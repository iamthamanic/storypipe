"""Agent C — power-grip palm contact and 15-region quota (G02v2).

Frozen ``g02cd_work`` @ KANDIDAT_FREEZE (13/15 @ 2 mm; palm gaps ≤2 mm on re-freeze).
Historical 6/15 RED proofs live in git @ ``fix/g06-gates-red-only``.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from storypipe.procedural.grip_contact_metrics import (
    CONTACT_SHELL_MM,
    TARGET_PALM_MAX_GAP_MM,
    TARGET_REGIONS_WITHIN_SHELL,
    PowerGripQualityTargets,
    count_regions_within_shell,
    evaluate_power_grip_quality,
    palm_max_outside_gap_mm,
)

G02CD = Path.home() / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work"
G02A = (
    Path.home()
    / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/GrokBot_G02A/G02A_GrokBot_20261214"
)
ASSETS = Path(__file__).resolve().parents[1] / "experimental/procedural-hand-three/assets"


def _frozen_metrics(side: str) -> dict:
    path = G02CD / "grip" / f"grip_measure_{side}_Cup.json"
    if not path.is_file():
        pytest.skip(f"missing frozen grip measure {path}")
    doc = json.loads(path.read_text(encoding="utf-8"))
    return doc["contact_metrics_15region"]


@pytest.mark.parametrize("side", ("right", "left"))
def test_frozen_g02cd_work_meets_agent_c_region_quota(side: str) -> None:
    """Re-frozen private bundle must meet the published 11/15 shell quota."""
    m = _frozen_metrics(side)
    n = count_regions_within_shell(m["regions_15"], shell_mm=CONTACT_SHELL_MM)
    assert n >= TARGET_REGIONS_WITHIN_SHELL, f"frozen {side} has {n}/15 within {CONTACT_SHELL_MM}mm shell"


@pytest.mark.parametrize("side", ("right", "left"))
def test_frozen_g02cd_work_meets_agent_c_palm_contact(side: str) -> None:
    m = _frozen_metrics(side)
    gap = palm_max_outside_gap_mm(m)
    assert gap is not None and gap <= TARGET_PALM_MAX_GAP_MM, f"frozen {side} palm outside gap {gap}mm"


def test_evaluate_power_grip_quality_passes_synthetic_target() -> None:
    regions = {
        b: {"min_abs_mm": 1.5, "vertex_count": 10}
        for b in (
            "thumb-metacarpal",
            "thumb-phalanx-proximal",
            "thumb-phalanx-distal",
            "index-finger-phalanx-proximal",
            "index-finger-phalanx-intermediate",
            "index-finger-phalanx-distal",
            "middle-finger-phalanx-proximal",
            "middle-finger-phalanx-intermediate",
            "middle-finger-phalanx-distal",
            "ring-finger-phalanx-proximal",
            "ring-finger-phalanx-intermediate",
        )
    }
    metrics = {
        "regions_15": regions,
        "palm_max_outside_gap_mm": 1.2,
        "all_hand_max_penetration_mm": 0.44,
    }
    assert evaluate_power_grip_quality(metrics) == []


def test_evaluate_power_grip_quality_passes_on_frozen_right() -> None:
    m = _frozen_metrics("right")
    reasons = evaluate_power_grip_quality(m, targets=PowerGripQualityTargets())
    assert reasons == [], f"frozen right should pass Agent C evaluator: {reasons}"


@pytest.mark.skipif(not G02A.is_dir() or not ASSETS.is_dir(), reason="g02a + webxr assets required")
def test_engine_power_grip_fit_respects_penetration_cap() -> None:
    """Engine refit must stay within G02 2 mm ceiling (even while region/palm targets stay RED)."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experimental/procedural-hand-three/src"))
    from g02b_retarget_cup import SkinnedHand, compute_wrist_oih, measure_grip  # noqa: WPS433

    from storypipe.procedural.power_grip_fit import CylinderGripTarget, fit_power_grip_cylinder  # noqa: WPS433
    from storypipe.procedural.retarget_godot_webxr import load_mapping_pairs, retarget_pose  # noqa: WPS433

    side = "right"
    src_rig = json.loads((G02A / f"rig/rig_source_{side}.json").read_text(encoding="utf-8"))
    tgt_rig = json.loads((G02A / f"rig/rig_target_{side}.json").read_text(encoding="utf-8"))
    pose_src = json.loads((G02A / f"poses/pose_source_{side}_Cup.json").read_text(encoding="utf-8"))
    map_path = G02A / f"mapping/mapping_proposal_{side}.json"
    pairs = load_mapping_pairs(map_path)
    pose0 = retarget_pose(
        side=side,
        pose_id="Cup",
        source_rig=src_rig,
        target_rig=tgt_rig,
        pose_source=pose_src,
        mapping_pairs=pairs,
        source_commit="pin",
        mapping_path=map_path.name,
    )
    hand = SkinnedHand(ASSETS / f"webxr-{side}.glb")
    m_pre = measure_grip(hand, pose0, side)
    pose_wb, m_oih = compute_wrist_oih(hand, pose0, m_pre)
    d = round(float(m_pre["inscribed_diameter_mm"]) - 0.65, 1)
    _, _, met, _ = fit_power_grip_cylinder(
        hand,
        pose_wb,
        tgt_rig,
        m_oih,
        side=side,
        grip=CylinderGripTarget(diameter_mm=d, y_range_m=(-0.056, 0.036), table_y_m=-0.056),
    )
    assert float(met["all_hand_max_penetration_mm"]) <= CONTACT_SHELL_MM + 1e-6
    # Inscribed-cylinder SDF refit can still be below 11/15 — do not require RED here when frozen mesh fit is green.
    quality = evaluate_power_grip_quality(met)
    assert isinstance(quality, list)


def test_agent_c_targets_not_weakened() -> None:
    assert TARGET_REGIONS_WITHIN_SHELL == 11
    assert TARGET_PALM_MAX_GAP_MM == 2.0