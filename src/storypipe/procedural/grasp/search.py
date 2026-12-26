"""Grasp candidate evaluation, search, selection, and serialization."""
from __future__ import annotations

import math
from ..hand import HandProportions, build_bones, fk
from ..object import CylinderObject, KATULU_MEDICINE_BOTTLE
from .pose_ops import GraspCandidate, _point_pen, _thumb_opposed, wrap_pose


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
