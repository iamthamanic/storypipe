"""Camera presets for environment shot instances (vertical 1080x1920)."""
from __future__ import annotations

CAMERA_PRESETS = {
    "establishing": {
        "mode": "world",
        "anchor": "establishing",
        "description": "Full room read; matches StoryPipe director wide/world",
        "soft_raster": {"yaw_deg": 18, "pitch_deg": -12},
    },
    "low_counter": {
        "mode": "world",
        "anchor": "low_counter",
        "description": "Lower eyeline for counter / prop inserts",
        "soft_raster": {"yaw_deg": 10, "pitch_deg": -5},
    },
    "over_shoulder": {
        "mode": "group",
        "anchor": "over_shoulder",
        "description": "Dialogue OTS; pairs with director two-shot",
        "soft_raster": {"yaw_deg": 32, "pitch_deg": -8},
    },
    "insert_prop": {
        "mode": "prop",
        "anchor": "prop_slot",
        "description": "Prop insert framing (0.4.6 camera mode prop)",
        "soft_raster": {"yaw_deg": 0, "pitch_deg": -20},
    },
}


def get_camera_preset(name: str) -> dict:
    from ..errors import StoryPipeError

    if name not in CAMERA_PRESETS:
        raise StoryPipeError("ENV_CAMERA", f"unknown camera preset {name!r}; known={sorted(CAMERA_PRESETS)}")
    return dict(CAMERA_PRESETS[name])

PRESETS = {
    "establishing": {"fov_deg": 50, "position": [0, 6, 14], "target": [0, 1.2, 0]},
    "wide": {"fov_deg": 45, "position": [0, 2.2, 7], "target": [0, 1.4, 0]},
    "medium_two_shot": {"fov_deg": 40, "position": [0, 1.6, 4.5], "target": [0, 1.35, 0]},
    "close_up": {"fov_deg": 35, "position": [0, 1.5, 1.6], "target": [0, 1.45, 0]},
    "street_level": {"fov_deg": 45, "position": [1.5, 1.7, 6], "target": [0, 1.6, 0]},
}
LIGHTING = {
    "morning": {"sun_elevation_deg": 18, "sun_azimuth_deg": 95, "ambient": 0.35, "key_intensity": 1.1},
    "afternoon": {"sun_elevation_deg": 42, "sun_azimuth_deg": 210, "ambient": 0.28, "key_intensity": 1.25},
    "evening": {"sun_elevation_deg": 8, "sun_azimuth_deg": 270, "ambient": 0.22, "key_intensity": 0.85},
    "interior_day": {"sun_elevation_deg": 55, "sun_azimuth_deg": 180, "ambient": 0.45, "key_intensity": 0.75},
    "interior_evening": {"sun_elevation_deg": 5, "sun_azimuth_deg": 240, "ambient": 0.3, "key_intensity": 0.55},
    "overcast": {"sun_elevation_deg": 35, "sun_azimuth_deg": 160, "ambient": 0.5, "key_intensity": 0.45},
}
