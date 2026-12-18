"""itch.io CC0 assets — local import with mandatory license attestation.

itch.io hosts mixed licenses. Only packs whose store page states CC0 / public domain may
be imported. This adapter never scrapes payment-walled content.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...errors import StoryPipeError
from ...util import sha_file, utc_now
from ..license import assert_cc0, license_record
from .base import SourceAdapter

RESEARCH = [
    {"asset_id": "itch-cc0-tag", "name": "itch.io CC0 tag browse",
     "url": "https://itch.io/games/tag-cc0", "license": "CC0-1.0",
     "notes": "Also search assets tagged cc0 / public-domain; verify each page"},
]


class ItchCC0Adapter(SourceAdapter):
    id = "itch"
    display_name = "itch.io (CC0)"
    license_default = "CC0-1.0"
    homepage = "https://itch.io"

    def search(self, query: str = "", *, limit: int = 20) -> list[dict]:
        return RESEARCH[:limit]

    def fetch(self, asset_id: str, dest_dir, *, resolution: str = "1k", local_path: str | None = None,
              page_url: str | None = None, author: str | None = None, license_attestation: str = "CC0-1.0") -> dict[str, Any]:
        if not local_path or not page_url:
            raise StoryPipeError("ENV_SOURCE", "itch adapter requires local_path and page_url with CC0 attestation")
        assert_cc0({"license": license_attestation}, context="itch")
        p = Path(local_path)
        if not p.is_file():
            raise StoryPipeError("ENV_SOURCE", f"missing {p}")
        lic = license_record(source=self.id, license=license_attestation, author=author, url=page_url,
                             notes=f"operator-attested itch CC0 asset {asset_id}")
        return {
            "source": self.id,
            "asset_id": asset_id,
            "primary_path": str(p),
            "files": [{"path": str(p), "sha256": sha_file(p)}],
            "license": lic,
            "fetched_utc": utc_now(),
        }
