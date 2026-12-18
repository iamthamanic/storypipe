"""Cartoon / toon style presets measured from an approved series background ref.

Colors and stroke widths are extracted from an existing starter background
(pharma_lab-style flat toon). This module does NOT invent a design sign-off — outputs remain
HUMAN APPROVAL PENDING until a human marks VISUAL PASS.
"""
from __future__ import annotations

from .status import ReviewStatus

# Measured palette from a flat-toon lab background SVG in a production series library (2026-12).
MEASURED_PHARMA_LAB_REF = {
    "ref_path": "library/starter/backgrounds/pharma_lab/back.svg",
    "fills": ["#b7c5c1", "#8e9da0", "#d7ded6", "#68878b", "#7c8e8d", "#dbead7"],
    "stroke": "#302c32",
    "stroke_width_main": 5,
    "stroke_width_guide": 7,
    "corner_radius": 8,
    "frame": [1080, 1920],
    "status": ReviewStatus.HUMAN_APPROVAL_PENDING.value,
    "note": "Palette/stroke measured from existing series SVG; not a new creative approval",
}

STYLE_PRESETS = {
    "pharma_lab_measured": MEASURED_PHARMA_LAB_REF,
    "flat_toon": {
        **MEASURED_PHARMA_LAB_REF,
        "id": "flat_toon",
        "description": "Flat toon fills + dark outline (measured lab/office language)",
    },
}


def get_style(style_id: str = "flat_toon") -> dict:
    from ..errors import StoryPipeError

    if style_id not in STYLE_PRESETS:
        raise StoryPipeError("ENV_STYLE", f"unknown style {style_id!r}; known={sorted(STYLE_PRESETS)}")
    return dict(STYLE_PRESETS[style_id])