"""Arm IK dataclasses, vector/quaternion math, and angle unwrapping."""
from __future__ import annotations

import numpy as np
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ArmJointLimits:
    """Anatomical joint angle bounds (degrees) for katulu-compatible humanoids."""
    elbow_min_deg: float = 4.0
    elbow_max_deg: float = 152.0
    shoulder_max_angle_deg: float = 145.0
    wrist_flex_max_deg: float = 85.0
    wrist_twist_min_deg: float = -125.0
    wrist_twist_max_deg: float = 125.0


@dataclass(frozen=True)
class ArmSpec:
    """Anatomical 3D two-bone arm definition in shared scene metres."""
    side: str  # "right" | "left"
    shoulder_world: tuple[float, float, float]
    upper_length_m: float
    forearm_length_m: float
    pole_hint_world: tuple[float, float, float]
    neutral_arm_dir: tuple[float, float, float] = (0.0, -1.0, 0.15)
    limits: ArmJointLimits = field(default_factory=ArmJointLimits)
    pole_prev_blend: float = 0.85


@dataclass(frozen=True)
class ArmIKSolution:
    """Solved spatial arm state with exact constant lengths and 4x4 bone frames."""
    side: str
    shoulder_world: tuple[float, float, float]
    elbow_world: tuple[float, float, float]
    wrist_world: tuple[float, float, float]
    wrist_target_world: tuple[float, float, float]
    wrist_quat_world: tuple[float, float, float, float]
    upper_mat4: list[float]
    forearm_mat4: list[float]
    wrist_mat4: list[float]
    upper_length_actual_m: float
    forearm_length_actual_m: float
    reachable: bool
    clamped: bool
    reach_ratio: float
    elbow_flex_deg: float
    shoulder_angle_deg: float
    wrist_flex_deg: float
    wrist_twist_deg: float
    within_limits: bool
    limit_violations: list[str]


def _normalize(v: np.ndarray, fallback: np.ndarray | None = None) -> np.ndarray:
    n = float(np.linalg.norm(v))
    if n > 1e-12:
        return v / n
    if fallback is not None:
        fn = float(np.linalg.norm(fallback))
        if fn > 1e-12:
            return fallback / fn
    return np.array([0.0, 1.0, 0.0], dtype=float)


def _quat_normalize(q: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    arr = np.asarray(q, dtype=float)
    n = float(np.linalg.norm(arr))
    if n < 1e-12:
        return (0.0, 0.0, 0.0, 1.0)
    arr = arr / n
    return (float(arr[0]), float(arr[1]), float(arr[2]), float(arr[3]))


def _quat_to_rot3(q: tuple[float, float, float, float]) -> np.ndarray:
    x, y, z, w = _quat_normalize(q)
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    return np.array([
        [1.0 - 2.0 * (yy + zz), 2.0 * (xy - wz), 2.0 * (xz + wy)],
        [2.0 * (xy + wz), 1.0 - 2.0 * (xx + zz), 2.0 * (yz - wx)],
        [2.0 * (xz - wy), 2.0 * (yz + wx), 1.0 - 2.0 * (xx + yy)],
    ], dtype=float)


def _mat4_from_origin_y_and_ref_z(origin: np.ndarray, y_axis: np.ndarray, ref_z: np.ndarray) -> list[float]:
    """Column-major right-handed 4x4 with +Y along segment direction."""
    y = _normalize(y_axis)
    x = np.cross(y, ref_z)
    if float(np.linalg.norm(x)) < 1e-8:
        alt = np.array([1.0, 0.0, 0.0], dtype=float) if abs(y[0]) < 0.9 else np.array([0.0, 0.0, 1.0], dtype=float)
        x = np.cross(y, alt)
    x = _normalize(x)
    z = _normalize(np.cross(x, y))
    M = np.eye(4, dtype=float)
    M[:3, 0] = x
    M[:3, 1] = y
    M[:3, 2] = z
    M[:3, 3] = origin
    return M.reshape(16, order="F").tolist()


def _mat4_from_pos_quat(pos: np.ndarray, quat_xyzw: tuple[float, float, float, float]) -> list[float]:
    M = np.eye(4, dtype=float)
    M[:3, :3] = _quat_to_rot3(quat_xyzw)
    M[:3, 3] = pos
    return M.reshape(16, order="F").tolist()


def _unwrap_deg(angle_deg: float, prev_deg: float | None) -> float:
    if prev_deg is None:
        return angle_deg
    out = float(angle_deg)
    while out - prev_deg > 180.0:
        out -= 360.0
    while out - prev_deg < -180.0:
        out += 360.0
    return out


def _canonical_deg(angle_deg: float) -> float:
    """Map any angle to (-180, 180] for anatomical limit checks (not temporal unwrap)."""
    a = float(angle_deg) % 360.0
    if a > 180.0:
        a -= 360.0
    elif a <= -180.0:
        a += 360.0
    return a
