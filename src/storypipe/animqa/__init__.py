"""Animation Quality Suite package (backend-independent run diagnostics)."""
from __future__ import annotations

from .frames import (
    ANIMQA_SCHEMA as ANIMQA_SCHEMA,
    _active_cut as _active_cut,
    _cache_roots as _cache_roots,
    _fps_from_sources as _fps_from_sources,
    _frame_index as _frame_index,
    _pixel_sha as _pixel_sha,
    _read_json as _read_json,
    _resolve_frame_path as _resolve_frame_path,
    _sha_file as _sha_file,
    inspect_frames as inspect_frames,
    load_frame_meta as load_frame_meta,
)
from .grips import (
    _SIDE_ALIASES as _SIDE_ALIASES,
    _line_map as _line_map,
    _shape_matches_grip as _shape_matches_grip,
    _side_matches_grip as _side_matches_grip,
    contact_checks as contact_checks,
    foot_slide as foot_slide,
    grip_checks as grip_checks,
    prop_over_face as prop_over_face,
    side_by_side as side_by_side,
)
from .metrics import (
    _normalize_landmarks as _normalize_landmarks,
    contact_phases_from_holds as contact_phases_from_holds,
    contact_points as contact_points,
    landmarks_from_frame_meta as landmarks_from_frame_meta,
    motion_spacing as motion_spacing,
    regression_compare as regression_compare,
    spacing_by_segment as spacing_by_segment,
    staging_visibility as staging_visibility,
    table_hip_sit_foot as table_hip_sit_foot,
)
from .onion import (
    flipbook as flipbook,
    onion_skin_plan as onion_skin_plan,
    onion_triplets as onion_triplets,
    register_pair as register_pair,
    render_onion_skins as render_onion_skins,
    render_onion_triplets as render_onion_triplets,
    setup_segments as setup_segments,
)
from .report import _default_out_dir as _default_out_dir, _md_report as _md_report, analyze_run as analyze_run
