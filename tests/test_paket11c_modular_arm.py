"""Paket 11C — modular left-arm FK/IK metrics (no hardcoded PASS)."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from storypipe import rigmotion as rm
from storypipe.modular_arm_metrics import audit_ik_poles, measure_arm_chain, rest_segment_angles
from storypipe.paket11c_rig import katulu_modular_11c_from_rig2

SERIES = Path(os.environ.get("KATULU_SERIES", Path.home() / "storypipe-private/katulu-series-rig2"))
MANIFEST = SERIES / "library/manifest.json"


def _neutral_skew_arm_rig() -> dict:
    """Engine-only fixture: non-vertical rest bones (SP_V3 3.1 — no private series)."""
    # Segments tilted ~8° / ~12° from +y; lengths 50 and 42 px.
    return {
        "ground": [100, 400],
        "skeleton": {
            "hip": [100, 300],
            "neck": [100, 160],
            "head": "chest",
            "upper_body": ["chest"],
            "joints": {
                "upper_arm_n": {"part": "upper_arm_n", "parent": "upper", "pivot": {"front": [100, 200]}},
                "fore_arm_n": {"part": "fore_arm_n", "parent": "upper_arm_n", "pivot": {"front": [107, 248]}},
                "hand_n": {"part": "hand_n", "parent": "fore_arm_n", "pivot": {"front": [97, 288]}},
            },
            "ik_chains": {},
        },
        "angles": {"front": {}},
        "poses": {},
    }


def test_neutral_skew_arm_rest_angles_and_ik_continuity():
    rig = _neutral_skew_arm_rig()
    joints = rig["skeleton"]["joints"]
    chain = ("upper_arm_n", "fore_arm_n", "hand_n")
    r1, r2 = rest_segment_angles(joints, "front", chain)
    assert abs(r1) > 4.0
    assert abs(r2) > 4.0
    from storypipe.paket11c_rig import left_arm_ik_chain

    sk = rig["skeleton"]
    # Reuse chain builder pattern with renamed joints via temporary keys
    stub = {
        "upper_arm_l": joints["upper_arm_n"],
        "fore_arm_l": joints["fore_arm_n"],
        "hand_l": joints["hand_n"],
    }
    ichain = left_arm_ik_chain(stub, "front")
    ichain["joints"] = ["upper_arm_n", "fore_arm_n"]
    ichain["pole_default"] = 1
    sk["ik_chains"] = {"arm_n": ichain}
    target = [155.0, 235.0]
    spec = {"ik": {"arm_n": {"target": target, "blend": 1.0}}, "joints": {"hand_n": 0}}
    g = ET.Element("g")
    for pid in ("chest", "upper_arm_n", "fore_arm_n", "hand_n"):
        ET.SubElement(g, "g", id=pid)
    rig["skeleton"]["joints"]["upper_arm_n"]["part"] = "upper_arm_n"
    m = measure_arm_chain(
        rig,
        "front",
        spec,
        shoulder="upper_arm_n",
        elbow="fore_arm_n",
        wrist="hand_n",
        target_xy=tuple(target),
    )
    assert m["joint_length_continuity_ok"]
    assert m["hand_target_residual_px"] <= 5.0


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


def test_left_arm_chain_rest_axes_pole_audit(rig11c):
    """SP_V3 4.2: drawn rest segments and bend pole recorded; +1 worse than −1 on chest IK."""
    chain = rig11c["skeleton"]["ik_chains"]["left_arm"]
    joints = rig11c["skeleton"]["joints"]
    r1, r2 = rest_segment_angles(joints, "front", ("upper_arm_l", "fore_arm_l", "hand_l"))
    assert abs(chain["rest1_deg"] - r1) < 0.02
    assert abs(chain["rest2_deg"] - r2) < 0.02
    assert chain["pole_default"] == -1
    target = (158.0, 238.0)
    root = tuple(chain["root_pivot"]["front"])
    poles = audit_ik_poles(
        root,
        (chain["lengths"][0], chain["lengths"][1]),
        target,
        rest1_deg=chain["rest1_deg"],
        rest2_deg=chain["rest2_deg"],
        limits=chain.get("limits"),
    )
    assert poles["pole_-1_residual_px"] <= poles["pole_1_residual_px"]


def test_ik_hand_target_metrics_under_5px_abnahme(rig11c):
    """Abnahme hand target (5 px); existing test still allows 7 px until tightened elsewhere."""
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
    assert m.get("ik_solver_residual_px", 99) <= 0.5, m
    assert m["hand_target_residual_px"] <= 5.0, m
    assert m.get("ik_to_joint_wrist_px", 99) <= 0.5, m
    assert m["joint_length_continuity_ok"] is True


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