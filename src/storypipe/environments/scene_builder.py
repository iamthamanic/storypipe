"""Deterministic scene presets → hybrid 3D templates."""
from __future__ import annotations

import hashlib

from ..util import utc_now
from .semantics import default_room_semantics, validate_semantics

PRESET_ASSETS = {
    "office_modern": {
        "category": "office",
        "taxonomy": "INTERIOR",
        "subtype": "office",
        "lighting_default": "interior_day",
        "shell": {"type": "interior_box", "size_m": [7.0, 3.0, 6.0]},
        "assets": ["metal_office_desk", "GreenChair_01", "desk_lamp_arm_01"],
        "placements": [
            {"asset": "metal_office_desk", "position": [0.0, 0.0, -1.0], "rotation_y_deg": 0},
            {"asset": "GreenChair_01", "position": [-1.0, 0.0, 0.2], "rotation_y_deg": 0},
            {"asset": "GreenChair_01", "position": [1.0, 0.0, 0.2], "rotation_y_deg": 180},
            {"asset": "desk_lamp_arm_01", "position": [0.8, 0.75, -0.8], "rotation_y_deg": 0},
        ],
    },
    "living_room": {
        "category": "living_room",
        "taxonomy": "INTERIOR",
        "subtype": "home",
        "lighting_default": "afternoon",
        "shell": {"type": "interior_box", "size_m": [6.5, 3.0, 5.5]},
        "assets": ["Sofa_01", "CoffeeTable_01", "ArmChair_01"],
        "placements": [
            {"asset": "ArmChair_01", "position": [1.5, 0.0, 3.0], "rotation_y_deg": 25},
            {"asset": "Ottoman_01", "position": [2.8, 0.0, 3.5], "rotation_y_deg": 0},
            {"asset": "CoffeeTable_01", "position": [3.2, 0.0, 2.5], "rotation_y_deg": 10},
            {"asset": "ClassicConsole_01", "position": [5.8, 0.0, 1.0], "rotation_y_deg": -90},
        ],
    },
    "downtown": {
        "category": "downtown",
        "taxonomy": "EXTERIOR",
        "subtype": "street",
        "lighting_default": "afternoon",
        "shell": {"type": "exterior_ground"},
        "assets": ["modular_street_seating", "street_lamp_01", "street_lamp_02", "fir_tree_01"],
        "placements": [
            {"asset": "CashRegister_01", "position": [-1.5, 0.0, 2.0], "rotation_y_deg": 40},
            {"asset": "Lantern_01", "position": [0.8, 0.0, 1.2], "rotation_y_deg": 0},
            {"asset": "Barrel_01", "position": [2.2, 0.0, 3.5], "rotation_y_deg": 15},
            {"asset": "boulder_01", "position": [-2.5, 0.0, 4.0], "rotation_y_deg": 30},
        ],
    },
    "residential_street": {
        "category": "residential",
        "taxonomy": "EXTERIOR",
        "subtype": "street",
        "lighting_default": "morning",
        "shell": {"type": "exterior_ground"},
        "assets": ["modular_street_seating", "street_lamp_01", "dead_tree_trunk", "grass_medium_01"],
        "placements": [
            {"asset": "WetFloorSign_01", "position": [0.5, 0.0, 2.5], "rotation_y_deg": -20},
            {"asset": "Lantern_01", "position": [2.0, 0.0, 1.0], "rotation_y_deg": 10},
            {"asset": "coast_land_rocks_02", "position": [-1.8, 0.0, 3.8], "rotation_y_deg": 45},
            {"asset": "bananas", "position": [1.2, 0.0, 4.2], "rotation_y_deg": 0},
        ],
    },
    "park_forest": {
        "category": "park",
        "taxonomy": "EXTERIOR",
        "subtype": "park",
        "lighting_default": "overcast",
        "shell": {"type": "exterior_ground"},
        "assets": ["fir_tree_01", "grass_medium_01", "grass_medium_02", "wild_rooibos_bush"],
        "placements": [
            {"asset": "boulder_01", "position": [-1.0, 0.0, 2.0], "rotation_y_deg": 0},
            {"asset": "bananas", "position": [1.5, 0.0, 1.5], "rotation_y_deg": 20},
            {"asset": "bark_debris_01", "position": [0.2, 0.0, 3.5], "rotation_y_deg": 55},
            {"asset": "celandine_01", "position": [2.5, 0.0, 4.0], "rotation_y_deg": -15},
        ],
    },
}


def _stable_template_id(preset: str, asset_ids: list[str]) -> str:
    payload = f"{preset}|{'|'.join(sorted(asset_ids))}"
    return f"tpl_{preset}_{hashlib.sha256(payload.encode()).hexdigest()[:10]}"


def build_template(preset: str, *, asset_ids: list[str]) -> dict:
    meta = PRESET_ASSETS[preset]
    id_map = {aid.replace("env_ph_", ""): aid for aid in asset_ids}
    # also map polyhaven names
    for aid in asset_ids:
        if aid.startswith("env_ph_"):
            id_map[aid[len("env_ph_"):]] = aid
    objects = []
    for plc in meta["placements"]:
        key = plc["asset"]
        aid = id_map.get(key) or f"env_ph_{key.lower()}"
        objects.append({
            "asset_id": aid,
            "source_asset_id": key,
            "position": plc["position"],
            "rotation_y_deg": plc.get("rotation_y_deg", 0),
            "scale": plc.get("scale", 1.0),
        })
    sem = default_room_semantics(width=meta["shell"].get("size_m", [6, 3, 5])[0],
                                 depth=meta["shell"].get("size_m", [6, 3, 5])[2]
                                 if meta["shell"].get("type") == "interior_box" else 8.0)
    if meta["taxonomy"] == "EXTERIOR":
        sem = validate_semantics({
            "walkable": [{"id": "ground", "polygon": [[-8, -8], [8, -8], [8, 8], [-8, 8]], "y": 0.0}],
            "camera_anchor": [{"id": "establishing", "xyz": [0, 1.6, 8], "look_at": [0, 1.2, 0]}],
            "spawn": [{"id": "actor_a", "xyz": [0, 0, 3]}, {"id": "actor_b", "xyz": [1.2, 0, 3]}],
        })
    tid = _stable_template_id(preset, asset_ids)
    body = {
        "preset": preset,
        "category": meta["category"],
        "taxonomy": meta["taxonomy"],
        "subtype": meta["subtype"],
        "shell": meta["shell"],
        "objects": objects,
        "semantics": sem,
        "default_lighting": meta["lighting_default"],
    }
    return {
        "schema_version": "1.0",
        "layer": "environment_template",
        "id": tid,
        "template_id": tid,
        "preset": preset,
        "category": meta["category"],
        "taxonomy": meta["taxonomy"],
        "subtype": meta["subtype"],
        "style_id": "katulu_toon",
        "shell": meta["shell"],
        "objects": objects,
        "asset_ids": list(asset_ids),
        "semantics": sem,
        "lighting_default": meta["lighting_default"],
        "body": body,
        "title": preset.replace("_", " ").title(),
        # Technical build only — never auto-approve for production final_ready / visual sign-off.
        "status": "HUMAN APPROVAL PENDING",
        "technical_status": "TECHNICAL PASS",
        "built_utc": utc_now(),
    }
