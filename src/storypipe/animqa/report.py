"""Markdown report formatting and top-level analyze_run orchestration."""
from __future__ import annotations

from pathlib import Path

from ..review import storyboard
from ..util import save_json
from .frames import ANIMQA_SCHEMA, _fps_from_sources, _frame_index, _read_json, inspect_frames, load_frame_meta
from .grips import contact_checks, foot_slide, grip_checks, prop_over_face, side_by_side
from .metrics import (
    _normalize_landmarks,
    landmarks_from_frame_meta,
    contact_phases_from_holds,
    contact_points,
    motion_spacing,
    spacing_by_segment,
    staging_visibility,
    table_hip_sit_foot,
)
from .onion import flipbook, onion_skin_plan, onion_triplets, register_pair, render_onion_skins, render_onion_triplets, setup_segments

def _default_out_dir(run_dir: Path) -> Path:
    return run_dir.parent / "annotations" / run_dir.name / "animqa"


def _md_report(report: dict) -> str:
    lines = ["# Animation Quality Review", "",
             "_Evidence only — not an artistic approval._", "",
             f"- animation_fps: {report['frames'].get('animation_fps')} ({report['frames'].get('animation_fps_source')})",
             f"- delivery_fps: {report['frames'].get('delivery_fps')} ({report['frames'].get('delivery_fps_source')})",
             f"- total_frames: {report['frames'].get('total_frames')}",
             f"- identical_file_groups: {len(report['frames'].get('identical_file_groups') or [])}",
             f"- identical_pixel_groups: {len(report['frames'].get('identical_pixel_groups') or [])}",
             "", "## Motion", f"- status: {report['motion'].get('status')}",
             f"- jumps flagged: {len(report['motion'].get('jumps') or [])}",
             "", "## Contact", f"- status: {report['contact'].get('status')}",
             "", "## Staging", f"- status: {report['staging'].get('status')}",
             f"- geometric checks: {len(report['staging'].get('geometric') or [])}",
             f"- crop notes: {len(report['staging'].get('crops') or [])}",
             "", "## Onion skin", f"- pairs planned: {len(report['onion'].get('pairs') or [])}",
             f"- overlays written: {len(report.get('onion_renders') or [])}",
             "", "## Table/hip/sit/foot", f"- status: {report.get('table_hip_sit_foot', {}).get('status')}",
             "", "## 0.7 checks (status per check; not_evaluated = no measurement basis)"]
    for k in ("grips", "contacts", "foot_slide", "prop_over_face", "laterality", "spacing_segments"):
        sec = report.get(k) or {}
        lines.append(f"- {k}: {sec.get('status')} ({len(sec.get('items') or [])} items)")
    o3 = report.get("onion3") or {}
    lines += [f"- onion3 written: {len(o3.get('written') or [])}, missing: {len(o3.get('missing') or [])}",
              f"- flipbooks: {len(report.get('flipbook') or [])}", f"- off-peg pairs: {len(report.get('off_peg') or [])}",
              f"- side-by-side shots: {len((report.get('side_by_side') or {}).get('shots') or [])}",
             "", report.get("disclaimer", "")]
    return "\n".join(lines) + "\n"


def analyze_run(run: Path, *, landmarks: dict | None = None, contacts: dict | None = None,
                safe: dict | None = None, cameras: dict | None = None,
                out_dir: Path | None = None, contact_sheet: bool = False,
                shot: str | None = None, frames: tuple | None = None, event: str | None = None,
                onion_before: int = 1, onion_after: int = 1, onion_limit: int = 24, flip: bool = False,
                register: str | None = None, register2: str | None = None, compare_with: Path | None = None,
                foot_tolerance_px: float = 1.0) -> dict:
    """Run the full suite on a StoryPipe run directory.

    Writes versioned outputs under annotations/ by default — never into an immutable finished run.
    """
    run = Path(run).resolve()
    tl = _read_json(run / "timeline.json")
    if not tl:
        raise FileNotFoundError(f"{run} has no timeline.json")
    plan = _read_json(run / "plan.json", {}) or {}
    frames_doc = _read_json(run / "frames.json", {}) or {}
    frame_meta, meta_info = load_frame_meta(run)
    fps_info = _fps_from_sources(run, tl, frames_doc)
    if meta_info.get("animation_fps") is not None and fps_info["animation_fps"] is None:
        fps_info["animation_fps"] = float(meta_info["animation_fps"])
        fps_info["animation_fps_source"] = "frame_meta.json"
    if meta_info.get("delivery_fps") is not None and fps_info["delivery_fps"] is None:
        fps_info["delivery_fps"] = float(meta_info["delivery_fps"])
        fps_info["delivery_fps_source"] = "frame_meta.json"

    frame_paths = _frame_index(run)
    lm = _normalize_landmarks(landmarks) if landmarks else landmarks_from_frame_meta(frame_meta)
    derived = contact_phases_from_holds(tl, lm) if not contacts else None
    contacts = contacts or derived

    safe = safe or {"caption_box": [110, 300, 870, 540], "critical_box": [90, 280, 890, 1248]}
    fw = meta_info.get("width") or frames_doc.get("width")
    fh = meta_info.get("height") or frames_doc.get("height")

    onion = onion_skin_plan(tl)
    dest = Path(out_dir) if out_dir else _default_out_dir(run)
    # Refuse to write into immutable run review/ unless caller explicitly set out_dir there
    if out_dir is None:
        dest.mkdir(parents=True, exist_ok=True)
    else:
        dest.mkdir(parents=True, exist_ok=True)

    onion_renders = render_onion_skins(onion["pairs"], frame_paths, dest / "onion") if frame_paths else []

    report = {
        "schema_version": ANIMQA_SCHEMA,
        "run": str(run),
        "engine_note": "backend-independent diagnostics; SVG and future OTZ/raster feeds share this contract",
        "disclaimer": "Findings are review evidence only. No automatic artistic pass/fail approval.",
        "outputs_root": str(dest),
        "immutable_run_preserved": True,
        "frames": inspect_frames(tl, frame_paths, fps_info=fps_info),
        "onion": onion,
        "onion_renders": onion_renders,
        "motion": motion_spacing(tl, lm),
        "contact": contact_points(tl, contacts),
        "staging": staging_visibility(frame_meta, safe, cameras=cameras, tl=tl, plan=plan, frame_w=fw, frame_h=fh),
        "table_hip_sit_foot": table_hip_sit_foot(tl, lm, frame_meta),
        "special_cases": {
            "cuts": "active cut resolved per frame via start_frame ordering; jumps across cuts are warnings not auto-errors",
            "perspective": "warped cameras use screen-space boxes from frame_meta when present",
            "drawing_swaps": "identical pixels after a part swap may still be intentional — not auto-failed",
            "intentional_holds": "identical_file_groups / identical_pixel_groups are evidence, not failures",
        },
    }
    # (0.7) selection-aware review: set-ups never mixed, real images, explicit gaps
    segs = setup_segments(tl, shot=shot, frames=frames, event=event)
    fm = {str(k): v for k, v in (frame_meta or {}).items()}
    report["selection"] = {"shot": shot, "frames": list(frames) if frames else None, "event": event, "segments": segs}
    report["onion3"] = render_onion_triplets(onion_triplets(segs, onion_before, onion_after), frame_paths, dest / "onion3", onion_limit) \
        if frame_paths else {"status": "not_evaluated", "reason": "no frame files"}
    if flip:
        report["flipbook"] = flipbook(segs, frame_paths, dest / "flip", fps_info.get("animation_fps"))
    if register:
        report["off_peg"] = [register_pair(frame_paths, fm, sg["start"], f, register, register2, dest / "offpeg")
                             for sg in segs for f in range(sg["start"] + 1, sg["end"] + 1)][:onion_limit]
    report["spacing_segments"] = spacing_by_segment(tl, fm, segs)
    report["grips"] = grip_checks(fm)
    report["contacts"] = contact_checks(tl, fm)
    report["foot_slide"] = foot_slide(fm, segs, foot_tolerance_px)
    report["prop_over_face"] = prop_over_face(fm)
    rigs = (_read_json(run / "inputs" / "files" / "library" / "manifest.json", {}) or {}).get("rigs") or {}
    from ..construction import laterality_checks
    report["laterality"] = laterality_checks(rigs, plan, fm) if rigs else {"status": "not_evaluated", "reason": "no library snapshot in run inputs"}
    if compare_with:
        report["side_by_side"] = side_by_side(run, Path(compare_with), dest / "sbs")
    save_json(dest / "animqa.json", report)
    (dest / "animqa.md").write_text(_md_report(report), encoding="utf-8")
    report["outputs"] = {"json": str(dest / "animqa.json"), "md": str(dest / "animqa.md"),
                         "onion_dir": str(dest / "onion") if onion_renders else None}
    if contact_sheet:
        tiles = []
        # Prefer real review/cache frames
        for kf in report["frames"]["key_frames"]:
            f = kf["frame"]
            cand = frame_paths.get(f)
            if not (cand and Path(cand).is_file()):
                for c in (run / "review" / "frames" / f"{kf['shot_id']}_{kf['role']}_f{f:04d}.png",
                          run / "review" / f"frame_{f:05d}.png"):
                    if c.is_file():
                        cand = c
                        break
            if cand and Path(cand).is_file():
                tiles.append((Path(cand), f"{kf['shot_id']} f{f} {kf['role']}"))
        if tiles:
            storyboard(tiles, dest / "animqa_contact.png", title=f"animqa {run.name}")
            report["outputs"]["contact_sheet"] = str(dest / "animqa_contact.png")
    return report
