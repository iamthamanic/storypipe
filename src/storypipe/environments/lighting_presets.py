"""Lighting presets for environment soft-raster / hybrid plates."""
from __future__ import annotations

LIGHTING_PRESETS = {
    "katulu_lab_flat": {
        "description": "Flat clinical key+fill matching Katulu pharma_lab SVG values",
        "key": {"intensity": 1.0, "color": "#dbead7"},
        "fill": {"intensity": 0.55, "color": "#b7c5c1"},
        "ambient": {"intensity": 0.35, "color": "#8e9da0"},
        "fill_rgb": (120, 140, 145),
        "stroke_rgb": (48, 44, 50),
        "status": "HUMAN APPROVAL PENDING",
    },
    "office_day": {
        "description": "Cool office daylight",
        "key": {"intensity": 1.0, "color": "#e8eef2"},
        "fill": {"intensity": 0.45, "color": "#c5d0d6"},
        "ambient": {"intensity": 0.3, "color": "#9aa7ad"},
        "fill_rgb": (130, 145, 155),
        "stroke_rgb": (48, 44, 50),
        "status": "HUMAN APPROVAL PENDING",
    },
    "exterior_overcast": {
        "description": "Soft overcast exterior",
        "key": {"intensity": 0.9, "color": "#f0f2f4"},
        "fill": {"intensity": 0.6, "color": "#cfd5d8"},
        "ambient": {"intensity": 0.4, "color": "#a8b0b4"},
        "fill_rgb": (140, 150, 155),
        "stroke_rgb": (48, 44, 50),
        "status": "HUMAN APPROVAL PENDING",
    },
}


def get_lighting_preset(name: str) -> dict:
    from ..errors import StoryPipeError

    if name not in LIGHTING_PRESETS:
        raise StoryPipeError("ENV_LIGHTING", f"unknown lighting preset {name!r}; known={sorted(LIGHTING_PRESETS)}")
    return dict(LIGHTING_PRESETS[name])
