"""Poly Haven models API (CC0). Downloads glTF 1k bundles and packs to GLB."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from ...errors import StoryPipeError
from ...util import sha_file, utc_now
from ..convert import pack_gltf_dir_to_glb
from ..license import license_record
from .base import SourceAdapter

API = "https://api.polyhaven.com"
UA = "StoryPipe-EnvironmentLibrary/0.5 (+https://github.com/iamthamanic/storypipe)"


def _get_json(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise StoryPipeError("ENV_SOURCE_HTTP", f"Poly Haven HTTP {e.code} for {url}") from e
    except urllib.error.URLError as e:
        raise StoryPipeError("ENV_SOURCE_HTTP", f"Poly Haven network error: {e}") from e


def _download(url: str, dest: Path) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
    return sha_file(dest)


class PolyHavenAdapter(SourceAdapter):
    id = "polyhaven"
    display_name = "Poly Haven"
    license_default = "CC0-1.0"
    homepage = "https://polyhaven.com/models"

    def search(self, query: str = "", *, limit: int = 20, category: str = "furniture") -> list[dict]:
        # API: /assets?t=models&c=<category>
        q = urllib.parse.urlencode({"t": "models", "c": category})
        data = _get_json(f"{API}/assets?{q}")
        items = []
        ql = (query or "").lower().strip()
        for aid, meta in data.items():
            name = meta.get("name") or aid
            tags = " ".join(meta.get("tags") or [])
            cats = " ".join(meta.get("categories") or [])
            hay = f"{aid} {name} {tags} {cats}".lower()
            if ql and ql not in hay:
                continue
            authors = meta.get("authors") or {}
            items.append({
                "source": self.id,
                "asset_id": aid,
                "name": name,
                "categories": meta.get("categories") or [],
                "tags": meta.get("tags") or [],
                "polycount": meta.get("polycount"),
                "authors": list(authors.keys()),
                "license": "CC0-1.0",
                "thumbnail_url": meta.get("thumbnail_url"),
                "url": f"https://polyhaven.com/a/{aid}",
            })
            if len(items) >= limit:
                break
        return items

    def fetch(self, asset_id: str, dest_dir, *, resolution: str = "1k") -> dict[str, Any]:
        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        files_meta = _get_json(f"{API}/files/{urllib.parse.quote(asset_id)}")
        gltf_root = (files_meta.get("gltf") or {}).get(resolution)
        if not isinstance(gltf_root, dict) or "gltf" not in gltf_root:
            raise StoryPipeError("ENV_SOURCE", f"Poly Haven {asset_id}: no gltf/{resolution}")
        entry = gltf_root["gltf"]
        url = entry["url"]
        includes = entry.get("include") or {}
        work = dest_dir / asset_id / resolution
        work.mkdir(parents=True, exist_ok=True)
        primary_name = Path(urllib.parse.urlparse(url).path).name
        primary = work / primary_name
        downloaded = [{"path": str(primary.relative_to(dest_dir)), "sha256": _download(url, primary), "url": url}]
        for rel, meta in includes.items():
            dest = work / rel
            downloaded.append({
                "path": str(dest.relative_to(dest_dir)),
                "sha256": _download(meta["url"], dest),
                "url": meta["url"],
            })
        glb_path = work / f"{asset_id}_{resolution}.glb"
        packed = pack_gltf_dir_to_glb(primary, glb_path)
        info = _get_json(f"{API}/info/{urllib.parse.quote(asset_id)}")
        authors = list((info.get("authors") or {}).keys())
        lic = license_record(
            source=self.id,
            license="CC0-1.0",
            author=", ".join(authors) if authors else None,
            url=f"https://polyhaven.com/a/{asset_id}",
            notes="Poly Haven models are released as CC0",
        )
        return {
            "source": self.id,
            "asset_id": asset_id,
            "resolution": resolution,
            "files": downloaded,
            "primary_path": str(glb_path),
            "pack": packed,
            "license": lic,
            "fetched_utc": utc_now(),
            "info": {"name": info.get("name"), "categories": info.get("categories"), "tags": info.get("tags")},
        }
