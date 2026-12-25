"""Deterministic scene composition: plan shot + frame state -> SVG."""
from __future__ import annotations

from .actor import (
    _att_loader as _att_loader,
    _loader as _loader,
    actor_in_view as actor_in_view,
    apply_drift_secondary as apply_drift_secondary,
    head_transplant as head_transplant,
    pose_actor as pose_actor,
)
from .cam import (
    DEFAULT_HEAD_BOX as DEFAULT_HEAD_BOX,
    actor_matrix as actor_matrix,
    body_box as body_box,
    box_to_screen as box_to_screen,
    camera as camera,
    head_box as head_box,
    homography as homography,
    post_ops as post_ops,
    prop_matrix as prop_matrix,
    screen_head_boxes as screen_head_boxes,
    tilt_matrix as tilt_matrix,
    to_screen as to_screen,
    warp_coeffs as warp_coeffs,
    warp_quad as warp_quad,
    zoom_camera as zoom_camera,
)
from .landmarks import (
    posed_body_box as posed_body_box,
    screen_body_boxes as screen_body_boxes,
    _hand_over_suffixes as _hand_over_suffixes,
    actor_landmarks as actor_landmarks,
    anchor_world as anchor_world,
    lift_hand_over as lift_hand_over,
    planted_foot as planted_foot,
)
from .props import (
    GRIP_RULES as GRIP_RULES,
    draw_prop as draw_prop,
    effective_shot as effective_shot,
    frame_camera as frame_camera,
    grip_point as grip_point,
    live_prop_focus as live_prop_focus,
    mouth_asset_id as mouth_asset_id,
    prop_local_to_world as prop_local_to_world,
    prop_place as prop_place,
    setup_start_frame as setup_start_frame,
)
from .raster import (
    _freeze_of as _freeze_of,
    _frozen_painted as _frozen_painted,
    _frozen_svg_worn as _frozen_svg_worn,
    _place_frozen_svg as _place_frozen_svg,
    _place_raster as _place_raster,
    _pose_painted_parts as _pose_painted_parts,
    _pose_raster_actor as _pose_raster_actor,
)
from .scene import compose_svg as compose_svg, figure_svg as figure_svg
