"""Screen-time and speaking-coverage metrics package."""
from __future__ import annotations

from .metrics import (
    AUDIO_CHANNELS as AUDIO_CHANNELS,
    CHECKED_CHANNELS as CHECKED_CHANNELS,
    CUT_INDEX_BASE as CUT_INDEX_BASE,
    DECLARED as DECLARED,
    DIAGNOSTIC_CHANNELS as DIAGNOSTIC_CHANNELS,
    HUMAN_STAGES as HUMAN_STAGES,
    KINDS as KINDS,
    KIND_CHANNELS as KIND_CHANNELS,
    ON_TARGET_MIN as ON_TARGET_MIN,
    VISUAL_CHANNELS as VISUAL_CHANNELS,
    exclusive_on_target_share as exclusive_on_target_share,
    figure_alpha as figure_alpha,
    figure_on_target_share as figure_on_target_share,
    figure_states as figure_states,
)
from .planner import (
    _counts as _counts,
    _stages as _stages,
    apply_visibility as apply_visibility,
    planned_coverage as planned_coverage,
)
