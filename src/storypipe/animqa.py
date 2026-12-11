"""Animation Quality Suite (0.5.1): backend-independent diagnostics over a finished run.

Reads timeline / frames / review meta already produced by StoryPipe. Emits machine-readable JSON and a
human markdown report. Never grants artistic approval — findings are evidence only.

Works on SVG-render runs today; designed so OTZ/raster backends can feed the same frame list + optional
landmark JSON later. Missing measurement bases become status ``not_evaluated``, never PASS.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .review import geometric_checks, key_frames, storyboard
from .util import load_json, save_json


def _sha_file(p: Path) -> str | None:
    if not p.is_file():
        return None
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_json(path: Path, default=None):
    if not Path(path).is_file():
        return default
    return load_json(path)


def _frame_index(run: Path) -> dict:
    """Map frame number -> cached PNG path from frames.json when present."""
    fr = _read_json(run / "frames.json", {}) or {}
    frames = fr.get("frames") or []
    # frames.json may be a list of cache-relative paths in order, or {frame: path}
    out = {}
    if isinstance(frames, dict):
        for k, v in frames.items():
            out[int(k)] = Path(v) if Path(v).is_absolute() else run.parent.parent / "cache" / v
        return out
    for i, v in enumerate(frames):
        if isinstance(v, str):
            out[i] = Path(v) if Path(v).is_absolute() else (run / v if (run / v).is_file() else Path(v))
    return out


def inspect_frames(tl: dict, frame_paths: dict | None = None) -> dict:
    """5.1 Frame inspector: enumerate frames with timecode, shot/cut bounds, duplicate hashes."""
    fps_anim = float(tl.get("animation_fps") or (tl.get("sample_rate", 48000) / max(1, tl.get("samples_per_frame", 4000))))
    # delivery fps is project-level; record both when present on the timeline / env
    fps_out = float(tl.get("delivery_fps") or fps_anim)
    total = int(tl.get("total_frames") or 0)
    shots = tl.get("shots") or []
    cuts = tl.get("cuts") or []
    rows = []
    hashes = {}
    for f in range(total):
        shot = next((s for s in shots if s["start_frame"] <= f < s["end_frame"]), None)
        cut = next((c for c in cuts if c["shot_id"] == (shot or {}).get("shot_id") and c["start_frame"] <= f
                    and (c.get("end_frame") is None or f < c["end_frame"])), None)
        tc = f / fps_anim if fps_anim else 0.0
        row = {"frame": f, "timecode_s": round(tc, 4), "shot_id": shot and shot["shot_id"],
               "cut_index": cut["index"] if cut else None, "black": f >= tl.get("black_from_frame", total)}
        p = (frame_paths or {}).get(f)
        if p and Path(p).is_file():
            dig = _sha_file(Path(p))
            row["png"] = str(p)
            row["sha256"] = dig
            hashes.setdefault(dig, []).append(f)
        rows.append(row)
    repeats = [{"sha256": h, "frames": fs, "count": len(fs),
                "note": "identical pixels; may be intentional hold — not an automatic error"}
               for h, fs in hashes.items() if len(fs) > 1]
    boundaries = [{"shot_id": s["shot_id"], "start_frame": s["start_frame"], "end_frame": s["end_frame"]} for s in shots]
    boundaries += [{"cut": c.get("id") or c["index"], "shot_id": c["shot_id"], "start_frame": c["start_frame"]} for c in cuts]
    return {"schema_version": "1.0", "animation_fps": fps_anim, "delivery_fps": fps_out, "total_frames": total,
            "frames": rows, "shot_cut_boundaries": boundaries, "identical_frame_groups": repeats,
            "key_frames": key_frames(tl)}


def onion_skin_plan(tl: dict, window: int = 1, sequences: list[dict] | None = None) -> dict:
    """5.2 Onion-skin / off-peg review plan (pairs of frames to overlay). Does not invent landmarks."""
    seqs = sequences or [{"shot_id": s["shot_id"], "start": s["start_frame"], "end": s["end_frame"] - 1}
                         for s in tl.get("shots", [])]
    pairs = []
    for s in seqs:
        a, b = int(s["start"]), int(s["end"])
        for f in range(a, b + 1):
            for d in range(1, window + 1):
                if f - d >= a:
                    pairs.append({"prev": f - d, "curr": f, "shot_id": s.get("shot_id"),
                                  "note": "overlay prev under curr; compare silhouette — intentional motion vs off-peg drift"})
    return {"schema_version": "1.0", "window": window, "pairs": pairs,
            "landmarks": "not_evaluated — supply anchor/landmark JSON per frame for alignment"}


def motion_spacing(tl: dict, landmarks: dict | None = None) -> dict:
    """5.3 Motion/spacing from optional landmarks {frame: {name: [x,y]}}. Missing → not_evaluated."""
    if not landmarks:
        return {"schema_version": "1.0", "status": "not_evaluated",
                "reason": "no landmark / anchor positions provided (do not invent joint positions)",
                "paths": [], "jumps": [], "spacing": []}
    names = sorted({n for fr in landmarks.values() for n in fr})
    paths, jumps, spacing = [], [], []
    frames = sorted(int(f) for f in landmarks)
    for name in names:
        pts = [(f, landmarks[f][name]) for f in frames if name in landmarks[f]]
        paths.append({"name": name, "samples": [{"frame": f, "xy": xy} for f, xy in pts]})
        for i in range(1, len(pts)):
            f0, (x0, y0) = pts[i - 1]
            f1, (x1, y1) = pts[i]
            dist = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            spacing.append({"name": name, "from": f0, "to": f1, "distance": round(dist, 3)})
            if f1 == f0 + 1 and dist > 80:  # heuristic flag only
                jumps.append({"name": name, "frame": f1, "distance": round(dist, 3),
                              "severity": "warn", "note": "large inter-frame jump — check cut/smear/swap before treating as error"})
    return {"schema_version": "1.0", "status": "evaluated", "paths": paths, "spacing": spacing, "jumps": jumps}


def contact_points(tl: dict, contacts: dict | None = None) -> dict:
    """5.4 Contact review. contacts = {phase_id: {frames, anchors: {a,b}, max_sep_px}}."""
    if not contacts:
        return {"schema_version": "1.0", "status": "not_evaluated",
                "reason": "no contact phases / anchor coordinates supplied", "items": []}
    items = []
    for pid, spec in contacts.items():
        a_name, b_name = (spec.get("anchors") or {}).get("a"), (spec.get("anchors") or {}).get("b")
        samples = spec.get("samples") or []  # [{frame, a:[x,y], b:[x,y]}]
        if not a_name or not b_name or not samples:
            items.append({"id": pid, "status": "not_evaluated", "reason": "incomplete contact metadata"})
            continue
        bad = []
        max_sep = float(spec.get("max_sep_px", 12))
        for s in samples:
            ax, ay = s["a"]
            bx, by = s["b"]
            d = ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5
            if d > max_sep:
                bad.append({"frame": s["frame"], "sep_px": round(d, 2)})
        items.append({"id": pid, "status": "fail" if bad else "pass", "violations": bad[:20],
                      "anchors": {"a": a_name, "b": b_name}, "max_sep_px": max_sep})
    return {"schema_version": "1.0", "status": "evaluated", "items": items}


def staging_visibility(frame_meta: dict, safe: dict, cameras=None, tl=None, plan=None) -> dict:
    """5.5 Visibility/staging — reuses geometric_checks; adds crop notes for hands/props when meta present."""
    tl = tl or {"captions": [], "lines": [], "samples_per_frame": 1, "sample_rate": 1, "total_frames": 0, "black_from_frame": 0}
    plan = plan or {}
    geo = geometric_checks(tl, plan, frame_meta, safe, cameras=cameras)
    extra = []
    for f, m in frame_meta.items():
        for key, label in (("hands", "hand"), ("props", "prop")):
            for iid, box in (m.get(key) or {}).items():
                if box[0] > 1080 or box[2] < 0 or box[1] > 1920 or box[3] < 0:
                    extra.append({"frame": f, "id": f"{label}:{iid}", "issue": "fully_outside_frame"})
                elif box[0] < 0 or box[2] > 1080 or box[1] < 0:
                    allow = (cameras or {}).get((m.get("camera") or {}).get("preset"), {}).get("allow_head_crop", False)
                    if not allow and key == "hands":
                        extra.append({"frame": f, "id": f"{label}:{iid}", "issue": "partially_cropped",
                                      "note": "distinguish intentional close-up from staging error"})
    return {"schema_version": "1.0", "geometric": geo, "crops": extra[:50],
            "note": "intentional close-ups may crop; engine does not auto-approve staging"}


def regression_compare(run_a: Path, run_b: Path) -> dict:
    """5.6 Compare two production runs (shot duration, frame hashes, optional metrics files)."""
    from .runs import compare_runs
    base = compare_runs(run_a, run_b)
    tla = load_json(run_a / "timeline.json") or {}
    tlb = load_json(run_b / "timeline.json") or {}
    shot_dur = {}
    for s in tla.get("shots", []):
        ob = next((x for x in tlb.get("shots", []) if x["shot_id"] == s["shot_id"]), None)
        shot_dur[s["shot_id"]] = {
            "a": s["end_frame"] - s["start_frame"],
            "b": (ob["end_frame"] - ob["start_frame"]) if ob else None,
        }
    qa = run_a / "review" / "animqa.json"
    qb = run_b / "review" / "animqa.json"
    findings = {"a_only": [], "b_only": [], "both": []}
    if qa.is_file() and qb.is_file():
        ja, jb = load_json(qa), load_json(qb)
        sa = {x["id"] for x in (ja.get("contact", {}).get("items") or []) if x.get("status") == "fail"}
        sb = {x["id"] for x in (jb.get("contact", {}).get("items") or []) if x.get("status") == "fail"}
        findings = {"a_only": sorted(sa - sb), "b_only": sorted(sb - sa), "both": sorted(sa & sb)}
    return {"schema_version": "1.0", "compare": base, "shot_duration": shot_dur, "finding_delta": findings,
            "side_by_side_contact_sheets": "use storypipe review / animqa --contact-sheet on each run"}


def _md_report(report: dict) -> str:
    lines = ["# Animation Quality Review", "",
             "_Evidence only — not an artistic approval._", "",
             f"- animation_fps: {report['frames'].get('animation_fps')}",
             f"- delivery_fps: {report['frames'].get('delivery_fps')}",
             f"- total_frames: {report['frames'].get('total_frames')}",
             f"- identical_frame_groups: {len(report['frames'].get('identical_frame_groups') or [])}",
             "", "## Motion", f"- status: {report['motion'].get('status')}",
             f"- jumps flagged: {len(report['motion'].get('jumps') or [])}",
             "", "## Contact", f"- status: {report['contact'].get('status')}",
             "", "## Staging", f"- geometric checks: {len(report['staging'].get('geometric') or [])}",
             f"- crop notes: {len(report['staging'].get('crops') or [])}",
             "", "## Onion skin", f"- pairs planned: {len(report['onion'].get('pairs') or [])}",
             "", report.get("disclaimer", "")]
    return "\n".join(lines) + "\n"


def analyze_run(run: Path, *, landmarks: dict | None = None, contacts: dict | None = None,
                safe: dict | None = None, cameras: dict | None = None,
                out_dir: Path | None = None, contact_sheet: bool = False) -> dict:
    """Run the full suite on a StoryPipe run directory. Writes animqa.json + animqa.md under review/."""
    run = Path(run).resolve()
    tl = _read_json(run / "timeline.json")
    if not tl:
        raise FileNotFoundError(f"{run} has no timeline.json")
    plan = _read_json(run / "plan.json", {}) or {}
    meta_path = run / "review" / "frame_meta.json"
    frame_meta = _read_json(meta_path, {}) or {}
    # frame_meta keys may be strings
    frame_meta = {int(k): v for k, v in frame_meta.items()} if frame_meta else {}
    safe = safe or {"caption_box": [110, 300, 870, 540], "critical_box": [90, 280, 890, 1248]}
    report = {
        "schema_version": "1.0",
        "run": str(run),
        "engine_note": "backend-independent diagnostics; SVG and future OTZ/raster feeds share this contract",
        "disclaimer": "Findings are review evidence only. No automatic artistic pass/fail approval.",
        "frames": inspect_frames(tl, _frame_index(run)),
        "onion": onion_skin_plan(tl),
        "motion": motion_spacing(tl, landmarks),
        "contact": contact_points(tl, contacts),
        "staging": staging_visibility(frame_meta, safe, cameras=cameras, tl=tl, plan=plan),
    }
    dest = Path(out_dir) if out_dir else (run / "review")
    dest.mkdir(parents=True, exist_ok=True)
    save_json(dest / "animqa.json", report)
    (dest / "animqa.md").write_text(_md_report(report), encoding="utf-8")
    report["outputs"] = {"json": str(dest / "animqa.json"), "md": str(dest / "animqa.md")}
    if contact_sheet:
        tiles = []
        for kf in report["frames"]["key_frames"]:
            # best-effort: look for review keyframe PNGs
            for cand in (run / "review" / f"frame_{kf['frame']:05d}.png",
                         run / "review" / "keys" / f"{kf['frame']:05d}.png"):
                if cand.is_file():
                    tiles.append((cand, f"{kf['shot_id']} f{kf['frame']} {kf['role']}"))
                    break
        if tiles:
            storyboard(tiles, dest / "animqa_contact.png", title=f"animqa {run.name}")
            report["outputs"]["contact_sheet"] = str(dest / "animqa_contact.png")
    return report
