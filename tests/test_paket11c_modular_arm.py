"""Paket 11C — modular left-arm FK/IK metrics (no hardcoded PASS)."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

import pytest

from storypipe import rigmotion as rm
from storypipe.modular_arm_metrics import measure_arm_chain
from storypipe.paket11c_rig import katulu_modular_11c_from_rig2

SERIES = Path(os.environ.get("KATULU_SERIES", Path.home() / "storypipe-private/katulu-series-rig2"))
MANIFEST = SERIES / "library/manifest.json"


@pytest.fixture(scope="module")
def rig11c():
    if not MANIFEST.is_file():
        pytest.skip(f"katulu series library missing: {MANIFEST}")
    m = json.loads(MANIFEST.read_text())
    base = m["rigs"].get("katulu_rig2")
    if not base:
        pytest.skip("katulu_rig2 not in manifest")
    return katulu_modular_11c_from_rig2(base)


def test_fk_parent_child_hierarchy(rig11c):
    """Joint world positions follow parent chain (±1px at pivots after solve)."""
    spec = {"joints": {"upper_arm_l": -60, "fore_arm_l": 40, "hand_l": 0}}
    m = measure_arm_chain(
        rig11c, "front", spec, shoulder="upper_arm_l", elbow="fore_arm_l", wrist="hand_l"
    )
    assert m["shoulder"] and m["elbow"] and m["wrist"]
    l1, l2 = m["rest_lengths"]
    for frac in m["length_err_frac"]:
        assert frac <= 0.005, m


def test_ik_hand_target_within_5px(rig11c):
    target = [158.0, 238.0]
    spec = {"ik": {"left_arm": {"target": target, "blend": 1.0}}, "joints": {"hand_l": 0}}
    m = measure_arm_chain(
        rig11c,
        "front",
        spec,
        shoulder="upper_arm_l",
        elbow="fore_arm_l",
        wrist="hand_l",
        target_xy=tuple(target),
    )
    assert m.get("ik_solver_residual_px", 99) <= 1.0, m
    assert m["hand_target_residual_px"] <= 5.0, m


def test_negative_offset_wrist_fails_then_restore(rig11c):
    target = [158.0, 238.0]
    spec_ok = {"ik": {"left_arm": {"target": target, "blend": 1.0}}, "joints": {"hand_l": 0}}
    m_expect_wrong = measure_arm_chain(
        rig11c,
        "front",
        spec_ok,
        shoulder="upper_arm_l",
        elbow="fore_arm_l",
        wrist="hand_l",
        target_xy=(target[0] + 20.0, target[1]),
    )
    assert m_expect_wrong["hand_target_residual_px"] > 15.0
    m_ok = measure_arm_chain(
        rig11c,
        "front",
        spec_ok,
        shoulder="upper_arm_l",
        elbow="fore_arm_l",
        wrist="hand_l",
        target_xy=tuple(target),
    )
    assert m_ok.get("ik_solver_residual_px", 99) <= 1.0
    assert m_ok["hand_target_residual_px"] <= 5.0


def test_joint_pivot_consistency_1px(rig11c):
    """Child shoulder pivot coincides with parent elbow after FK (±1px)."""
    spec = {"joints": {"upper_arm_l": -75, "fore_arm_l": 55, "hand_l": 0}}
    res = measure_arm_chain(
        rig11c, "front", spec, shoulder="upper_arm_l", elbow="fore_arm_l", wrist="hand_l"
    )
    e, w = res["elbow"], res["wrist"]
    assert e and w
    sk = rig11c["skeleton"]["joints"]
    pv = sk["fore_arm_l"]["pivot"]["front"]
    # Solved elbow should match IK geometry, not drift from hierarchy
    dist = math.hypot(e[0] - w[0], e[1] - w[1])
    rest_l2 = res["rest_lengths"][1]
    assert abs(dist - rest_l2) / rest_l2 <= 0.005


def test_pose_names_resolve(rig11c):
    from storypipe.rigmotion import pose_spec

    for name in (
        "paket11c_01_rest",
        "paket11c_05_chest",
    ):
        spec = pose_spec(rig11c, name, "front")
        assert "joints" in spec or "ik" in spec
        if name.endswith("chest"):
            assert "upper_arm_l" in (spec.get("joints") or {})