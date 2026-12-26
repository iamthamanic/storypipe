"""Deterministic director/planning package."""
from __future__ import annotations

from .assets import required_asset_ids as required_asset_ids
from .events import resolve_shot_events as resolve_shot_events
from .occlusion import (
    _check_combined_views as _check_combined_views, _check_grip as _check_grip,
    _check_view as _check_view, _has_prop_anchor as _has_prop_anchor,
    _prop_occlusion as _prop_occlusion, _resolve_contact as _resolve_contact,
    _secondary_fields as _secondary_fields, _view_event_span as _view_event_span,
    _view_fields as _view_fields,
)
from .planner import (
    ANIMATION_DEFAULTS as ANIMATION_DEFAULTS, make_plan as make_plan,
    overlap_warnings as overlap_warnings, resolve_animation as resolve_animation,
)
from .staging import (
    Coverage as Coverage, STAGING_DEFAULTS as STAGING_DEFAULTS, _eyes as _eyes,
    _rect_cover as _rect_cover, load_substitutions as load_substitutions,
    solve_staging as solve_staging,
)
from .planner import EXPOSURE_CHANNELS as EXPOSURE_CHANNELS
from .occlusion import CONTACT_KINDS as CONTACT_KINDS
