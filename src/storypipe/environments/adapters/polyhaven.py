"""Poly Haven (CC0) model importer via public API."""
from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path, PurePosixPath

from storypipe.environments.license_policy import evaluate_license
from storypipe.errors import StoryPipeError


class PolyHavenAdapter:
    provider = "polyhaven"
    base = "https://api.polyhaven.com"

    def _get(self, path: str) -> dict:
        req = urllib.request.Request(f"{self.base}{path}", headers={"User-Agent": "storypipe-environment/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            raise StoryPipeError("ENV_SOURCE_FETCH", f"Poly Haven API failed: {path}", details={"error": str(e)}) from e

    def download_bytes(self, url: str) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": "storypipe-environment/1.0"})
        with urllib.request.urlopen(req, timeout=300) as resp:
            return resp.read()

    def import_model(self, asset_name: str, *, resolution: str = "1k") -> dict:
        info = self._get(f"/info/{asset_name}")
        if info.get("type") not in (2, "model", "models"):
            cats = info.get("categories") or []
            if not any(c in cats for c in ("furniture", "nature", "collection")) and not info.get("name"):
                raise StoryPipeError("ENV_IMPORT_TYPE", f"{asset_name} is not a Poly Haven model")
        lic = evaluate_license(
            "CC0",
            source=f"polyhaven:{asset_name}",
            extra={
                "provider": "polyhaven",
                "license_url": "https://polyhaven.com/license",
                "evidence": "Poly Haven CC0 license page",
            },
        )
        files = self._get(f"/files/{asset_name}")
        gltf_res = files.get("gltf", {}).get(resolution) or files.get("gltf", {}).get("1k")
        if not gltf_res or "gltf" not in gltf_res:
            raise StoryPipeError("ENV_IMPORT_FORMAT", f"no glTF at {resolution} for {asset_name}")
        entry = gltf_res["gltf"]
        gltf_url = entry["url"]
        gltf_bytes = self.download_bytes(gltf_url)
        gltf_doc = json.loads(gltf_bytes.decode("utf-8"))
        sidecars: dict[str, bytes] = {}
        include = entry.get("include") or {}
        for rel_path, meta in include.items():
            sidecars[PurePosixPath(rel_path).name] = self.download_bytes(meta["url"])

        def remap_uri(uri: str | None) -> str | None:
            if not uri or re.match(r"^data:", uri):
                return uri
            name = PurePosixPath(uri).name
            return name if name in sidecars else uri

        for img in gltf_doc.get("images") or []:
            if "uri" in img:
                img["uri"] = remap_uri(img["uri"])
        for buf in gltf_doc.get("buffers") or []:
            if "uri" in buf:
                buf["uri"] = remap_uri(buf["uri"])
        gltf_bytes = json.dumps(gltf_doc).encode("utf-8")
        return {
            "source_id": f"polyhaven_{asset_name}",
            "provider": self.provider,
            "original_name": info.get("name") or asset_name,
            "authors": info.get("authors"),
            "source_url": f"https://polyhaven.com/a/{asset_name}",
            "download_url": gltf_url,
            "categories": info.get("categories") or [],
            "license": lic.to_dict(),
            "primary_gltf": {"filename": f"{asset_name}.gltf", "bytes": gltf_bytes},
            "sidecars": sidecars,
        }