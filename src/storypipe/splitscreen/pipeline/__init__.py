"""Splitscreen feature pipeline package."""
from __future__ import annotations

from .frames import (
    _caption_for as _caption_for,
    render_feature_frames as render_feature_frames,
)
from .stages import (
    RegionProject as RegionProject,
    align_blocks as align_blocks,
    compile_feature as compile_feature,
    mix_feature as mix_feature,
    plan_passthrough as plan_passthrough,
    region_project as region_project,
    validate_feature as validate_feature,
    voice_blocks as voice_blocks,
)
