"""PH-G00 fail-closed acceptance gates + immutable RED baseline proofs.

Issue #4: pins, executable gate entry, negative evidence rejection, and
reproducible RED logs for pose-position drop + prop mesh mismatch on baseline.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from storypipe.procedural import gate_check as gc


REPO = Path(__file__).resolve().parents[1]


def test_baseline_pins_match_files():
    baseline = gc.load_baseline()
    errs = gc.verify_asset_pins(baseline, repo=REPO)
    assert errs == [], errs


def test_g00_passes_and_archives_red(tmp_path, monkeypatch):
    # Use real repo paths; archive under .qa/evidence
    result = gc.check_g00(repo=REPO)
    assert result.status == "PASS", result.reasons
    assert result.exit_code == 0
    red = REPO / ".qa/evidence/hand-integration/g00/baseline_red.json"
    assert red.is_file()
    pre = REPO / ".qa/evidence/hand-integration/g00/baseline_red_pre_fix.json"
    assert pre.is_file(), "immutable pre-fix RED archive required"
    doc = json.loads(pre.read_text())
    assert doc["pose_position_drop"]["defect"] is True
    assert doc["prop_mesh_mismatch"]["defect"] is True


def test_red_pose_position_drop_archived_pre_fix():
    """RED before G01 fix archived: blend_bones dropped Handhold free-bone positions."""
    pre = REPO / ".qa/evidence/hand-integration/g00/baseline_red_pre_fix.json"
    doc = json.loads(pre.read_text())
    red = doc["pose_position_drop"]
    assert red["source_bones_with_position"] >= 10
    assert red["defect"] is True
    assert red["missing_position_count"] == red["source_bones_with_position"]


def test_red_prop_mesh_mismatch_archived_pre_fix():
    """RED before G01 fix archived: parametric bottle ≠ calibrated GLB."""
    pre = REPO / ".qa/evidence/hand-integration/g00/baseline_red_pre_fix.json"
    doc = json.loads(pre.read_text())
    red = doc["prop_mesh_mismatch"]
    assert red["glb_height_m"] == pytest.approx(0.096, abs=1e-6)
    assert red["defect"] is True
    assert red["app_loads_prop_glb_mesh"] is False


def test_ready_aggregator_fail_closed_until_later_gates():
    """READY stays fail-closed until g05 candidate evidence exists."""
    agg = gc.aggregate(mode="ready", allow_dirty=True)
    assert agg["status"] in ("NOT_READY", "READY_FOR_REVIEW")
    assert agg["matrix"]["g00"]["status"] == "PASS"
    assert agg["matrix"]["g01"]["status"] == "PASS"
    # Without a complete g05 package, READY must not claim success from test count alone.
    if agg["matrix"].get("g05", {}).get("status") != "PASS":
        assert agg["ok"] is False
        assert agg["exit_code"] != 0


def test_negative_missing_asset_pin_fails(tmp_path):
    baseline = gc.load_baseline()
    # Point one asset at a missing file
    bad = json.loads(json.dumps(baseline))
    bad["assets"]["webxr-right.glb"]["path"] = "experimental/procedural-hand-three/assets/DOES_NOT_EXIST.glb"
    p = tmp_path / "baseline.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    # verify_asset_pins uses the dict directly
    errs = gc.verify_asset_pins(bad, repo=REPO)
    assert errs and any("missing" in e for e in errs)


def test_negative_wrong_hash_fails():
    baseline = gc.load_baseline()
    bad = json.loads(json.dumps(baseline))
    bad["assets"]["webxr-right.glb"]["sha256"] = "0" * 64
    errs = gc.verify_asset_pins(bad, repo=REPO)
    assert errs and any("mismatch" in e for e in errs)


def test_negative_bare_pass_flag_rejected():
    errs = gc.assert_evidence_record_valid({"status": "PASS", "pass_flag_only": True})
    assert errs
    assert any("pass_flag" in e or "raw evidence" in e for e in errs)


def test_negative_skip_rejected():
    errs = gc.assert_evidence_record_valid({"status": "SKIP"})
    assert any("SKIP" in e for e in errs)


def test_negative_wrong_commit_rejected():
    errs = gc.assert_evidence_record_valid({
        "status": "PASS",
        "command": "pytest",
        "engine_sha": "deadbeef",
        "engine_sha_expected": "cafebabe",
        "raw_evidence": {"ok": True},
    })
    assert any("wrong commit" in e for e in errs)


def test_negative_stale_artifact_hash(tmp_path):
    art = tmp_path / "frame.png"
    art.write_bytes(b"not-a-real-png")
    errs = gc.assert_evidence_record_valid({
        "status": "PASS",
        "command": "render",
        "raw_evidence": {"frames": 1},
        "artifact_path": str(art),
        "artifact_sha256_expected": "0" * 64,
    })
    assert any("sha256" in e for e in errs)


def test_negative_pass_record_without_raw_loaded_as_fail(tmp_path, monkeypatch):
    gate_dir = tmp_path / "g05"
    gate_dir.mkdir()
    (gate_dir / "result.json").write_text(json.dumps({"status": "PASS"}), encoding="utf-8")
    monkeypatch.setattr(gc, "EVIDENCE_ROOT", tmp_path)
    monkeypatch.setattr(gc, "PRIVATE_EVIDENCE", tmp_path / "private")
    r = gc.check_g05()
    assert r.status == "FAIL"
    assert any("without raw" in x for x in r.reasons)


def test_matrix_reports_blocked_or_fail_without_dummy_pass_for_g06():
    agg = gc.aggregate(mode="matrix", gates=("g06", "g07"), allow_dirty=True)
    assert agg["matrix"]["g06"]["status"] in ("NOT_IMPLEMENTED", "FAIL", "BLOCKED", "WAITING_HUMAN")
    assert agg["matrix"]["g06"]["status"] != "PASS"
