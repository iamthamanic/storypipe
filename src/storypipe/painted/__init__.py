"""Painted character parts, geometry sampling, and detach package."""
from __future__ import annotations

from .detach import (
    _local_pivot as _local_pivot,
    anchor_rig as anchor_rig,
    apply_svg_detach as apply_svg_detach,
    explicit_pivot as explicit_pivot,
)
from .geometry import (
    _arc as _arc,
    _composed_to as _composed_to,
    _cubic as _cubic,
    _draw_order as _draw_order,
    _nums as _nums,
    _quad as _quad,
    _shape_points as _shape_points,
    _svg_parents as _svg_parents,
    geometry_bbox as geometry_bbox,
    path_samples as path_samples,
)
from .motion import (
    _driver_rot as _driver_rot,
    _lerp as _lerp,
    _motion as _motion,
    _xf as _xf,
    clip_painted as clip_painted,
    is_painted as is_painted,
    key_parts as key_parts,
    parts_of as parts_of,
    pose_painted as pose_painted,
    resolve as resolve,
)
from .rig_bridge import (
    HAND_ALIASES as HAND_ALIASES,
    merge_painted_outfit as merge_painted_outfit,
    painted_pose_exports as painted_pose_exports,
    solve_painted_ik as solve_painted_ik,
)
