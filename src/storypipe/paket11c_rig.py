"""(Paket 11C) Katulu modular front rig overlay: IK chain + proof poses on katulu_rig2 skeleton."""
from __future__ import annotations

import copy
import math
from typing import Any

from .modular_arm_metrics import segment_lengths_from_pivots

MASTER_C_SHA256 = "0b21fe534f1246e088930753d52861997676e19fbf8e95a497189fdea56cae9e"

CHAIN = ("upper_arm_l", "fore_arm_l", "hand_l")


def left_arm_ik_chain(joints: dict, angle: str = "front") -> dict[str, Any]:
    l1, l2 = segment_lengths_from_pivots(joints, angle, CHAIN)
    sh = joints["upper_arm_l"]["pivot"]
    if isinstance(sh, dict):
        sh = sh.get(angle) or sh.get("front")
    return {
        "type": "joints",
        "joints": ["upper_arm_l", "fore_arm_l"],
        "lengths": [l1, l2],
        "root_pivot": {"front": list(sh)},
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


def animation_target_frame(frame: int, total: int, *, variant: int = 1) -> list[float]:
    """Timeline for KATULU_MODULAR_ARM_PROOF_001 / _002 (24fps, no face motion)."""
    t = frame / max(1, total - 1)
    if variant == 1:
        if t < 0.15:
            u = t / 0.15
            return [170.0 + 20.0 * u, 270.0 - 55.0 * u]
        if t < 0.55:
            u = (t - 0.15) / 0.4
            return [190.0 + 15.0 * math.sin(u * math.pi), 215.0 - 25.0 * u]
        if t < 0.85:
            u = (t - 0.55) / 0.3
            return [205.0 - 40.0 * u, 190.0 + 35.0 * u]
        u = (t - 0.85) / 0.15
        return [165.0 + 5.0 * u, 225.0 + 20.0 * (1.0 - u)]
    # Proof 002: different path / timing (shorter emphasis on high reach)
    if t < 0.25:
        u = t / 0.25
        return [175.0, 260.0 - 70.0 * u]
    if t < 0.6:
        u = (t - 0.25) / 0.35
        return [175.0 + 35.0 * u, 190.0 - 30.0 * u]
    u = (t - 0.6) / 0.4
    return [210.0 - 45.0 * u, 160.0 + 50.0 * u]