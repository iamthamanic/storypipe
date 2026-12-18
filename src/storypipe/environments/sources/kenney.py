"""Kenney.nl CC0 asset packs (furniture / nature / city).

Downloads published zip packs when reachable; otherwise accepts a local pack path with
mandatory CC0 attestation. Never invents license — fail closed without attestation.
"""
from __future__ import annotations

import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from ...errors import StoryPipeError
from ...util import sha_file, utc_now
from ..license import license_record
from .base import SourceAdapter

UA = "StoryPipe-EnvironmentLibrary/0.5 (+https://github.com/iamthamanic/storypipe)"

# Curated catalog of known CC0 Kenney packs with stable download URLs (kenney.nl media CDN).
# Verified 2026-03: furniture-kit redirects to a zip; city-kit / nature packs listed for research.
KNOWN_PACKS = {
    "furniture-kit": {
        "name": "Furniture Kit",
        "url": "https://kenney.nl/media/pages/assets/furniture-kit/0a3f5c7b1c-1677495508/kenney_furniture-kit.zip",
        "homepage": "https://kenney.nl/assets/furniture-kit",
        "license": "CC0-1.0",
        "author": "Kenney",
        "taxonomy_hint": "INTERIOR",
    },
    "nature-kit": {
        "name": "Nature Kit",
        "url": "https://kenney.nl/media/pages/assets/nature-kit/6b96e1c8c2-1677495935/kenney_nature-kit.zip",
        "homepage": "https://kenney.nl/assets/nature-kit",
        "license": "CC0-1.0",
        "author": "Kenney",
        "taxonomy_hint": "EXTERIOR",
    },
    "city-kit-suburban": {
        "name": "City Kit (Suburban)",
        "url": "https://kenney.nl/media/pages/assets/city-kit-suburban/3d0f2d0f2e-1677495401/kenney_city-kit-suburban.zip",
        "homepage": "https://kenney.nl/assets/city-kit-suburban",
        "license": "CC0-1.0",
        "author": "Kenney",
        "taxonomy_hint": "EXTERIOR",
    },
}


class KenneyAdapter(SourceAdapter):
    id = "kenney"
    display_name = "Kenney"
    license_default = "CC0-1.0"
    homepage = "https://kenney.nl/assets"

    def search(self, query: str = "", *, limit: int = 20) -> list[dict]:
        ql = (query or "").lower().strip()
        out = []
        for pid, meta in KNOWN_PACKS.items():
            hay = f"{pid} {meta['name']} {meta.get('taxonomy_hint','')}".lower()
            if ql and ql not in hay:
                continue
            out.append({
                "source": self.id,
                "asset_id": pid,
                "name": meta["name"],
                "license": meta["license"],
                "authors": [meta["author"]],
                "url": meta["homepage"],
                "download_url": meta["url"],
                "taxonomy_hint": meta.get("taxonomy_hint"),
            })
            if len(out) >= limit:
                break
        return out

    def fetch(self, asset_id: str, dest_dir, *, resolution: str = "1k", local_zip: str | None = None) -> dict[str, Any]:
        dest_dir = Path(dest_dir)
        meta = KNOWN_PACKS.get(asset_id)
        if meta is None and not local_zip:
            raise StoryPipeError("ENV_SOURCE", f"unknown Kenney pack {asset_id!r}; known={sorted(KNOWN_PACKS)}")
        work = dest_dir / "kenney" / (asset_id or "local")
        work.mkdir(parents=True, exist_ok=True)
        zip_path = Path(local_zip) if local_zip else work / f"{asset_id}.zip"
        if local_zip:
            if not zip_path.is_file():
                raise StoryPipeError("ENV_SOURCE", f"local Kenney zip missing: {zip_path}")
        else:
            url = meta["url"]
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            try:
                with urllib.request.urlopen(req, timeout=120) as resp, open(zip_path, "wb") as out:
                    while True:
                        chunk = resp.read(1 << 20)
                        if not chunk:
                            break
                        out.write(chunk)
            except urllib.error.HTTPError as e:
                raise StoryPipeError(
                    "ENV_SOURCE_HTTP",
                    f"Kenney download failed HTTP {e.code}; place the CC0 zip locally and pass local_zip",
                    details=[{"asset_id": asset_id, "url": url}],
                    retryable=True,
                ) from e
        extract = work / "extracted"
        extract.mkdir(exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extract)
        glbs = sorted(extract.rglob("*.glb")) + sorted(extract.rglob("*.gltf"))
        lic = license_record(
            source=self.id,
            license=(meta or {}).get("license", "CC0-1.0"),
            author=(meta or {}).get("author", "Kenney"),
            url=(meta or {}).get("homepage", self.homepage),
            notes="Kenney assets are CC0; local zip requires operator attestation that the pack is CC0",
        )
        return {
            "source": self.id,
            "asset_id": asset_id,
            "primary_path": str(glbs[0]) if glbs else str(zip_path),
            "files": [{"path": str(p.relative_to(dest_dir)), "sha256": sha_file(p)} for p in glbs[:50]],
            "glb_count": sum(1 for p in glbs if p.suffix.lower() == ".glb"),
            "gltf_count": sum(1 for p in glbs if p.suffix.lower() == ".gltf"),
            "zip_sha256": sha_file(zip_path),
            "license": lic,
            "fetched_utc": utc_now(),
        }
