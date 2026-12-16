"""G06 engine regression gates (PH-REV-20261216-2127 follow-up).

Executable checks on spatial jobs and live measure-contact where the g02cd bundle
and Three.js runtime are available. These tests gate motion coupling, occlusion
continuity, and full-hand contact — not human visual approval.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from storypipe.procedural.skin_contact import evaluate_contact
from storypipe.procedural.spatial_geometry import elbow_pixel_jump
from storypipe.procedural.spatial_scene import (
    build_behind_body_occlusion_job,
    build_ten_stage_spatial_job,
)
from storypipe.procedural.three_export import export_grip_first_clip_json

REPO_ROOT = Path(__file__).resolve().parents[1]
G02CD_BUNDLE = Path.home() / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work"
RENDER_MJS = REPO_ROOT / "experimental/procedural-hand-three/src/render.mjs"
MEASURE_JS = REPO_ROOT / "experimental/procedural-hand-three/src/measure-contact.mjs"


def _has_live() -> bool:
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
    assert out_path.is_file(), f"measure-contact failed exit={proc.returncode}: {proc.stderr[-500:]}"
    doc = json.loads(out_path.read_text(encoding="utf-8"))
    doc["_exit"] = proc.returncode
    return doc


@pytest.mark.skipif(not _has_live(), reason="g02cd_work + Three.js required")
def test_g06_ten_stage_close_frames_no_full_hand_penetration(tmp_path: Path):
    for kind in ("perspective", "ortho"):
        job = build_ten_stage_spatial_job(G02CD_BUNDLE, camera_kind=kind)
        for fi in (32, 33):
            doc = _measure_frame(job, fi, tmp_path, f"ten_{kind}_{fi}")
            assert doc.get("full_hand_ok") is True, (
                f"{kind} f{fi}: max_pen={doc.get('full_hand_max_penetration_mm')}"
            )
            if doc.get("full_hand_max_penetration_mm") is not None:
                assert float(doc["full_hand_max_penetration_mm"]) <= 2.0


@pytest.mark.skipif(not _has_live(), reason="g02cd_work + Three.js required")
def test_g06_ten_stage_release_no_prop_penetration(tmp_path: Path):
    job = build_ten_stage_spatial_job(G02CD_BUNDLE, camera_kind="perspective")
    doc = _measure_frame(job, 113, tmp_path, "ten_release_113")
    assert doc.get("full_hand_ok") is True, doc
    if doc.get("full_hand_max_penetration_mm") is not None:
        assert float(doc["full_hand_max_penetration_mm"]) <= 2.0


@pytest.mark.skipif(not _has_live(), reason="g02cd_work + Three.js required")
def test_g06_behind_body_no_elbow_jump_and_limited_torso_overlap():
    job = build_behind_body_occlusion_job(G02CD_BUNDLE)
    frames = job["frames"]
    for a, b in zip(frames, frames[1:]):
        jump = elbow_pixel_jump(a, b)
        assert jump < 55.0, f"elbow jump {jump:.1f}px between f{a['i']} and f{b['i']}"
    behind = [f for f in frames if f.get("hand_behind_torso")]
    assert behind, "expected behind-torso segment"
    overlap = [f for f in behind if f.get("arm_torso_overlap")]
    assert len(overlap) <= max(2, len(behind) // 4), f"forearm in torso on {len(overlap)} behind frames"


@pytest.mark.skipif(not _has_live(), reason="g02cd_work + Three.js required")
def test_g06_g04_approach_hold_contact(tmp_path: Path):
    job = export_grip_first_clip_json(G02CD_BUNDLE, out_path=tmp_path / "g04.json", n_frames=48)
    hold_i = next(f["i"] for f in job["frames"] if f.get("phase") == "hold")
    doc = _measure_frame(job, hold_i, tmp_path, "g04_hold")
    errs = evaluate_contact(doc, expect_ok=True)
    assert not errs, errs
    regions = int(doc.get("contact_regions_within_2mm") or doc.get("regions_within_2mm") or 0)
    if regions and regions < 9:
        pytest.fail(f"hold contact regions {regions}/15 below interim engine target 9")


def test_g06_wrist_hold_coupling_in_stage_three_geometry():
    job = build_ten_stage_spatial_job(G02CD_BUNDLE if G02CD_BUNDLE.is_dir() else Path("/nonexistent"))
    if not (G02CD_BUNDLE / "poses").is_dir():
        pytest.skip("bundle missing")
    stage3 = [f for f in job["frames"] if f["stage_num"] == 3]
    assert len(stage3) == 10
    first, mid, last = stage3[0], stage3[4], stage3[-1]
    d0 = mid["arm"]["wrist_world"]
    d1 = first["arm"]["wrist_world"]
    assert d0 != d1, "wrist must move during close while fingers curl"
    assert last["linked"] is True