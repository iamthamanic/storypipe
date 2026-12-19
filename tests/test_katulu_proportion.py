"""Wrist-to-fingertip is locked to 1.79 bottle diameters before the grip solve."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experimental/procedural-hand-three/src"))

from g02b_retarget_cup import SkinnedHand  # noqa: E402

from storypipe.procedural.katulu_proportion import (  # noqa: E402
    HAND_LENGTH_PER_DIAMETER,
    apply_katulu_length_ratio,
    grip_y_range_m,
    wrist_to_middle_tip_m,
)

_GLB = ROOT / "experimental/procedural-hand-three/assets/webxr-right.glb"


def _rest_pose(hand: SkinnedHand) -> dict:
    bones = []
    for name, idx in hand.name.items():
        node = hand.nodes[idx]
        if "translation" not in node and "rotation" not in node:
            continue
        bones.append(
            {
                "name": name,
                "position": [float(x) for x in node.get("translation", [0, 0, 0])],
                "quaternion": [float(x) for x in node.get("rotation", [0, 0, 0, 1])],
            }
        )
    return {"bones": bones}


def _segment_m(hand: SkinnedHand, pose: dict, a: str, b: str) -> float:
    locs = {
        bone["name"]: {"rotation": bone["quaternion"], "translation": bone["position"]}
        for bone in pose["bones"]
    }
    _v, wm = hand.skin(locs)
    inv = np.linalg.inv(wm[hand.name["wrist"]])

    def local(name: str) -> np.ndarray:
        p = wm[hand.name[name]][:3, 3]
        return inv[:3, :3] @ p + inv[:3, 3]

    return float(np.linalg.norm(local(a) - local(b)))


def test_length_ratio_shortens_the_palm_and_keeps_the_finger() -> None:
    hand = SkinnedHand(_GLB)
    pose = _rest_pose(hand)
    before = _segment_m(hand, pose, "middle-finger-phalanx-proximal", "middle-finger-tip")
    diameter_mm = 50.08
    updated, tip_m, _slide = apply_katulu_length_ratio(hand, pose, diameter_mm)
    after = _segment_m(hand, updated, "middle-finger-phalanx-proximal", "middle-finger-tip")
    assert abs(after - before) < 1e-6
    assert abs(tip_m - HAND_LENGTH_PER_DIAMETER * (diameter_mm / 1000.0)) < 5e-4
    assert abs(wrist_to_middle_tip_m(hand, updated) - tip_m) < 1e-6


def test_body_height_is_one_point_nine_three_diameters() -> None:
    y0, y1 = grip_y_range_m(50.08)
    assert abs((y1 - y0) - 1.93 * 0.05008) < 1e-9
    assert y0 == -0.056
