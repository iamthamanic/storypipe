"""Environment registry: Source → Asset → Template → Series Location → Scene/Shot Instance.

Stored under <project>/environments/ as JSON documents + small SVG previews. Binary GLBs
live only in the content-addressed cache.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..errors import StoryPipeError
from ..util import check_id, dump_json, load_json, save_json, sha_file, sha_json, utc_now
from .cache import EnvCache
from .convert import ensure_glb, glb_header_info
from .license import assert_cc0
from .semantics import validate_semantics
from .status import ReviewStatus, normalize_status
from .taxonomy import validate_taxonomy


LAYER_DIRS = {
    "sources": "sources",
    "assets": "assets",
    "templates": "templates",
    "locations": "locations",
    "scenes": "scenes",
    "shots": "shots",
}


class EnvRegistry:
    def __init__(self, root: Path, cache: EnvCache):
        self.root = Path(root).resolve()
        self.cache = cache
        self.root.mkdir(parents=True, exist_ok=True)
        for d in LAYER_DIRS.values():
            (self.root / d).mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.root / "manifest.json"
        if not self.manifest_path.is_file():
            save_json(self.manifest_path, {
                "schema": "storypipe.environment_registry/1",
                "created_utc": utc_now(),
                "counts": {k: 0 for k in LAYER_DIRS},
            })

    @classmethod
    def for_project(cls, project) -> "EnvRegistry":
        root = project.opt_path("environments", "environments")
        return cls(root, EnvCache.for_project(project))

    def _path(self, layer: str, eid: str) -> Path:
        check_id(eid, f"{layer}_id")
        if layer not in LAYER_DIRS:
            raise StoryPipeError("ENV_REGISTRY", f"unknown layer {layer}")
        return self.root / LAYER_DIRS[layer] / f"{eid}.json"

    def _save(self, layer: str, eid: str, doc: dict) -> dict:
        p = self._path(layer, eid)
        doc = dict(doc)
        doc["id"] = eid
        doc["updated_utc"] = utc_now()
        doc["doc_sha256"] = sha_json({k: v for k, v in doc.items() if k != "doc_sha256"})
        save_json(p, doc)
        self._bump(layer)
        return doc

    def _bump(self, layer: str):
        m = load_json(self.manifest_path)
        m["counts"][layer] = len(list((self.root / LAYER_DIRS[layer]).glob("*.json")))
        m["updated_utc"] = utc_now()
        save_json(self.manifest_path, m)

    def get(self, layer: str, eid: str) -> dict:
        p = self._path(layer, eid)
        if not p.is_file():
            raise StoryPipeError("ENV_NOT_FOUND", f"{layer}/{eid} not found")
        return load_json(p)

    def list(self, layer: str) -> list[dict]:
        d = self.root / LAYER_DIRS[layer]
        rows = []
        for p in sorted(d.glob("*.json")):
            doc = load_json(p)
            rows.append({"id": doc.get("id", p.stem), "kind": doc.get("kind"), "status": doc.get("status"),
                         "taxonomy": doc.get("taxonomy"), "path": str(p)})
        return rows

    # ---- layer writers -------------------------------------------------
    def register_source(self, source_id: str, payload: dict) -> dict:
        lic = assert_cc0(payload.get("license") if isinstance(payload.get("license"), dict)
                         else {"license": payload.get("license", "CC0-1.0")}, context=source_id)
        doc = {
            "kind": "environment.source_asset",
            "schema": "storypipe.environment_source/1",
            "source_adapter": payload.get("source_adapter") or payload.get("source"),
            "remote_id": payload.get("remote_id") or payload.get("asset_id"),
            "license": payload.get("license") if isinstance(payload.get("license"), dict) else {"license": lic},
            "files": payload.get("files") or [],
            "primary_path": payload.get("primary_path"),
            "cas_sha256": payload.get("cas_sha256"),
            "meta": payload.get("info") or payload.get("meta") or {},
            "status": ReviewStatus.TECHNICAL_PASS.value if payload.get("cas_sha256") else ReviewStatus.PARTIAL.value,
        }
        return self._save("sources", source_id, doc)

    def register_asset(self, asset_id: str, *, source_id: str, taxonomy: str, subtype: str,
                       cas_sha256: str, format: str = "glb", semantics: dict | None = None,
                       preview_rel: str | None = None) -> dict:
        validate_taxonomy(taxonomy, subtype)
        src = self.get("sources", source_id)
        info = glb_header_info(self.cache.get(cas_sha256)) if format == "glb" else {}
        doc = {
            "kind": "environment.asset",
            "schema": "storypipe.environment_asset/1",
            "source_id": source_id,
            "source_doc_sha256": src.get("doc_sha256"),
            "taxonomy": taxonomy,
            "subtype": subtype,
            "format": format,
            "cas_sha256": cas_sha256,
            "glb_info": info,
            "semantics": validate_semantics(semantics or {}),
            "preview": preview_rel,
            "version": f"r1+{cas_sha256[:12]}",
            "status": ReviewStatus.TECHNICAL_PASS.value,
        }
        return self._save("assets", asset_id, doc)

    def register_template(self, template_id: str, payload: dict) -> dict:
        validate_taxonomy(payload["taxonomy"], payload.get("subtype"))
        doc = {
            "kind": "environment.template",
            "schema": "storypipe.environment_template/1",
            "taxonomy": payload["taxonomy"],
            "subtype": payload.get("subtype"),
            "style_id": payload.get("style_id", "katulu_toon"),
            "slots": payload.get("slots") or [],
            "asset_ids": payload.get("asset_ids") or [],
            "builder": payload.get("builder"),
            "svg_paths": payload.get("svg_paths") or {},
            "semantics": validate_semantics(payload.get("semantics") or {}),
            "status": payload.get("status") or ReviewStatus.HUMAN_APPROVAL_PENDING.value,
        }
        return self._save("templates", template_id, doc)

    def register_location(self, location_id: str, *, template_id: str, series_id: str,
                          background_id: str, view: str = "establishing",
                          continuity_key: str | None = None) -> dict:
        tmpl = self.get("templates", template_id)
        doc = {
            "kind": "environment.series_location",
            "schema": "storypipe.series_location/1",
            "series_id": series_id,
            "template_id": template_id,
            "template_doc_sha256": tmpl.get("doc_sha256"),
            "background_id": background_id,  # binds into library.manifest backgrounds
            "default_view": view,
            "continuity_key": continuity_key or f"{series_id}:{location_id}",
            "taxonomy": tmpl.get("taxonomy"),
            "subtype": tmpl.get("subtype"),
            "status": ReviewStatus.HUMAN_APPROVAL_PENDING.value,
        }
        return self._save("locations", location_id, doc)

    def instantiate_scene(self, scene_id: str, *, location_id: str, episode_id: str,
                          overrides: dict | None = None) -> dict:
        loc = self.get("locations", location_id)
        doc = {
            "kind": "environment.scene_instance",
            "schema": "storypipe.scene_instance/1",
            "location_id": location_id,
            "location_doc_sha256": loc.get("doc_sha256"),
            "episode_id": episode_id,
            "background": {"id": loc["background_id"], "view": loc.get("default_view", "establishing")},
            "overrides": overrides or {},
            "isolation": {"scene_id": scene_id, "parent_location": location_id},
            "status": ReviewStatus.NOT_REVIEWED.value,
        }
        return self._save("scenes", scene_id, doc)

    def instantiate_shot(self, shot_id: str, *, scene_id: str, camera_preset: str,
                         lighting_preset: str = "katulu_lab_flat",
                         asset_versions: dict | None = None) -> dict:
        scene = self.get("scenes", scene_id)
        doc = {
            "kind": "environment.shot_instance",
            "schema": "storypipe.shot_instance/1",
            "scene_id": scene_id,
            "scene_doc_sha256": scene.get("doc_sha256"),
            "camera_preset": camera_preset,
            "lighting_preset": lighting_preset,
            "background": dict(scene["background"]),
            "asset_versions": asset_versions or {},
            "isolation": {"shot_id": shot_id, "parent_scene": scene_id},
            "status": ReviewStatus.NOT_REVIEWED.value,
        }
        return self._save("shots", shot_id, doc)

    def set_status(self, layer: str, eid: str, status: str) -> dict:
        doc = self.get(layer, eid)
        doc["status"] = normalize_status(status)
        return self._save(layer, eid, doc)

    def ingest_glb_to_cas(self, path: Path, *, source_key: str, license_meta: dict) -> dict:
        assert_cc0(license_meta if "license" in license_meta else {"license": license_meta.get("spdx", "CC0-1.0")})
        work = self.cache.root / "work"
        work.mkdir(exist_ok=True)
        try:
            converted = ensure_glb(Path(path), work / source_key.replace("/", "_"))
        except StoryPipeError as e:
            data = Path(path).read_bytes() if Path(path).is_file() else None
            self.cache.quarantine(source_key.replace("/", "_")[:80], e.code, {"message": e.message}, data=data)
            raise
        rec = self.cache.put_file(Path(converted["path"]), meta={
            "source_key": source_key,
            "license": license_meta,
            "convert": converted,
            "mime": "model/gltf-binary",
        })
        link = self.cache.link_source(source_key, rec["sha256"])
        glb_header_info(self.cache.get(rec["sha256"]))
        return {**rec, **link}
