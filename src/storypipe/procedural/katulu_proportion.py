"""Pre-solve Katulu hand and bottle proportions (issue #7).

The series measurement is wrist-to-middle-fingertip / bottle diameter =
``41.25 / 23`` px (about 1.79). Bottle body height is 1.93 diameters.
The cap is 0.83 diameters across and 0.38 diameters tall.

These are fixed inputs. The grip solver does not scale the hand or the
bottle to chase them. ``apply_katulu_length_ratio`` shortens the palm by
sliding the finger rig toward the wrist. Finger segment lengths stay put,
so the measured grip aperture stays the bottle diameter.
"""
from __future__ import annotations

import json
from .hand_protocol import SkinnedHand

import numpy as np

# rig2 hand_length_check ref_relaxed / medicine_bottle wrap_M diameter_px
HAND_LENGTH_PER_DIAMETER = 41.25 / 23.0
BOTTLE_BODY_HEIGHT_PER_DIAMETER = 1.93
CAP_DIAMETER_PER_DIAMETER = 0.83
CAP_HEIGHT_PER_DIAMETER = 0.38

# Historical grip-body bottom, kept so the bottle still sits on the same table.
GRIP_Y_BOTTOM_M = -0.056


def grip_y_range_m(diameter_mm: float, y_bottom_m: float = GRIP_Y_BOTTOM_M) -> tuple[float, float]:
    """Body cylinder whose height is 1.93 diameters, bottom on the table anchor."""
    height = BOTTLE_BODY_HEIGHT_PER_DIAMETER * (float(diameter_mm) / 1000.0)
    y0 = float(y_bottom_m)
    return (y0, y0 + height)


def _pose_locals(pose: dict) -> dict[str, dict]:
    return {
        b["name"]: {"rotation": b["quaternion"], "translation": b["position"]}
        for b in pose.get("bones") or []
        if "quaternion" in b and "position" in b
    }


def wrist_to_middle_tip_m(hand: SkinnedHand, pose: dict) -> float:
    """Straight-line distance from the wrist joint to the middle fingertip, metres."""
    _V, Wm = hand.skin(_pose_locals(pose))
    inv = np.linalg.inv(Wm[hand.name["wrist"]])
    tip = Wm[hand.name["middle-finger-tip"]][:3, 3]
    pw = inv[:3, :3] @ tip + inv[:3, 3]
    return float(np.linalg.norm(pw))


def slide_object_with_fingers(m_oih: np.ndarray, slide_m: np.ndarray) -> np.ndarray:
    """Move the bottle by the same wrist-space slide as the finger rig."""
    out = np.array(m_oih, dtype=float, copy=True)
    out[:3, 3] = out[:3, 3] - np.asarray(slide_m, dtype=float)
    return out


def _slide_finger_rig(hand: SkinnedHand, pose: dict, slide_m: np.ndarray) -> dict:
    """Translate every non-wrist bone by ``slide_m`` in wrist space. Wrist stays."""
    out = json.loads(json.dumps(pose))
    slide = np.asarray(slide_m, dtype=float)
    locs = _pose_locals(out)
    _V, Wm = hand.skin(locs)
    inv = np.linalg.inv(Wm[hand.name["wrist"]])
    wrist_w = Wm[hand.name["wrist"]]
    by_name = {b["name"]: b for b in out.get("bones") or [] if "name" in b}
    for name, idx in hand.name.items():
        bone = by_name.get(name)
        if bone is None or name == "wrist" or "position" not in bone:
            continue
        origin = Wm[idx][:3, 3]
        local = inv[:3, :3] @ origin + inv[:3, 3]
        moved = local - slide
        world = wrist_w[:3, :3] @ moved + wrist_w[:3, 3]
        new_pos = [float(x) for x in world]
        old_pos = [float(x) for x in bone["position"]]
        bone["position"] = new_pos
        # Keep the rest→hold offset. Otherwise release opens back to the long bind
        # and the fingers sweep through the bottle.
        if "restPosition" in bone and bone["restPosition"] is not None:
            rest = [float(x) for x in bone["restPosition"]]
            bone["restPosition"] = [
                rest[i] + (new_pos[i] - old_pos[i]) for i in range(3)
            ]
    return out


def apply_katulu_length_ratio(hand: SkinnedHand, pose: dict, inscribed_diameter_mm: float) -> tuple[dict, float, np.ndarray]:
    """Slide the finger rig toward the wrist until wrist→middle tip is 1.79 × D.

    Returns the updated pose, the achieved tip distance in metres, and the
    wrist-space slide that was applied. The same slide moves the bottle so
    the fingers and the grip stay together. Finger segment lengths stay put.
    """
    d_m = float(inscribed_diameter_mm) / 1000.0
    if d_m <= 0.0:
        raise ValueError(f"inscribed diameter must be positive, got {inscribed_diameter_mm}")
    target = HAND_LENGTH_PER_DIAMETER * d_m
    tip_d = wrist_to_middle_tip_m(hand, pose)
    if tip_d < 1e-6:
        raise ValueError("middle fingertip is on the wrist; cannot apply the length ratio")
    locs = _pose_locals(pose)
    _V, Wm = hand.skin(locs)
    inv = np.linalg.inv(Wm[hand.name["wrist"]])
    tip_w = Wm[hand.name["middle-finger-tip"]][:3, 3]
    tip = inv[:3, :3] @ tip_w + inv[:3, 3]
    direction = tip / float(np.linalg.norm(tip))
    slide = direction * (tip_d - target)
    out = _slide_finger_rig(hand, pose, slide)
    achieved = wrist_to_middle_tip_m(hand, out)
    return out, achieved, slide
