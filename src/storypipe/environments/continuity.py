"""Continuity for series locations / scene instances (store + registry paths)."""
from __future__ import annotations

import copy
from typing import Any

from ..errors import StoryPipeError
from ..util import sha_json, utc_now
from .registry import EnvRegistry


def merge_location_for_instance(location_doc: dict, *, overrides: dict | None = None) -> dict:
    """Deep-copy a series location body into an isolated scene instance payload."""
    body = copy.deepcopy(location_doc.get("body") or {})
    if overrides:
        # shallow+nested merge for lighting / prop_state / camera only
        for k, v in overrides.items():
            if isinstance(v, dict) and isinstance(body.get(k), dict):
                body[k] = {**body[k], **v}
            else:
                body[k] = copy.deepcopy(v)
    return body


def apply_prop_state(body: dict, prop_state: dict | None) -> dict:
    """Apply continuity prop placements onto instance body objects (by asset_id / slot)."""
    out = copy.deepcopy(body)
    if not prop_state:
        return out
    objs = out.setdefault("objects", [])
    by_id = {o.get("asset_id"): o for o in objs}
    for key, state in prop_state.items():
        if key in by_id and isinstance(state, dict):
            by_id[key].update(state)
        else:
            objs.append({"asset_id": key, **(state if isinstance(state, dict) else {"note": state})})
    out["prop_state"] = copy.deepcopy(prop_state)
    out["prop_state_sha256"] = sha_json(prop_state)
    return out


def create_scene_instance(
    store,
    *,
    location_id: str,
    episode_id: str,
    scene_id: str,
    instance_id: str,
    overrides: dict | None = None,
    prop_state: dict | None = None,
) -> dict:
    """Create an isolated scene instance pinned to a location document hash."""
    loc = store.get_doc("locations", location_id)
    body = merge_location_for_instance(loc, overrides=overrides)
    body = apply_prop_state(body, prop_state)
    doc = {
        "schema_version": "1.0",
        "layer": "scene_instance",
        "instance_id": instance_id,
        "location_id": location_id,
        "location_version": loc.get("version", "1"),
        "location_doc_sha256": sha_json(loc),
        "episode_id": episode_id,
        "scene_id": scene_id,
        "body": body,
        "isolation": True,
        "created_utc": utc_now(),
        "status": "NOT_REVIEWED",
    }
    return store.put_instance(doc)


def check_continuity(registry: EnvRegistry, *, location_id: str | None = None) -> dict:
    """Verify scene/shot instances pin the same location template hash and background id."""
    locations = [registry.get("locations", location_id)] if location_id else [
        registry.get("locations", r["id"]) for r in registry.list("locations")
    ]
    report = {"ok": True, "locations": [], "errors": []}
    scenes = [registry.get("scenes", r["id"]) for r in registry.list("scenes")]
    shots = [registry.get("shots", r["id"]) for r in registry.list("shots")]
    for loc in locations:
        lid = loc["id"]
        related_scenes = [s for s in scenes if s.get("location_id") == lid]
        related_shots = [sh for sh in shots if any(s["id"] == sh.get("scene_id") for s in related_scenes)]
        row = {
            "location_id": lid,
            "template_doc_sha256": loc.get("template_doc_sha256"),
            "background_id": loc.get("background_id"),
            "scenes": len(related_scenes),
            "shots": len(related_shots),
            "issues": [],
        }
        for s in related_scenes:
            if s.get("location_doc_sha256") != loc.get("doc_sha256"):
                row["issues"].append({"scene": s["id"], "code": "LOCATION_HASH_DRIFT"})
            if s.get("background", {}).get("id") != loc.get("background_id"):
                row["issues"].append({"scene": s["id"], "code": "BACKGROUND_MISMATCH"})
        for sh in related_shots:
            parent = next((s for s in related_scenes if s["id"] == sh.get("scene_id")), None)
            if parent and sh.get("background", {}).get("id") != parent.get("background", {}).get("id"):
                row["issues"].append({"shot": sh["id"], "code": "SHOT_BG_MISMATCH"})
        if row["issues"]:
            report["ok"] = False
            report["errors"].extend(row["issues"])
        report["locations"].append(row)
    return report


def assert_continuity(registry: EnvRegistry, **kwargs) -> dict:
    r = check_continuity(registry, **kwargs)
    if not r["ok"]:
        raise StoryPipeError("ENV_CONTINUITY", "continuity check failed", details=r["errors"][:50])
    return r
