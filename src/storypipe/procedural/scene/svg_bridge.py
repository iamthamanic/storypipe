"""Double-transform guard, SVG projection, forearm anchor, and manifest."""
from __future__ import annotations

import math
from ...errors import StoryPipeError
from .camera import AXIS, AnchorRef, CameraSpec, DEFAULT_CAMERA, SCENE_SCHEMA, SVG_ART_Y, _norm_kind, project_world_point
from dataclasses import asdict


def assert_no_double_camera_transform(*, three_camera_applied: bool, svg_camera_transform: str | None) -> None:
    """Reject applying an SVG camera pan/zoom/scale/matrix transform on top of a camera-baked 3D layer."""
    if not three_camera_applied or svg_camera_transform is None:
        return
    txt = str(svg_camera_transform).strip().lower()
    if not txt or txt in ("none", "identity", "matrix(1 0 0 1 0 0)", "matrix(1,0,0,1,0,0)", "translate(0 0)", "translate(0,0)", "scale(1)", "scale(1 1)"):
        return
    raise StoryPipeError(
        "DOUBLE_CAMERA_TRANSFORM",
        f"cannot apply non-identity SVG camera transform {svg_camera_transform!r} over 3D camera-projected layer",
        stage="procedural.scene",
    )


def project_world_to_svg(p: tuple[float, float, float], cam: CameraSpec | None = None,
                         *, view: str = "front", width: int = 480, height: int = 480
                         ) -> tuple[float, float, float]:
    """Project shared-world point -> SVG pixel (x, y) + depth (for occlusion).

    Depth is view-space Z (larger = farther from camera for front). Same function
    must be used by SVG PoC render and any Three.js path so layers agree.
    """
    cam = cam or DEFAULT_CAMERA
    if _norm_kind(cam.kind) == "perspective" and view == "front":
        cam_sized = CameraSpec(
            kind="perspective",
            ortho_half_w=cam.ortho_half_w,
            ortho_half_h=cam.ortho_half_h,
            near=cam.near,
            far=cam.far,
            fov_y_deg=cam.fov_y_deg,
            width_px=int(width),
            height_px=int(height),
            eye=cam.eye,
            target=cam.target,
            up=cam.up,
            px_per_meter=cam.px_per_meter,
        )
        proj = project_world_point(p, cam_sized)
        return (proj["x_px"], proj["y_px"], proj["depth_m"])
    x, y, z = p
    if view == "front":
        u, v, depth = x, y, z
    elif view == "side":
        u, v, depth = z, y, -x
    elif view in ("q34", "three_quarter"):
        a = math.radians(40)
        u = x * math.cos(a) + z * math.sin(a)
        v = y
        depth = -x * math.sin(a) + z * math.cos(a)
    else:
        raise ValueError(f"unsupported view {view!r} (no silent fallback)")
    cx, cy = width / 2.0, height / 2.0 + 20.0
    sx = cx + u * cam.px_per_meter
    sy = cy - v * cam.px_per_meter  # world +Y -> SVG -row
    return (sx, sy, depth)


def forearm_attach_anchor(wrist_xyz: tuple[float, float, float],
                          *, along=(-0.0, 0.008, -0.045)) -> AnchorRef:
    """Elbow-ish stub in **shared world**, parented to wrist — not a hand-local CRS.

    Series forearm SVG will later parent under the same wrist world matrix that
    compose already uses for ``right_hand`` / joint anchors (SPX-19).
    """
    return AnchorRef(
        id="forearm_attach",
        parent="wrist",
        xyz=(wrist_xyz[0] + along[0], wrist_xyz[1] + along[1], wrist_xyz[2] + along[2]),
        kind="forearm_attach",
    )


def scene_manifest(*, camera: CameraSpec | None = None, anchors: list[AnchorRef] | None = None,
                   stubs: list[str] | None = None, commits: list[str] | None = None) -> dict:
    """JSON blob embedded in PoC evidence so later hybrid work has a stable contract."""
    cam = camera or DEFAULT_CAMERA
    return {
        "schema": SCENE_SCHEMA,
        "axis": AXIS,
        "svg_art_y": SVG_ART_Y,
        "shared_spatial_space": True,
        "projection_modes": ["orthographic", "perspective"],
        "camera": asdict(cam),
        "anchors": [asdict(a) for a in (anchors or [])],
        "commits": commits or [
            "single_world_metres_right_handed",
            "camera_owned_by_scene_not_hand",
            "grips_and_wrist_in_world_or_parent_local",
            "same_project_fn_for_svg_and_three",
            "occlusion_by_shared_depth",
            "reuse_svg_assets_as_textured_planes_or_compose_layers",
        ],
        "stubs": stubs or [
            "full_actor_transform_hierarchy_in_three",
            "unified_toon_material_glsl",
            "flat_2d_billboards_in_three_scene",
            "produce_compose_wiring",
            "series_forearm_drawing_bind",
        ],
        "non_goals_now": [
            "no_full_engine_migration",
            "no_private_hand_crs",
            "no_extra_production_gui",
            "no_blender_dependency",
        ],
    }
