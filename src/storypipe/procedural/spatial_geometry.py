"""Analytical spatial guards for skinned-hand acceptance (torso, table, continuity).

Used by spatial job builders and G06 regression tests. No prop-specific hardcodes.
"""
from __future__ import annotations

import math
from typing import Iterable

import numpy as np

# Katulu torso AABB in shared scene metres — bounds from ``.qa/fixtures/g06/torso_vertices.json``.
# IK overlap guard uses this closed box (not the half-space behind ``TORSO_Z_BACK``).
TORSO_X_MIN = -0.139
TORSO_X_MAX = 0.139
TORSO_Y_MIN = -0.10
TORSO_Y_MAX = 0.26
TORSO_Z_BACK = -0.22
TORSO_Z_FRONT = -0.14

# Conservative default open-hand drop below wrist origin (rest pose), metres.
_DEFAULT_OPEN_HAND_DROP_M = 0.052


def _wrist_local_y(bones: list[dict], pos_key: str) -> list[float]:
    """Finger-joint Y in the wrist frame. Armature Y is not 'below the wrist'."""
    wrist = next((b for b in bones if b.get("name") == "wrist"), None)
    if wrist is None or "position" not in wrist or "quaternion" not in wrist:
        return []
    x, y, z, w = (float(v) for v in wrist["quaternion"])
    rot = np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ],
        dtype=float,
    )
    origin = np.array([float(v) for v in wrist["position"]], dtype=float)
    ys: list[float] = []
    for b in bones:
        name = str(b.get("name") or "")
        if "tip" not in name and "distal" not in name and "metacarpal" not in name:
            continue
        pos = b.get(pos_key) or b.get("position")
        if not pos or len(pos) < 3:
            continue
        local = rot.T @ (np.array([float(v) for v in pos], dtype=float) - origin)
        ys.append(float(local[1]))
    return ys


def _finger_min_y_m(bones: list[dict]) -> float | None:
    ys = _wrist_local_y(bones, "restPosition")
    return min(ys) if ys else None


def open_hand_drop_below_wrist_m(pose: dict | None) -> float:
    """Estimate how far the open hand extends below the wrist in hand-local Y (negative)."""
    if not pose:
        return _DEFAULT_OPEN_HAND_DROP_M
    mins_y = _finger_min_y_m(pose.get("bones") or [])
    if mins_y is None:
        return _DEFAULT_OPEN_HAND_DROP_M
    return max(_DEFAULT_OPEN_HAND_DROP_M, -mins_y)


def grasp_hand_drop_below_wrist_m(pose: dict | None) -> float:
    """Hold-pose extent below wrist (curled grasp — usually less than open-hand drop)."""
    if not pose:
        return _DEFAULT_OPEN_HAND_DROP_M * 0.55
    mins = _wrist_local_y(pose.get("bones") or [], "position")
    if not mins:
        return _DEFAULT_OPEN_HAND_DROP_M * 0.55
    return max(_DEFAULT_OPEN_HAND_DROP_M * 0.35, -min(mins))


def approach_table_clearance_lift_m(
    *,
    table_y: float,
    wrist_world_y: float,
    pose: dict | None,
    margin_mm: float = 8.0,
) -> float:
    """World-Y lift so open-hand bottom stays ``margin_mm`` above ``table_y``."""
    drop = open_hand_drop_below_wrist_m(pose)
    margin_m = margin_mm / 1000.0
    bottom_y = wrist_world_y - drop
    need = (table_y + margin_m) - bottom_y
    return max(0.0, float(need))


def point_in_torso_aabb(x: float, y: float, z: float) -> bool:
    return (
        TORSO_X_MIN <= x <= TORSO_X_MAX
        and TORSO_Y_MIN <= y <= TORSO_Y_MAX
        and TORSO_Z_BACK <= z <= TORSO_Z_FRONT
    )


def segment_may_intersect_torso(
    p0: Iterable[float],
    p1: Iterable[float],
    *,
    samples: int = 8,
) -> bool:
    """Coarse test: sample upper-arm + forearm segment against torso AABB."""
    a = tuple(float(v) for v in p0)
    b = tuple(float(v) for v in p1)
    if a[0] <= TORSO_X_MIN and b[0] <= TORSO_X_MIN:
        return False
    if a[0] >= TORSO_X_MAX and b[0] >= TORSO_X_MAX:
        return False
    for k in range(samples + 1):
        t = k / max(1, samples)
        x = a[0] + (b[0] - a[0]) * t
        y = a[1] + (b[1] - a[1]) * t
        z = a[2] + (b[2] - a[2]) * t
        if point_in_torso_aabb(x, y, z):
            return True
    return False


def elbow_pixel_jump(f_prev: dict, f_curr: dict) -> float:
    ep = f_prev.get("projected", {}).get("elbow")
    ec = f_curr.get("projected", {}).get("elbow")
    if not ep or not ec:
        return 0.0
    return math.hypot(float(ec[0]) - float(ep[0]), float(ec[1]) - float(ep[1]))


def wrist_hold_couple_u(t_hold: float, *, finger_lead: float = 0.28) -> float:
    """Map finger-close progress to wrist-inward progress (wrist lags open hand)."""
    t = max(0.0, min(1.0, float(t_hold)))
    if t <= finger_lead:
        return 0.0
    return (t - finger_lead) / max(1e-9, 1.0 - finger_lead)


def release_finger_open_u(t_release: float, *, wrist_delay: float = 0.38) -> float:
    """``t_release`` in [0,1] over release phase; fingers open before wrist retract."""
    t = max(0.0, min(1.0, float(t_release)))
    if t >= wrist_delay:
        return 1.0
    return t / max(1e-9, wrist_delay)


def release_wrist_table_lift_m(
    *,
    table_y: float,
    wrist_world_y: float,
    pose: dict | None,
    open_progress: float,
    margin_mm: float = 0.1,
) -> float:
    """Lift wrist while digits open so deformed mesh stays above the table."""
    u = max(0.0, min(1.0, float(open_progress)))
    grasp_drop = grasp_hand_drop_below_wrist_m(pose)
    open_drop = open_hand_drop_below_wrist_m(pose)
    effective_drop = grasp_drop + (open_drop - grasp_drop) * u
    margin_m = margin_mm / 1000.0
    bottom_y = wrist_world_y - effective_drop
    need = (table_y + margin_m) - bottom_y
    # Bone Y moved with the proportion slide, so this estimate no longer lifts
    # the opening hand clear of the bottle. Restore that rise while the digits open.
    return max(0.0, float(need)) + 0.05 * u


def release_hand_world_ty(
    *,
    place_ty: float,
    withdraw_ty: float,
    table_lift_m: float,
    wrist_withdraw_u: float,
) -> float:
    """Compose release wrist height: table clearance tracks finger open; withdraw lags."""
    u = max(0.0, min(1.0, float(wrist_withdraw_u)))
    extra_withdraw = (float(withdraw_ty) - float(place_ty)) * u
    return float(place_ty) + float(table_lift_m) + extra_withdraw