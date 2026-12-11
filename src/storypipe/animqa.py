"""Animation Quality Suite (0.5.1): backend-independent diagnostics over a finished run.

Reads timeline / frames / review meta already produced by StoryPipe. Emits machine-readable JSON and a
human markdown report plus optional diagnostic PNGs. Never grants artistic approval — findings are evidence only.

Never mutates an immutable finished run directory (run_manifest would invalidate). Default outputs go under
``runs/<episode>/annotations/<run_id>/animqa/``.

Works on SVG-render runs today; designed so OTZ/raster backends can feed the same frame list + optional
landmark JSON later. Missing measurement bases become status ``not_evaluated``, never PASS.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .review import geometric_checks, key_frames, storyboard
from .util import load_json, save_json


ANIMQA_SCHEMA = "1.1"


def _sha_file(p: Path) -> str | None:
    if not p.is_file():
        return None
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _pixel_sha(p: Path) -> str | None:
    """Hash of decoded grayscale pixels (distinguishes identical PNG files vs identical decoded pixels)."""
    if not p.is_file():
        return None
    try:
        from PIL import Image
        import numpy as np
        arr = np.asarray(Image.open(p).convert("L"))
        return hashlib.sha256(arr.tobytes()).hexdigest()
    except Exception:
        return None


def _read_json(path: Path, default=None):
    if not Path(path).is_file():
        return default
    return load_json(path)


def _cache_roots(run: Path, frames_doc: dict | None = None) -> list[Path]:
    """Candidate cache roots for resolving producer-stored relative frame paths."""
    roots = []
    # transferred package may ship cache next to the run
    for cand in (run / "cache", run.parent / "cache", run.parent.parent / "cache"):
        if cand.is_dir():
            roots.append(cand.resolve())
    # project cache: runs/<ep>/<run_id> → project/cache
    proj_cache = run.parent.parent / "cache"
    if proj_cache.is_dir():
        roots.append(proj_cache.resolve())
    # env / frames.json may name an absolute cache
    env = _read_json(run / "environment.json", {}) or {}
    for key in ("cache", "cache_root"):
        v = (env.get("project") or {}).get(key) or env.get(key)
        if v and Path(v).is_dir():
            roots.append(Path(v).resolve())
    if frames_doc and frames_doc.get("cache_root") and Path(frames_doc["cache_root"]).is_dir():
        roots.append(Path(frames_doc["cache_root"]).resolve())
    # de-dupe preserving order
    out, seen = [], set()
    for r in roots:
        s = str(r)
        if s not in seen:
            seen.add(s)
            out.append(r)
    return out


def _resolve_frame_path(v: str | Path, run: Path, roots: list[Path]) -> Path:
    p = Path(v)
    if p.is_absolute() and p.is_file():
        return p
    # relative to run (copied frames)
    rp = run / p
    if rp.is_file():
        return rp
    for root in roots:
        cand = root / p
        if cand.is_file():
            return cand
    # review keyframe copies
    for cand in (run / "review" / "frames" / p.name, run / "review" / p.name):
        if cand.is_file():
            return cand
    return p if p.is_absolute() else (roots[0] / p if roots else run / p)


def _frame_index(run: Path) -> dict:
    """Map frame number -> cached PNG path from frames.json when present.

    Resolves producer-stored cache-relative paths against configured cache roots / transferred packages.
    """
    fr = _read_json(run / "frames.json", {}) or {}
    frames = fr.get("frames") or []
    roots = _cache_roots(run, fr if isinstance(fr, dict) else None)
    out = {}
    if isinstance(frames, dict):
        for k, v in frames.items():
            out[int(k)] = _resolve_frame_path(v, run, roots)
        return out
    for i, v in enumerate(frames):
        if isinstance(v, str):
            out[i] = _resolve_frame_path(v, run, roots)
    return out


def _fps_from_sources(run: Path, tl: dict, frames_doc: dict | None = None) -> dict:
    """Animation / delivery FPS from real sources only — no invented fallbacks.

    Sources (in order): frames.json → timeline.fps / samples_per_frame+sample_rate → environment project format.
    Missing delivery_fps stays None (reported as not_evaluated), never silently copied from animation fps.
    """
    if frames_doc is None:
        frames_doc = _read_json(run / "frames.json", {}) or {}
    env = _read_json(run / "environment.json", {}) or {}
    fmt = (env.get("project") or {}).get("format") or {}
    anim = frames_doc.get("animation_fps")
    if anim is None and tl.get("fps") is not None:
        anim = tl["fps"]
    if anim is None and tl.get("sample_rate") and tl.get("samples_per_frame"):
        anim = tl["sample_rate"] / tl["samples_per_frame"]
    if anim is None and fmt.get("animation_fps") is not None:
        anim = fmt["animation_fps"]
    delivery = frames_doc.get("delivery_fps")
    if delivery is None and fmt.get("delivery_fps") is not None:
        delivery = fmt["delivery_fps"]
    # plan.json director/format rarely carries fps; project format via env is the production source
    return {
        "animation_fps": float(anim) if anim is not None else None,
        "delivery_fps": float(delivery) if delivery is not None else None,
        "animation_fps_source": "frames.json" if frames_doc.get("animation_fps") is not None
        else ("timeline.fps" if tl.get("fps") is not None
              else ("timeline.samples_per_frame" if tl.get("samples_per_frame") and tl.get("sample_rate")
                    else ("environment.format" if fmt.get("animation_fps") is not None else None))),
        "delivery_fps_source": "frames.json" if frames_doc.get("delivery_fps") is not None
        else ("environment.format" if fmt.get("delivery_fps") is not None else None),
    }


def _active_cut(tl: dict, shot: dict | None, f: int) -> dict | None:
    """Identify the active insert/cut for frame f among possibly many cuts on the same shot."""
    if not shot:
        return None
    cuts = [c for c in (tl.get("cuts") or []) if c.get("shot_id") == shot["shot_id"] and c["start_frame"] <= f]
    if not cuts:
        return None
    # last cut that has started; respect end_frame when present
    active = None
    for c in sorted(cuts, key=lambda x: (x["start_frame"], x.get("index", 0))):
        end = c.get("end_frame")
        if end is not None and f >= end:
            continue
        active = c
    return active


def load_frame_meta(run: Path) -> tuple[dict, dict]:
    """Load persisted frame_meta or reconstruct minimally from review keys. Missing → empty (no geometric PASS)."""
    doc = _read_json(run / "review" / "frame_meta.json", {}) or {}
    raw = doc.get("frames") if isinstance(doc, dict) and "frames" in doc else doc
    meta = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                meta[int(k)] = v
            except (TypeError, ValueError):
                continue
    info = {k: doc.get(k) for k in ("width", "height", "animation_fps", "delivery_fps") if isinstance(doc, dict) and k in doc}
    return meta, info


def inspect_frames(tl: dict, frame_paths: dict | None = None, *, fps_info: dict | None = None) -> dict:
    """5.1 Frame inspector: enumerate frames with timecode, shot/cut bounds, duplicate file vs pixel hashes."""
    fps_info = fps_info or {}
    fps_anim = fps_info.get("animation_fps")
    fps_out = fps_info.get("delivery_fps")
    total = int(tl.get("total_frames") or 0)
    shots = tl.get("shots") or []
    rows = []
    file_hashes, pixel_hashes = {}, {}
    for f in range(total):
        shot = next((s for s in shots if s["start_frame"] <= f < s["end_frame"]), None)
        cut = _active_cut(tl, shot, f)
        tc = (f / fps_anim) if fps_anim else None
        row = {"frame": f, "timecode_s": round(tc, 4) if tc is not None else None,
               "shot_id": shot and shot["shot_id"],
               "cut_index": cut["index"] if cut else None,
               "cut_id": (cut.get("id") if cut else None),
               "black": f >= tl.get("black_from_frame", total)}
        p = (frame_paths or {}).get(f)
        if p and Path(p).is_file():
            dig = _sha_file(Path(p))
            pix = _pixel_sha(Path(p))
            row["png"] = str(p)
            row["sha256_file"] = dig
            row["sha256_pixels"] = pix
            if dig:
                file_hashes.setdefault(dig, []).append(f)
            if pix:
                pixel_hashes.setdefault(pix, []).append(f)
        rows.append(row)
    identical_files = [{"sha256_file": h, "frames": fs, "count": len(fs),
                        "note": "identical PNG bytes; may be intentional hold — not an automatic error"}
                       for h, fs in file_hashes.items() if len(fs) > 1]
    identical_pixels = [{"sha256_pixels": h, "frames": fs, "count": len(fs),
                         "note": "identical decoded pixels (file bytes may still differ)"}
                        for h, fs in pixel_hashes.items() if len(fs) > 1]
    boundaries = [{"shot_id": s["shot_id"], "start_frame": s["start_frame"], "end_frame": s["end_frame"]} for s in shots]
    boundaries += [{"cut": c.get("id") or c["index"], "shot_id": c["shot_id"], "start_frame": c["start_frame"],
                    "end_frame": c.get("end_frame"), "index": c.get("index")} for c in tl.get("cuts") or []]
    return {"schema_version": ANIMQA_SCHEMA,
            "animation_fps": fps_anim, "delivery_fps": fps_out,
            "animation_fps_source": fps_info.get("animation_fps_source"),
            "delivery_fps_source": fps_info.get("delivery_fps_source"),
            "total_frames": total, "frames": rows, "shot_cut_boundaries": boundaries,
            "identical_file_groups": identical_files, "identical_pixel_groups": identical_pixels,
            # keep legacy key as alias of file groups
            "identical_frame_groups": identical_files,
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
    return {"schema_version": ANIMQA_SCHEMA, "window": window, "pairs": pairs,
            "landmarks": "not_evaluated — supply anchor/landmark JSON per frame for alignment"}


def render_onion_skins(pairs: list[dict], frame_paths: dict, out_dir: Path, limit: int = 12) -> list[dict]:
    """Write real onion-skin PNG overlays (prev in red-tint, curr in cyan-tint) using Pillow."""
    try:
        from PIL import Image
        import numpy as np
    except ImportError:
        return [{"status": "not_evaluated", "reason": "Pillow unavailable"}]
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for pair in pairs[:limit]:
        pa, pb = frame_paths.get(pair["prev"]), frame_paths.get(pair["curr"])
        if not (pa and pb and Path(pa).is_file() and Path(pb).is_file()):
            continue
        a = np.asarray(Image.open(pa).convert("RGB"), dtype=np.float32)
        b = np.asarray(Image.open(pb).convert("RGB"), dtype=np.float32)
        if a.shape != b.shape:
            continue
        # classic onion: previous channel-biased red, current cyan
        blend = np.clip(0.45 * a * np.array([1.2, 0.4, 0.4]) + 0.55 * b * np.array([0.4, 1.0, 1.0]), 0, 255).astype("uint8")
        dest = out_dir / f"onion_{pair['prev']:04d}_{pair['curr']:04d}.png"
        Image.fromarray(blend).save(dest)
        # silhouette / frame diff
        da = np.asarray(Image.open(pa).convert("L"), dtype=np.int16)
        db = np.asarray(Image.open(pb).convert("L"), dtype=np.int16)
        diff = np.clip(np.abs(db - da) * 3, 0, 255).astype("uint8")
        ddest = out_dir / f"diff_{pair['prev']:04d}_{pair['curr']:04d}.png"
        Image.fromarray(diff).save(ddest)
        written.append({"prev": pair["prev"], "curr": pair["curr"], "onion": str(dest), "diff": str(ddest),
                        "mean_abs_delta": float(np.mean(np.abs(db - da)))})
    return written


def _normalize_landmarks(landmarks: dict | None) -> dict[int, dict]:
    """Accept {frame: {name: [x,y]}} with int or str frame keys; return int-keyed dict used for all indexing."""
    if not landmarks:
        return {}
    out = {}
    for k, v in landmarks.items():
        out[int(k)] = v
    return out


def motion_spacing(tl: dict, landmarks: dict | None = None) -> dict:
    """5.3 Motion/spacing from optional landmarks {frame: {name: [x,y]}}. Missing → not_evaluated.

    After int-converting landmark keys, all indexing uses the normalized int-key dict (no KeyError on JSON string keys).
    """
    lm = _normalize_landmarks(landmarks)
    if not lm:
        return {"schema_version": ANIMQA_SCHEMA, "status": "not_evaluated",
                "reason": "no landmark / anchor positions provided (do not invent joint positions)",
                "paths": [], "jumps": [], "spacing": [], "velocity": [], "acceleration": []}
    names = sorted({n for fr in lm.values() for n in fr})
    paths, jumps, spacing, velocity, acceleration = [], [], [], [], []
    frames = sorted(lm)
    for name in names:
        pts = [(f, lm[f][name]) for f in frames if name in lm[f]]
        paths.append({"name": name, "samples": [{"frame": f, "xy": xy} for f, xy in pts]})
        dists = []
        for i in range(1, len(pts)):
            f0, (x0, y0) = pts[i - 1]
            f1, (x1, y1) = pts[i]
            dist = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            dt = max(1, f1 - f0)
            vel = dist / dt
            dists.append(dist)
            spacing.append({"name": name, "from": f0, "to": f1, "distance": round(dist, 3)})
            velocity.append({"name": name, "from": f0, "to": f1, "velocity_px_per_frame": round(vel, 3)})
            if f1 == f0 + 1 and dist > 80:
                jumps.append({"name": name, "frame": f1, "distance": round(dist, 3),
                              "severity": "warn",
                              "note": "large inter-frame jump — check cut/smear/swap/drawing change before treating as error"})
        for i in range(1, len(velocity)):
            if velocity[i]["name"] != name or velocity[i - 1]["name"] != name:
                continue
            acceleration.append({"name": name, "at": velocity[i]["to"],
                                 "accel": round(velocity[i]["velocity_px_per_frame"] - velocity[i - 1]["velocity_px_per_frame"], 3)})
        # weight / contour spacing note: uneven spacing flagged when coefficient of variation is high
        if len(dists) >= 3:
            import statistics
            mean = statistics.mean(dists) or 1.0
            cv = statistics.pstdev(dists) / mean
            spacing.append({"name": name, "spacing_cv": round(cv, 3),
                            "note": "high CV suggests uneven weight spacing — review ease, not auto-fail"})
    return {"schema_version": ANIMQA_SCHEMA, "status": "evaluated", "paths": paths, "spacing": spacing,
            "velocity": velocity, "acceleration": acceleration, "jumps": jumps}


def contact_phases_from_holds(tl: dict, landmarks: dict | None = None) -> dict | None:
    """Derive contact phase specs from prop hold events when landmarks for hand+prop exist."""
    lm = _normalize_landmarks(landmarks)
    if not lm:
        return None
    phases = {}
    for e in tl.get("events") or []:
        if e.get("channel") != "prop":
            continue
        val = str(e.get("value") or "")
        if not val.startswith("hold:") or val.count(":") < 2:
            continue
        _, actor, anchor = val.split(":", 2)
        pid = e.get("target") or "prop"
        hand_key = f"{actor}:{anchor}"
        prop_key = f"prop:{pid}"
        samples = []
        for f in range(e["start_frame"], e.get("end_frame", e["start_frame"] + 1)):
            fr = lm.get(f) or {}
            if hand_key in fr and prop_key in fr:
                samples.append({"frame": f, "a": fr[hand_key][:2], "b": fr[prop_key][:2]})
        if samples:
            phases[f"hold_{pid}_{e.get('index', 0)}"] = {
                "anchors": {"a": hand_key, "b": prop_key}, "max_sep_px": 48, "samples": samples,
                "derived_from": "prop_hold_event"}
    return phases or None


def contact_points(tl: dict, contacts: dict | None = None) -> dict:
    """5.4 Contact review. contacts = {phase_id: {frames, anchors: {a,b}, max_sep_px}}."""
    if not contacts:
        return {"schema_version": ANIMQA_SCHEMA, "status": "not_evaluated",
                "reason": "no contact phases / anchor coordinates supplied", "items": []}
    items = []
    for pid, spec in contacts.items():
        a_name, b_name = (spec.get("anchors") or {}).get("a"), (spec.get("anchors") or {}).get("b")
        samples = spec.get("samples") or []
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
                      "anchors": {"a": a_name, "b": b_name}, "max_sep_px": max_sep,
                      "derived_from": spec.get("derived_from")})
    return {"schema_version": ANIMQA_SCHEMA, "status": "evaluated", "items": items}


def table_hip_sit_foot(tl: dict, landmarks: dict | None = None, frame_meta: dict | None = None) -> dict:
    """Measure table/hip/sit/foot only when data exists; else not_evaluated. No invented joints."""
    lm = _normalize_landmarks(landmarks)
    keys_wanted = ("hip", "sit", "foot", "table", "ground")
    present = sorted({n for fr in lm.values() for n in fr if any(k in n.lower() for k in keys_wanted)})
    if not present and not any((m.get("landmarks") or {}) for m in (frame_meta or {}).values()):
        return {"schema_version": ANIMQA_SCHEMA, "status": "not_evaluated",
                "reason": "no hip/sit/foot/table landmarks in supplied data", "items": []}
    items = []
    for name in present:
        pts = [(f, lm[f][name]) for f in sorted(lm) if name in lm[f]]
        items.append({"name": name, "samples": len(pts), "status": "evaluated" if pts else "not_evaluated"})
    return {"schema_version": ANIMQA_SCHEMA, "status": "evaluated" if items else "not_evaluated", "items": items}


def staging_visibility(frame_meta: dict, safe: dict, cameras=None, tl=None, plan=None,
                       frame_w: int | None = None, frame_h: int | None = None) -> dict:
    """5.5 Visibility/staging — reuses geometric_checks; crop notes use actual resolution."""
    tl = tl or {"captions": [], "lines": [], "samples_per_frame": 1, "sample_rate": 1, "total_frames": 0, "black_from_frame": 0}
    plan = plan or {}
    if not frame_meta:
        return {"schema_version": ANIMQA_SCHEMA, "geometric": [], "crops": [],
                "status": "not_evaluated",
                "reason": "missing frame_meta — refuse geometric PASS",
                "note": "intentional close-ups may crop; engine does not auto-approve staging"}
    # infer resolution from meta when not provided
    if not frame_w or not frame_h:
        for m in frame_meta.values():
            frame_w = frame_w or m.get("frame_w")
            frame_h = frame_h or m.get("frame_h")
            if frame_w and frame_h:
                break
    geo = geometric_checks(tl, plan, frame_meta, safe, cameras=cameras, frame_w=frame_w, frame_h=frame_h)
    extra = []
    for f, m in frame_meta.items():
        fw = int(m.get("frame_w") or frame_w or 0)
        fh = int(m.get("frame_h") or frame_h or 0)
        if not fw or not fh:
            continue
        for key, label in (("hands", "hand"), ("props", "prop"), ("bodies", "body")):
            for iid, box in (m.get(key) or {}).items():
                if box[0] > fw or box[2] < 0 or box[1] > fh or box[3] < 0:
                    extra.append({"frame": f, "id": f"{label}:{iid}", "issue": "fully_outside_frame"})
                elif box[0] < 0 or box[2] > fw or box[1] < 0 or box[3] > fh:
                    allow = (cameras or {}).get((m.get("camera") or {}).get("preset"), {}).get("allow_head_crop", False)
                    if not allow and key in ("hands", "props"):
                        extra.append({"frame": f, "id": f"{label}:{iid}", "issue": "partially_cropped",
                                      "edge": ("bottom" if box[3] > fh else "top" if box[1] < 0
                                               else "right" if box[2] > fw else "left"),
                                      "note": "distinguish intentional close-up from staging error"})
    return {"schema_version": ANIMQA_SCHEMA, "geometric": geo, "crops": extra[:50], "status": "evaluated",
            "frame_w": frame_w, "frame_h": frame_h,
            "note": "intentional close-ups may crop; engine does not auto-approve staging"}


def landmarks_from_frame_meta(frame_meta: dict) -> dict:
    """Extract landmark dict from persisted frame_meta.landmarks (pose/skeleton calcs at render time)."""
    out = {}
    for f, m in frame_meta.items():
        lm = m.get("landmarks") or {}
        if lm:
            out[int(f)] = {k: (v[:2] if isinstance(v, (list, tuple)) else v) for k, v in lm.items()}
    return out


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
    def _find_animqa(run: Path):
        cands = [run.parent / "annotations" / run.name / "animqa" / "animqa.json",
                 run / "review" / "animqa.json"]
        for c in cands:
            if c.is_file():
                return c
        return None
    qa, qb = _find_animqa(run_a), _find_animqa(run_b)
    findings = {"a_only": [], "b_only": [], "both": []}
    if qa and qb:
        ja, jb = load_json(qa), load_json(qb)
        sa = {x["id"] for x in (ja.get("contact", {}).get("items") or []) if x.get("status") == "fail"}
        sb = {x["id"] for x in (jb.get("contact", {}).get("items") or []) if x.get("status") == "fail"}
        findings = {"a_only": sorted(sa - sb), "b_only": sorted(sb - sa), "both": sorted(sa & sb)}
    return {"schema_version": ANIMQA_SCHEMA, "compare": base, "shot_duration": shot_dur, "finding_delta": findings,
            "side_by_side_contact_sheets": "use storypipe review / animqa --contact-sheet on each run"}


def _default_out_dir(run: Path) -> Path:
    """Versioned outputs outside the immutable run tree."""
    return run.parent / "annotations" / run.name / "animqa"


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
             "", report.get("disclaimer", "")]
    return "\n".join(lines) + "\n"


def analyze_run(run: Path, *, landmarks: dict | None = None, contacts: dict | None = None,
                safe: dict | None = None, cameras: dict | None = None,
                out_dir: Path | None = None, contact_sheet: bool = False) -> dict:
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
