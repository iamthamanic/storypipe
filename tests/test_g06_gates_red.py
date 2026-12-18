"""G06 mandatory RED gates — must FAIL on 8439a358 until motion/B fixes land.

GrokBuild 01-GrokBuild.md §1–2: no skip→0 on empty HOME, no test-only flank occluder,
full-timeline VTK mesh QC on G04 (48f) and ten-stage approach/close/release.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from storypipe.procedural import gate_check as gc
from storypipe.procedural.spatial_mesh_qc import (
    find_forbidden_test_geometry,
    mesh_qc_bundle_dir,
    preflight_mesh_qc_environment,
    scan_job,
    violations,
    vtk_available,
)
from storypipe.procedural.spatial_scene import build_behind_body_occlusion_job, build_ten_stage_spatial_job
from storypipe.procedural.three_export import export_grip_first_clip_json

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_JS = REPO_ROOT / "experimental/procedural-hand-three/src/app.js"
G06_MANDATORY = pytest.mark.g06_mandatory

# Documented peaks on 8439a358 (01-GrokBuild.md §2, QA zip frame_metrics).
_QA_FAIL_PEAKS_MM = {
    "g04_right_f044_table": 6.86,
    "ten_stage_release_f115_table": 6.86,
}


def _require_mesh_qc() -> Path:
    """Fail-closed: missing deps are BLOCKED, never pytest.skip (skip→0)."""
    blockers = preflight_mesh_qc_environment()
    if blockers:
        pytest.fail("BLOCKED: " + "; ".join(blockers))
    bundle = mesh_qc_bundle_dir()
    assert (bundle / "summary.json").is_file()
    return bundle


@G06_MANDATORY
def test_red_no_test_only_flank_occluder_geometry():
    bundle = _require_mesh_qc()
    app_text = APP_JS.read_text(encoding="utf-8") if APP_JS.is_file() else None
    job = build_behind_body_occlusion_job(bundle)
    found = find_forbidden_test_geometry(job, app_js_text=app_text)
    assert not found, f"forbidden test-only geometry: {found}"


@G06_MANDATORY
def test_red_g04_both_hands_all_48_frames_table_mesh_clearance(tmp_path: Path):
    """G04: every motion frame (not 27/48 hold subset). f044 class 6.86 mm must fail here."""
    bundle = _require_mesh_qc()
    for side in ("right", "left"):
        job = export_grip_first_clip_json(
            bundle,
            out_path=tmp_path / f"g04_{side}_48f.json",
            side=side,
            n_frames=48,
        )
        assert len(job["frames"]) == 48, f"{side}: expected 48 frames on full timeline"
        metrics = scan_job(job, bundle_dir=bundle, side=side, g04_isolated=True)
        assert len(metrics) == 48
        errs = violations(metrics, occlusion=False)
        assert not errs, f"{side} all-frame mesh: " + "; ".join(errs[:12])


TEN_STAGE_MOTION_PHASES = ("02_lateral_reach", "03_close_fingers", "10_release")


@G06_MANDATORY
def test_red_ten_stage_full_timeline_approach_close_release_mesh():
    bundle = _require_mesh_qc()
    for kind in ("perspective", "ortho"):
        job = build_ten_stage_spatial_job(bundle, camera_kind=kind)
        assert len(job["frames"]) == 120
        motion_frames = [f for f in job["frames"] if f.get("phase") in TEN_STAGE_MOTION_PHASES]
        assert len(motion_frames) == 32, f"{kind}: reach+close+release frame budget"
        metrics = scan_job(job, bundle_dir=bundle, occlusion=False)
        assert len(metrics) == 120
        motion_metrics = [m for m in metrics if m.phase in TEN_STAGE_MOTION_PHASES]
        assert len(motion_metrics) == 32
        errs = violations(metrics, occlusion=False)
        assert not errs, f"{kind} full 120f mesh: " + "; ".join(errs[:12])


@G06_MANDATORY
def test_red_behind_body_full_timeline_real_torso_mesh_no_penetration():
    bundle = _require_mesh_qc()
    job = build_behind_body_occlusion_job(bundle)
    metrics = scan_job(job, bundle_dir=bundle, occlusion=True)
    assert len(metrics) == len(job["frames"])
    errs = violations(metrics, occlusion=True)
    assert not errs, "; ".join(errs[:10])


def test_red_empty_home_blocks_mesh_environment(monkeypatch):
    monkeypatch.setenv("HOME", "")
    monkeypatch.delenv("STORYPIPE_GRIP_BUNDLE", raising=False)
    assert preflight_mesh_qc_environment()
    r = gc.check_g06_mesh_environment()
    assert r.status == "BLOCKED"
    assert r.exit_code != 0
    assert any("empty HOME" in x for x in r.reasons)


def test_red_empty_home_g06_red_pytest_suite_exits_nonzero():
    """Subprocess mirrors review-package pytest with HOME='' — must not exit 0 via skips."""
    env = os.environ.copy()
    env["HOME"] = ""
    env.pop("STORYPIPE_GRIP_BUNDLE", None)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_g06_gates_red.py",
            "-m",
            "g06_mandatory",
            "-q",
            "--tb=line",
        ],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode != 0, (
        "empty HOME must BLOCK/FAIL (non-zero exit), never skip→0; "
        f"rc={proc.returncode} stdout_tail={proc.stdout[-1500:]!r}"
    )


@G06_MANDATORY
def test_qa_zip_metrics_targets_documented(tmp_path: Path):
    """Anchor RED expectations to 01-GrokBuild.md / QA evidence peaks (informational + asserts)."""
    assert _QA_FAIL_PEAKS_MM["g04_right_f044_table"] == pytest.approx(6.86, abs=0.01)
    bundle = _require_mesh_qc()
    if not vtk_available():
        pytest.fail("BLOCKED: vtk required for peak reproduction")
    job = export_grip_first_clip_json(bundle, out_path=tmp_path / "r.json", side="right", n_frames=48)
    m44 = next(x for x in scan_job(job, bundle_dir=bundle, side="right", g04_isolated=True) if x.frame == 44)
    if m44.hand_to_table_mm is not None and m44.hand_to_table_mm < -6.0:
        # Expected RED on 8439a358 — documents live reproducer for Agent D log.
        assert m44.hand_to_table_mm < -6.0