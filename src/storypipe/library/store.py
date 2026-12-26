"""Library store class: path safety, stat cache, index queries, and delegation."""
from __future__ import annotations

import json
import os
from pathlib import Path

from ..errors import StoryPipeError
from ..util import atomic_write, inside, load_json, require_major, save_json, sha_json
from .checks import validate_library
from .index_verify import build_library_index
from .spec_collect import collect_manifest_specs
from .staging import (
    PATCHABLE,
    import_staged_asset,
    patch_library_manifest,
    render_contact_sheet,
    render_preview,
    stage_asset,
)

SUPPORTED_LIBRARY_MAJORS = {1}
ANGLES = ("front", "three_quarter_left", "three_quarter_right", "profile_left", "profile_right", "back")
VISEMES = "XABCDEFGH"


class Library:
    PATCHABLE = PATCHABLE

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
        specs, raw_rasters = collect_manifest_specs(self)
        return build_library_index(self, specs, raw_rasters)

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
        from storypipe import library as _lib_pkg

        _sha_file = _lib_pkg.sha_file
        e = self.get(aid)
        p = self.file(e["path"])
        if e.get("raster"):  # (0.8) verify full sequence once per Library instance; selected frame is re-verified on use
            if self._verified_sequences.get(aid) != e["sha256"]:
                if sha_json([_sha_file(self.file(f["path"])) for f in e["raster"]["frames"]]) != e["sha256"]:
                    raise StoryPipeError("ASSET_HASH_MISMATCH", f"{aid} changed on disk; stage a new revision and reindex")
                self._verified_sequences[aid] = e["sha256"]
            return e, p
        if _sha_file(p) != e["sha256"]:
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
        return render_preview(self, aid, out_dir, width=width)

    def contact_sheet(self, ids: list[str], out: Path, cols=8, cell=180, title="") -> Path:
        return render_contact_sheet(self, ids, out, cols=cols, cell=cell, title=title)

    def validate(self, fang_rules: dict | None = None) -> dict:
        return validate_library(self, fang_rules=fang_rules)

    def stage(self, staging_dir: Path, svg_path: Path, kind: str, target_rel: str, entry: dict) -> dict:
        return stage_asset(self, staging_dir, svg_path, kind, target_rel, entry)

    def patch_manifest(self, at: list[str], value, note: str = "") -> dict:
        return patch_library_manifest(self, at, value, note=note)

    def import_staged(self, stage_dir: Path) -> dict:
        return import_staged_asset(self, stage_dir)
