"""Phase 2 verification/hashing (parallel PNG/WAV + stat cache) and Phase 3 index assembly."""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import raster as _raster
from .. import svgsafe as _svgsafe
from .. import util as _util
from ..errors import StoryPipeError
from ..util import sha_json, utc_now
from .checks import _check_wav


def _pkg():
    from storypipe import library as _m
    return _m


def build_library_index(lib, specs: list[tuple], raw_rasters: list[tuple[int, object, str]]) -> dict:
    m, entries = lib.manifest, {}
    _l = _pkg()
    sha_file = _l.sha_file
    read_svg = _l.read_svg
    inspect_svg_file = _l.inspect_svg_file
    use_fast_path = (sha_file is _util.sha_file) and (read_svg is _svgsafe.read_svg)

    # Phase 2: validate & hash unique files (parallel fast path or monkeypatch-compatible sequential path)
    raster_by_idx = {idx: (spec, rkind) for idx, spec, rkind in raw_rasters}
    png_cache: dict[tuple[str, bool, Path], dict] = {}
    sha_by_path: dict[Path, str] = {}
    sha_by_rel: dict[str, str] = {}
    svg_ids_by_path: dict[Path, frozenset[str]] = {}
    png_ok: set[tuple[Path, bool]] = set()

    if not use_fast_path:
        checked_wav: set[Path] = set()
        checked_svg: set[Path] = set()
        for idx, (aid, rel, kind, description, meta) in enumerate(specs):
            p = lib.file(rel)
            if idx in raster_by_idx:
                spec, rkind = raster_by_idx[idx]
                rm_ = _raster.index_meta(lib.root, spec, rkind, path_resolver=lib.file)
                meta.pop("_raster_pending", None)
                meta["raster"] = rm_
                meta.setdefault("viewBox", [0, 0, rm_["frames"][0]["w"], rm_["frames"][0]["h"]])
                continue
            if kind == "sfx":
                if p not in checked_wav:
                    _check_wav(p)
                    checked_wav.add(p)
            else:
                if p not in checked_svg:
                    read_svg(p)
                    checked_svg.add(p)
            h = sha_by_path.get(p)
            if h is None:
                h = sha_file(p)
                sha_by_path[p] = h
            sha_by_rel[rel] = h
    else:
        cp, stat_files = lib._load_stat_cache()
        stat_dirty = False
        svg_jobs: list[tuple[str, Path]] = []
        wav_jobs: list[tuple[str, Path]] = []
        png_jobs: list[tuple[str, bool, Path]] = []
        seen_svg: set[Path] = set()
        seen_wav: set[Path] = set()
        seen_png: set[tuple[str, bool, Path]] = set()
        rel_to_path: dict[str, Path] = {}
        need_ids_rels: set[str] = set()

        for idx, (aid, rel, kind, description, meta) in enumerate(specs):
            if kind in ("body", "mouth"):
                need_ids_rels.add(rel)
            if idx in raster_by_idx:
                spec, rkind = raster_by_idx[idx]
                need_alpha = rkind != "background_back"
                rdict = {"raster": spec} if isinstance(spec, str) else spec
                files = rdict["raster"] if isinstance(rdict["raster"], list) else [rdict["raster"]]
                for f in files:
                    p = lib.file(f)
                    key = (f, need_alpha, p)
                    if key not in seen_png:
                        seen_png.add(key)
                        png_jobs.append(key)
                continue
            p = rel_to_path.get(rel)
            if p is None:
                p = lib.file(rel)
                rel_to_path[rel] = p
            if kind == "sfx":
                if p not in seen_wav:
                    seen_wav.add(p)
                    wav_jobs.append((rel, p))
            else:
                if p not in seen_svg:
                    seen_svg.add(p)
                    svg_jobs.append((rel, p))

        svg_misses: list[tuple[str, Path, int, int]] = []
        wav_misses: list[tuple[str, Path, int, int]] = []
        png_misses: list[tuple[str, bool, Path, int, int]] = []

        for rel, p in svg_jobs:
            try:
                st = os.stat(p)
            except OSError:
                raise StoryPipeError("ASSET_MISSING", f"SVG file missing: {p}") from None
            c = stat_files.get(rel)
            need_ids = rel in need_ids_rels
            if (c and c.get("kind") == "svg" and c.get("mtime_ns") == st.st_mtime_ns and c.get("size") == st.st_size
                    and (not need_ids or "ids" in c)):
                sha_by_path[p] = c["sha256"]
                if "ids" in c:
                    svg_ids_by_path[p] = frozenset(c["ids"])
            else:
                svg_misses.append((rel, p, st.st_mtime_ns, st.st_size))

        for rel, p in wav_jobs:
            try:
                st = os.stat(p)
            except OSError:
                raise StoryPipeError("ASSET_MISSING", f"sfx file missing: {p}") from None
            c = stat_files.get(rel)
            if c and c.get("kind") == "wav" and c.get("mtime_ns") == st.st_mtime_ns and c.get("size") == st.st_size:
                sha_by_path[p] = c["sha256"]
            else:
                wav_misses.append((rel, p, st.st_mtime_ns, st.st_size))

        for f, need_alpha, p in png_jobs:
            try:
                st = os.stat(p)
            except OSError:
                raise StoryPipeError("ASSET_MISSING", f"raster missing: {f}") from None
            ck = f"png:{int(need_alpha)}:{f}"
            c = stat_files.get(ck)
            if c and c.get("kind") == "png" and c.get("mtime_ns") == st.st_mtime_ns and c.get("size") == st.st_size:
                png_cache[(f, need_alpha, p)] = c["meta"]
                png_ok.add((p, need_alpha))
            else:
                png_misses.append((f, need_alpha, p, st.st_mtime_ns, st.st_size))

        total_misses = len(svg_misses) + len(wav_misses) + len(png_misses)
        if total_misses:
            stat_dirty = True
            workers = min(8, os.cpu_count() or 4)

            def _do_wav(item):
                rel_, p_, mtime_ns_, size_ = item
                _check_wav(p_)
                return rel_, p_, mtime_ns_, size_, sha_file(p_)

            def _do_png_chunk(chunk):
                out = []
                for f_, na_, p_, mtime_ns_, size_ in chunk:
                    info_ = _raster.inspect_png(
                        lib.root, f_, na_, root_resolved=lib.root, resolved_path=p_, size=size_,
                    )
                    out.append((f_, na_, p_, mtime_ns_, size_, info_))
                return out

            def _chunks(items, n_chunks):
                if not items:
                    return []
                step = max(1, (len(items) + n_chunks - 1) // n_chunks)
                return [items[i:i + step] for i in range(0, len(items), step)]

            # Run GIL-free PNG decoding + WAV checks in threads while SVGs validate sequentially (avoids GIL contention)
            if wav_misses or png_misses:
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    fut_wav = [ex.submit(_do_wav, it) for it in wav_misses]
                    fut_png = [ex.submit(_do_png_chunk, ch) for ch in _chunks(png_misses, workers * 2)]
                    for rel_, p_, mtime_ns_, size_ in svg_misses:
                        h_, ids_ = inspect_svg_file(p_, mtime_ns=mtime_ns_, size=size_)
                        sha_by_path[p_] = h_
                        svg_ids_by_path[p_] = ids_
                        rec = {"kind": "svg", "mtime_ns": mtime_ns_, "size": size_, "sha256": h_}
                        if rel_ in need_ids_rels:
                            rec["ids"] = list(ids_)
                        stat_files[rel_] = rec
                    for fut in fut_wav:
                        rel_, p_, mtime_ns_, size_, h_ = fut.result()
                        sha_by_path[p_] = h_
                        stat_files[rel_] = {"kind": "wav", "mtime_ns": mtime_ns_, "size": size_, "sha256": h_}
                    for fut in fut_png:
                        for f_, na_, p_, mtime_ns_, size_, info_ in fut.result():
                            png_cache[(f_, na_, p_)] = info_
                            png_ok.add((p_, na_))
                            stat_files[f"png:{int(na_)}:{f_}"] = {"kind": "png", "mtime_ns": mtime_ns_, "size": size_, "meta": info_}
            else:
                for rel_, p_, mtime_ns_, size_ in svg_misses:
                    h_, ids_ = inspect_svg_file(p_, mtime_ns=mtime_ns_, size=size_)
                    sha_by_path[p_] = h_
                    svg_ids_by_path[p_] = ids_
                    rec = {"kind": "svg", "mtime_ns": mtime_ns_, "size": size_, "sha256": h_}
                    if rel_ in need_ids_rels:
                        rec["ids"] = list(ids_)
                    stat_files[rel_] = rec

        if stat_dirty:
            lib._save_stat_cache(cp, stat_files)

        for rel, p in rel_to_path.items():
            sha_by_rel[rel] = sha_by_path[p]

        for idx, (spec, rkind) in raster_by_idx.items():
            meta = specs[idx][4]
            meta.pop("_raster_pending", None)
            rm_ = _raster.index_meta(lib.root, spec, rkind, path_resolver=lib.file, stat_cache=png_cache)
            meta["raster"] = rm_
            meta.setdefault("viewBox", [0, 0, rm_["frames"][0]["w"], rm_["frames"][0]["h"]])

    lib._last_svg_ids = svg_ids_by_path
    lib._last_png_ok = png_ok

    # Phase 3: assemble immutable entries dict identically
    default_source = m.get("default_source", "unspecified")
    for aid, rel, kind, description, meta in specs:
        if "raster" in meta:
            h = sha_json([f["sha256"] for f in meta["raster"]["frames"]])
        else:
            h = sha_by_rel[rel]
        status = meta.pop("status", "draft")
        entries[aid] = {"id": aid, "kind": kind, "description": description, "path": rel, "sha256": h,
                        "version": f"{meta.pop('revision', 'r1')}+{h[:12]}", "status": status,
                        "approval": meta.pop("approval", None), "source": meta.pop("source", default_source),
                        **meta}

    from ..splitscreen.source import index_entry as _source_index
    for mid, spec in (m.get("source_media") or {}).items():  # (0.9) hashed local episode picture+sound
        ent = _source_index(lib, mid, spec)
        entries[ent["id"]] = ent
    return {"schema_version": "1.0", "library_id": m.get("library_id"), "built_utc": utc_now(),
            "manifest_sha256": sha_file(lib.manifest_path), "entries": dict(sorted(entries.items()))}
