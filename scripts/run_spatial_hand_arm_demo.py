#!/usr/bin/env python3
"""Render the mandatory 10-stage spatial test scenes + behind-body occlusion demo.

Writes all PNG sequences, MP4s, contact sheets, transform logs, and metrics under
``~/storypipe-private/evidence-hand-integration/spatial_hand_arm_20261215/`` (and
copies review deliverables to Desktop). Nothing private is stored in git.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from storypipe.procedural.spatial_scene import (
    build_behind_body_occlusion_job,
    build_ten_stage_spatial_job,
)


def _make_contact_sheet(
    items: list[tuple[Path, str]],
    out_path: Path,
    *,
    cols: int = 4,
    thumb_w: int = 320,
    thumb_h: int = 240,
    bg=(242, 239, 231, 255),
) -> Path:
    rows = max(1, math.ceil(len(items) / cols))
    pad = 12
    label_h = 24
    sheet = Image.new("RGBA", (cols * thumb_w + (cols + 1) * pad, rows * (thumb_h + label_h) + (rows + 1) * pad), bg)
    draw = ImageDraw.Draw(sheet)
    for idx, (img_path, label) in enumerate(items):
        r, c = divmod(idx, cols)
        x0 = pad + c * (thumb_w + pad)
        y0 = pad + r * (thumb_h + label_h + pad)
        draw.rectangle([x0 - 1, y0 - 1, x0 + thumb_w, y0 + thumb_h + label_h], outline=(48, 44, 50, 255), width=2)
        with Image.open(img_path) as im:
            rgba = im.convert("RGBA").resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
        # Composite onto crisp off-white tile so alpha outlines & shading read clearly
        tile = Image.new("RGBA", (thumb_w, thumb_h), (247, 245, 240, 255))
        tile.alpha_composite(rgba)
        sheet.paste(tile, (x0, y0))
        draw.rectangle([x0, y0 + thumb_h, x0 + thumb_w, y0 + thumb_h + label_h], fill=(48, 44, 50, 255))
        draw.text((x0 + 8, y0 + thumb_h + 5), label, fill=(247, 245, 240, 255))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    return out_path


def _encode_mp4(frames_dir: Path, out_mp4: Path, fps: int = 24) -> None:
    pattern = str(frames_dir / "f*.png")
    # Composite alpha onto clean light studio canvas so transparent WebGL clears render crisply in QuickTime/MP4
    cmd = [
        "ffmpeg", "-y", "-framerate", str(fps), "-pattern_type", "glob", "-i", pattern,
        "-filter_complex", f"color=c=#f4f1ea:s=960x720:r={fps}[bg];[bg][0:v]overlay=shortest=1,format=yuv420p",
        "-r", str(fps), "-fps_mode", "cfr",
        "-c:v", "libx264", "-crf", "16", "-movflags", "+faststart", str(out_mp4),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed ({res.returncode}): {res.stderr[-1000:]}")


def _run_render(repo_root: Path, job_path: Path, out_dir: Path, bundle_dir: Path) -> None:
    render_mjs = repo_root / "experimental/procedural-hand-three/src/render.mjs"
    env = {
        **os.environ,
        "PATH": f"{Path.home() / '.hermes/node/bin'}:{os.environ.get('PATH', '')}",
    }
    cmd = [
        "node", str(render_mjs),
        "--job", str(job_path),
        "--out", str(out_dir),
        "--views", "front",
        "--frames", "all",
        "--width", "960",
        "--height", "720",
        "--metrics",
        "--extra-assets", str(bundle_dir / "props"),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(repo_root))
    if res.returncode != 0:
        raise RuntimeError(f"render.mjs failed ({res.returncode}):\n{res.stdout[-1000:]}\n{res.stderr[-1000:]}")


def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    bundle_dir = Path.home() / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work"
    out_root = Path.home() / "storypipe-private/evidence-hand-integration/spatial_hand_arm_20261215"
    desktop_dir = Path.home() / "Desktop/StoryPipe_Spatial_Hand_Arm_Review_2026-12-15"
    out_root.mkdir(parents=True, exist_ok=True)
    desktop_dir.mkdir(parents=True, exist_ok=True)

    jobs_spec = [
        ("ten_stage_perspective", build_ten_stage_spatial_job(bundle_dir, camera_kind="perspective")),
        ("ten_stage_ortho", build_ten_stage_spatial_job(bundle_dir, camera_kind="ortho")),
        ("behind_body_occlusion", build_behind_body_occlusion_job(bundle_dir)),
    ]

    summary: dict = {"runs": {}}
    for name, doc in jobs_spec:
        run_dir = out_root / name
        run_dir.mkdir(parents=True, exist_ok=True)
        job_path = run_dir / "job.json"
        job_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")

        # Write light transform log (without bloated finger bones arrays per frame)
        log_frames = [
            {
                "i": f["i"],
                "phase": f["phase"],
                "stage_num": f["stage_num"],
                "camera_cut": f["camera_cut"],
                "linked": f["linked"],
                "arm": {k: v for k, v in f["arm"].items() if k not in ("upper_mat4", "forearm_mat4")},
                "projected": f["projected"],
                "depth_m": round(f["depth_m"], 5),
                "prop_table_clearance_mm": f["prop_table_clearance_mm"],
                "hold_slip_mm": (f["hold_binding"]["slip_mm"] if f["hold_binding"] else None),
                "hand_behind_torso": f["hand_behind_torso"],
            }
            for f in doc["frames"]
        ]
        log_path = run_dir / f"{name}_transform_log.json"
        log_path.write_text(json.dumps({"frames": log_frames}, indent=2), encoding="utf-8")

        render_out = run_dir / "render"
        _run_render(repo_root, job_path, render_out, bundle_dir)

        mp4_path = run_dir / f"{name}.mp4"
        _encode_mp4(render_out / "front", mp4_path, fps=doc["fps"])

        # Contact sheet picking representative frames across every stage/cut
        manifest = json.loads((render_out / "manifest.json").read_text(encoding="utf-8"))
        metrics = json.loads((render_out / "frame_metrics.json").read_text(encoding="utf-8"))
        picks: list[tuple[Path, str]] = []
        if name.startswith("ten_stage"):
            # Pick mid-frame of stages 1..7, all 3 cuts in stage 8, mid of 9..10
            pick_indices = [4, 20, 34, 42, 54, 70, 82, 91, 95, 99, 106, 117]
            for pi in pick_indices:
                fr = doc["frames"][pi]
                m_row = manifest["frames"][pi]
                picks.append((render_out / m_row["path"], f"f{pi:03d} {fr['phase']} ({fr['camera_cut']})"))
        else:
            pick_indices = [2, 6, 9, 12, 16, 20, 24, 28, 33]
            for pi in pick_indices:
                fr = doc["frames"][pi]
                m_row = manifest["frames"][pi]
                picks.append((render_out / m_row["path"], f"f{pi:03d} {fr['phase']} z={fr['arm']['wrist_world'][2]:.2f}"))

        sheet_path = run_dir / f"contact_sheet_{name}.png"
        _make_contact_sheet(picks, sheet_path, cols=4 if len(picks) == 12 else 3)

        shutil.copy2(sheet_path, desktop_dir / sheet_path.name)
        shutil.copy2(mp4_path, desktop_dir / mp4_path.name)
        shutil.copy2(log_path, desktop_dir / log_path.name)
        shutil.copy2(render_out / "frame_metrics.json", desktop_dir / f"{name}_frame_metrics.json")

        summary["runs"][name] = {
            "frames": len(doc["frames"]),
            "render_manifest": str(render_out / "manifest.json"),
            "frame_metrics": str(render_out / "frame_metrics.json"),
            "transform_log": str(log_path),
            "contact_sheet": str(sheet_path),
            "mp4": str(mp4_path),
            "metrics_count": len(metrics["frames"]),
        }

    report_path = out_root / "spatial_acceptance_report.json"
    report_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    shutil.copy2(report_path, desktop_dir / report_path.name)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
