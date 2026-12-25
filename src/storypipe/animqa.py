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
    except (OSError, ValueError):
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
    # project cache: <project>/runs/<ep>/<run_id> -> <project>/cache (0.7: was one level short, i.e. <project>/runs/cache)
    proj_cache = run.parent.parent.parent / "cache"
    if proj_cache.is_dir():
        roots.append(proj_cache.resolve())
    # the cache the run actually used (first trace record)
    tr = run / "trace.jsonl"
    if tr.is_file():
        try:
            first = json.loads(tr.open(encoding="utf-8").readline() or "{}")
            if first.get("cache") and Path(first["cache"]).is_dir():
                roots.append(Path(first["cache"]).resolve())
        except (ValueError, OSError):
            pass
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
    from .construction import laterality_checks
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


# ====================================================================== (0.7) frame selection, onions, flipbooks
def setup_segments(tl: dict, shot: str | None = None, frames: tuple | None = None, event: str | None = None) -> list[dict]:
    """Camera set-ups (shot start / cuts) clipped to a selection: shot id, frame range [a, b] or event '<shot>#<index>'.
    Onions, flipbooks, spacing and registration never cross a set-up boundary."""
    lo, hi = 0, int(tl.get("total_frames") or 0) - 1
    if event:
        sid, _, idx = event.partition("#")
        ev = next((e for e in tl.get("events", []) if e["shot_id"] == sid and str(e.get("index")) == idx), None)
        if ev is None:
            raise ValueError(f"event {event} not in timeline")
        lo, hi, shot = ev["start_frame"], ev["end_frame"] - 1, sid
    if frames:
        lo, hi = max(lo, int(frames[0])), min(hi, int(frames[1]))
    out = []
    for s in tl.get("shots", []):
        if shot and s["shot_id"] != shot:
            continue
        starts = [s["start_frame"]] + sorted(c["start_frame"] for c in tl.get("cuts", []) if c["shot_id"] == s["shot_id"])
        ends = starts[1:] + [s["end_frame"]]
        for i, (a, b) in enumerate(zip(starts, ends)):
            a2, b2 = max(a, lo), min(b - 1, hi, tl.get("black_from_frame", b) - 1)
            if a2 <= b2:
                out.append({"shot_id": s["shot_id"], "setup": i, "start": a2, "end": b2})
    return out


def onion_triplets(segments: list[dict], before: int = 1, after: int = 1) -> list[dict]:
    """prev / current / next frames inside one set-up (no onion over a hard cut)."""
    out = []
    for sg in segments:
        for f in range(sg["start"], sg["end"] + 1):
            prev = [f - d for d in range(1, before + 1) if f - d >= sg["start"]]
            nxt = [f + d for d in range(1, after + 1) if f + d <= sg["end"]]
            out.append({"shot_id": sg["shot_id"], "setup": sg["setup"], "curr": f, "prev": prev, "next": nxt})
    return out


def render_onion_triplets(trips: list[dict], frame_paths: dict, out_dir: Path, limit: int = 24) -> dict:
    """Onion = earlier frames tinted red, later frames green, current frame on top; plus |curr - prev| diff images.
    Missing frame files are listed, never skipped silently."""
    import numpy as np
    from PIL import Image
    out_dir.mkdir(parents=True, exist_ok=True)
    written, missing = [], []
    load = lambda f: np.asarray(Image.open(frame_paths[f]).convert("RGB"), dtype=np.float32)
    for t in trips[:limit]:
        need = [t["curr"]] + t["prev"] + t["next"]
        gone = [f for f in need if not (frame_paths.get(f) and Path(frame_paths[f]).is_file())]
        if gone:
            missing.append({"curr": t["curr"], "missing_frames": gone})
            continue
        cur = load(t["curr"])
        acc = cur * 0.5
        for k, f in enumerate(t["prev"]):
            acc += load(f) * np.array([1.0, 0.35, 0.35]) * (0.3 / (k + 1))
        for k, f in enumerate(t["next"]):
            acc += load(f) * np.array([0.35, 1.0, 0.35]) * (0.3 / (k + 1))
        dest = out_dir / f"onion3_{t['curr']:05d}.png"
        Image.fromarray(np.clip(acc / max(1e-6, 0.5 + 0.3 * sum(1 / (k + 1) for k in range(len(t['prev']))) + 0.3 * sum(1 / (k + 1) for k in range(len(t['next'])))) , 0, 255).astype("uint8")).save(dest)
        row = {"curr": t["curr"], "prev": t["prev"], "next": t["next"], "onion": str(dest)}
        if t["prev"]:
            d = np.abs(cur - load(t["prev"][0])).max(axis=2)
            ddest = out_dir / f"diff_{t['prev'][0]:05d}_{t['curr']:05d}.png"
            Image.fromarray(np.clip(d * 3, 0, 255).astype("uint8")).save(ddest)
            row.update(diff=str(ddest), changed_px=int((d > 0).sum()), mean_abs_delta=round(float(d.mean()), 4))
        written.append(row)
    return {"written": written, "missing": missing, "limit": limit, "selected": len(trips)}


def flipbook(segments: list[dict], frame_paths: dict, out_dir: Path, fps: float | None) -> list[dict]:
    """Ordered PNG sequence + looping GIF per set-up (flipping without a UI). Missing frames are listed and the loop is not
    written when any frame is missing (a gap would fake the timing)."""
    from PIL import Image
    out = []
    for sg in segments:
        d = out_dir / f"flip_{sg['shot_id']}_{sg['setup']}"
        d.mkdir(parents=True, exist_ok=True)
        fr = list(range(sg["start"], sg["end"] + 1))
        gone = [f for f in fr if not (frame_paths.get(f) and Path(frame_paths[f]).is_file())]
        row = {**sg, "dir": str(d), "frames": len(fr), "missing_frames": gone}
        if not gone:
            ims = []
            for i, f in enumerate(fr):
                im = Image.open(frame_paths[f]).convert("RGB")
                im.save(d / f"{i:05d}_f{f:05d}.png")
                ims.append(im.resize((max(1, im.width // 3), max(1, im.height // 3))))
            if fps and ims:
                ims[0].save(d / "loop.gif", save_all=True, append_images=ims[1:], duration=int(round(1000 / fps)), loop=0)
                row["loop"] = str(d / "loop.gif")
        out.append(row)
    return out


# ====================================================================== (0.7) off-peg registration and spacing
def register_pair(frame_paths: dict, frame_meta: dict, a: int, b: int, landmark: str, landmark2: str | None, out_dir: Path) -> dict:
    """Off-peg: align frame b onto frame a by its landmarks (translation; with a second landmark also rotation + scale) in
    output px, then overlay and diff. A rigid move disappears after registration; a contour / volume change remains.
    Missing landmark -> not_evaluated (no guessed peg)."""
    import numpy as np
    from PIL import Image
    la = ((frame_meta.get(str(a)) or frame_meta.get(a) or {}).get("landmarks_screen") or {})
    lb = ((frame_meta.get(str(b)) or frame_meta.get(b) or {}).get("landmarks_screen") or {})
    if landmark not in la or landmark not in lb or (landmark2 and (landmark2 not in la or landmark2 not in lb)):
        return {"pair": [a, b], "status": "not_evaluated", "reason": f"landmark {landmark}{'/' + landmark2 if landmark2 else ''} missing"}
    if not (frame_paths.get(a) and frame_paths.get(b) and Path(frame_paths[a]).is_file() and Path(frame_paths[b]).is_file()):
        return {"pair": [a, b], "status": "not_evaluated", "reason": "frame file missing"}
    A, B = Image.open(frame_paths[a]).convert("RGB"), Image.open(frame_paths[b]).convert("RGB")
    (ax, ay), (bx, by) = la[landmark][:2], lb[landmark][:2]
    rot, sc = 0.0, 1.0
    if landmark2:
        import math
        (ax2, ay2), (bx2, by2) = la[landmark2][:2], lb[landmark2][:2]
        va, vb = (ax2 - ax, ay2 - ay), (bx2 - bx, by2 - by)
        rot = math.degrees(math.atan2(va[1], va[0]) - math.atan2(vb[1], vb[0]))
        sc = (math.hypot(*va) or 1.0) / (math.hypot(*vb) or 1.0)
    # PIL affine maps output -> input: x_in = R^-1 (x_out - a) / sc + b
    import math
    r = math.radians(-rot)
    c, s = math.cos(r) / sc, math.sin(r) / sc
    coeffs = (c, -s, bx - c * ax + s * ay, s, c, by - s * ax - c * ay)
    Breg = B.transform(A.size, Image.Transform.AFFINE, coeffs, resample=Image.Resampling.BICUBIC)
    an, bn, rn = (np.asarray(x, dtype=np.int16) for x in (A, B, Breg))
    before, after = np.abs(an - bn).max(axis=2), np.abs(an - rn).max(axis=2)
    out_dir.mkdir(parents=True, exist_ok=True)
    over = np.clip(0.5 * an * np.array([1.2, 0.4, 0.4]) + 0.5 * rn * np.array([0.4, 1.0, 1.0]), 0, 255).astype("uint8")
    p1, p2 = out_dir / f"offpeg_{a:05d}_{b:05d}.png", out_dir / f"offpeg_diff_{a:05d}_{b:05d}.png"
    Image.fromarray(over).save(p1)
    Image.fromarray(np.clip(after * 3, 0, 255).astype("uint8")).save(p2)
    return {"pair": [a, b], "status": "evaluated", "landmarks": [landmark] + ([landmark2] if landmark2 else []),
            "registration": {"dx": round(ax - bx, 3), "dy": round(ay - by, 3), "rot_deg": round(rot, 4), "scale": round(sc, 5)},
            "changed_px_before": int((before > 16).sum()), "changed_px_after": int((after > 16).sum()),
            "overlay": str(p1), "residual_diff": str(p2),
            "note": "residual after registration = shape / contour change (not judged); rigid motion removed"}


def spacing_by_segment(tl: dict, frame_meta: dict, segments: list[dict], names: list[str] | None = None) -> dict:
    """Weight spacing per landmark and set-up: path length, per-frame distance, velocity, acceleration; runs of zero motion
    are holds; a screen move with an unchanged world point is camera-only. Contour quality is not claimed from landmarks."""
    rows = []
    for sg in segments:
        fr = [f for f in range(sg["start"], sg["end"] + 1) if str(f) in frame_meta or f in frame_meta]
        meta = lambda f: frame_meta.get(str(f)) or frame_meta.get(f) or {}
        nm = names or sorted({k for f in fr for k, v in (meta(f).get("landmarks") or {}).items() if isinstance(v, list)})
        for n in nm:
            pts = [(f, meta(f).get("landmarks", {}).get(n), meta(f).get("landmarks_screen", {}).get(n)) for f in fr]
            pts = [p for p in pts if p[1] is not None]
            if len(pts) < 2:
                continue
            d, holds, cam_only, run = [], [], [], 0
            for (f0, w0, s0), (f1, w1, s1) in zip(pts, pts[1:]):
                dw = ((w1[0] - w0[0]) ** 2 + (w1[1] - w0[1]) ** 2) ** 0.5
                ds = ((s1[0] - s0[0]) ** 2 + (s1[1] - s0[1]) ** 2) ** 0.5 if s0 and s1 else None
                d.append(round(dw, 3))
                if dw < 1e-6 and (ds is None or ds < 1e-6):
                    run += 1
                else:
                    if run:
                        holds.append({"until": f0, "frames": run + 1})
                    run = 0
                if dw < 1e-6 and ds and ds > 1e-6:
                    cam_only.append(f1)
            if run:
                holds.append({"until": pts[-1][0], "frames": run + 1})
            acc = [round(d[i] - d[i - 1], 3) for i in range(1, len(d))]
            rows.append({"segment": sg, "landmark": n, "path_px": round(sum(d), 3), "distance_per_frame": d,
                         "acceleration": acc, "holds": holds, "camera_only_frames": cam_only, "space": "world px"})
    return {"status": "evaluated" if rows else "not_evaluated", "items": rows,
            "reason": None if rows else "no landmarks in frame_meta for the selection"}


# ====================================================================== (0.7) grips, contacts, feet, props over faces
_SIDE_ALIASES = {
    "hand_r": {"hand_r", "right_hand", "r_hand"},
    "right_hand": {"hand_r", "right_hand", "r_hand"},
    "r_hand": {"hand_r", "right_hand", "r_hand"},
    "hand_l": {"hand_l", "left_hand", "l_hand"},
    "left_hand": {"hand_l", "left_hand", "l_hand"},
    "l_hand": {"hand_l", "left_hand", "l_hand"},
}


def _shape_matches_grip(shape: str, allowed: list) -> bool:
    """True if glyph name matches a grip rule entry (strip _front/_back; contact≈closed)."""
    allowed_set = set(allowed)
    if shape in allowed_set:
        return True
    stem = shape.rsplit("_", 1)[0] if shape.endswith(("_front", "_back")) else shape
    if stem in allowed_set:
        return True
    bits = stem.split("_")
    if len(bits) >= 3 and bits[0] == "grip":
        phase = {"contact": "closed", "approach": "open", "preshape": "open"}.get(bits[2], bits[2])
        return f"grip_{bits[1]}_{phase}" in allowed_set
    return False


def _side_matches_grip(anchor: str | None, sides: list) -> bool:
    if not anchor:
        return False
    if anchor in sides:
        return True
    aliases = _SIDE_ALIASES.get(anchor, {anchor})
    return bool(aliases & set(sides))


def grip_checks(frame_meta: dict) -> dict:
    """Per held frame: the hand shape shown, the hand side and the prop rotation against the grip's rules
    (type, hand_shapes, sides, rot_range). Tweening frames are approach frames, not grips. No grip rules -> not_evaluated.
    (0.8.1 / SPX-05/06) also measures hand↔prop grip distance in world px on every held frame (parent-transfer residual)."""
    phases = {}
    for f in sorted(frame_meta, key=lambda k: int(k)):
        m = frame_meta[f]
        lm = m.get("landmarks") or {}
        for pid, ps in (m.get("prop_states") or {}).items():
            if ps.get("mode") != "held" or ps.get("tween"):
                continue
            key = f"{pid}@{ps.get('actor')}:{ps.get('anchor')}:{ps.get('grip') or '-'}"
            ph = phases.setdefault(key, {"prop": pid, "actor": ps.get("actor"), "anchor": ps.get("anchor"), "grip": ps.get("grip"),
                                         "frames": [], "violations": [], "rules": ps.get("grip_rules"),
                                         "lock_distances": [], "max_lock_px": 0.0})
            ph["frames"].append(int(f))
            hand = lm.get(f"{ps.get('actor')}:{ps.get('anchor')}")
            prop = lm.get(f"prop:{pid}") or (ps.get("grip_world") and list(ps["grip_world"][:2]))
            if hand is None or prop is None:
                # Missing / untransformed grip anchor must not produce a Grip-Lock PASS.
                ph["violations"].append({"frame": int(f), "issues": ["grip anchor or prop grip landmark missing (no lock PASS)"]})
                ph.setdefault("unmeasured_frames", []).append(int(f))
            elif hand and prop:
                dist = ((hand[0] - prop[0]) ** 2 + (hand[1] - prop[1]) ** 2) ** 0.5
                ph["lock_distances"].append({"frame": int(f), "distance_px": round(dist, 3)})
                ph["max_lock_px"] = max(ph["max_lock_px"], dist)
            rules = ps.get("grip_rules")
            if not rules:
                continue
            shape = (m.get("hand_shapes") or {}).get(f"{ps.get('actor')}:{ps.get('anchor')}")
            bad = []
            if rules.get("hand_shapes"):
                # Required grips (0.7): unknown/missing shape fails; aliases via _shape_matches_grip (0.8.1).
                if shape is None:
                    bad.append("hand shape unknown in this frame")
                elif not _shape_matches_grip(shape, rules["hand_shapes"]):
                    bad.append(f"hand shape {shape} not in {rules['hand_shapes']}")
            if rules.get("sides") and not _side_matches_grip(ps.get("anchor"), rules["sides"]):
                bad.append(f"held by {ps.get('anchor')}, grip allows {rules['sides']}")
            rr = rules.get("rot_range")
            if rr and not (float(rr[0]) <= float(ps.get("rot_deg", 0)) <= float(rr[1])):
                bad.append(f"prop rotation {ps.get('rot_deg')} outside {rr}")
            if bad:
                ph["violations"].append({"frame": int(f), "issues": bad})
    items = []
    for key, ph in phases.items():
        lock_tol = float((ph.get("rules") or {}).get("lock_tolerance_px", 1.0))
        lock_fail = ph["max_lock_px"] > lock_tol and ph["lock_distances"]
        if lock_fail:
            ph["violations"].append({"frame": "hold", "issues": [f"grip lock max {ph['max_lock_px']:.3f}px > {lock_tol}px (SPX-05)"]})
        st = "not_evaluated" if not ph["rules"] and not ph["lock_distances"] else "fail" if ph["violations"] else "pass"
        items.append({"id": key, **{k: v for k, v in ph.items() if k not in ("frames", "lock_distances")},
                      "frames": [ph["frames"][0], ph["frames"][-1]],
                      "held_frames": len(ph["frames"]), "lock_samples": len(ph["lock_distances"]),
                      "status": st,
                      **({"reason": "prop grip has no rules (hand_shapes / sides / rot_range)"} if st == "not_evaluated" else {}),
                      "note": "a locked anchor alone is not evidence of a believable grip drawing (human review)"})
    return {"status": "evaluated" if any(i["status"] != "not_evaluated" for i in items) else "not_evaluated", "items": items}


def contact_checks(tl: dict, frame_meta: dict) -> dict:
    """Declared contact phases (channel contact): per frame the distance between the actor landmark and the target
    (prop grip, background contact point, ground line, other landmark) in world px against tolerance_px."""
    items = []
    for e in tl.get("events", []):
        if e.get("channel") != "contact":
            continue
        tol = float(e.get("tolerance_px", 12))
        bad, measured, unmeasured = [], 0, []
        for f in range(e["start_frame"], e["end_frame"]):
            lm = ((frame_meta.get(str(f)) or frame_meta.get(f) or {}).get("landmarks") or {})
            a = lm.get(e.get("contact_anchor"))
            tgt = e.get("contact_target", "")
            if tgt.endswith(":seat"):
                # Prefer per-frame seat_world from prop transform; fall back to landmark or static target_xy.
                pid = tgt.split(":")[1] if tgt.startswith("prop:") else None
                ps = ((frame_meta.get(str(f)) or frame_meta.get(f) or {}).get("prop_states") or {}).get(pid or "")
                b = (ps or {}).get("seat_world") or lm.get(tgt) or lm.get(f"prop:{pid}:seat")
                if b is None and e.get("seat_local") and ps and ps.get("grip_world") is not None:
                    from .compose import prop_local_to_world
                    gl = ps.get("grip_local") or [0.0, 0.0]
                    gw = ps["grip_world"]
                    b = list(prop_local_to_world(e["seat_local"][0], e["seat_local"][1],
                                                 gw[0], gw[1], float(ps.get("scale", 1.0)),
                                                 float(ps.get("rot_deg", 0.0)), gl))
                if b is None:
                    b = e.get("target_xy")  # last resort (prop-local only — may fail under moved props)
            elif e.get("target_xy") and not (e.get("seat_local") and tgt.endswith(":seat")):
                b = e["target_xy"]
            elif tgt.endswith(":ground_line"):
                g = lm.get(tgt.replace(":ground_line", ":ground"))
                b = [a[0], g[1]] if (a and g) else None
            else:
                b = lm.get(tgt)
            if not a or not b:
                unmeasured.append(f)
                continue
            measured += 1
            dist = ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
            if dist > tol:
                bad.append({"frame": f, "distance_px": round(dist, 2)})
        st = "not_evaluated" if not measured else "fail" if bad else ("partial" if unmeasured else "pass")
        items.append({"id": f"{e['shot_id']}#{e.get('index')}", "kind": e.get("kind"), "anchor": e.get("contact_anchor"),
                      "target": e.get("contact_target"), "frames": [e["start_frame"], e["end_frame"] - 1], "tolerance_px": tol,
                      "measured_frames": measured, "unmeasured_frames": unmeasured[:20], "violations": bad[:20], "status": st})
    return {"status": "evaluated" if items else "not_evaluated", "items": items,
            "reason": None if items else "no contact events in the timeline"}


def foot_slide(frame_meta: dict, segments: list[dict], tolerance_px: float = 1.0) -> dict:
    """While one walk drawing plants a foot (frame_meta.planted), that foot's world point must stay put: drift per
    plant phase in world px. No plant data -> not_evaluated."""
    items = []
    for sg in segments:
        phase = {}
        for f in range(sg["start"], sg["end"] + 1):
            m = frame_meta.get(str(f)) or frame_meta.get(f) or {}
            for iid, foot in (m.get("planted") or {}).items():
                p = (m.get("landmarks") or {}).get(f"{iid}:{foot}")
                cur = phase.get(iid)
                if cur and cur["foot"] == foot and cur["last"] == f - 1 and p:
                    cur["pts"].append(p)
                    cur["last"] = f
                else:
                    if cur:
                        items.append(cur)
                    phase[iid] = {"actor": iid, "foot": foot, "first": f, "last": f, "pts": [p] if p else [], "segment": sg}
        items += list(phase.values())
    out = []
    for it in items:
        pts = it.pop("pts")
        if len(pts) < 2:
            continue
        drift = max(((x - pts[0][0]) ** 2 + (y - pts[0][1]) ** 2) ** 0.5 for x, y in pts)
        out.append({**it, "drift_px": round(drift, 3), "status": "fail" if drift > tolerance_px else "pass"})
    return {"status": "evaluated" if out else "not_evaluated", "tolerance_px": tolerance_px, "items": out,
            "reason": None if out else "no planted-foot data (rig cycles.walk.feet / plant)"}


def prop_over_face(frame_meta: dict, min_cover: float = 0.25) -> dict:
    """A prop box covering a large part of a head box (screen px) is reported, except when the prop is held by that
    actor in an insert (camera mode prop). Evidence for review; intentional occlusion is decided by a human."""
    hits = []
    for f, m in frame_meta.items():
        heads, insert = m.get("heads") or {}, ((m.get("camera") or {}).get("mode") == "prop")
        for pid, pb in (m.get("props") or {}).items():
            ps = (m.get("prop_states") or {}).get(pid) or {}
            for iid, hb in heads.items():
                ix = max(0.0, min(pb[2], hb[2]) - max(pb[0], hb[0]))
                iy = max(0.0, min(pb[3], hb[3]) - max(pb[1], hb[1]))
                cover = ix * iy / max(1e-6, (hb[2] - hb[0]) * (hb[3] - hb[1]))
                if cover >= min_cover and not (insert and ps.get("actor") == iid):
                    hits.append({"frame": int(f), "prop": pid, "actor": iid, "head_cover": round(cover, 3)})
    hits.sort(key=lambda h: h["frame"])
    return {"status": "evaluated" if frame_meta else "not_evaluated", "min_cover": min_cover, "items": hits[:50], "count": len(hits)}


# ====================================================================== (0.7) synchronised before / after comparison
def _line_map(la: dict, lb: dict):
    """sample offset in line A -> sample offset in line B, piecewise linear through the measured word boundaries of the same
    line (same tokens) in both runs; only start/end when the word lists differ (recorded)."""
    wa, wb = la.get("words") or [], lb.get("words") or []
    same = [w["text"] for w in wa] == [w["text"] for w in wb]
    pa = [la["start_sample"]] + ([x for w in wa for x in (w["start_sample"], w["end_sample"])] if same else []) + [la["end_sample"]]
    pb = [lb["start_sample"]] + ([x for w in wb for x in (w["start_sample"], w["end_sample"])] if same else []) + [lb["end_sample"]]

    def f(s):
        for i in range(len(pa) - 1):
            if pa[i] <= s <= pa[i + 1]:
                span = pa[i + 1] - pa[i]
                return pb[i] + (pb[i + 1] - pb[i]) * ((s - pa[i]) / span if span else 0.0)
        return pb[-1] + (s - pa[-1])  # after the last word (pause / hold): same rate
    return f, ("word_anchors" if same else "line_start_end_only (word lists differ)")


def side_by_side(run_a: Path, run_b: Path, out_dir: Path, per_shot: int = 6) -> dict:
    """Paired frames of two runs per shot, aligned on the shared time base through word anchors (not by frame index and never
    stretched): for each sampled frame of run A the frame of run B at the same word-relative time. Writes A | B | diff rows as
    one PNG sheet per shot + JSON (mapping, unequal lengths, unpaired frames). Both runs stay untouched."""
    import numpy as np
    from PIL import Image, ImageDraw
    run_a, run_b = Path(run_a), Path(run_b)
    ta, tb = load_json(run_a / "timeline.json"), load_json(run_b / "timeline.json")
    pa, pb = _frame_index(run_a), _frame_index(run_b)
    out_dir.mkdir(parents=True, exist_ok=True)
    shots = []
    for sa in ta["shots"]:
        sb = next((s for s in tb["shots"] if s["shot_id"] == sa["shot_id"]), None)
        row = {"shot_id": sa["shot_id"], "frames_a": sa["end_frame"] - sa["start_frame"],
               "frames_b": (sb["end_frame"] - sb["start_frame"]) if sb else None}
        if sb is None:
            shots.append({**row, "status": "unpaired", "reason": "shot missing in run B"})
            continue
        la = next(l for l in ta["lines"] if l["line_id"] == sa["line_id"])
        lb = next((l for l in tb["lines"] if l["line_id"] == sb["line_id"]), None)
        fmap, basis = _line_map(la, lb) if lb else (None, "none")
        n = row["frames_a"]
        picks = sorted({sa["start_frame"] + round(i * (n - 1) / max(1, per_shot - 1)) for i in range(per_shot)})
        pairs, tiles = [], []
        for fa in picks:
            ca = fa * ta["samples_per_frame"] + ta["samples_per_frame"] // 2
            fb = int(fmap(ca) // tb["samples_per_frame"]) if fmap else None
            ok = fb is not None and sb["start_frame"] <= fb < sb["end_frame"]
            pr = {"frame_a": fa, "frame_b": fb if ok else None, "basis": basis}
            if not ok:
                pr["status"] = "unpaired (outside run B shot)"
            elif not (pa.get(fa) and pb.get(fb) and Path(pa[fa]).is_file() and Path(pb[fb]).is_file()):
                pr["status"] = "missing frame file"
            else:
                A, B = Image.open(pa[fa]).convert("RGB"), Image.open(pb[fb]).convert("RGB")
                Bs = B if B.size == A.size else B.resize(A.size)
                d = np.abs(np.asarray(A, dtype=np.int16) - np.asarray(Bs, dtype=np.int16)).max(axis=2)
                pr.update(status="paired", changed_px=int((d > 0).sum()), resized_b=B.size != A.size)
                tiles.append((fa, fb, A, Bs, Image.fromarray(np.clip(d * 3, 0, 255).astype("uint8")).convert("RGB")))
            pairs.append(pr)
        if tiles:
            w = 200
            h = int(tiles[0][2].height * w / tiles[0][2].width)
            sheet = Image.new("RGB", (3 * w + 8, len(tiles) * (h + 18)), "white")
            dr = ImageDraw.Draw(sheet)
            for i, (fa, fb, A, Bs, D) in enumerate(tiles):
                y = i * (h + 18)
                dr.text((2, y + 2), f"A f{fa} | B f{fb} | diff", fill="black")
                for k, im in enumerate((A, Bs, D)):
                    sheet.paste(im.resize((w, h)), (k * (w + 4), y + 16))
            dest = out_dir / f"sbs_{sa['shot_id']}.png"
            sheet.save(dest)
            row["sheet"] = str(dest)
        row.update(status="compared", basis=basis, pairs=pairs,
                   length_note=None if row["frames_a"] == row["frames_b"] else
                   f"unequal lengths ({row['frames_a']} vs {row['frames_b']} frames): paired by word-relative time, not stretched")
        shots.append(row)
    rep = {"schema_version": ANIMQA_SCHEMA, "run_a": str(run_a), "run_b": str(run_b), "shots": shots,
           "time_base": {"a": [ta["sample_rate"], ta["fps"]], "b": [tb["sample_rate"], tb["fps"]]},
           "only_in_b": [s["shot_id"] for s in tb["shots"] if s["shot_id"] not in {x["shot_id"] for x in ta["shots"]}]}
    save_json(out_dir / "side_by_side.json", rep)
    return rep
