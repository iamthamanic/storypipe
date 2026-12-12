"""Deterministic object-centric grasp candidates + scoring.

Provenance: high-level *ideas* (sample approach angles, wrap fingers knuckle-first,
score contact vs penetration, mark slip) align with the public Handhold MIT design
docs. Algorithms here are StoryPipe-owned Python — not a port of Handhold TypeScript.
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
            pen = obj.capsule_penetration(seg.origin, seg.tip, seg.radius)
            # stop when skin would penetrate beyond a thin contact band
            if pen > 0.0015:
                break
            best = flex
            # contact: within band
            if abs(pen) < 0.0015 and pen >= -0.0005:
                # keep closing slightly for wrap pressure on distal joints only
                if joint_i == 0:
                    break
        pose[name] = {"flex": best, "abd": pose.get(name, {}).get("abd", 0.0)}
    return pose


def wrap_pose(obj: CylinderObject, *, wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll,
              props: HandProportions | None = None, side: str = "right",
              thumb_lag: bool = True) -> dict:
    """Close fingers onto the object; thumb closes after fingers (observable behaviour)."""
    props = props or HandProportions.katulu_rig2()
    bones = build_bones(props, side=side)
    pose = open_pose()
    # slight abduction fan
    pose["index_0"]["abd"] = -0.06
    pose["ring_0"]["abd"] = 0.06
    pose["pinky_0"]["abd"] = 0.12
    pose["thumb_0"]["abd"] = 0.85
    pose["thumb_0"]["flex"] = 0.35

    order = ["index", "middle", "ring", "pinky"]
    if not thumb_lag:
        order = ["thumb"] + order
    for f in order:
        pose = _close_finger_onto(obj, f, pose, bones, props, wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll)
        pose = couple_fingers(pose, strength=0.18)
    if thumb_lag:
        pose = _close_finger_onto(obj, "thumb", pose, bones, props, wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll)
    return clamp_pose(pose, bones)


def _evaluate(obj, pose, bones, props, wrist_xyz, wrist_yaw, wrist_pitch, wrist_roll) -> dict:
    joints = fk(bones, pose, props, wrist_xyz=wrist_xyz, wrist_yaw=wrist_yaw,
                wrist_pitch=wrist_pitch, wrist_roll=wrist_roll)
    pen = 0.0
    contacts = 0
    segments = 0
    for j in joints:
        if j.name == "palm":
            continue
        segments += 1
        p = obj.capsule_penetration(j.origin, j.tip, j.radius)
        if p > pen:
            pen = p
        # near-contact band
        if -0.002 <= p <= 0.0018:
            contacts += 1
    wrap_ratio = contacts / max(1, segments)
    # thumb opposition: tip should be near bottle and roughly opposite the fingers
    tips = {j.name.split("_")[0]: j.tip for j in joints if j.name.endswith("_2")}
    thumb_ok = False
    if "thumb" in tips and "index" in tips:
        t, i = tips["thumb"], tips["index"]
        # vectors from bottle centre
        c = obj.center
        vt = (t[0] - c[0], t[2] - c[2])
        vi = (i[0] - c[0], i[2] - c[2])
        nt = math.hypot(*vt) or 1.0
        ni = math.hypot(*vi) or 1.0
        dot = (vt[0] * vi[0] + vt[1] * vi[1]) / (nt * ni)
        thumb_ok = dot < 0.35 and abs(nt - obj.radius) < obj.radius * 0.85
    # score: contacts good, penetration bad, wrap good, thumb bonus
    score = contacts * 1.0 + wrap_ratio * 4.0 + (1.5 if thumb_ok else 0.0) - pen * 80.0
    holds = contacts >= 4 and pen <= 0.0025 and wrap_ratio >= 0.25
    reason = "ok" if holds else (
        "penetration" if pen > 0.0025 else
        "insufficient_contact" if contacts < 4 else
        "weak_wrap"
    )
    return {
        "score": score, "contacts": contacts, "penetration": pen,
        "wrap_ratio": wrap_ratio, "holds": holds, "reason": reason, "thumb_ok": thumb_ok,
    }


def search_grasps(obj: CylinderObject | None = None, *, side: str = "right",
                  props: HandProportions | None = None,
                  yaw_samples: int = 12, standoff: float | None = None) -> list[GraspCandidate]:
    """Sample approach yaws around the bottle; wrap; score. Deterministic order."""
    obj = obj or KATULU_MEDICINE_BOTTLE
    props = props or HandProportions.katulu_rig2()
    # Standoff scales with palm so Katulu-sized hands still reach wrap_M.
    stand = float(standoff) if standoff is not None else (props.palm_length * 0.62 + 0.006)
    bones = build_bones(props, side=side)
    cands: list[GraspCandidate] = []
    for i in range(yaw_samples):
        yaw = (2.0 * math.pi * i) / yaw_samples
        # wrist outside the cylinder along −normal (palm faces object)
        nx, nz = math.cos(yaw), math.sin(yaw)
        wrist = (
            obj.center[0] - nx * (obj.radius + stand),
            obj.center[1] - 0.01,
            obj.center[2] - nz * (obj.radius + stand),
        )
        # palm faces +normal toward bottle; fingers roughly +Y (up the bottle) for wrap_M
        wrist_yaw = yaw + math.pi  # face inward
        wrist_pitch = -0.35
        wrist_roll = 0.15 if side == "right" else -0.15
        pose = wrap_pose(obj, wrist_xyz=wrist, wrist_yaw=wrist_yaw, wrist_pitch=wrist_pitch,
                         wrist_roll=wrist_roll, props=props, side=side)
        ev = _evaluate(obj, pose, bones, props, wrist, wrist_yaw, wrist_pitch, wrist_roll)
        cands.append(GraspCandidate(
            approach_yaw=yaw, wrist_xyz=wrist, wrist_yaw=wrist_yaw, wrist_pitch=wrist_pitch,
            wrist_roll=wrist_roll, pose=pose, score=ev["score"], contacts=ev["contacts"],
            penetration=ev["penetration"], wrap_ratio=ev["wrap_ratio"], holds=ev["holds"],
            reason=ev["reason"],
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
    }
