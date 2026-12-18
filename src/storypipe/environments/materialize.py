"""Materialize Series Locations into the existing library backgrounds (compose path).

Does not invent a parallel render pipeline — patches library/manifest.json backgrounds
and writes SVG layers under library/environments/<location_id>/.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from ..errors import StoryPipeError
from ..library import Library
from ..util import load_json, save_json, sha_file, utc_now
from .builder import build_backdrop_layers, write_template_svgs
from .registry import EnvRegistry
from .status import ReviewStatus


def materialize_location(
    project,
    registry: EnvRegistry,
    location_id: str,
    *,
    rebuild_template: bool = False,
) -> dict:
    """Ensure location's background_id exists in the series library with hashed SVG layers."""
    loc = registry.get("locations", location_id)
    tmpl = registry.get("templates", loc["template_id"])
    lib_root = project.path("library")
    manifest_path = lib_root / "manifest.json"
    if not manifest_path.is_file():
        raise StoryPipeError("ENV_MATERIALIZE", f"library manifest missing: {manifest_path}")
    manifest = load_json(manifest_path)

    svg_dir = lib_root / "environments" / location_id
    svg_paths = tmpl.get("svg_paths") or {}
    if rebuild_template or not svg_paths.get("back") or not Path(svg_paths["back"]).is_file():
        built = build_backdrop_layers(
            template_id=tmpl["id"],
            taxonomy=tmpl["taxonomy"],
            subtype=tmpl.get("subtype") or "office",
            style_id=tmpl.get("style_id") or "katulu_toon",
            title=location_id,
        )
        written = write_template_svgs(built, registry.root / "templates" / tmpl["id"])
        tmpl = registry.register_template(tmpl["id"], {
            **tmpl,
            "svg_paths": written,
            "semantics": built["semantics"],
            "builder": built,
            "status": ReviewStatus.HUMAN_APPROVAL_PENDING.value,
        })
        svg_paths = written

    svg_dir.mkdir(parents=True, exist_ok=True)
    back_src = Path(svg_paths["back"])
    fg_src = Path(svg_paths["foreground"])
    # Prefer absolute paths from registry; also accept relative to registry root
    if not back_src.is_file():
        back_src = registry.root / svg_paths["back"]
        fg_src = registry.root / svg_paths["foreground"]
    back_rel = f"environments/{location_id}/back.svg"
    fg_rel = f"environments/{location_id}/foreground.svg"
    shutil.copy2(back_src, lib_root / back_rel)
    shutil.copy2(fg_src, lib_root / fg_rel)

    bg_id = loc["background_id"]
    view = loc.get("default_view") or "establishing"
    backgrounds = manifest.setdefault("backgrounds", {})
    entry = backgrounds.setdefault(bg_id, {"description": f"env location {location_id}", "status": "draft",
                                           "source": "storypipe.environments", "views": {}})
    entry["views"][view] = {"back": back_rel, "foreground": fg_rel}
    entry["environment"] = {
        "location_id": location_id,
        "template_id": loc["template_id"],
        "template_doc_sha256": loc.get("template_doc_sha256"),
        "back_sha256": sha_file(lib_root / back_rel),
        "foreground_sha256": sha_file(lib_root / fg_rel),
        "materialized_utc": utc_now(),
    }
    save_json(manifest_path, manifest)

    lib = Library(lib_root, project)
    index = lib.write_index()
    return {
        "location_id": location_id,
        "background_id": bg_id,
        "view": view,
        "paths": {"back": back_rel, "foreground": fg_rel},
        "hashes": entry["environment"],
        "index_assets": len(index["entries"]),
        "status": ReviewStatus.TECHNICAL_PASS.value,
        "visual_status": ReviewStatus.HUMAN_APPROVAL_PENDING.value,
    }


def materialize_all_locations(project, registry: EnvRegistry) -> dict:
    results = []
    for row in registry.list("locations"):
        results.append(materialize_location(project, registry, row["id"]))
    return {"count": len(results), "items": results}
