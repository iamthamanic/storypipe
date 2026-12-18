"""Environment semantics: walkable, collision, seats, grips, camera anchors."""
from __future__ import annotations

from typing import Any

from ..errors import StoryPipeError
from ..util import check_id

SEMANTIC_KINDS = frozenset({
    "walkable",
    "collision",
    "seat",
    "grip",
    "camera_anchor",
    "spawn",
    "prop_slot",
    "light_anchor",
    "occlusion",
})


def validate_semantics(semantics: dict[str, Any]) -> dict:
    if not isinstance(semantics, dict):
        raise StoryPipeError("ENV_SEMANTICS", "semantics must be an object")
    out: dict[str, Any] = {}
    for kind, items in semantics.items():
        if kind not in SEMANTIC_KINDS:
            raise StoryPipeError("ENV_SEMANTICS", f"unknown semantic kind {kind!r}; allowed={sorted(SEMANTIC_KINDS)}")
        if not isinstance(items, list):
            raise StoryPipeError("ENV_SEMANTICS", f"{kind} must be a list")
        cleaned = []
        for i, it in enumerate(items):
            if not isinstance(it, dict) or "id" not in it:
                raise StoryPipeError("ENV_SEMANTICS", f"{kind}[{i}] needs id")
            check_id(it["id"], f"{kind}.id")
            row = dict(it)
            # normalize common spatial fields
            for key in ("xy", "xyz", "bbox", "polygon", "normal"):
                if key in row and not isinstance(row[key], list):
                    raise StoryPipeError("ENV_SEMANTICS", f"{kind}.{it['id']}.{key} must be a list")
            cleaned.append(row)
        out[kind] = cleaned
    return out


def default_room_semantics(*, width: float = 6.0, depth: float = 5.0) -> dict:
    """Rule-based starter semantics for a modular rectangular room (metres, +Y up)."""
    return validate_semantics({
        "walkable": [{"id": "floor", "polygon": [[0, 0], [width, 0], [width, depth], [0, depth]], "y": 0.0}],
        "collision": [
            {"id": "wall_n", "bbox": [0, 0, 2.8, width, 0.2, 0.1]},
            {"id": "wall_s", "bbox": [0, 0, 0, width, 2.8, 0.1]},
            {"id": "wall_w", "bbox": [0, 0, 0, 0.1, 2.8, depth]},
            {"id": "wall_e", "bbox": [width, 0, 0, 0.1, 2.8, depth]},
        ],
        "seat": [{"id": "seat_main", "xyz": [width * 0.35, 0.45, depth * 0.55], "yaw_deg": 0}],
        "grip": [{"id": "counter_edge", "xyz": [width * 0.5, 1.0, depth * 0.25], "hand": "either"}],
        "camera_anchor": [
            {"id": "establishing", "xyz": [width * 0.5, 1.6, depth * 1.15], "look_at": [width * 0.5, 1.2, depth * 0.4]},
            {"id": "low_counter", "xyz": [width * 0.5, 1.1, depth * 0.9], "look_at": [width * 0.5, 1.0, depth * 0.3]},
            {"id": "over_shoulder", "xyz": [width * 0.25, 1.5, depth * 0.7], "look_at": [width * 0.55, 1.4, depth * 0.45]},
        ],
        "spawn": [{"id": "actor_a", "xyz": [width * 0.35, 0, depth * 0.55]}, {"id": "actor_b", "xyz": [width * 0.65, 0, depth * 0.55]}],
        "prop_slot": [{"id": "table_center", "xyz": [width * 0.5, 0.75, depth * 0.45]}],
        "light_anchor": [{"id": "key", "xyz": [width * 0.2, 2.4, depth * 0.3]}, {"id": "fill", "xyz": [width * 0.8, 2.2, depth * 0.6]}],
    })
