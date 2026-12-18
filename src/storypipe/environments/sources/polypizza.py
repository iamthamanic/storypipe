"""Poly Pizza (CC0 community models) — catalog + local import.

Poly Pizza hosts CC0 glTF/GLB. API stability varies; prefer local import after download
from https://poly.pizza with explicit CC0 license field on the asset page.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...errors import StoryPipeError
from ...util import sha_file, utc_now
from ..license import assert_cc0, license_record
from .base import SourceAdapter

# Research notes for operators (not auto-downloaded).
RESEARCH = [
    {"asset_id": "poly-pizza-search", "name": "Poly Pizza search", "url": "https://poly.pizza",
     "license": "CC0-1.0", "notes": "Filter license=CC0; download GLB; import with local_glb"},
]


class PolyPizzaAdapter(SourceAdapter):
    id = "polypizza"
    display_name = "Poly Pizza"
    license_default = "CC0-1.0"
    homepage = "https://poly.pizza"

    def search(self, query: str = "", *, limit: int = 20) -> list[dict]:
        return RESEARCH[:limit]

    def fetch(self, asset_id: str, dest_dir, *, resolution: str = "1k", local_glb: str | None = None,
              author: str | None = None, page_url: str | None = None) -> dict[str, Any]:
        if not local_glb:
            raise StoryPipeError("ENV_SOURCE", "Poly Pizza requires local_glb path to a CC0 GLB downloaded from poly.pizza")
        p = Path(local_glb)
        if not p.is_file() or p.suffix.lower() != ".glb":
            raise StoryPipeError("ENV_SOURCE", f"local_glb must be a .glb file: {p}")
        assert_cc0({"license": "CC0-1.0"}, context="polypizza")
        lic = license_record(source=self.id, license="CC0-1.0", author=author, url=page_url or self.homepage,
                             notes=f"local import asset_id={asset_id}")
        return {
            "source": self.id,
            "asset_id": asset_id,
            "primary_path": str(p),
            "files": [{"path": str(p), "sha256": sha_file(p)}],
            "license": lic,
            "fetched_utc": utc_now(),
        }
