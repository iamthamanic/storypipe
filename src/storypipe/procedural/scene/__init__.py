"""Shared 3D/SVG spatial scene space and camera package."""
from __future__ import annotations

from .camera import (
    AXIS as AXIS,
    AnchorRef as AnchorRef,
    CameraSpec as CameraSpec,
    DEFAULT_CAMERA as DEFAULT_CAMERA,
    POC_CLOSEUP_CAMERA as POC_CLOSEUP_CAMERA,
    S2_CAMERA_DOC as S2_CAMERA_DOC,
    S2_RUN_ID as S2_RUN_ID,
    SCENE_SCHEMA as SCENE_SCHEMA,
    SVG_ART_Y as SVG_ART_Y,
    SpatialSceneSpace as SpatialSceneSpace,
    VIEW_TO_S2 as VIEW_TO_S2,
    _norm_kind as _norm_kind,
    camera_projection_matrix as camera_projection_matrix,
    camera_view_matrix as camera_view_matrix,
    project_world_point as project_world_point,
    world_from_svg_px as world_from_svg_px,
)
from .svg_bridge import (
    assert_no_double_camera_transform as assert_no_double_camera_transform,
    forearm_attach_anchor as forearm_attach_anchor,
    project_world_to_svg as project_world_to_svg,
    scene_manifest as scene_manifest,
)
