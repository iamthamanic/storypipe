"""Quaternius CC0 packs (research + local import).

Quaternius publishes CC0 game-ready packs. Direct CDN URLs change; this adapter catalogs
known packs and imports from a local download directory after CC0 attestation.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...errors import StoryPipeError
from ...util import sha_file, utc_now
from ..license import license_record
from .base import SourceAdapter

KNOWN = {
    "ultimate-modular-interior": {
        "name": "Ultimate Modular Interior",
        "homepage": "https://quaternius.com/",
        "license": "CC0-1.0",
        "author": "Quaternius",
        "taxonomy_hint": "INTERIOR",
        "notes": "Download from quaternius.com; import via local_dir",
    },
    "ultimate-modular-menagerie": {
        "name": "Ultimate Modular Menagerie / Nature",
        "homepage": "https://quaternius.com/",
        "license": "CC0-1.0",
        "author": "Quaternius",
        "taxonomy_hint": "EXTERIOR",
    },
}


class QuaterniusAdapter(SourceAdapter):
    id = "quaternius"
    display_name = "Quaternius"
    license_default = "CC0-1.0"
    homepage = "https://quaternius.com/"

    def search(self, query: str = "", *, limit: int = 20) -> list[dict]:
        ql = (query or "").lower().strip()
        out = []
        for pid, meta in KNOWN.items():
            if ql and ql not in f"{pid} {meta['name']}".lower():
                continue
            out.append({"source": self.id, "asset_id": pid, **{k: meta[k] for k in meta}, "authors": [meta["author"]]})
            if len(out) >= limit:
                break
        return out

    def fetch(self, asset_id: str, dest_dir, *, resolution: str = "1k", local_dir: str | None = None) -> dict[str, Any]:
        if not local_dir:
            raise StoryPipeError(
                "ENV_SOURCE",
                "Quaternius requires local_dir pointing at a downloaded CC0 pack (no unstable CDN URL pinned)",
                details=[{"asset_id": asset_id, "homepage": self.homepage}],
            )
        root = Path(local_dir)
        if not root.is_dir():
            raise StoryPipeError("ENV_SOURCE", f"Quaternius local_dir missing: {root}")
        glbs = sorted(root.rglob("*.glb"))
        if not glbs:
            raise StoryPipeError("ENV_SOURCE", f"no GLB files under {root}")
        meta = KNOWN.get(asset_id, {"name": asset_id, "license": "CC0-1.0", "author": "Quaternius", "homepage": self.homepage})
        lic = license_record(source=self.id, license=meta["license"], author=meta.get("author"), url=meta.get("homepage"),
                             notes="Operator attested local Quaternius CC0 pack")
        return {
            "source": self.id,
            "asset_id": asset_id,
            "primary_path": str(glbs[0]),
            "files": [{"path": str(p), "sha256": sha_file(p)} for p in glbs[:100]],
            "glb_count": len(glbs),
            "license": lic,
            "fetched_utc": utc_now(),
        }
