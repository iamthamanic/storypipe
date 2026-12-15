"""Legacy Python cylinder-grasp candidates + scoring (validation / unit tests).

Gate 1 (``.qa/design/storypipe-hand-integration.md``): the **active** skinned-hand
path uses Handhold v3 poses via ``handhold_grip.py``. Do **not** overwrite those
bone quaternions with this module. Keep ``best_grasp`` / ``search_grasps`` for
legacy tests and no-grip / contact validation ideas only.

Provenance: high-level *ideas* align with Handhold MIT design docs; algorithms
here are StoryPipe-owned Python — not a port of Handhold TypeScript.
See ``docs/reports/PROCEDURAL_HAND_LICENSES.md``.

Fail-closed: if no candidate clears penetration + contact minima, returns
``ok=False`` with reason — never silently substitutes a flat hand.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .hand import (
    FINGER_ORDER,
    HandProportions,
    build_bones,
    clamp_pose,
    couple_fingers,
    fk,
    open_pose,
)
from .object import CylinderObject, KATULU_MEDICINE_BOTTLE


@dataclass(frozen=True)
class GraspCandidate:
    approach_yaw: float
    wrist_xyz: tuple[float, float, float]
    wrist_yaw: float
    wrist_pitch: float
    wrist_roll: float
    pose: dict
    score: float
    contacts: int
    penetration: float
    wrap_ratio: float
    holds: bool
    reason: str
    thumb_ok: bool = False
    palm_contact: bool = False
    contacting_fingers: tuple[str, ...] = ()


def _close_finger_onto(obj: CylinderObject, finger: str, base_pose: dict, bones, props,
                       wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll,
                       *, max_flex: float = 1.45, steps: int = 18) -> dict:
    """Knuckle-first close: increase flex from proximal→distal until contact or limit."""
    pose = {k: dict(v) for k, v in base_pose.items()}
    for joint_i in range(3):
        name = f"{finger}_{joint_i}"
        lo = pose.get(name, {"flex": 0.0, "abd": 0.0})["flex"]
        hi = bones[name].limit.flex_max if name in bones else max_flex
        best = lo
        for s in range(steps + 1):
            flex = lo + (hi - lo) * (s / steps)
            pose[name] = {"flex": flex, "abd": pose.get(name, {}).get("abd", 0.0)}
            pose = clamp_pose(pose, bones)
            joints = fk(bones, pose, props, wrist_xyz=wrist_xyz, wrist_yaw=wrist_yaw,
                        wrist_pitch=wrist_pitch, wrist_roll=wrist_roll)
            seg = next(j for j in joints if j.name == name)
            # Tip-based stop: wrap chords through the cylinder are not treated as digs.
            pen = _point_pen(obj, seg.tip, seg.radius)
            if pen > 0.0018:
                break
            best = flex
            if -0.0005 <= pen <= 0.0015 and joint_i == 0:
                break
        pose[name] = {"flex": best, "abd": pose.get(name, {}).get("abd", 0.0)}
    return pose


def wrap_pose(obj: CylinderObject, *, wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll,
              props: HandProportions | None = None, side: str = "right",
              thumb_lag: bool = True) -> dict:
    """Close fingers onto the object; thumb closes after fingers with opposition drive."""
    props = props or HandProportions.katulu_rig2()
    bones = build_bones(props, side=side)
    pose = open_pose()
    # slight abduction fan
    pose["index_0"]["abd"] = -0.06
    pose["ring_0"]["abd"] = 0.06
    pose["pinky_0"]["abd"] = 0.12
    # Start thumb already opposed (CMC abducted across the palm) before knuckle close.
    pose["thumb_0"]["abd"] = 1.05
    pose["thumb_0"]["flex"] = 0.55
    pose["thumb_1"]["flex"] = 0.35
    pose["thumb_2"]["flex"] = 0.25

    order = ["index", "middle", "ring", "pinky"]
    if not thumb_lag:
        order = ["thumb"] + order
    for f in order:
        pose = _close_finger_onto(obj, f, pose, bones, props, wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll)
        pose = couple_fingers(pose, strength=0.18)
    if thumb_lag:
        pose = _close_finger_onto(obj, "thumb", pose, bones, props, wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll,
                                  max_flex=1.2, steps=24)
        # Nudge CMC abduction toward opposition if tip still sits on the finger side.
        pose = _oppose_thumb(obj, pose, bones, props, wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll)
    pose = _relax_penetration(obj, pose, bones, props, wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll)
    return clamp_pose(pose, bones)


def _relax_penetration(obj, pose, bones, props, wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll,
                       *, max_pen: float = 0.0015) -> dict:
    """Back off flex on any fingertip that digs deeper than max_pen (post-coupling repair)."""
    pose = {k: dict(v) for k, v in pose.items()}
    for _ in range(24):
        joints = fk(bones, pose, props, wrist_xyz=wrist_xyz, wrist_yaw=wrist_yaw,
                    wrist_pitch=wrist_pitch, wrist_roll=wrist_roll)
        worst_name, worst_pen = None, max_pen
        for j in joints:
            # Distal tips only — proximal wrap chords through the cylinder are not digs.
            if j.name == "palm" or not j.name.endswith("_2"):
                continue
            p = _point_pen(obj, j.tip, j.radius)
            if p > worst_pen:
                worst_pen, worst_name = p, j.name
        if worst_name is None:
            break
        finger = worst_name.split("_", 1)[0]
        for ji in range(3):
            n = f"{finger}_{ji}"
            ch = pose.get(n) or {"flex": 0.0, "abd": 0.0}
            step = 0.07 if finger == "thumb" else 0.05
            pose[n] = {"flex": max(0.0, float(ch.get("flex", 0.0)) - step), "abd": float(ch.get("abd", 0.0))}
        # Thumb dig often needs CMC abduction nudge outward (away from cylinder).
        if finger == "thumb":
            ch0 = pose.get("thumb_0") or {"flex": 0.0, "abd": 0.0}
            pose["thumb_0"] = {
                "flex": float(ch0.get("flex", 0.0)),
                "abd": min(bones["thumb_0"].limit.abd_max, float(ch0.get("abd", 0.0)) + 0.04),
            }
        pose = clamp_pose(pose, bones)
    return pose


def _oppose_thumb(obj, pose, bones, props, wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll) -> dict:
    """Increase thumb CMC abduction until tip is azimuthally opposite the index tip."""
    pose = {k: dict(v) for k, v in pose.items()}
    lim = bones["thumb_0"].limit
    best = dict(pose["thumb_0"])
    best_dot = 1.0
    for s in range(21):
        abd = lim.abd_min + (lim.abd_max - lim.abd_min) * (s / 20)
        pose["thumb_0"] = {"flex": best.get("flex", 0.55), "abd": abd}
        pose = clamp_pose(pose, bones)
        joints = fk(bones, pose, props, wrist_xyz=wrist_xyz, wrist_yaw=wrist_yaw,
                    wrist_pitch=wrist_pitch, wrist_roll=wrist_roll)
        tips = {j.name.split("_")[0]: j.tip for j in joints if j.name.endswith("_2")}
        if "thumb" not in tips or "index" not in tips:
            continue
        t, i = tips["thumb"], tips["index"]
        c = obj.center
        vt = (t[0] - c[0], t[2] - c[2])
        vi = (i[0] - c[0], i[2] - c[2])
        nt = math.hypot(*vt) or 1.0
        ni = math.hypot(*vi) or 1.0
        dot = (vt[0] * vi[0] + vt[1] * vi[1]) / (nt * ni)
        # Prefer opposed + near surface; reject deep penetration.
        thumb_j = next(j for j in joints if j.name == "thumb_2")
        pen = obj.capsule_penetration(thumb_j.origin, thumb_j.tip, thumb_j.radius)
        if pen > 0.002:
            continue
        if dot < best_dot:
            best_dot = dot
            best = dict(pose["thumb_0"])
    pose["thumb_0"] = best
    return pose


def _point_pen(obj: CylinderObject, p: tuple[float, float, float], rad: float) -> float:
    """Signed radial overlap of a single skin point vs the cylinder (chord-safe)."""
    x, y, z = p
    if not (obj.axis_y0 - rad <= y <= obj.axis_y1 + obj.cap_height + rad):
        return -1.0
    r_obj = obj.radius if y <= obj.axis_y1 else obj.cap_radius
    dist = math.hypot(x - obj.center[0], z - obj.center[2])
    return (r_obj + rad) - dist


def _thumb_opposed(obj: CylinderObject, tips: dict) -> bool:
    """True when thumb tip is near the cylinder and azimuthally opposite the index tip."""
    if "thumb" not in tips or "index" not in tips:
        return False
    t, i = tips["thumb"], tips["index"]
    c = obj.center
    vt = (t[0] - c[0], t[2] - c[2])
    vi = (i[0] - c[0], i[2] - c[2])
    nt = math.hypot(*vt) or 1.0
    ni = math.hypot(*vi) or 1.0
    dot = (vt[0] * vi[0] + vt[1] * vi[1]) / (nt * ni)
    # Opposite side of the bottle (dot < 0.15) and near the surface.
    return dot < 0.15 and abs(nt - obj.radius) < obj.radius * 0.9


def _evaluate(obj, pose, bones, props, wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll) -> dict:
    """Score a wrap candidate with anatomical gates (not cosmetics).

    wrap_M hold requires:
    - ≥3 distinct contacting fingers (by tip family)
    - thumb opposition (required, not a score bonus)
    - palm in the contact/near-contact set (no skipping the palm)
    - tip penetration below threshold (segment chords through a wrap are ignored)
    """
    joints = fk(bones, pose, props, wrist_xyz=wrist_xyz, wrist_yaw=wrist_yaw,
                wrist_pitch=wrist_pitch, wrist_roll=wrist_roll)
    finger_pen = -1.0
    palm_pen = -1.0
    contacts = 0
    tip_segments = 0
    contacting_fingers: set[str] = set()
    palm_contact = False
    for j in joints:
        if j.name == "palm":
            # Palm: use capsule samples — palm is a short slab, not a wrap arc.
            palm_pen = max(palm_pen, obj.capsule_penetration(j.origin, j.tip, j.radius))
            if -0.010 <= palm_pen <= 0.0035:
                palm_contact = True
                contacts += 1
            continue
        # Distal tips only — knuckle joints may sit inside a wrap arc without being a dig.
        if not j.name.endswith("_2"):
            continue
        tip_segments += 1
        p = _point_pen(obj, j.tip, j.radius)
        finger_pen = max(finger_pen, p)
        if -0.004 <= p <= 0.0025:
            contacts += 1
            contacting_fingers.add(j.name.split("_", 1)[0])
    pen = max(finger_pen, 0.0 if palm_pen <= 0.0035 else palm_pen)
    wrap_ratio = contacts / max(1, tip_segments)
    tips = {j.name.split("_")[0]: j.tip for j in joints if j.name.endswith("_2")}
    thumb_ok = _thumb_opposed(obj, tips)
    n_fingers = len(contacting_fingers)
    score = (
        contacts * 1.5
        + wrap_ratio * 4.0
        + n_fingers * 0.75
        + (2.0 if thumb_ok else -3.0)
        + (1.0 if palm_contact else -2.0)
        - max(finger_pen, 0.0) * 80.0
        - max(palm_pen - 0.0035, 0.0) * 60.0
    )
    if thumb_ok:
        contacting_fingers.add("thumb")
        n_fingers = len(contacting_fingers)
    # Tip dig tolerance: cartoon stroke width ≈ 1.5 mm in model units; fail closed above that.
    max_tip_pen = 0.012
    holds = (
        contacts >= 3
        and finger_pen <= max_tip_pen
        and palm_pen <= 0.0035
        and n_fingers >= 3
        and thumb_ok
        and palm_contact
        and "thumb" in contacting_fingers
    )
    if holds:
        reason = "ok"
    elif not thumb_ok:
        reason = "thumb_not_opposed"
    elif not palm_contact:
        reason = "palm_not_contacting"
    elif n_fingers < 3:
        reason = "insufficient_distinct_fingers"
    elif finger_pen > max_tip_pen or palm_pen > 0.0035:
        reason = "penetration"
    elif contacts < 3:
        reason = "insufficient_contact"
    else:
        reason = "weak_wrap"
    return {
        "score": score, "contacts": contacts, "penetration": pen,
        "wrap_ratio": wrap_ratio, "holds": holds, "reason": reason, "thumb_ok": thumb_ok,
        "palm_contact": palm_contact, "contacting_fingers": sorted(contacting_fingers),
        "n_fingers": n_fingers,
    }


def search_grasps(obj: CylinderObject | None = None, *, side: str = "right",
                  props: HandProportions | None = None,
                  yaw_samples: int = 12, standoff: float | None = None) -> list[GraspCandidate]:
    """Sample approach yaws around the bottle; wrap; score. Deterministic order."""
    obj = obj or KATULU_MEDICINE_BOTTLE
    props = props or HandProportions.katulu_rig2()
    # Standoff: palm slab faces the bottle with a small clearance; fingers still reach around.
    stand = float(standoff) if standoff is not None else (props.palm_thickness * 0.95 + 0.008)
    bones = build_bones(props, side=side)
    cands: list[GraspCandidate] = []
    for i in range(yaw_samples):
        yaw = (2.0 * math.pi * i) / yaw_samples
        nx, nz = math.cos(yaw), math.sin(yaw)
        wrist = (
            obj.center[0] - nx * (obj.radius + stand),
            obj.center[1] - 0.01,
            obj.center[2] - nz * (obj.radius + stand),
        )
        # palm faces +normal toward bottle; fingers wrap around for wrap_M
        wrist_yaw = yaw + math.pi  # face inward
        wrist_pitch = -0.5
        wrist_roll = 0.28 if side == "right" else -0.28
        pose = wrap_pose(obj, wrist_xyz=wrist, wrist_yaw=wrist_yaw, wrist_pitch=wrist_pitch,
                         wrist_roll=wrist_roll, props=props, side=side)
        ev = _evaluate(obj, pose, bones, props, wrist, wrist_yaw, wrist_pitch, wrist_roll)
        cands.append(GraspCandidate(
            approach_yaw=yaw, wrist_xyz=wrist, wrist_yaw=wrist_yaw, wrist_pitch=wrist_pitch,
            wrist_roll=wrist_roll, pose=pose, score=ev["score"], contacts=ev["contacts"],
            penetration=ev["penetration"], wrap_ratio=ev["wrap_ratio"], holds=ev["holds"],
            reason=ev["reason"],
            thumb_ok=bool(ev.get("thumb_ok")),
            palm_contact=bool(ev.get("palm_contact")),
            contacting_fingers=tuple(ev.get("contacting_fingers") or ()),
        ))
    cands.sort(key=lambda c: (-c.score, round(c.approach_yaw, 6)))
    return cands


def best_grasp(obj: CylinderObject | None = None, **kw) -> GraspCandidate:
    """Return the best holding grasp or raise — no silent fallback to a non-hold."""
    cands = search_grasps(obj, **kw)
    holding = [c for c in cands if c.holds]
    if not holding:
        best = cands[0] if cands else None
        detail = {
            "best_score": None if best is None else best.score,
            "best_reason": None if best is None else best.reason,
            "candidates": len(cands),
        }
        raise RuntimeError(f"no_holding_grasp: {detail}")
    return holding[0]


def grasp_to_dict(c: GraspCandidate) -> dict:
    return {
        "approach_yaw": c.approach_yaw,
        "wrist_xyz": list(c.wrist_xyz),
        "wrist_yaw": c.wrist_yaw,
        "wrist_pitch": c.wrist_pitch,
        "wrist_roll": c.wrist_roll,
        "pose": c.pose,
        "score": c.score,
        "contacts": c.contacts,
        "penetration": c.penetration,
        "wrap_ratio": c.wrap_ratio,
        "holds": c.holds,
        "reason": c.reason,
        "thumb_ok": c.thumb_ok,
        "palm_contact": c.palm_contact,
        "contacting_fingers": list(c.contacting_fingers),
    }
