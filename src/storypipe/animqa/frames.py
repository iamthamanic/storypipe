"""Run frame indexing, hashing, FPS lookup, and frame metadata loading."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..review import key_frames
from ..util import load_json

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
