"""End-to-end procedural hand PoC runner and skinned review package builder."""
from __future__ import annotations

from .. import POC_SCHEMA
from ...errors import StoryPipeError
from ..hand import HandProportions
from ..handhold_grip import load_validated_grip
from ..object import KATULU_MEDICINE_BOTTLE
from ..scene import AnchorRef, POC_CLOSEUP_CAMERA, S2_CAMERA_DOC, VIEW_TO_S2, scene_manifest
from ..three_export import export_clip_json, stage_assets_into
from .compare import _acceptance_md, _run_three_renderer
from .media import PRIMARY_VIEW, VIEWS
from datetime import datetime, timezone

import json
import shutil
from pathlib import Path

from .media import _engine_tip_sha, _ffmpeg_mp4

def run_poc(*, out_dir: Path | None = None, n_frames: int = 48, fps: int = 24,
            side: str = "right", make_mp4: bool = True, compare_s2: bool = True,
            width: int = 480, height: int = 480) -> dict:
    """Skinned Handhold-authority PoC. SVG capsule is not an acceptance path."""
    del width, height  # SVG raster size unused on skinned path
    out = Path(out_dir or (Path.home() / "storypipe-private/evidence-hand-integration"))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run = out / f"poc-{stamp}"
    run.mkdir(parents=True, exist_ok=True)

    tip = _engine_tip_sha()
    props = HandProportions.katulu_rig2()
    bottle = KATULU_MEDICINE_BOTTLE
    cam = POC_CLOSEUP_CAMERA

    grip = load_validated_grip(side=side)
    stage_assets_into(run, grip)

    three_job = run / "three_poses.json"
    job_doc = export_clip_json(
        None, out_path=three_job, n_frames=n_frames, side=side, grip=grip, fps=fps,
    )
    three_out = run / "three_renders"
    _run_three_renderer(three_job, three_out, frames="all")

    # Encode MP4s from fresh Three.js sequences only (never SVG capsules).
    mp4s: dict[str, str | None] = {}
    if make_mp4:
        for view in VIEWS:
            # ffmpeg needs sequential %04d — rewrite to numbered links.
            src = three_out / view
            seq = run / "seq_three" / view
            seq.mkdir(parents=True, exist_ok=True)
            pngs = sorted(src.glob("f*_*.png"))
            for i, p in enumerate(pngs):
                dest = seq / f"f{i:04d}.png"
                if dest.exists() or dest.is_symlink():
                    dest.unlink()
                dest.symlink_to(p.resolve())
            dest_mp4 = run / f"procedural_grab_{view}.mp4"
            got = _ffmpeg_mp4(seq, "f%04d.png", dest_mp4, fps)
            if got is None:
                raise StoryPipeError(
                    "THREE_MP4_ENCODE_FAILED",
                    f"ffmpeg failed for view {view}",
                    stage="procedural.encode",
                )
            mp4s[view] = str(got)

    # Lift vs hold must differ in world Y on linked frames (Gate 4 motion).
    hold_ys = [f["prop_world"][13] for f in job_doc["frames"] if f["phase"] == "hold"]
    lift_ys = [f["prop_world"][13] for f in job_doc["frames"] if f["phase"] == "lift"]
    if not hold_ys or not lift_ys:
        raise StoryPipeError(
            "MOTION_PHASES_MISSING",
            f"hold/lift missing in clip phases={[f['phase'] for f in job_doc['frames']]}",
            stage="procedural.motion",
        )
    lift_delta = max(lift_ys) - min(hold_ys)
    if lift_delta < 0.01:
        raise StoryPipeError(
            "MOTION_LIFT_INVISIBLE",
            f"hold/lift prop Y delta {lift_delta:.5f} < 0.01 m",
            stage="procedural.motion",
        )

    s2_paths = {}
    if compare_s2:
        s2_root = Path.home() / "storypipe-private/evidence-0.8.1-rig2/deliverables"
        for name in ("S2_GRAB.mp4", "S2_GRAB_24fps.mp4"):
            p = s2_root / name
            if p.is_file():
                s2_paths[name] = str(p)

    acceptance = {
        "renderer": "skinned_glb_threejs",
        "handhold_stable": grip.stable,
        "handhold_pose_sha256": grip.pose_sha256,
        "hand_glb_sha256": grip.hand_sha256,
        "prop_glb_sha256": grip.prop_sha256,
        "handedness": grip.handedness,
        "views_rendered": list(VIEWS),
        "primary_view": PRIMARY_VIEW,
        "frames_all": True,
        "lift_prop_delta_m": lift_delta,
        "katulu_stroke_tokens": {"stroke": "#302c32", "fill": "#aab494", "stroke_width": 2.5},
        "proportions_profile": props.source,
        "series_bottle_fixture": bottle.source,
        "headless_storypipe_cli": True,
        "production_path_untouched": True,
        "svg_capsule_acceptance": False,
        "pending_external_visual_review": True,
        "misses": [
            "WebXR generic-hand is base mesh — Katulu style/silhouette still pending visual PASS",
            "not wired into compose/interact/produce",
            "series forearm drawing not bound",
            "S2 is full-body 9:16; PoC is shared-CRS orthographic hand+bottle close-up",
        ],
    }

    oih = grip.pose.get("objectInHandBone") or {}
    scene = scene_manifest(
        camera=cam,
        anchors=[
            AnchorRef("handBone", "world", (0.0, 0.0, 0.0), grip.hand_bone),
            AnchorRef("grip_objectInHandBone", "handBone", tuple(oih.get("position") or (0, 0, 0)), "grip"),
            AnchorRef("bottle_fixture", "world", bottle.center, "contact"),
        ],
    )

    manifest = {
        "schema": POC_SCHEMA,
        "created_utc": stamp,
        "engine_tip_sha": tip,
        "shared_scene": scene,
        "proportions": props.source,
        "bottle": bottle.source,
        "cameras": {"s2": S2_CAMERA_DOC, "poc_closeup": cam.__dict__, "view_roles": VIEW_TO_S2},
        "grip": {
            "handedness": grip.handedness,
            "handBone": grip.hand_bone,
            "stable": grip.stable,
            "pose_sha256": grip.pose_sha256,
            "hand_sha256": grip.hand_sha256,
            "prop_sha256": grip.prop_sha256,
            "pose_path": str(grip.pose_path),
        },
        "n_frames": n_frames,
        "fps": fps,
        "mp4": mp4s.get(PRIMARY_VIEW) or mp4s.get("front"),
        "mp4s": mp4s,
        "three_job": str(three_job),
        "three_renders": str(three_out),
        "three_renderer_ok": True,
        "s2_comparison": s2_paths,
        "acceptance": acceptance,
        "contract": ".qa/design/storypipe-hand-integration.md",
    }

    (run / "manifest.json").write_text(json.dumps(manifest, indent=2, default=list), encoding="utf-8")

    # Review package: Three.js evidence only (SVG capsule is historical, not READY).
    pkg = _assemble_skinned_review_package(run, tip=tip, fps=fps, man=manifest, three_out=three_out)
    manifest["visual_review_package"] = str(pkg)
    (run / "manifest.json").write_text(json.dumps(manifest, indent=2, default=list), encoding="utf-8")
    (run / "ACCEPTANCE.md").write_text(
        _acceptance_md(acceptance, run, mp4s, s2_paths, pkg), encoding="utf-8",
    )

    # Pointer stays out of tracked docs/ (issue #9 / PH-REV-2316: repro must not
    # mutate git-tracked files). Write under the private evidence root + .qa/.
    pointer = (
        "# Procedural hand — GrokBot visual review pointer\n\n"
        f"**Status:** pending new Review-ID (PH-REV-20261212-1348 was VISUAL FAIL)\n\n"
        f"- **Skinned Three.js package:** `{pkg}`\n"
        f"- **Engine tip:** `{tip}`\n"
        f"- **PoC run:** `{run}`\n"
        f"- **Contract:** `.qa/design/storypipe-hand-integration.md`\n\n"
        "SVG capsule is archived history only — not acceptance. "
        "CLI: `storypipe procedural-hand --experimental`.\n"
    )
    (run.parent / "PROCEDURAL_HAND_VISUAL_REVIEW_POINTER.md").write_text(pointer, encoding="utf-8")
    qa_ptr = Path(__file__).resolve().parents[4] / ".qa" / "evidence" / "hand-integration" / "VISUAL_REVIEW_POINTER.md"
    qa_ptr.parent.mkdir(parents=True, exist_ok=True)
    qa_ptr.write_text(pointer, encoding="utf-8")
    return manifest


def _assemble_skinned_review_package(run: Path, *, tip: str, fps: int, man: dict, three_out: Path) -> Path:
    """Immutable review package for GrokBot — Three.js MP4s + frames, no private series secrets."""
    root = run.parent
    pkg = root / f"REVIEW_SKINNED_{run.name}"
    if pkg.exists():
        shutil.rmtree(pkg)
    for sub in ("mp4", "threejs", "docs", "tests", "refs"):
        (pkg / sub).mkdir(parents=True, exist_ok=True)
    for view in VIEWS:
        src = three_out / view
        if src.is_dir():
            dest = pkg / "threejs" / view
            dest.mkdir(parents=True, exist_ok=True)
            for p in sorted(src.glob("*.png")):
                shutil.copy2(p, dest / p.name)
        mp4 = run / f"procedural_grab_{view}.mp4"
        if mp4.is_file():
            shutil.copy2(mp4, pkg / "mp4" / mp4.name)
    if (three_out / "manifest.json").is_file():
        shutil.copy2(three_out / "manifest.json", pkg / "threejs" / "manifest.json")
    if (three_out / "SHA256SUMS").is_file():
        shutil.copy2(three_out / "SHA256SUMS", pkg / "threejs" / "SHA256SUMS")
    if (run / "three_poses.json").is_file():
        shutil.copy2(run / "three_poses.json", pkg / "docs" / "three_poses.json")
    if (run / "manifest.json").is_file():
        shutil.copy2(run / "manifest.json", pkg / "docs" / "run_manifest.json")
    phr = Path.home() / "storypipe-private/evidence-hand-integration/gate0/refs/PHR1348-05_zielreferenz_PHR-03.png"
    if phr.is_file():
        shutil.copy2(phr, pkg / "refs" / phr.name)
    (pkg / "COMMITS.txt").write_text(
        f"Review package for skinned Handhold path\n"
        f"Engine tip: {tip}\n"
        f"Handhold: 270b74ee4d5c64f8e7d7ac19aea760115d3aba59\n"
        f"fps: {fps}\n"
        f"run: {run}\n",
        encoding="utf-8",
    )
    (pkg / "REVIEW.md").write_text(
        "# READY candidate — skinned Handhold / WebXR hand\n\n"
        f"**Engine tip:** `{tip}`\n"
        "**Gate:** `--experimental` only. No produce / main / PyPI / EP001 r5.\n"
        "**Self-approval:** evidence only — not a visual PASS.\n\n"
        "Watch `mp4/procedural_grab_q34.mp4` first. Confirm skinned hand (not capsules), "
        "visible lift vs hold, and contact.\n",
        encoding="utf-8",
    )
    return pkg
