"""OpenGameArt CC0 filter — research catalog + local import only.

OGA hosts mixed licenses; only assets explicitly tagged CC0 may be imported. No scraping
of non-CC0 pages.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...errors import StoryPipeError
from ...util import sha_file, utc_now
from ..license import assert_cc0, license_record
from .base import SourceAdapter

RESEARCH = [
    {"asset_id": "oga-cc0-3d", "name": "OpenGameArt CC0 3D search",
     "url": "https://opengameart.org/art-search-advanced?keys=&field_art_type_tid%5B%5D=10&sort_by=count&sort_order=DESC&field_license_tid%5B%5D=2",
     "license": "CC0-1.0", "notes": "Use license filter CC0; verify page before import"},
]


class OpenGameArtAdapter(SourceAdapter):
    id = "opengameart"
    display_name = "OpenGameArt (CC0)"
    license_default = "CC0-1.0"
    homepage = "https://opengameart.org"

    def search(self, query: str = "", *, limit: int = 20) -> list[dict]:
        return RESEARCH[:limit]

    def fetch(self, asset_id: str, dest_dir, *, resolution: str = "1k", local_path: str | None = None,
              page_url: str | None = None, author: str | None = None, license: str = "CC0-1.0") -> dict[str, Any]:
        if not local_path:
            raise StoryPipeError("ENV_SOURCE", "OpenGameArt requires local_path to a verified CC0 file")
        assert_cc0({"license": license}, context="opengameart")
        p = Path(local_path)
        if not p.is_file():
            raise StoryPipeError("ENV_SOURCE", f"missing {p}")
        lic = license_record(source=self.id, license=license, author=author, url=page_url or self.homepage,
                             notes=f"operator-verified CC0 OGA asset {asset_id}")
        return {
            "source": self.id,
            "asset_id": asset_id,
            "primary_path": str(p),
            "files": [{"path": str(p), "sha256": sha_file(p)}],
            "license": lic,
            "fetched_utc": utc_now(),
        }
