"""Spatial ten-stage and behind-body scene builders."""
from __future__ import annotations

from .behind_body import build_behind_body_occlusion_job as build_behind_body_occlusion_job
from .helpers import (
    DEFAULT_ASSETS_DIR as DEFAULT_ASSETS_DIR,
    _behind_body_pole_prev_blend as _behind_body_pole_prev_blend, _cam_dict as _cam_dict,
    _clamp_wrist_step as _clamp_wrist_step, _eval_waypoint_chain as _eval_waypoint_chain,
    _katulu_scene_spec as _katulu_scene_spec, _lerp3 as _lerp3,
    _record_arm_torso_overlap as _record_arm_torso_overlap, _smoothstep as _smoothstep,
    _solve_behind_body_frame_with_subbeat as _solve_behind_body_frame_with_subbeat,
    default_spatial_scene_cameras as default_spatial_scene_cameras,
)
from .solver import _solve_frame_record as _solve_frame_record
from .ten_stage import build_ten_stage_spatial_job as build_ten_stage_spatial_job
