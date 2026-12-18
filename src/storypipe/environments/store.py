"""EnvironmentStore: hybrid 3D template index (Source→Asset→Template→Location→Instance).

JSON documents under <project>/environments/hybrid/; GLBs in content-addressed cache + bundle dirs.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..errors import StoryPipeError
from ..project import Project
from ..util import atomic_write, check_id, dump_json, load_json, save_json, sha_json, utc_now
from .cache import EnvCache
from .semantics import validate_semantics


class EnvironmentStore:
    SCHEMA = "storypipe.environment_store/1"

    def __init__(self, project: Project):
        self.project = project
        self.root = project.opt_path("environments", "environments") / "hybrid"
        self.root.mkdir(parents=True, exist_ok=True)
        self.cache = EnvCache.for_project(project)
        self.cache_root = self.cache.root
        self.bundles_root = self.root / "bundles"
        self.bundles_root.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.root / "registry.json"
        self._registry: dict[str, Any] | None = None

    @property
    def registry(self) -> dict[str, Any]:
        if self._registry is None:
            self._registry = load_json(self.registry_path) if self.registry_path.is_file() else {}
        return self._registry

    def _flush_registry(self) -> None:
        reg = dict(self.registry)
        reg.setdefault("schema", self.SCHEMA)
        reg["updated_utc"] = utc_now()
        stats = {layer: len(reg.get(layer) or {}) for layer in ("assets", "templates", "locations", "instances")}
        reg["stats"] = {**stats, "cache": self.cache.stats()}
        atomic_write(self.registry_path, dump_json(reg))
        self._registry = reg

    def ensure_layout(self) -> None:
        for layer in ("assets", "templates", "locations", "instances"):
            (self.root / layer).mkdir(parents=True, exist_ok=True)
        if not self.registry_path.is_file():
            atomic_write(
                self.registry_path,
                dump_json({
                    "schema": self.SCHEMA,
                    "created_utc": utc_now(),
                    "assets": {},
                    "templates": {},
                    "locations": {},
                    "instances": {},
                    "stats": {},
                }),
            )
            self._registry = None

    def _layer_path(self, layer: str, obj_id: str) -> Path:
        if layer not in ("assets", "templates", "locations", "instances"):
            raise StoryPipeError("ENV_STORE", f"unknown layer {layer}")
        check_id(obj_id, f"{layer}_id")
        return self.root / layer / f"{obj_id}.json"

    def _register_path(self, layer: str, obj_id: str, rel_path: str) -> None:
        reg = self.registry
        reg.setdefault(layer, {})[obj_id] = {"path": rel_path, "updated_utc": utc_now()}
        self._flush_registry()

    def put_doc(self, layer: str, doc: dict) -> dict:
        oid = doc.get("id")
        if not oid:
            raise StoryPipeError("ENV_STORE", "document missing id")
        check_id(oid, f"{layer}_id")
        out = dict(doc)
        out["updated_utc"] = utc_now()
        out["doc_sha256"] = sha_json({k: v for k, v in out.items() if k != "doc_sha256"})
        p = self._layer_path(layer, oid)
        save_json(p, out)
        rel = str(p.relative_to(self.project.root))
        self._register_path(layer, oid, rel)
        return out

    def get_doc(self, layer: str, obj_id: str) -> dict:
        meta = (self.registry.get(layer) or {}).get(obj_id)
        if not meta:
            raise StoryPipeError("ENV_NOT_FOUND", f"{layer}/{obj_id} not in store index")
        p = self.project.root / meta["path"]
        if not p.is_file():
            raise StoryPipeError("ENV_NOT_FOUND", f"{layer}/{obj_id} file missing: {p}")
        return load_json(p)

    def put_template(self, doc: dict) -> dict:
        doc = dict(doc)
        doc.setdefault("kind", "environment.hybrid_template")
        doc.setdefault("schema", "storypipe.hybrid_template/1")
        if "semantics" in doc:
            doc["semantics"] = validate_semantics(doc["semantics"])
        tid = doc.get("id") or doc.get("template_id")
        if not tid:
            raise StoryPipeError("ENV_STORE", "template missing id")
        doc["id"] = tid
        doc.setdefault("template_id", tid)
        return self.put_doc("templates", doc)

    def put_asset(self, doc: dict) -> dict:
        doc = dict(doc)
        doc.setdefault("kind", "environment.hybrid_asset")
        doc.setdefault("schema", "storypipe.hybrid_asset/1")
        return self.put_doc("assets", doc)

    def put_location(self, doc: dict) -> dict:
        doc = dict(doc)
        doc.setdefault("kind", "environment.series_location")
        return self.put_doc("locations", doc)

    def put_instance(self, doc: dict) -> dict:
        doc = dict(doc)
        doc.setdefault("kind", "environment.scene_instance")
        return self.put_doc("instances", doc)

    def search(
        self,
        *,
        layer: str = "assets",
        query: str = "",
        category: str | None = None,
        limit: int = 50,
    ) -> list[dict]:
        q = (query or "").lower().strip()
        items: list[dict] = []
        for oid in sorted((self.registry.get(layer) or {}).keys()):
            try:
                doc = self.get_doc(layer, oid)
            except StoryPipeError:
                continue
            if category and doc.get("category") != category:
                continue
            hay = " ".join(
                str(doc.get(k, "")) for k in ("id", "title", "category", "source_asset_id", "preset")
            ).lower()
            if q and q not in hay:
                continue
            items.append({"id": oid, "category": doc.get("category"), "kind": doc.get("kind"), "status": doc.get("status")})
            if len(items) >= limit:
                break
        return items

    def bundle_dir_for(self, source: str, remote_id: str) -> Path:
        safe = re.sub(r"[^a-zA-Z0-9._-]+", "_", remote_id)[:80]
        d = self.bundles_root / source / safe
        d.mkdir(parents=True, exist_ok=True)
        return d