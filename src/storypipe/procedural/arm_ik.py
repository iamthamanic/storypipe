"""Spatial 3D Arm Rig (Shoulder -> Elbow -> Wrist) in shared scene metres.

Leaves legacy 2D ``src/storypipe/ik.py`` completely untouched.
Uses column-major 4x4 matrices matching Three.js and WebXR hand coordinates.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..errors import StoryPipeError
from .scene import CameraSpec, project_world_point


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


def solve_arm_ik_3d(
    spec: ArmSpec,
    wrist_target_xyz: tuple[float, float, float],
    wrist_target_quat_xyzw: tuple[float, float, float, float],
    *,
    prev_solution: ArmIKSolution | None = None,
    clamp_reachable: bool = True,
    wrist_forward_local: tuple[float, float, float] = (0.0, 0.0, -1.0),
    wrist_up_local: tuple[float, float, float] = (0.0, 1.0, 0.0),
) -> ArmIKSolution:
    """Solve 3D Shoulder -> Elbow -> Wrist kinematics with constant segment lengths.

    Guarantees:
    - Constant ``upper_length_m`` and ``forearm_length_m`` (clamped if unreachable).
    - Elbow bent strictly toward ``spec.pole_hint_world``.
    - Hemisphere-continuous wrist quaternion + unwrapped wrist twist.
    - Explicit reachability & anatomical joint-limit checks.
    """
    if spec.side not in ("left", "right"):
        raise StoryPipeError("ARM_IK_SIDE", f"invalid arm side: {spec.side!r}")
    L1 = float(spec.upper_length_m)
    L2 = float(spec.forearm_length_m)
    if L1 <= 0.0 or L2 <= 0.0:
        raise StoryPipeError("ARM_IK_LENGTHS", f"positive arm lengths required, got ({L1}, {L2})")

    shoulder = np.asarray(spec.shoulder_world, dtype=float)
    target = np.asarray(wrist_target_xyz, dtype=float)
    pole_hint = np.asarray(spec.pole_hint_world, dtype=float)

    vec = target - shoulder
    dist_raw = float(np.linalg.norm(vec))
    d_min = max(0.02, abs(L1 - L2) + 0.015)
    d_max = (L1 + L2) * 0.998

    reachable = (d_min <= dist_raw <= d_max)
    clamped = False
    if dist_raw < 1e-8:
        dir_sw = np.array([0.0, -1.0, 0.0], dtype=float)
    else:
        dir_sw = vec / dist_raw

    d_eff = dist_raw
    wrist_world = target.copy()
    if not reachable and clamp_reachable:
        d_eff = max(d_min, min(d_max, dist_raw))
        wrist_world = shoulder + dir_sw * d_eff
        clamped = True
    elif not reachable:
        d_eff = max(d_min, min(d_max, dist_raw))

    # Pole-plane bend direction orthogonal to shoulder->wrist vector
    pole_vec = pole_hint - shoulder
    if prev_solution is not None:
        prev_elbow = np.asarray(prev_solution.elbow_world, dtype=float) - shoulder
        prev_bend = prev_elbow - float(np.dot(prev_elbow, dir_sw)) * dir_sw
        pn = float(np.linalg.norm(prev_bend))
        if pn > 1e-5:
            w_prev = max(0.0, min(1.0, float(spec.pole_prev_blend)))
            pole_vec = (1.0 - w_prev) * pole_vec + w_prev * prev_bend
    bend_proj = pole_vec - float(np.dot(pole_vec, dir_sw)) * dir_sw
    if float(np.linalg.norm(bend_proj)) < 1e-6:
        if prev_solution is not None:
            prev_elbow = np.asarray(prev_solution.elbow_world, dtype=float) - shoulder
            bend_proj = prev_elbow - float(np.dot(prev_elbow, dir_sw)) * dir_sw
        if float(np.linalg.norm(bend_proj)) < 1e-6:
            fallback_axis = np.array([-1.0 if spec.side == "right" else 1.0, -1.0, -0.5], dtype=float)
            bend_proj = fallback_axis - float(np.dot(fallback_axis, dir_sw)) * dir_sw
    bend_dir = _normalize(bend_proj)

    # Analytic 3D law of cosines
    cos_a = max(-1.0, min(1.0, (L1 * L1 + d_eff * d_eff - L2 * L2) / (2.0 * L1 * max(1e-9, d_eff))))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))
    elbow_world = shoulder + dir_sw * (L1 * cos_a) + bend_dir * (L1 * sin_a)

    # Actual segment directions and lengths
    u_vec = elbow_world - shoulder
    f_vec = wrist_world - elbow_world
    l1_actual = float(np.linalg.norm(u_vec))
    l2_actual = float(np.linalg.norm(f_vec))
    u_dir = _normalize(u_vec)
    f_dir = _normalize(f_vec)

    # Pole-plane normal gives stable right-handed reference axis orthogonal to bend plane
    pole_normal = _normalize(np.cross(dir_sw, bend_dir), fallback=np.array([0.0, 0.0, 1.0], dtype=float))

    # Enforce quaternion double-cover continuity against previous frame
    wq = _quat_normalize(wrist_target_quat_xyzw)
    if prev_solution is not None:
        dot_q = sum(wq[i] * prev_solution.wrist_quat_world[i] for i in range(4))
        if dot_q < 0.0:
            wq = (-wq[0], -wq[1], -wq[2], -wq[3])

    R_wrist = _quat_to_rot3(wq)
    fwd_local = _normalize(np.asarray(wrist_forward_local, dtype=float))
    up_local = _normalize(np.asarray(wrist_up_local, dtype=float))
    hand_fwd_world = _normalize(R_wrist @ fwd_local)
    hand_up_world = _normalize(R_wrist @ up_local)

    # Anatomical joint angles
    # Elbow flexion: 0 deg when upper & forearm are collinear, up to 180 deg fully folded
    elbow_dot = max(-1.0, min(1.0, float(np.dot(u_dir, f_dir))))
    elbow_flex_deg = math.degrees(math.acos(elbow_dot))

    neutral_dir = _normalize(np.asarray(spec.neutral_arm_dir, dtype=float))
    sh_dot = max(-1.0, min(1.0, float(np.dot(u_dir, neutral_dir))))
    shoulder_angle_deg = math.degrees(math.acos(sh_dot))

    wf_dot = max(-1.0, min(1.0, float(np.dot(f_dir, hand_fwd_world))))
    wrist_flex_deg = math.degrees(math.acos(wf_dot))

    # Wrist roll/twist around forearm axis measured relative to outward bend_dir (neutral handshake/cup grip = 0 deg)
    ref_n = bend_dir - float(np.dot(bend_dir, f_dir)) * f_dir
    if float(np.linalg.norm(ref_n)) < 1e-6:
        ref_n = pole_normal - float(np.dot(pole_normal, f_dir)) * f_dir
    ref_n = _normalize(ref_n)
    ref_b = _normalize(np.cross(f_dir, ref_n))
    up_proj = hand_up_world - float(np.dot(hand_up_world, f_dir)) * f_dir
    if float(np.linalg.norm(up_proj)) < 1e-6:
        raw_twist_deg = 0.0
    else:
        up_proj = _normalize(up_proj)
        raw_twist_deg = math.degrees(
            math.atan2(float(np.dot(up_proj, ref_b)), float(np.dot(up_proj, ref_n)))
        )
    wrist_twist_deg = _unwrap_deg(
        raw_twist_deg,
        prev_solution.wrist_twist_deg if prev_solution is not None else None,
    )

    lim = spec.limits
    violations: list[str] = []
    if not reachable:
        violations.append(f"unreachable_distance:{dist_raw:.4f}m")
    if elbow_flex_deg < lim.elbow_min_deg or elbow_flex_deg > lim.elbow_max_deg:
        violations.append(f"elbow_flex:{elbow_flex_deg:.1f}deg")
    if shoulder_angle_deg > lim.shoulder_max_angle_deg:
        violations.append(f"shoulder_angle:{shoulder_angle_deg:.1f}deg")
    if wrist_flex_deg > lim.wrist_flex_max_deg:
        violations.append(f"wrist_flex:{wrist_flex_deg:.1f}deg")
    twist_for_limit = _canonical_deg(raw_twist_deg)
    if twist_for_limit < lim.wrist_twist_min_deg or twist_for_limit > lim.wrist_twist_max_deg:
        violations.append(f"wrist_twist:{twist_for_limit:.1f}deg")

    upper_mat4 = _mat4_from_origin_y_and_ref_z(shoulder, u_dir, pole_normal)
    # Orient forearm Z smoothly toward hand up-vector orthogonalized against f_dir
    forearm_ref_z = hand_up_world if float(np.linalg.norm(np.cross(f_dir, hand_up_world))) > 1e-4 else pole_normal
    forearm_mat4 = _mat4_from_origin_y_and_ref_z(elbow_world, f_dir, forearm_ref_z)
    wrist_mat4 = _mat4_from_pos_quat(wrist_world, wq)

    return ArmIKSolution(
        side=spec.side,
        shoulder_world=(float(shoulder[0]), float(shoulder[1]), float(shoulder[2])),
        elbow_world=(float(elbow_world[0]), float(elbow_world[1]), float(elbow_world[2])),
        wrist_world=(float(wrist_world[0]), float(wrist_world[1]), float(wrist_world[2])),
        wrist_target_world=(float(target[0]), float(target[1]), float(target[2])),
        wrist_quat_world=wq,
        upper_mat4=upper_mat4,
        forearm_mat4=forearm_mat4,
        wrist_mat4=wrist_mat4,
        upper_length_actual_m=l1_actual,
        forearm_length_actual_m=l2_actual,
        reachable=reachable,
        clamped=clamped,
        reach_ratio=dist_raw / (L1 + L2),
        elbow_flex_deg=float(elbow_flex_deg),
        shoulder_angle_deg=float(shoulder_angle_deg),
        wrist_flex_deg=float(wrist_flex_deg),
        wrist_twist_deg=float(wrist_twist_deg),
        within_limits=(len(violations) == 0),
        limit_violations=violations,
    )


def project_arm_chain_to_2d(sol: ArmIKSolution, cam: CameraSpec) -> dict:
    """Project the invisible 3D shoulder->elbow->wrist chain for SVG sleeve drivers."""
    return {
        "shoulder": project_world_point(sol.shoulder_world, cam),
        "elbow": project_world_point(sol.elbow_world, cam),
        "wrist": project_world_point(sol.wrist_world, cam),
        "upper_length_m": sol.upper_length_actual_m,
        "forearm_length_m": sol.forearm_length_actual_m,
        "reachable": sol.reachable,
        "within_limits": sol.within_limits,
    }
