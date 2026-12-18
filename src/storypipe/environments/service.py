"""Environment Library service — CLI + agent-first API.

Wraps EnvironmentStore (Source→Asset→Template→Location→Instance→Shot) and the Three.js
render path. Also exposes plural `environments.*` helpers for adapter search/fetch.
"""
from __future__ import annotations

import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..errors import StoryPipeError
from ..library import Library
from ..project import Project
from ..util import check_id, load_json, save_json, utc_now
from .builder import build_backdrop_layers, list_builder_subtypes, write_template_svgs
from .camera_presets import CAMERA_PRESETS, LIGHTING, PRESETS, get_camera_preset
from .continuity import check_continuity, create_scene_instance
from .import_pipeline import import_manual_zip, import_polyhaven_models
from .lighting_presets import LIGHTING_PRESETS, get_lighting_preset
from .materialize import materialize_all_locations, materialize_location
from .production import (
    bake_background_plate,
    batch_reference_renders,
    create_series_location,
    ensure_mandatory_sets,
    katulu_test_episode_plan,
)
from .registry import EnvRegistry
from .render import render_frame
from .review_package import build_html_review_package
from .scene_builder import PRESET_ASSETS, build_template
from .soft_raster import render_glb_png
from .sources import list_adapters
from .status import STATUS_VOCABULARY
from .store import EnvironmentStore
from .style import STYLE_PRESETS, get_style
from .taxonomy import TAXONOMY


class EnvironmentService:
    def __init__(self, project: Project):
        self.project = project
        self.store = EnvironmentStore(project)
        self.store.ensure_layout()
        self.registry = EnvRegistry.for_project(project)

    # ---- store / CLI (singular `environment`) --------------------------
    def search(self, query: str = "", *, layer: str = "assets", category: str | None = None, limit: int = 50) -> dict:
        items = self.store.search(layer=layer, query=query, category=category, limit=limit)
        return {"layer": layer, "count": len(items), "items": items}

    def inspect(self, layer: str, obj_id: str) -> dict:
        return self.store.get_doc(layer, obj_id)

    def import_polyhaven(self, names: list[str], *, resolution: str = "1k") -> dict:
        if not names:
            raise StoryPipeError("USAGE", "import polyhaven needs asset names")
        return import_polyhaven_models(self.store, names, resolution=resolution)

    def import_zip(self, path: str, *, source_id: str, license_id: str = "CC0") -> dict:
        return import_manual_zip(self.store, Path(path), source_id=source_id, license_id=license_id)

    def build_preset(self, preset: str) -> dict:
        if preset not in PRESET_ASSETS:
            raise StoryPipeError("ENV_TEMPLATE", f"unknown preset {preset}; known={sorted(PRESET_ASSETS)}")
        meta = PRESET_ASSETS[preset]
        # Prefer already-imported assets matching preset names
        existing = []
        for name in meta["assets"]:
            aid = f"env_ph_{name.lower()}"
            if aid in self.store.registry.get("assets", {}):
                existing.append(aid)
        if len(existing) < len(set(meta["assets"])):
            imported = import_polyhaven_models(self.store, meta["assets"])
            existing = imported["assets"]
        doc = build_template(preset, asset_ids=existing)
        return self.store.put_template(doc)

    def create_location(self, template_id: str, location_id: str, title: str | None = None, **kwargs) -> dict:
        """CLI signature: create_location(template_id, location_id, title).

        Also accepts agent-first kwargs template= / background_id= via create_location_agent.
        """
        # Agent-first overload: first arg is location_id when template= kw present historically
        if "template" in kwargs or kwargs.get("background_id") is not None or kwargs.get("series_id") is not None:
            return self.create_location_agent(template_id, kwargs.get("template") or location_id,
                                             background_id=kwargs.get("background_id"),
                                             series_id=kwargs.get("series_id"))
        return create_series_location(
            self.store, template_id=template_id, location_id=location_id, title=title or location_id,
        )

    def create_location_agent(self, location_id: str, template_id: str, background_id: str | None = None,
                              series_id: str | None = None) -> dict:
        series_id = series_id or self.project.data.get("name") or "series"
        background_id = background_id or location_id
        # Ensure SVG template exists in EnvRegistry path for materialize
        if template_id not in [r["id"] for r in self.registry.list("templates")]:
            # try store template → SVG backdrop
            try:
                st = self.store.get_doc("templates", template_id)
                subtype = "office"
                tax = "INTERIOR"
                cat = (st.get("category") or "")
                if cat in ("downtown", "residential", "park"):
                    tax, subtype = "EXTERIOR", "street" if cat != "park" else "park"
                elif cat == "living_room":
                    subtype = "home"
                elif cat == "executive_office":
                    subtype = "office"
                self.create_template(template_id, tax, subtype)
            except StoryPipeError:
                self.create_template(template_id, "INTERIOR", "office")
        loc = self.registry.register_location(
            location_id, template_id=template_id, series_id=series_id, background_id=background_id,
        )
        mat = materialize_location(self.project, self.registry, location_id)
        # Mirror into store locations for production_sheet
        create_series_location(self.store, template_id=template_id, location_id=location_id, title=location_id)
        return {"location": loc, "materialize": mat}

    def create_instance(self, location_id: str, episode_id: str, scene_id: str, instance_id: str) -> dict:
        return create_scene_instance(
            self.store,
            location_id=location_id,
            episode_id=episode_id,
            scene_id=scene_id,
            instance_id=instance_id,
        )

    def render(self, template_id: str, *, camera: str = "wide", lighting: str = "afternoon", out: str | None = None) -> dict:
        tpl = self.store.get_doc("templates", template_id)
        out_path = Path(out) if out else self.store.cache_root / "renders" / f"{template_id}_{camera}_{lighting}.png"
        return render_frame(self.store, tpl, camera=camera, lighting=lighting, out=out_path)

    def validate_registry(self) -> dict:
        reg = self.store.registry
        errors = []
        for layer in ("assets", "templates", "locations", "instances"):
            for oid, meta in (reg.get(layer) or {}).items():
                p = self.project.root / meta["path"]
                if not p.is_file():
                    errors.append({"layer": layer, "id": oid, "error": "missing_file"})
                else:
                    try:
                        load_json(p)
                    except Exception as e:
                        errors.append({"layer": layer, "id": oid, "error": str(e)})
        return {"status": "ok" if not errors else "failed", "errors": errors, "stats": reg.get("stats")}

    def e2e_bootstrap(self) -> dict:
        """Import 5 mandatory sets, bake backgrounds, ≥30 reference renders, Katulu 3-scene plan + HTML pack."""
        presets = ensure_mandatory_sets(self.store)
        templates = {k: v["template_id"] for k, v in presets.items()}
        # Series locations for Katulu
        loc_map = {}
        for preset, tid in templates.items():
            lid = f"katulu_{preset}"
            create_series_location(self.store, template_id=tid, location_id=lid, title=preset.replace("_", " "))
            loc_map[preset] = lid
        # Bake a few plates into library backgrounds (compose path)
        lib = Library(self.project.path("library"), self.project)
        bakes = []
        for preset, tid in list(templates.items())[:3]:
            try:
                bakes.append(bake_background_plate(
                    self.store, lib, template_id=tid, background_id=loc_map[preset],
                    camera="wide", lighting=PRESET_ASSETS[preset]["lighting_default"],
                ))
            except StoryPipeError as e:
                bakes.append({"preset": preset, "error": e.code, "message": e.message, "technical_status": "BLOCKED"})

        ref_dir = self.project.path("cache") / "env" / "reference_renders"
        renders = batch_reference_renders(self.store, templates, ref_dir)
        # Pad to ≥30 with extra camera/lighting combos if needed
        if sum(1 for r in renders if r.get("output") and not r.get("error")) < 30:
            cams = list(PRESETS.keys())
            lights = list(LIGHTING.keys())
            for preset, tid in templates.items():
                tpl = self.store.get_doc("templates", tid)
                for cam in cams:
                    for lit in lights:
                        if sum(1 for r in renders if r.get("output") and not r.get("error")) >= 30:
                            break
                        out = ref_dir / f"extra_{preset}_{cam}_{lit}.png"
                        if out.is_file():
                            continue
                        try:
                            renders.append(render_frame(self.store, tpl, camera=cam, lighting=lit, out=out))
                        except Exception as e:
                            renders.append({"error": str(e), "camera": cam, "lighting": lit, "technical_status": "FAIL"})
                    if sum(1 for r in renders if r.get("output") and not r.get("error")) >= 30:
                        break

        ok_renders = [r for r in renders if r.get("output") and Path(r["output"]).is_file()]
        # Katulu plan
        plan = katulu_test_episode_plan({
            "investor_office": loc_map.get("office_modern", "katulu_office_modern"),
            "downtown": loc_map.get("downtown", "katulu_downtown"),
        })
        plan_path = self.project.root / "episodes" / "ENVLIB_KATULU_TEST.plan.json"
        plan_path.parent.mkdir(parents=True, exist_ok=True)
        save_json(plan_path, plan)

        matrix = []
        for preset, tid in templates.items():
            matrix.append({
                "id": tid, "layer": "template", "status": "TECHNICAL PASS",
                "notes": f"preset={preset}; visual HUMAN APPROVAL PENDING",
            })
        for r in ok_renders:
            matrix.append({
                "id": Path(r["output"]).name, "layer": "render",
                "status": r.get("technical_status", "TECHNICAL PASS"),
                "notes": f"{r.get('camera')}/{r.get('lighting')}; {r.get('review_status', 'NOT_REVIEWED')}",
            })
        # G06 honesty
        matrix.append({
            "id": "G06_grip", "layer": "hand_system", "status": "BLOCKED",
            "notes": "Environment library does not claim G06 grip; leave Hand/Contact work untouched",
        })

        metrics = {
            "presets": len(presets),
            "templates": len(templates),
            "locations": len(loc_map),
            "imports": self.store.registry.get("stats", {}),
            "reference_render_count": len(ok_renders),
            "bake_count": len([b for b in bakes if "error" not in b]),
            "bake_failures": [b for b in bakes if "error" in b],
            "cache": {"root": str(self.store.cache_root)},
            "utc": utc_now(),
        }
        review = build_html_review_package(
            self.project.path("cache") / "env" / "review_package",
            title="StoryPipe Environment Library Review",
            matrix=matrix,
            render_paths=[r["output"] for r in ok_renders],
            metrics=metrics,
            katulu={"plan": str(plan_path), "episode_id": plan["episode_id"], "blocks": len(plan["blocks"])},
        )
        return {
            "presets": list(presets.keys()),
            "templates": templates,
            "locations": loc_map,
            "bakes": bakes,
            "reference_render_count": len(ok_renders),
            "reference_render_dir": str(ref_dir),
            "reference_renders": [r["output"] for r in ok_renders],
            "katulu_plan": str(plan_path),
            "review_package": review,
            "metrics": metrics,
            "status_matrix": matrix,
            "g06": "BLOCKED — not in env-library scope",
        }

    # ---- agent-first plural `environments` -----------------------------
    def sources_list(self) -> dict:
        adapters = list_adapters()
        return {
            "adapters": [
                {"id": a.id, "name": a.display_name, "license": a.license_default, "homepage": a.homepage}
                for a in adapters.values()
            ],
            "taxonomy": TAXONOMY,
            "status_vocabulary": STATUS_VOCABULARY,
            "store_adapters": ["polyhaven", "zip"],
        }

    def sources_search(self, adapter_id: str, query: str = "", limit: int = 20) -> dict:
        adapters = list_adapters()
        if adapter_id not in adapters:
            raise StoryPipeError("ENV_SOURCE", f"unknown adapter {adapter_id}; known={sorted(adapters)}")
        items = adapters[adapter_id]().search(query, limit=limit)
        return {"adapter": adapter_id, "count": len(items), "items": items}

    def sources_fetch(self, adapter_id: str, asset_id: str, **kwargs) -> dict:
        adapters = list_adapters()
        if adapter_id not in adapters:
            raise StoryPipeError("ENV_SOURCE", f"unknown adapter {adapter_id}")
        dest = self.registry.cache.root / "downloads" / adapter_id
        result = adapters[adapter_id]().fetch(asset_id, dest, **kwargs)
        primary = Path(result["primary_path"])
        source_key = f"{adapter_id}:{asset_id}"
        cas = self.registry.ingest_glb_to_cas(primary, source_key=source_key, license_meta=result["license"])
        source_doc = self.registry.register_source(
            check_id(f"{adapter_id}_{asset_id}".replace(".", "_")[:90], "source_id"),
            {**result, "source_adapter": adapter_id, "cas_sha256": cas["sha256"], "remote_id": asset_id},
        )
        return {"fetch": {k: v for k, v in result.items() if k != "files"}, "cas": cas, "source": source_doc,
                "cache_stats": self.registry.cache.stats()}

    def create_template(self, template_id: str, taxonomy: str, subtype: str, style_id: str = "katulu_toon") -> dict:
        built = build_backdrop_layers(template_id=template_id, taxonomy=taxonomy, subtype=subtype, style_id=style_id,
                                      title=template_id)
        written = write_template_svgs(built, self.registry.root / "templates" / template_id)
        doc = self.registry.register_template(template_id, {
            "taxonomy": taxonomy, "subtype": subtype, "style_id": style_id,
            "svg_paths": written, "semantics": built["semantics"],
            "builder": {"builder": built["builder"], "furniture": built["furniture"]},
        })
        return {"template": doc, "svg": written}

    def create_scene(self, scene_id: str, location_id: str, episode_id: str) -> dict:
        return {"scene": self.registry.instantiate_scene(scene_id, location_id=location_id, episode_id=episode_id)}

    def create_shot(self, shot_id: str, scene_id: str, camera_preset: str, lighting_preset: str = "katulu_lab_flat") -> dict:
        if camera_preset not in CAMERA_PRESETS and camera_preset not in PRESETS:
            get_camera_preset(camera_preset)
        get_lighting_preset(lighting_preset) if lighting_preset in LIGHTING_PRESETS else None
        return {"shot": self.registry.instantiate_shot(shot_id, scene_id=scene_id, camera_preset=camera_preset,
                                                       lighting_preset=lighting_preset)}

    def register_asset_from_source(self, asset_id: str, source_id: str, taxonomy: str, subtype: str) -> dict:
        src = self.registry.get("sources", source_id)
        cas = src.get("cas_sha256")
        if not cas:
            raise StoryPipeError("ENV_ASSET", f"source {source_id} has no cas_sha256")
        preview_dir = self.registry.root / "previews"
        preview_dir.mkdir(exist_ok=True)
        glb = self.registry.cache.get(cas)
        light = get_lighting_preset("katulu_lab_flat")
        prev = render_glb_png(glb, preview_dir / f"{asset_id}.png",
                              fill_rgb=tuple(light["fill_rgb"]), stroke_rgb=tuple(light["stroke_rgb"]))
        doc = self.registry.register_asset(
            asset_id, source_id=source_id, taxonomy=taxonomy, subtype=subtype, cas_sha256=cas,
            preview_rel=str(Path(prev["path"]).relative_to(self.registry.root)),
        )
        return {"asset": doc, "preview": prev}

    def render_shot_plate(self, shot_id: str, out_dir: Path | None = None) -> dict:
        shot = self.registry.get("shots", shot_id)
        scene = self.registry.get("scenes", shot["scene_id"])
        loc = self.registry.get("locations", scene["location_id"])
        out_dir = Path(out_dir or (self.project.path("cache") / "environments" / "plates"))
        out_dir.mkdir(parents=True, exist_ok=True)
        lib = self.project.path("library")
        back = lib / f"environments/{loc['id']}/back.svg"
        if not back.is_file():
            materialize_location(self.project, self.registry, loc["id"])
        dest = out_dir / f"{shot_id}_back.svg"
        dest.write_bytes(back.read_bytes())
        return {"shot_id": shot_id, "kind": "svg_backdrop", "path": str(dest), "background": shot["background"]}

    def catalog(self) -> dict:
        return {
            "store": self.store.registry.get("stats"),
            "layers": {k: self.registry.list(k) for k in ("sources", "assets", "templates", "locations", "scenes", "shots")},
            "cache": self.registry.cache.stats(),
            "presets": {
                "cameras": sorted(set(CAMERA_PRESETS) | set(PRESETS)),
                "lighting": sorted(set(LIGHTING_PRESETS) | set(LIGHTING)),
                "styles": sorted(STYLE_PRESETS),
                "builder_subtypes": list_builder_subtypes(),
                "scene_presets": sorted(PRESET_ASSETS),
            },
            "utc": utc_now(),
        }

    def continuity(self, location_id: str | None = None) -> dict:
        return check_continuity(self.registry, location_id=location_id)

    def materialize(self, location_id: str | None = None) -> dict:
        if location_id:
            return materialize_location(self.project, self.registry, location_id)
        return materialize_all_locations(self.project, self.registry)


class StudioHTTPServer:
    """Minimal read-only studio for environment catalog + renders."""

    def __init__(self, project: Project):
        self.project = project
        self.svc = EnvironmentService(project)
        engine_root = Path(__file__).resolve().parents[3]
        self.studio_dir = engine_root / "studio"
        self.cache_dir = project.path("cache") / "env"

    def run(self, host: str, port: int):
        svc = self.svc
        studio_dir = self.studio_dir
        cache_dir = self.cache_dir
        project_root = self.project.root

        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(studio_dir), **kwargs)

            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path == "/api/environments/catalog":
                    body = json.dumps(svc.catalog()).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if parsed.path.startswith("/cache/"):
                    rel = parsed.path[len("/cache/"):]
                    target = (cache_dir / rel).resolve()
                    if not str(target).startswith(str(cache_dir.resolve())) or not target.is_file():
                        self.send_error(404)
                        return
                    data = target.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png" if target.suffix == ".png" else "application/octet-stream")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                return super().do_GET()

            def log_message(self, fmt, *args):
                return

        httpd = ThreadingHTTPServer((host, port), Handler)
        return httpd
