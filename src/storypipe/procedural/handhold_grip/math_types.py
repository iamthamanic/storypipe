"""ValidatedGrip / GripZoneSpec dataclasses and quaternion / 4x4 matrix math."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path


POSE_FORMAT = "handhold-pose"
POSE_VERSION = 3

_REPO = Path(__file__).resolve().parents[4]
_DEFAULT_ASSETS = _REPO / "experimental/procedural-hand-three/assets"


@dataclass(frozen=True)
class ValidatedGrip:
    pose: dict
    pose_path: Path
    hand_glb: Path
    prop_glb: Path
    hand_sha256: str
    prop_sha256: str
    pose_sha256: str
    handedness: str
    hand_bone: str
    stable: bool


@dataclass(frozen=True)
class GripZoneSpec:
    """Validated spatial grip zone attaching a compatible hand pose to a prop geometry."""
    grip_id: str
    prop_id: str
    prop_sha256: str
    diameter_mm: float
    y_range_m: tuple[float, float]
    local_y_min_m: float
    position_local: tuple[float, float, float]
    orientation_local_quat: tuple[float, float, float, float]
    grip_axis_local: tuple[float, float, float]
    compatible_pose_id: str
    compatible_pose_sha256: str
    allowed_sides: tuple[str, ...]
    approach_direction_local: tuple[float, float, float]
    object_in_hand_bone_mat4: list[float]
    object_in_hand_bone_trs: dict


from ...util import sha_file

_sha256 = sha_file
_sha256_file = sha_file


def _quat_mul(a, b):
    """Hamilton product; quats as (x,y,z,w)."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _quat_normalize(q):
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    return (x / n, y / n, z / n, w / n)


def _quat_slerp(a, b, t: float):
    ax, ay, az, aw = _quat_normalize(a)
    bx, by, bz, bw = _quat_normalize(b)
    dot = ax * bx + ay * by + az * bz + aw * bw
    if dot < 0.0:
        bx, by, bz, bw = -bx, -by, -bz, -bw
        dot = -dot
    if dot > 0.9995:
        return _quat_normalize((
            ax + t * (bx - ax),
            ay + t * (by - ay),
            az + t * (bz - az),
            aw + t * (bw - aw),
        ))
    theta_0 = math.acos(max(-1.0, min(1.0, dot)))
    theta = theta_0 * t
    s0 = math.sin(theta_0 - theta) / math.sin(theta_0)
    s1 = math.sin(theta) / math.sin(theta_0)
    return (
        s0 * ax + s1 * bx,
        s0 * ay + s1 * by,
        s0 * az + s1 * bz,
        s0 * aw + s1 * bw,
    )


def _mat_mul(a, b):
    """4x4 column-major multiply (Three.js / glTF convention)."""
    out = [0.0] * 16
    for c in range(4):
        for r in range(4):
            out[c * 4 + r] = (
                a[0 * 4 + r] * b[c * 4 + 0]
                + a[1 * 4 + r] * b[c * 4 + 1]
                + a[2 * 4 + r] * b[c * 4 + 2]
                + a[3 * 4 + r] * b[c * 4 + 3]
            )
    return out


def _mat_decompose_trs(m: list[float]) -> tuple[list[float], tuple[float, float, float, float], list[float]]:
    """Decompose column-major TRS (uniform-ish scale) to position/quat/scale."""
    sx = math.sqrt(m[0] * m[0] + m[1] * m[1] + m[2] * m[2]) or 1.0
    sy = math.sqrt(m[4] * m[4] + m[5] * m[5] + m[6] * m[6]) or 1.0
    sz = math.sqrt(m[8] * m[8] + m[9] * m[9] + m[10] * m[10]) or 1.0
    r = [
        m[0] / sx, m[1] / sx, m[2] / sx,
        m[4] / sy, m[5] / sy, m[6] / sy,
        m[8] / sz, m[9] / sz, m[10] / sz,
    ]
    # Rotation matrix → quaternion (shepperd)
    tr = r[0] + r[4] + r[8]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2.0
        qw = 0.25 * s
        qx = (r[5] - r[7]) / s
        qy = (r[6] - r[2]) / s
        qz = (r[1] - r[3]) / s
    elif r[0] > r[4] and r[0] > r[8]:
        s = math.sqrt(1.0 + r[0] - r[4] - r[8]) * 2.0
        qw = (r[5] - r[7]) / s
        qx = 0.25 * s
        qy = (r[3] + r[1]) / s
        qz = (r[6] + r[2]) / s
    elif r[4] > r[8]:
        s = math.sqrt(1.0 + r[4] - r[0] - r[8]) * 2.0
        qw = (r[6] - r[2]) / s
        qx = (r[3] + r[1]) / s
        qy = 0.25 * s
        qz = (r[7] + r[5]) / s
    else:
        s = math.sqrt(1.0 + r[8] - r[0] - r[4]) * 2.0
        qw = (r[1] - r[3]) / s
        qx = (r[6] + r[2]) / s
        qy = (r[7] + r[5]) / s
        qz = 0.25 * s
    pos = [m[12], m[13], m[14]]
    return pos, _quat_normalize((qx, qy, qz, qw)), [sx, sy, sz]


def _mat_lerp_rigid(a: list[float], b: list[float], t: float) -> list[float]:
    """Rigid TRS interpolation (slerp rotation + lerp translation/scale)."""
    pa, qa, sa = _mat_decompose_trs(a)
    pb, qb, sb = _mat_decompose_trs(b)
    t = max(0.0, min(1.0, float(t)))
    p = [pa[i] + (pb[i] - pa[i]) * t for i in range(3)]
    s = [sa[i] + (sb[i] - sa[i]) * t for i in range(3)]
    q = _quat_slerp(qa, qb, t)
    return _mat_from_trs(p, q, s)


def _mat_from_trs(position, quaternion, scale=(1.0, 1.0, 1.0)):
    x, y, z, w = _quat_normalize(tuple(quaternion))
    sx, sy, sz = scale
    # Rotation matrix from quat, then scale, then translation (column-major).
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    m = [
        (1 - 2 * (yy + zz)) * sx, 2 * (xy + wz) * sx, 2 * (xz - wy) * sx, 0.0,
        2 * (xy - wz) * sy, (1 - 2 * (xx + zz)) * sy, 2 * (yz + wx) * sy, 0.0,
        2 * (xz + wy) * sz, 2 * (yz - wx) * sz, (1 - 2 * (xx + yy)) * sz, 0.0,
        float(position[0]), float(position[1]), float(position[2]), 1.0,
    ]
    return m


def _mat_invert(m):
    """Invert a TRS-like 4x4 (assumes affine invertible)."""
    # Use adjugate for general 4x4; fine for our TRS matrices.
    import numpy as np

    a = np.array(m, dtype=float).reshape(4, 4, order="F")
    inv = np.linalg.inv(a)
    return inv.reshape(16, order="F").tolist()
