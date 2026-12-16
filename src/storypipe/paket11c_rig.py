"""(Paket 11C) Katulu modular front rig overlay: IK chain + proof poses on katulu_rig2 skeleton."""
from __future__ import annotations

import copy
import math
from typing import Any

from .modular_arm_metrics import segment_lengths_from_pivots

MASTER_C_SHA256 = "0b21fe534f1246e088930753d52861997676e19fbf8e95a497189fdea56cae9e"

CHAIN = ("upper_arm_l", "fore_arm_l", "hand_l")


def _segment_rest_deg_from_pivots(joints: dict, angle: str, j0: str, j1: str) -> float:
    """Rest draw direction of j0→j1 vs +y (matches ``ik.solve_two_bone`` / ``rigmotion.R``)."""

    def pv(name: str) -> tuple[float, float]:
        p = joints[name]["pivot"]
        if isinstance(p, dict):
            p = p.get(angle) or p.get("front")
        return float(p[0]), float(p[1])

    a, b = pv(j0), pv(j1)
    return math.degrees(math.atan2(-(b[0] - a[0]), b[1] - a[1]))


def left_arm_ik_chain(joints: dict, angle: str = "front") -> dict[str, Any]:
    l1, l2 = segment_lengths_from_pivots(joints, angle, CHAIN)
    sh = joints["upper_arm_l"]["pivot"]
    if isinstance(sh, dict):
        sh = sh.get(angle) or sh.get("front")
    rest1 = _segment_rest_deg_from_pivots(joints, angle, CHAIN[0], CHAIN[1])
    rest2_abs = _segment_rest_deg_from_pivots(joints, angle, CHAIN[1], CHAIN[2])
    return {
        "type": "joints",
        "joints": ["upper_arm_l", "fore_arm_l"],
        "lengths": [l1, l2],
        "root_pivot": {"front": list(sh)},
        "rest1_deg": rest1,
        "rest2_deg": rest2_abs - rest1,
        "pole_default": 1,
        "limits": {"parent": [-135, 110], "child": [-130, 160]},
    }


def katulu_modular_11c_from_rig2(rig2: dict) -> dict:
    """Isolated Paket 11C rig: same modular SVG art as katulu_rig2, + left-arm IK + static poses."""
    r = copy.deepcopy(rig2)
    r["status"] = "draft"
    r["paket"] = "11c"
    r["master_c_sha256"] = MASTER_C_SHA256
    sk = r.setdefault("skeleton", {})
    joints = sk.get("joints") or {}
    sk["ik_chains"] = {"left_arm": left_arm_ik_chain(joints, "front")}
    poses = r.setdefault("poses", {})
    poses["paket11c_01_rest"] = {
        "joints": {"upper_arm_l": -15, "fore_arm_l": 8, "hand_l": 0},
        "front": ["upper_arm_l", "fore_arm_l", "hand_l"],
    }
    poses["paket11c_02_hang"] = {"joints": {"upper_arm_l": 55, "fore_arm_l": 12, "hand_l": 0}}
    poses["paket11c_03_tpose"] = {"joints": {"upper_arm_l": -88, "fore_arm_l": 5, "hand_l": 0}}
    poses["paket11c_04_raise"] = {"joints": {"upper_arm_l": -120, "fore_arm_l": 25, "hand_l": 0}}
    # Chest-hand target (viewer-right arm toward sternum)
    poses["paket11c_05_chest"] = {
        "ik": {"left_arm": {"target": [158.0, 238.0], "blend": 1.0, "pole": 1}},
        "joints": {"hand_l": 0},
        "front": ["hand_l", "fore_arm_l", "upper_arm_l"],
    }
    poses["paket11c_06_return"] = copy.deepcopy(poses["paket11c_01_rest"])
    poses["paket11c_anim"] = copy.deepcopy(poses["paket11c_01_rest"])
    return r


def _smoothstep(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3.0 - 2.0 * u)


def _lerp(a: float, b: float, u: float) -> float:
    return a + (b - a) * u


# ABNAHME proof 001/002 frame bands @ 24 fps (144 frames): rest / to-chest / hold / return / rest.
REST_IK = [170.0, 270.0]
CHEST_IK_V1 = [158.0, 238.0]
CHEST_IK_V2 = [162.0, 228.0]


def animation_target_frame(frame: int, total: int = 144, *, variant: int = 1) -> list[float]:
    """IK hand target timeline for modular arm proofs (frame-indexed; no motion in rest bands)."""
    _ = total  # fixed 144-frame contract; total kept for callers
    if variant == 1:
        if frame <= 23 or frame >= 120:
            return list(REST_IK)
        if frame <= 59:
            u = _smoothstep((frame - 24) / 35.0)
            return [_lerp(REST_IK[0], CHEST_IK_V1[0], u), _lerp(REST_IK[1], CHEST_IK_V1[1], u)]
        if frame <= 83:
            return list(CHEST_IK_V1)
        u = _smoothstep((frame - 84) / 35.0)
        return [_lerp(CHEST_IK_V1[0], REST_IK[0], u), _lerp(CHEST_IK_V1[1], REST_IK[1], u)]
    # Proof 002: different chest target and shifted transition windows.
    if frame <= 19 or frame >= 124:
        return list(REST_IK)
    if frame <= 55:
        u = _smoothstep((frame - 20) / 35.0)
        return [_lerp(REST_IK[0], CHEST_IK_V2[0], u), _lerp(REST_IK[1], CHEST_IK_V2[1], u)]
    if frame <= 87:
        return list(CHEST_IK_V2)
    u = _smoothstep((frame - 88) / 35.0)
    return [_lerp(CHEST_IK_V2[0], REST_IK[0], u), _lerp(CHEST_IK_V2[1], REST_IK[1], u)]