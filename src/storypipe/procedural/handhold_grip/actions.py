"""Bundle grip-zone extraction, wrist solve, hold invariant, and action parsing."""
from __future__ import annotations

from .math_types import _mat_from_trs
from pathlib import Path

import math

from ...errors import StoryPipeError
from .math_types import GripZoneSpec, _mat_decompose_trs, _mat_invert, _mat_mul

def grip_zone_from_bundle(
    bundle: dict,
    *,
    side: str | None = None,
    grip_id: str = "cup_wrap",
    allowed_sides: tuple[str, ...] | None = None,
) -> GripZoneSpec:
    """Build a full spatial ``GripZoneSpec`` from a validated G02c/d grip-first bundle."""
    pose = bundle["pose"]
    pose_side = str(side or pose.get("handedness") or bundle.get("side") or "right")
    pm = bundle["prop_manifest"]
    zone = pm.get("grip_zone") or {}
    y_rng = zone.get("y_range_m") or [-0.04, 0.03]
    y_min = float(y_rng[0])
    y_max = float(y_rng[1])
    y_center = 0.5 * (y_min + y_max)

    oih = pose["objectInHandBone"]
    t_wrist_prop = _mat_from_trs(
        oih["position"],
        oih["quaternion"],
        oih.get("scale") or [1.0, 1.0, 1.0],
    )
    t_prop_wrist = _mat_invert(t_wrist_prop)
    # Approach direction in prop-local XZ plane pointing from prop center toward wrist
    wx, wz = float(t_prop_wrist[12]), float(t_prop_wrist[14])
    wn = math.hypot(wx, wz)
    if wn > 1e-6:
        approach = (wx / wn, 0.0, wz / wn)
    else:
        approach = (0.0, 0.0, 1.0)

    sides = tuple(allowed_sides) if allowed_sides is not None else (pose_side,)
    return GripZoneSpec(
        grip_id=str(grip_id),
        prop_id=str(pm.get("asset_id") or "prop"),
        prop_sha256=str(bundle.get("prop_sha256") or pm.get("sha256") or ""),
        diameter_mm=float(zone.get("diameter_mm") or pm.get("body_diameter_mm") or 55.0),
        y_range_m=(y_min, y_max),
        local_y_min_m=float(pm.get("local_y_min_m", -0.056)),
        position_local=(0.0, y_center, 0.0),
        orientation_local_quat=(0.0, 0.0, 0.0, 1.0),
        grip_axis_local=(0.0, 1.0, 0.0),
        compatible_pose_id=str(pose.get("pose_id") or Path(bundle.get("pose_path") or f"{pose_side}-cup").stem),
        compatible_pose_sha256=str(bundle.get("pose_sha256") or ""),
        allowed_sides=sides,
        approach_direction_local=approach,
        object_in_hand_bone_mat4=t_wrist_prop,
        object_in_hand_bone_trs={
            "position": [float(v) for v in oih["position"]],
            "quaternion": [float(v) for v in oih["quaternion"]],
            "scale": [float(v) for v in (oih.get("scale") or [1.0, 1.0, 1.0])],
        },
    )


def solve_wrist_from_prop_grip(
    prop_world_mat4: list[float],
    grip_zone: GripZoneSpec,
    *,
    side: str,
) -> list[float]:
    """Compute world wrist matrix from prop world transform + validated ``objectInHandBone``.

    Satisfies ``T_world_wrist @ T_wrist_prop == T_world_prop``.
    """
    if side not in grip_zone.allowed_sides:
        raise StoryPipeError(
            "GRIP_SIDE_INVALID",
            f"side {side!r} not in allowed_sides={grip_zone.allowed_sides} for grip {grip_zone.grip_id}",
            stage="procedural.handhold_grip",
        )
    if len(prop_world_mat4) != 16:
        raise StoryPipeError("GRIP_TRANSFORM_INVALID", "prop_world_mat4 must be 16 floats")
    t_prop_wrist = _mat_invert(grip_zone.object_in_hand_bone_mat4)
    return _mat_mul(prop_world_mat4, t_prop_wrist)


def verify_hold_binding_invariant(
    hand_world_mat4: list[float],
    prop_world_mat4: list[float],
    grip_zone: GripZoneSpec,
) -> dict:
    """Measure translation & rotation drift from ``T_world_handBone @ T_handBone_prop == T_world_prop``."""
    expected_prop = _mat_mul(hand_world_mat4, grip_zone.object_in_hand_bone_mat4)
    pe, qe, _ = _mat_decompose_trs(expected_prop)
    pa, qa, _ = _mat_decompose_trs(prop_world_mat4)
    pos_err_mm = math.sqrt(sum((pe[i] - pa[i]) ** 2 for i in range(3))) * 1000.0
    dot_q = abs(sum(qe[i] * qa[i] for i in range(4)))
    dot_q = max(-1.0, min(1.0, dot_q))
    rot_err_deg = math.degrees(2.0 * math.acos(dot_q))
    return {
        "slip_mm": float(pos_err_mm),
        "rot_err_deg": float(rot_err_deg),
        "invariant_ok": bool(pos_err_mm < 1e-3 and rot_err_deg < 1e-2),
    }


def _rodrigues(v: tuple[float, float, float], axis: tuple[float, float, float], angle_rad: float) -> tuple[float, float, float]:
    import numpy as np

    k = np.asarray(axis, dtype=float)
    kn = float(np.linalg.norm(k))
    if kn < 1e-12 or abs(angle_rad) < 1e-12:
        return (float(v[0]), float(v[1]), float(v[2]))
    k = k / kn
    vec = np.asarray(v, dtype=float)
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    rot = vec * c + np.cross(k, vec) * s + k * (float(np.dot(k, vec)) * (1.0 - c))
    return (float(rot[0]), float(rot[1]), float(rot[2]))


def prop_world_from_reference(
    position_xyz: tuple[float, float, float],
    *,
    up_dir: tuple[float, float, float] = (0.0, 1.0, 0.0),
    facing_dir: tuple[float, float, float] = (0.0, 0.0, 1.0),
    roll_deg: float = 0.0,
    roll_axis_world: tuple[float, float, float] | None = None,
) -> list[float]:
    """Construct an unambiguous 4x4 column-major prop world matrix from explicit reference axes."""
    import numpy as np

    y = np.asarray(up_dir, dtype=float)
    yn = float(np.linalg.norm(y))
    y = y / (yn or 1.0)
    f = np.asarray(facing_dir, dtype=float)
    z = f - float(np.dot(f, y)) * y
    zn = float(np.linalg.norm(z))
    if zn < 1e-8:
        alt = np.array([0.0, 0.0, 1.0], dtype=float) if abs(y[2]) < 0.9 else np.array([1.0, 0.0, 0.0], dtype=float)
        z = alt - float(np.dot(alt, y)) * y
        zn = float(np.linalg.norm(z)) or 1.0
    z = z / zn
    x = np.cross(y, z)
    xn = float(np.linalg.norm(x)) or 1.0
    x = x / xn

    if abs(float(roll_deg)) > 1e-9:
        ax = roll_axis_world if roll_axis_world is not None else (float(z[0]), float(z[1]), float(z[2]))
        ang = math.radians(float(roll_deg))
        x = np.asarray(_rodrigues(tuple(x), ax, ang), dtype=float)
        y = np.asarray(_rodrigues(tuple(y), ax, ang), dtype=float)
        z = np.asarray(_rodrigues(tuple(z), ax, ang), dtype=float)

    M = np.eye(4, dtype=float)
    M[:3, 0] = x
    M[:3, 1] = y
    M[:3, 2] = z
    M[:3, 3] = np.asarray(position_xyz, dtype=float)
    return M.reshape(16, order="F").tolist()


SPATIAL_HAND_VERBS = frozenset({
    "idle", "reach", "grasp", "hold", "lift", "present",
    "extend", "rotate_wrist", "place", "release", "move_behind",
})


def parse_spatial_hand_action(action: dict) -> dict:
    """Deterministically validate a spatial hand action from an episode plan (zero runtime LLM)."""
    if not isinstance(action, dict):
        raise StoryPipeError("SPATIAL_ACTION_INVALID", "action must be a dict")
    side = action.get("side")
    verb = action.get("verb")
    if side not in ("left", "right"):
        raise StoryPipeError("SPATIAL_ACTION_SIDE", f"invalid hand side: {side!r}")
    if verb not in SPATIAL_HAND_VERBS:
        raise StoryPipeError("SPATIAL_ACTION_VERB", f"invalid spatial hand verb: {verb!r}")
    out = {
        "side": side,
        "verb": verb,
        "prop_id": action.get("prop_id"),
        "grip_id": action.get("grip_id"),
        "reference_pose": action.get("reference_pose"),
    }
    if verb in ("grasp", "hold", "lift", "present", "extend", "rotate_wrist", "place"):
        if not out["prop_id"]:
            raise StoryPipeError("SPATIAL_ACTION_PROP", f"verb {verb!r} requires prop_id")
    return out
