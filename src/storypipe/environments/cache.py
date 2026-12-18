"""Content-addressed local cache for environment binaries.

Layout under <project>/cache/environments/ (or STORYPIPE_ENV_CACHE):
  cas/<sha256[:2]>/<sha256>          — immutable blob
  meta/<sha256>.json                 — provenance (license, source, mime)
  quarantine/<sha256>/               — rejected imports (license/convert failures)
  index.json                         — dedup map source_key → sha256

Git never stores these blobs; only registry metadata and small SVG previews belong in VCS.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from ..errors import StoryPipeError
from ..util import atomic_write, dump_json, load_json, sha_bytes, sha_file, utc_now


class EnvCache:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.cas = self.root / "cas"
        self.meta = self.root / "meta"
        self.quarantine = self.root / "quarantine"
        self.index_path = self.root / "index.json"
        for d in (self.cas, self.meta, self.quarantine):
            d.mkdir(parents=True, exist_ok=True)
        if not self.index_path.is_file():
            atomic_write(self.index_path, dump_json({"schema": "storypipe.env_cache.index/1", "entries": {}}))

    @classmethod
    def for_project(cls, project) -> "EnvCache":
        override = os.environ.get("STORYPIPE_ENV_CACHE")
        if override:
            return cls(Path(override))
        cache_root = project.path("cache") / "environments"
        return cls(cache_root)

    def _blob_path(self, digest: str) -> Path:
        return self.cas / digest[:2] / digest

    def has(self, digest: str) -> bool:
        return self._blob_path(digest).is_file()

    def get(self, digest: str) -> Path:
        p = self._blob_path(digest)
        if not p.is_file():
            raise StoryPipeError("ENV_CACHE_MISS", f"cas blob missing: {digest}")
        return p

    def put_bytes(self, data: bytes, *, meta: dict) -> dict:
        digest = sha_bytes(data)
        dest = self._blob_path(digest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.is_file():
            atomic_write(dest, data)
        record = {
            "sha256": digest,
            "bytes": len(data),
            "stored_utc": utc_now(),
            **meta,
        }
        atomic_write(self.meta / f"{digest}.json", dump_json(record))
        return record

    def put_file(self, path: Path, *, meta: dict) -> dict:
        data = Path(path).read_bytes()
        return self.put_bytes(data, meta=meta)

    def link_source(self, source_key: str, digest: str) -> dict:
        idx = load_json(self.index_path)
        entries = idx.setdefault("entries", {})
        prev = entries.get(source_key)
        if prev and prev != digest:
            # keep both blobs; record dedup note
            entries[source_key] = digest
            idx.setdefault("replaced", []).append({"key": source_key, "from": prev, "to": digest, "utc": utc_now()})
        else:
            entries[source_key] = digest
        atomic_write(self.index_path, dump_json(idx))
        return {"source_key": source_key, "sha256": digest, "dedup": prev == digest if prev else False}

    def resolve_source(self, source_key: str) -> str | None:
        return load_json(self.index_path).get("entries", {}).get(source_key)

    def quarantine(self, digest_or_name: str, reason: str, payload: dict | None = None, data: bytes | None = None) -> dict:
        qdir = self.quarantine / digest_or_name
        qdir.mkdir(parents=True, exist_ok=True)
        rec = {"reason": reason, "utc": utc_now(), "payload": payload or {}}
        atomic_write(qdir / "quarantine.json", dump_json(rec))
        if data is not None:
            atomic_write(qdir / "blob.bin", data)
        return rec

    def stats(self) -> dict:
        blobs = list(self.cas.glob("*/*"))
        q = [p for p in self.quarantine.iterdir() if p.is_dir()] if self.quarantine.is_dir() else []
        idx = load_json(self.index_path) if self.index_path.is_file() else {"entries": {}}
        total = sum(p.stat().st_size for p in blobs if p.is_file())
        return {
            "cas_blobs": len(blobs),
            "cas_bytes": total,
            "index_keys": len(idx.get("entries") or {}),
            "quarantine": len(q),
            "root": str(self.root),
        }
