"""Asset library: manifest -> immutable content-versioned index; search, show, preview, usage, validation, staging."""
from __future__ import annotations

import json
import os
import shutil
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import svgsafe as _svgsafe
from . import util as _util
from .errors import StoryPipeError
from .svgsafe import append_parts, inspect_svg_file, read_svg, sanitize_text, svg_ids, tag
from .util import atomic_write, inside, load_json, require_major, save_json, sha_bytes, sha_file, sha_json, utc_now

SUPPORTED_LIBRARY_MAJORS = {1}
ANGLES = ("front", "three_quarter_left", "three_quarter_right", "profile_left", "profile_right", "back")
VISEMES = "XABCDEFGH"


class Library:
    def __init__(self, root: Path, project=None):
        self.root = Path(root).resolve()
        self.project = project
        self.manifest_path = self.root / "manifest.json"
        self.index_path = self.root / "library_index.json"
        snap = getattr(project, "snapshot", None)
        if snap is not None and project is not None and self.root.is_relative_to(project.root):
            sd = snap / "files" / self.root.relative_to(project.root)
            if (sd / "manifest.json").is_file():
                self.manifest_path = sd / "manifest.json"
                if (sd / "library_index.json").is_file():
                    self.index_path = sd / "library_index.json"
        self.manifest = load_json(self.manifest_path)
        require_major(self.manifest, SUPPORTED_LIBRARY_MAJORS, "library manifest")
        self._index = None
        self._verified_sequences: dict[str, str] = {}
        self._resolved_files: dict[str, Path] = {}
        self._resolved_dirs: dict[str, Path] = {"": self.root}
        self._last_svg_ids: dict[Path, frozenset[str]] = {}
        self._last_png_ok: set[tuple[Path, bool]] = set()

    # ------------------------------------------------------------------ index
    def file(self, rel: str) -> Path:
        cached = self._resolved_files.get(rel)
        if cached is not None:
            return cached
        rel_str = str(rel)
        if not rel_str or "\\" in rel_str or rel_str.startswith("/"):
            resolved = inside(self.root, rel, "asset path", root_resolved=self.root)
            self._resolved_files[rel] = resolved
            return resolved
        parts = rel_str.split("/")
        if ".." in parts:
            raise StoryPipeError("UNSAFE_PATH", f"asset path must be relative without '..': {rel}")
        parent_rel, _, name = rel_str.rpartition("/")
        parent_dir = self._resolved_dirs.get(parent_rel)
        if parent_dir is None:
            parent_dir = inside(self.root, parent_rel, "asset path", root_resolved=self.root)
            self._resolved_dirs[parent_rel] = parent_dir
        candidate = parent_dir / name if name not in ("", ".") else parent_dir
        if name not in ("", ".") and not os.path.islink(candidate):
            self._resolved_files[rel] = candidate
            return candidate
        resolved = inside(self.root, rel, "asset path", root_resolved=self.root)
        self._resolved_files[rel] = resolved
        return resolved

    def _stat_cache_path(self) -> Path | None:
        if self.project is None:
            return None
        try:
            cache_dir = self.project.path("cache")
        except (StoryPipeError, KeyError, AttributeError):
            return None
        if cache_dir.is_relative_to(self.root):
            return None
        return cache_dir / "library_stat_v1.json"

    def _load_stat_cache(self) -> tuple[Path | None, dict]:
        cp = self._stat_cache_path()
        if cp is None or not cp.is_file():
            return cp, {}
        try:
            doc = json.loads(cp.read_text(encoding="utf-8"))
            if doc.get("schema_version") == "1" and isinstance(doc.get("files"), dict):
                return cp, doc["files"]
        except (OSError, ValueError, TypeError):
            pass
        return cp, {}

    def _save_stat_cache(self, cp: Path | None, files: dict) -> None:
        if cp is None:
            return
        try:
            atomic_write(cp, json.dumps({"schema_version": "1", "files": files}, separators=(",", ":")))
        except OSError:
            pass

    def models3d(self, collection="models3d"):
        """Read a verified draft collection separately from the approved raster/SVG index."""
        from .models3d import catalog
        return catalog(self.file(collection))

    def build_index(self) -> dict:
        m, entries = self.manifest, {}
        use_fast_path = (sha_file is _util.sha_file) and (read_svg is _svgsafe.read_svg)
        specs: list[tuple] = []
        raw_rasters: list[tuple[int, object, str]] = []

        def add(aid, rel, kind, description, **meta):
            idx = len(specs)
            if "raster" not in meta and str(rel).lower().endswith(".png") and kind != "sfx":
                raw_rasters.append((idx, rel, "background_back" if kind == "background" else "prop"))
            specs.append((aid, rel, kind, description, meta))

        def add_raster(aid, rel, kind, description, spec, rkind, **meta):
            idx = len(specs)
            raw_rasters.append((idx, spec, rkind))
            meta["_raster_pending"] = True
            specs.append((aid, rel, kind, description, meta))

        for rig, r in m.get("rigs", {}).items():
            for angle, a in r["angles"].items():
                pre = f"character/{rig}/{angle}"
                common = {"rig": rig, "species": r.get("species"), "anatomical_fangs": r.get("fang_count"), "angle": angle,
                          "viewBox": r.get("canvas", [0, 0, 300, 460]), "ground_anchor": r.get("ground"),
                          "status": r.get("status", "draft"), "source": r.get("source", m.get("default_source", "unspecified"))}
                add(pre + "/base", a["base"], "body", f"{rig} neutral body {angle}", layer=10, **common)
                for k, rel in a.get("eyes", {}).items():
                    add(f"{pre}/eyes/{k}", rel, "expression", f"{rig} eyes '{k}' at {angle}", layer=20, emotion=k,
                        compatible_base=pre + "/base", **common)
                for k, rel in a.get("mouths", {}).items():
                    add(f"{pre}/mouth/{k}", rel, "mouth", f"{rig} viseme {k} at {angle}", layer=30, viseme=k,
                        compatible_base=pre + "/base", **common)
                for mset, vs in (a.get("mouth_sets") or {}).items():  # (0.4.5) emotional mouth sets
                    for k, rel in vs.items():
                        add(f"{pre}/mouthset/{mset}/{k}", rel, "mouth", f"{rig} viseme {k} ({mset} mouth set) at {angle}",
                            layer=30, viseme=k, mouth_set=mset, compatible_base=pre + "/base", **common)
                for layer in a.get("layers") or []:  # (0.9) painted PNG layer stack
                    if layer.get("name") and layer.get("art"):
                        add(f"{pre}/layer/{layer['name']}", layer["art"], "part", f"{rig} layer {layer['name']} at {angle}",
                            layer=12, rig=rig, angle=angle, viewBox=r.get("canvas", [0, 0, 300, 460]),
                            status=r.get("status", "draft"), source=r.get("source", m.get("default_source", "unspecified")))
            for k, att in (r.get("attachments") or {}).items():  # (0.3) anchored attachment art (origin = hang point)
                if att.get("art"):
                    add(f"character/{rig}/attachment/{k}", att["art"], "attachment", f"{rig} attachment '{k}'", layer=12, rig=rig,
                        viewBox=[-30, -30, 60, 60], status=att.get("status", r.get("status", "draft")),
                        source=att.get("source", r.get("source", m.get("default_source", "unspecified"))))
            for oname, o in (r.get("outfits") or {}).items():  # (0.4) wardrobe layers on the base rig
                for angle, vs in (o.get("views") or {}).items():
                    arts = dict(vs.get("swap") or {})
                    arts.update({l["name"]: l["art"] for l in vs.get("add") or []})
                    for nm, rel in sorted(arts.items()):
                        add(f"character/{rig}/outfit/{oname}/{angle}/{nm}", rel, "outfit", f"{rig} outfit '{oname}' layer {nm} at {angle}",
                            layer=11, rig=rig, angle=angle, outfit=oname, viewBox=r.get("canvas", [0, 0, 300, 460]),
                            status=o.get("status", r.get("status", "draft")), source=o.get("source", r.get("source", m.get("default_source", "unspecified"))))
                    # (0.8.1 / SPX-21) pose/sit/bend variants scoped to the selected outfit
                    for part, table in (vs.get("variants") or {}).items():
                        if not isinstance(table, dict):
                            continue
                        for variant, rel in table.items():
                            if not rel:
                                continue
                            add(f"character/{rig}/outfit/{oname}/{angle}/variant/{part}/{variant}", rel, "outfit_variant",
                                f"{rig} outfit '{oname}' {part}/{variant} at {angle}",
                                layer=11, rig=rig, angle=angle, outfit=oname, part=part, variant=variant,
                                viewBox=r.get("canvas", [0, 0, 300, 460]),
                                status=o.get("status", r.get("status", "draft")),
                                source=o.get("source", r.get("source", m.get("default_source", "unspecified"))))
            for view, table in (r.get("painted_parts") or {}).items():  # (0.9) painted PNG parts with pivot/parent
                if not isinstance(table, dict):
                    continue
                for part, spec in table.items():
                    if isinstance(spec, dict) and spec.get("art"):
                        add(f"character/{rig}/{view}/painted/{part}", spec["art"], "part",
                            f"{rig} painted part {part} at {view}", layer=10, rig=rig, angle=view,
                            viewBox=r.get("canvas", [0, 0, 300, 460]), status=r.get("status", "draft"),
                            source=r.get("source", m.get("default_source", "unspecified")))
            for part, variants in (r.get("parts") or {}).items():  # (0.4) drawing variants of a part (pose/cycle swaps)
                for variant, by_angle in variants.items():
                    for angle, rel in (by_angle.items() if isinstance(by_angle, dict) else [("*", by_angle)]):
                        aid = f"character/{rig}/part/{part}/{variant}" if angle == "*" else f"character/{rig}/{angle}/part/{part}/{variant}"
                        add(aid, rel, "part", f"{rig} part {part} variant {variant}" + ("" if angle == "*" else f" at {angle}"), layer=10,
                            rig=rig, viewBox=r.get("canvas", [0, 0, 300, 460]), status=r.get("status", "draft"),
                            source=r.get("source", m.get("default_source", "unspecified")))
            for k, rel in (r.get("hands") or {}).items():  # (0.3) hand glyphs in hand-local coordinates
                add(f"character/{rig}/hand/{k}", rel, "hand", f"{rig} hand shape '{k}'", layer=15, rig=rig, hand_shape=k,
                    viewBox=[-30, -30, 60, 60], status=r.get("status", "draft"), source=r.get("source", m.get("default_source", "unspecified")))
        from . import raster as _raster
        for pid, pr in m.get("props", {}).items():
            for view, v in pr["views"].items():
                if v.get("raster"):  # (0.8) typed raster prop: RGBA PNG or PNG sequence; viewBox = image px
                    f0_rel = v["raster"][0] if isinstance(v["raster"], list) else v["raster"]
                    extra = {**({"grips": v["grips"]} if v.get("grips") else {}),
                             **({"seat_surface": v["seat_surface"]} if v.get("seat_surface") else {}),
                             **({"hand_3d": v["hand_3d"]} if v.get("hand_3d") else {})}
                    add_raster(f"prop/{pid}/{view}", f0_rel, "prop", pr.get("description", pid), v, "prop",
                               angle=view, pivot=v.get("anchor"), status=pr.get("status", "draft"),
                               source=pr.get("source", m.get("default_source", "unspecified")), **extra)
                    continue
                extra = {**({"grips": v["grips"]} if v.get("grips") else {}),
                         **({"seat_surface": v["seat_surface"]} if v.get("seat_surface") else {})}
                add(f"prop/{pid}/{view}", v["path"], "prop", pr.get("description", pid), angle=view, viewBox=v["viewBox"],
                    pivot=v.get("anchor"), status=pr.get("status", "draft"), source=pr.get("source", m.get("default_source", "unspecified")),
                    **extra)
        for bid, b in m.get("backgrounds", {}).items():
            for view, layers in b["views"].items():
                for layer, rel in layers.items():
                    if isinstance(rel, dict) or str(rel).lower().endswith(".png"):  # (0.8) raster background / foreground layer
                        f0_src = rel["raster"] if isinstance(rel, dict) else rel
                        f0_rel = f0_src[0] if isinstance(f0_src, list) else f0_src
                        rkind = "background_back" if layer == "back" else "foreground"
                        add_raster(f"background/{bid}/{view}/{layer}", f0_rel, "background", f"{b.get('description', bid)} {view} {layer}",
                                   rel, rkind, angle=view, layer_name=layer,
                                   status=b.get("status", "draft"), source=b.get("source", m.get("default_source", "unspecified")),
                                   **({"contacts": b["contacts"][view]} if (b.get("contacts") or {}).get(view) and layer == "back" else {}))
                        continue
                    add(f"background/{bid}/{view}/{layer}", rel, "background", f"{b.get('description', bid)} {view} {layer}",
                        angle=view, layer_name=layer, viewBox=b.get("viewBox", [0, 0, 1080, 1920]),
                        status=b.get("status", "draft"), source=b.get("source", m.get("default_source", "unspecified")),
                        **({"contacts": b["contacts"][view]} if (b.get("contacts") or {}).get(view) and layer == "back" else {}))
        for fid, fx in m.get("effects", {}).items():
            add(f"effect/{fid}", fx["path"], "effect", fx.get("description", fid), viewBox=fx.get("viewBox", [0, 0, 1080, 1920]),
                status=fx.get("status", "draft"), source=fx.get("source", m.get("default_source", "unspecified")))
        for sid, sx in m.get("sfx", {}).items():  # (0.4) sound effects (48 kHz WAV) for the sfx event channel
            add(f"sfx/{sid}", sx["path"], "sfx", sx.get("description", sid), gain_db=float(sx.get("gain_db", -12.0)),
                license=sx.get("license"), status=sx.get("status", "draft"), source=sx.get("source", m.get("default_source", "unspecified")))
        for oid, o in m.get("overlays", {}).items():
            add(f"overlay/{oid}", o["path"], "overlay", o.get("description", oid), viewBox=o.get("viewBox", [0, 0, 1080, 1920]),
                qa_only=True, status=o.get("status", "draft"))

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
                p = self.file(rel)
                if idx in raster_by_idx:
                    spec, rkind = raster_by_idx[idx]
                    rm_ = _raster.index_meta(self.root, spec, rkind, path_resolver=self.file)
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
            cp, stat_files = self._load_stat_cache()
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
                        p = self.file(f)
                        key = (f, need_alpha, p)
                        if key not in seen_png:
                            seen_png.add(key)
                            png_jobs.append(key)
                    continue
                p = rel_to_path.get(rel)
                if p is None:
                    p = self.file(rel)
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
                            self.root, f_, na_, root_resolved=self.root, resolved_path=p_, size=size_,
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
                self._save_stat_cache(cp, stat_files)

            for rel, p in rel_to_path.items():
                sha_by_rel[rel] = sha_by_path[p]

            for idx, (spec, rkind) in raster_by_idx.items():
                meta = specs[idx][4]
                meta.pop("_raster_pending", None)
                rm_ = _raster.index_meta(self.root, spec, rkind, path_resolver=self.file, stat_cache=png_cache)
                meta["raster"] = rm_
                meta.setdefault("viewBox", [0, 0, rm_["frames"][0]["w"], rm_["frames"][0]["h"]])

        self._last_svg_ids = svg_ids_by_path
        self._last_png_ok = png_ok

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

        from .splitscreen.source import index_entry as _source_index
        for mid, spec in (m.get("source_media") or {}).items():  # (0.9) hashed local episode picture+sound
            ent = _source_index(self, mid, spec)
            entries[ent["id"]] = ent
        return {"schema_version": "1.0", "library_id": m.get("library_id"), "built_utc": utc_now(),
                "manifest_sha256": sha_file(self.manifest_path), "entries": dict(sorted(entries.items()))}

    def write_index(self):
        d = self.build_index()
        save_json(self.index_path, d)
        self._index = d["entries"]
        return d

    @property
    def index(self) -> dict:
        if self._index is None:
            if self.index_path.is_file():
                d = load_json(self.index_path)
                require_major(d, {1}, "library index")
                self._index = d["entries"]
            else:
                self._index = self.build_index()["entries"]
        return self._index

    def get(self, aid: str) -> dict:
        e = self.index.get(aid)
        if e is None:
            raise StoryPipeError("UNKNOWN_ASSET", f"unknown asset id {aid}")
        return e

    def resolve(self, aid: str) -> tuple[dict, Path]:
        """Return (entry, path) after verifying the on-disk hash equals the indexed version (immutability)."""
        e = self.get(aid)
        p = self.file(e["path"])
        if e.get("raster"):  # (0.8) verify full sequence once per Library instance; selected frame is re-verified on use
            if self._verified_sequences.get(aid) != e["sha256"]:
                if sha_json([sha_file(self.file(f["path"])) for f in e["raster"]["frames"]]) != e["sha256"]:
                    raise StoryPipeError("ASSET_HASH_MISMATCH", f"{aid} changed on disk; stage a new revision and reindex")
                self._verified_sequences[aid] = e["sha256"]
            return e, p
        if sha_file(p) != e["sha256"]:
            raise StoryPipeError("ASSET_HASH_MISMATCH", f"{aid} changed on disk; stage a new revision and reindex")
        return e, p

    def has(self, aid: str) -> bool:
        return aid in self.index

    # --------------------------------------------------------------- queries
    def search(self, kind=None, query="", rig=None, angle=None, status=None, limit=50):
        q = (query or "").lower().split()
        rows = []
        for e in self.index.values():
            if kind and e["kind"] != kind:
                continue
            if rig and e.get("rig") != rig:
                continue
            if angle and e.get("angle") != angle:
                continue
            if status and e["status"] != status:
                continue
            hay = (e["id"] + " " + e["description"]).lower()
            if all(t in hay for t in q):
                rows.append(e)
        return {"total": len(rows), "items": rows[: max(0, min(1000, limit))]}

    def rig(self, rig: str) -> dict:
        r = self.manifest.get("rigs", {}).get(rig)
        if r is None:
            raise StoryPipeError("UNKNOWN_RIG", f"unknown rig {rig}")
        return r

    def preview(self, aid: str, out_dir: Path, width: int | None = None) -> dict:
        import cairosvg
        e, p = self.resolve(aid)
        vb = e["viewBox"]
        root = ET.Element(tag("svg"), {"viewBox": " ".join(map(str, vb)), "width": str(vb[2]), "height": str(vb[3])})
        if e["kind"] in ("expression", "mouth"):
            base = self.file(self.get(e["compatible_base"])["path"])
            append_parts(root, base, "base")
            append_parts(root, p, "overlay")
        else:
            append_parts(root, p, "asset")
        svg = ET.tostring(root)
        out = Path(out_dir) / f"{sha_bytes(svg)[:24]}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        if not out.is_file():
            cairosvg.svg2png(bytestring=svg, write_to=str(out), output_width=width or int(vb[2]))
        return {"asset_id": aid, "version": e["version"], "status": e["status"], "preview": str(out),
                "note": "Draft preview for inspection; not a visual approval."}

    def contact_sheet(self, ids: list[str], out: Path, cols=8, cell=180, title="") -> Path:
        """Render several assets (with their base for overlays) into one labelled PNG for agent/human review."""
        from PIL import Image, ImageDraw
        tiles = []
        for aid in ids:
            info = self.preview(aid, out.parent / "_tiles" / out.stem, width=cell)
            im = Image.open(info["preview"]).convert("RGBA")
            im.thumbnail((cell, cell * 2))
            bg = Image.new("RGBA", im.size, "#fbf7ef")
            tiles.append((aid, Image.alpha_composite(bg, im).convert("RGB")))
        rows = (len(tiles) + cols - 1) // cols
        th = max((t.height for _, t in tiles), default=cell) + 30
        sheet = Image.new("RGB", (cols * cell, rows * th + 30), "#efe6d6")
        d = ImageDraw.Draw(sheet)
        d.text((8, 8), title, fill="#302c32")
        for i, (aid, t) in enumerate(tiles):
            x, y = (i % cols) * cell, 30 + (i // cols) * th
            sheet.paste(t, (x + (cell - t.width) // 2, y + 24))
            lab = aid.split("/", 2)[-1]
            d.text((x + 3, y + 4), lab if len(lab) <= cell // 6 else "…" + lab[-(cell // 6 - 1):], fill="#302c32")
        out.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out)
        return out

    # ------------------------------------------------------------ validation
    def validate(self, fang_rules: dict | None = None) -> dict:
        errors, warnings = [], []
        try:
            fresh = self.build_index()["entries"]
        except StoryPipeError as e:
            return {"status": "fail", "errors": [e.message], "warnings": [], "asset_count": 0}
        cur = self.index
        if set(cur) != set(fresh):
            errors.append(f"index out of date: {len(set(fresh) ^ set(cur))} ids differ (run 'assets index')")
        for k, v in fresh.items():
            if k in cur and cur[k]["sha256"] != v["sha256"]:
                errors.append(f"hash mismatch {k}: file changed after indexing")
        fr = fang_rules or {}
        visible = set(fr.get("fang_visible_visemes", "BCDEGH"))
        from . import rigmotion
        for rig, r in self.manifest.get("rigs", {}).items():
            status = r.get("status") or "draft"
            candidate = status in ("draft", "candidate")
            # (0.8.1) incomplete candidates may diagnose; missing joint art / hand glyphs are warnings that
            # keep status≠approved (final blocked) but do not hard-fail preview validation.
            buck = warnings if candidate else errors
            for e in rigmotion.validate_rig(r):
                # Hand-shape gaps on candidate poses are warnings; structural skeleton errors stay hard.
                if candidate and ("hand shape" in e or "not in rig hands" in e):
                    warnings.append(f"{rig}: {e}")
                else:
                    errors.append(f"{rig}: {e}")
            joints = ((r.get("skeleton") or {}).get("joints") or {}) if isinstance(r.get("skeleton"), dict) else {}
            cached_ids = self._last_svg_ids
            if joints:  # (0.6) a joint's part must exist in every view that gives it a pivot
                for ang, av in r["angles"].items():
                    if str(av["base"]).lower().endswith(".png"):
                        continue  # (0.9) painted PNG rigs have no SVG part ids
                    bp = self.file(av["base"])
                    ids = cached_ids.get(bp)
                    if ids is None:
                        ids = frozenset(svg_ids(bp))
                    al = ((r["skeleton"].get("aliases") or {}).get(ang) or {})
                    for jn, jd in joints.items():
                        part = al.get(jd.get("part", jn), jd.get("part", jn))
                        if rigmotion.joint_pivot(jd, ang) is not None and part not in ids:
                            msg = f"{rig}/{ang}: joint {jn} part {part} missing in base art"
                            buck.append(msg)
            for body_v, heads in (r.get("view_combinations") or {}).items():  # (0.6) independent head / body views
                for hv in [body_v] + list(heads or []):
                    if hv not in r["angles"]:
                        errors.append(f"{rig}: view_combinations uses unknown view {hv}")
            if r.get("attachments") and not any(str(av["base"]).lower().endswith(".png") for av in r["angles"].values()):
                roots = {ang: read_svg(self.file(av["base"])) for ang, av in r["angles"].items()}
                errors += [f"{rig}: {e}" for e in rigmotion.validate_attachments(r, roots)]
            want = r.get("fang_count", 0)
            if r.get("species") in fr.get("species_fangs", {}) and fr["species_fangs"][r["species"]] != want:
                errors.append(f"{rig}: fang_count {want} contradicts species rule for {r['species']}")
            sets_seen = set()
            for angle, a in r["angles"].items():
                if angle == "back" and (a.get("mouths") or a.get("mouth_sets")):
                    errors.append(f"{rig}/back: back view must not have mouths")
                for mset, vs in (a.get("mouth_sets") or {}).items():  # (0.4.5) a set must cover every default viseme
                    sets_seen.add(mset)
                    gap = sorted(set(a.get("mouths", {})) - set(vs))
                    if gap:
                        errors.append(f"{rig}/{angle}: mouth set '{mset}' misses visemes {gap}")
                mouth_items = list(a.get("mouths", {}).items()) + [(v, rel) for vs in (a.get("mouth_sets") or {}).values() for v, rel in vs.items()]
                for v, rel in mouth_items:
                    mp = self.file(rel)
                    if str(rel).lower().endswith(".png"):
                        if (mp, True) not in self._last_png_ok:
                            from .raster import inspect_png
                            inspect_png(self.root, rel, True, root_resolved=self.root, resolved_path=mp)
                        continue
                    mids = cached_ids.get(mp)
                    if mids is None:
                        mids = frozenset(svg_ids(mp))
                    f = {i for i in mids if i.startswith("fang_")}
                    if want == 0 and f:
                        errors.append(f"{rig}/{angle}/{v}: non-fanged rig contains fang geometry {sorted(f)}")
                    elif want and v in visible:
                        expect = fr.get("profile_visible_fangs", 1) if angle.startswith("profile") else want
                        if len(f) != expect:
                            errors.append(f"{rig}/{angle}/{v}: expected {expect} visible fang ids, found {len(f)}")
            for expr, mset in (r.get("mouth_set_for") or {}).items():  # (0.4.5)
                if mset not in sets_seen:
                    errors.append(f"{rig}: mouth_set_for '{expr}' -> '{mset}' but no view defines mouth set '{mset}'")
        from .splitscreen.source import validate_library_sources
        errors += validate_library_sources(self)
        return {"status": "pass" if not errors else "fail", "asset_count": len(fresh),
                "approved_count": sum(e["status"] == "approved" for e in fresh.values()), "errors": errors,
                "warnings": warnings, "note": "Technical validation only; not visual approval."}

    # --------------------------------------------------------------- staging
    def stage(self, staging_dir: Path, svg_path: Path, kind: str, target_rel: str, entry: dict) -> dict:
        """Copy a candidate SVG (or, for kind 'sfx', a PCM WAV) into staging with a pending manifest patch; it is not usable
        until imported."""
        inside(self.root, target_rel, "target path")
        if kind == "sfx":  # (0.4)
            _check_wav(Path(svg_path))
            data = Path(svg_path).read_bytes()
            h = sha_bytes(data)
            sd = Path(staging_dir) / h[:16]
            sd.mkdir(parents=True, exist_ok=True)
            (sd / "asset.wav").write_bytes(data)
        else:
            raw = Path(svg_path).read_text(encoding="utf-8")
            sanitize_text(raw, Path(svg_path).name)
            h = sha_bytes(raw.encode())
            sd = Path(staging_dir) / h[:16]
            sd.mkdir(parents=True, exist_ok=True)
            (sd / "asset.svg").write_text(raw, encoding="utf-8")
        req = {"schema_version": "1.0", "kind": kind, "target_path": target_rel, "manifest_patch": entry,
               "sha256": h, "staged_utc": utc_now(), "status": "staged", "approval": None}
        save_json(sd / "stage.json", req)
        return {"staged": str(sd), **req}

    PATCHABLE = ("skeleton", "poses", "body_box", "attachments", "outfits", "parts", "cycles", "clips", "anchors", "gaze", "hands", "costumes", "status", "retired_by",
                 "mouth_set_for")

    def patch_manifest(self, at: list[str], value, note: str = "") -> dict:
        """(0.3) data-only manifest patch (rig skeleton / pose specs / body box); SVG art still goes through stage/import.
        Validated, never overwrites silently (previous value recorded), appended to library/manifest_patches.jsonl."""
        from . import rigmotion
        # (0.4.5) rigs.<rig>.angles.<view>.mouth_sets[...]; (0.5) also .eyes[...] / .mouths[...] (re-point imported face art,
        # e.g. one shared expression library used by several rigs)
        mouth_sets = len(at) >= 5 and at[2] == "angles" and at[4] in ("mouth_sets", "eyes", "mouths")
        if len(at) < 3 or at[0] != "rigs" or at[1] not in self.manifest.get("rigs", {}) or (at[2] not in self.PATCHABLE and not mouth_sets):
            raise StoryPipeError("PATCH_PATH", f"patchable: rigs.<existing rig>.{{{','.join(self.PATCHABLE)}}}[...], got {'.'.join(at)}")
        m = json.loads(json.dumps(self.manifest))
        node = m
        for key in at[:-1]:
            node = node.setdefault(key, {})
        prev = node.get(at[-1])
        node[at[-1]] = value
        errs = rigmotion.validate_rig(m["rigs"][at[1]])
        rr = m["rigs"][at[1]]
        if rr.get("attachments"):
            errs += rigmotion.validate_attachments(rr, {ang: read_svg(self.file(av["base"])) for ang, av in rr["angles"].items()})
            for k, att in rr["attachments"].items():
                if att.get("art") and not self.file(att["art"]).is_file():
                    errs.append(f"attachment {k}: art {att['art']} not imported (stage + import the SVG first)")
        for ang, av in rr["angles"].items():  # (0.5) eye / default-mouth art must be imported
            if isinstance(av.get("eyes"), dict):
                errs += [f"eyes {ang}/{k}: art {rel} not imported" for k, rel in av["eyes"].items() if not self.file(rel).is_file()]
            if isinstance(av.get("mouths"), dict):
                errs += [f"mouth {ang}/{k}: art {rel} not imported" for k, rel in av["mouths"].items() if not self.file(rel).is_file()]
        for ang, av in rr["angles"].items():  # (0.4.5) mouth-set art must be imported and cover every viseme
            for mset, vs in (av.get("mouth_sets") or {}).items():
                errs += [f"mouth set {mset}/{ang}/{v}: art {rel} not imported" for v, rel in vs.items() if not self.file(rel).is_file()]
                gap = sorted(set(av.get("mouths", {})) - set(vs))
                if gap:
                    errs.append(f"mouth set {mset}/{ang}: misses visemes {gap}")
        sets = {ms for av in rr["angles"].values() for ms in (av.get("mouth_sets") or {})}
        errs += [f"mouth_set_for {e} -> unknown mouth set {ms}" for e, ms in (rr.get("mouth_set_for") or {}).items() if ms not in sets]
        if errs:
            raise StoryPipeError("PATCH_INVALID", "; ".join(errs))
        save_json(self.manifest_path, m)
        self.manifest = m
        rec = {"utc": utc_now(), "at": at, "previous_sha256": sha_bytes(json.dumps(prev, sort_keys=True).encode()) if prev is not None else None,
               "value_sha256": sha_bytes(json.dumps(value, sort_keys=True).encode()), "note": note}
        with open(self.root / "manifest_patches.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
        self.write_index()
        return rec

    def import_staged(self, stage_dir: Path) -> dict:
        req = load_json(Path(stage_dir) / "stage.json")
        dst = self.file(req["target_path"])
        if dst.exists() and sha_file(dst) != req["sha256"]:
            raise StoryPipeError("WOULD_OVERWRITE", f"{req['target_path']} exists with different content; use a new revision path")
        dst.parent.mkdir(parents=True, exist_ok=True)
        src = Path(stage_dir) / ("asset.wav" if req.get("kind") == "sfx" else "asset.svg")
        shutil.copyfile(src, dst)
        patch = req.get("manifest_patch") or {}
        m = self.manifest
        if patch.get("at"):  # (0.3.1) a staged file without a manifest entry (e.g. attachment art) is valid
            node = m
            for key in patch["at"][:-1]:
                node = node.setdefault(key, {})
            node[patch["at"][-1]] = patch["value"]
            save_json(self.manifest_path, m)
        req["status"] = "imported"
        req["imported_utc"] = utc_now()
        save_json(Path(stage_dir) / "stage.json", req)
        self.write_index()
        return req


def _check_wav(p: Path) -> None:
    """(0.4) sfx assets must be readable PCM WAV files."""
    import wave
    try:
        with wave.open(str(p), "rb") as w:
            if w.getnframes() <= 0:
                raise ValueError("empty")
    except Exception as e:  # noqa: BLE001
        raise StoryPipeError("BAD_SFX", f"{p.name}: not a readable PCM WAV ({e})") from None
