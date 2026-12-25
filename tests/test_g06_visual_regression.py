"""G06 engine regression gates — full-timeline mesh QC + live Three.js where required."""
from __future__ import annotations

import json
import math
import os
import subprocess
from pathlib import Path

import pytest

from storypipe.procedural.skin_contact import evaluate_contact
from storypipe.procedural.spatial_geometry import elbow_pixel_jump
from storypipe.procedural.spatial_mesh_qc import scan_job, violations, vtk_available
from storypipe.procedural.spatial_scene import (
    build_behind_body_occlusion_job,
    build_ten_stage_spatial_job,
)
from storypipe.procedural.three_export import export_grip_first_clip_json

REPO_ROOT = Path(__file__).resolve().parents[1]
G02CD_BUNDLE = Path.home() / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work"
MEASURE_JS = REPO_ROOT / "experimental/procedural-hand-three/src/measure-contact.mjs"

G06_REQUIRE_VTK = vtk_available() and G02CD_BUNDLE.is_dir()


def _has_live_three() -> bool:
    return (
        (G02CD_BUNDLE / "poses/webxr-right-cup-retarget.pose.json").is_file()
        and (REPO_ROOT / "experimental/procedural-hand-three/node_modules/three").is_dir()
        and MEASURE_JS.is_file()
    )


def _measure_frame(job: dict, frame_i: int, tmp_path: Path, name: str) -> dict:
    job_path = tmp_path / f"{name}.json"
    out_path = tmp_path / f"{name}_contact.json"
    job_path.write_text(json.dumps(job), encoding="utf-8")
    env = {**os.environ, "PATH": f"{Path.home() / '.hermes/node/bin'}:{os.environ.get('PATH', '')}"}
    cmd = [
        "node",
        str(MEASURE_JS),
        "--job",
        str(job_path),
        "--frame",
        str(frame_i),
        "--out",
        str(out_path),
        "--extra-assets",
        str(G02CD_BUNDLE / "props"),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(REPO_ROOT), timeout=120)
    assert out_path.is_file(), f"measure-contact failed exit={proc.returncode}: {proc.stderr[-800:]}"
    return json.loads(out_path.read_text(encoding="utf-8"))


@pytest.mark.skipif(not G06_REQUIRE_VTK, reason="g02cd_work bundle + vtk required")
def test_g06_ten_stage_full_timeline_mesh_clearance():
    for kind in ("perspective", "ortho"):
        job = build_ten_stage_spatial_job(G02CD_BUNDLE, camera_kind=kind)
        assert len(job["frames"]) == 120
        metrics = scan_job(job, bundle_dir=G02CD_BUNDLE, occlusion=False)
        errs = violations(metrics, occlusion=False)
        assert not errs, f"{kind}: " + "; ".join(errs[:8])


@pytest.mark.skipif(not G06_REQUIRE_VTK, reason="g02cd_work bundle + vtk required")
def test_g06_behind_body_full_timeline_no_torso_or_table_penetration():
    job = build_behind_body_occlusion_job(G02CD_BUNDLE)
    metrics = scan_job(job, bundle_dir=G02CD_BUNDLE, occlusion=True)
    errs = violations(metrics, occlusion=True)
    assert not errs, "; ".join(errs[:10])
    front0 = job["frames"][0]["arm"]["wrist_world"]
    front_end = job["frames"][-1]["arm"]["wrist_world"]
    assert math.dist(front0, front_end) < 0.08, "return path must reach front wrist pose"


@pytest.mark.skipif(not G06_REQUIRE_VTK, reason="g02cd_work bundle + vtk required")
def test_g06_g04_both_hands_all_hold_frames_mesh_clearance(tmp_path: Path):
    for side in ("right", "left"):
        job = export_grip_first_clip_json(
            G02CD_BUNDLE,
            out_path=tmp_path / f"g04_{side}.json",
            side=side,
            n_frames=48,
        )
        hold_frames = [f for f in job["frames"] if f.get("phase") == "hold" or (f.get("linked") and f["i"] >= 12)]
        assert len(hold_frames) >= 20, f"{side}: expected dense hold segment"
        metrics = scan_job(job, bundle_dir=G02CD_BUNDLE, side=side, g04_isolated=True)
        hold_metrics = [m for m in metrics if m.linked or m.phase == "hold"]
        errs = violations(hold_metrics, occlusion=False)
        assert not errs, f"{side} hold: " + "; ".join(errs[:6])


@pytest.mark.skipif(not _has_live_three(), reason="Three.js required")
def test_g06_release_phases_no_prop_penetration(tmp_path: Path):
    for kind in ("perspective",):
        job = build_ten_stage_spatial_job(G02CD_BUNDLE, camera_kind=kind)
        rel = [f["i"] for f in job["frames"] if "release" in str(f.get("phase", ""))]
        assert rel, "no release stage frames"
        for fi in rel:
            doc = _measure_frame(job, fi, tmp_path, f"rel_{fi}")
            assert doc.get("full_hand_ok") is True, f"f{fi}: {doc.get('full_hand_max_penetration_mm')} mm"


@pytest.mark.skipif(not _has_live_three(), reason="g02cd_work required")
def test_g06_behind_body_elbow_continuity_and_analytic_overlap_cap():
    job = build_behind_body_occlusion_job(G02CD_BUNDLE)
    frames = job["frames"]
    for a, b in zip(frames, frames[1:]):
        jump = elbow_pixel_jump(a, b)
        assert jump < 55.0, f"elbow jump {jump:.1f}px between f{a['i']} and f{b['i']}"
    behind = [f for f in frames if f.get("phase") == "behind_torso_occluded"]
    assert len(behind) >= 8
    overlap = [f for f in frames if f.get("arm_torso_overlap")]
    assert len(overlap) == 0, f"forearm segment in torso AABB on {len(overlap)} frames"


def test_g06_wrist_hold_coupling_in_stage_three_geometry():
    if not G02CD_BUNDLE.is_dir():
        pytest.skip("bundle missing")
    job = build_ten_stage_spatial_job(G02CD_BUNDLE)
    stage3 = [f for f in job["frames"] if f["stage_num"] == 3]
    assert len(stage3) == 10
    first, mid, last = stage3[0], stage3[4], stage3[-1]
    assert mid["arm"]["wrist_world"] != first["arm"]["wrist_world"]
    assert last["linked"] is True


@pytest.mark.skipif(not _has_live_three(), reason="Three.js required")
def test_g06_negative_mutation_fails_contact(tmp_path: Path):
    from storypipe.procedural.skin_contact import run_contact_measure

    doc = run_contact_measure(bundle_dir=G02CD_BUNDLE, mutate_offset_mm=15.0, n_frames=16)
    errs = evaluate_contact(doc, expect_ok=False)
    assert not errs, errs


def test_g06_home_must_not_skip_mesh_gates(monkeypatch):
    """Manifest-style empty HOME must not disable VTK mesh gates (no /nonexistent fallback)."""
    monkeypatch.setenv("HOME", "")
    assert G02CD_BUNDLE.is_dir() or pytest.skip("no bundle")
    assert vtk_available(), "vtk must be installed for mandatory G06 mesh QC"
    job = build_ten_stage_spatial_job(G02CD_BUNDLE)
    metrics = scan_job(job, bundle_dir=G02CD_BUNDLE)
    assert len(metrics) == len(job["frames"])