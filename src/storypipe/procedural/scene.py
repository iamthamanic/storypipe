"""Shared hybrid scene-space contract (design + PoC stubs).

Three.js hands must live in the **same** scene as SVG assets — not a private
hand-only CRS. This module names the frame, camera ownership, anchors, and
what the bottle PoC stubs vs commits to. No produce-path wiring yet.

Aligns with ``docs/reports/PROCEDURAL_HAND_ARCHITECTURE.md`` § Shared scene space.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

# Schema id for evidence / future contract bump (not on produce yet).
SCENE_SCHEMA = "storypipe.scene.shared/0.1-poc"

# --- Coordinate frame (committed) ------------------------------------------------
# Right-handed. Units: metres in world; SVG art maps via ``px_per_meter``.
# +X right, +Y up, +Z toward camera (front view looking down −Z).
# This matches render3d normalisation (+Y up, +Z front) so GLB props and
# procedural hands share one world with future SVG planes.
AXIS = {"right": "+X", "up": "+Y", "front": "+Z", "handedness": "right"}

# SVG compose historically uses +Y down in art space. Shared scene keeps +Y up;
# only the **projection / raster** step flips Y into SVG or PNG rows.
SVG_ART_Y = "down"  # document-only: compositor convention, not a second world


@dataclass(frozen=True)
class CameraSpec:
    """Single camera owned by the scene (not by the hand renderer)."""
    kind: str = "orthographic"  # "orthographic" | "perspective"
    # Ortho half-extents in metres (world), before aspect fit
    ortho_half_w: float = 0.12
    ortho_half_h: float = 0.12
    near: float = 0.01
    far: float = 2.0
    # Look-at: eye on +Z looking at origin for "front"
    eye: tuple[float, float, float] = (0.0, 0.0, 0.45)
    target: tuple[float, float, float] = (0.0, 0.0, 0.0)
    up: tuple[float, float, float] = (0.0, 1.0, 0.0)
    px_per_meter: float = 1400.0  # raster scale; same for SVG and Three.js paths


@dataclass(frozen=True)
class AnchorRef:
    """Named contact / attach point in **shared world** metres (or parent-local)."""
    id: str
    parent: str  # "world" | actor id | prop id | "wrist" | joint name
    xyz: tuple[float, float, float]
    kind: str  # "grip" | "wrist" | "contact" | "forearm_attach"


DEFAULT_CAMERA = CameraSpec()

# S2_GRAB production camera (from evidence frame_meta) — one camera for the whole shot.
# Design space 1080×1920; delivery 540×960; body view three_quarter_right (plan).
# StoryPipe 2D world camera: mode=world, preset=wide, zoom=1, tx=ty=0 (no FOV cone).
S2_RUN_ID = "R20261212T085816Z-2dbad9"
S2_CAMERA_DOC = {
    "source": "evidence-0.8.1-rig2/deliverables/S2_GRAB_24fps_reports/frame_meta.json",
    "s2_run_id": S2_RUN_ID,
    "plan_view": "three_quarter_right (Körper), Tisch rechts vorne, Flasche auf dem Tisch",
    "kind": "storypipe_2d_world",
    "mode": "world",
    "preset": "wide",
    "tx": 0.0,
    "ty": 0.0,
    "zoom": 1.0,
    "unique_across_120_frames": True,
    "design_width": 1080,
    "design_height": 1920,
    "delivery_width": 540,
    "delivery_height": 960,
    "aspect": "9:16",
    "animation_fps": 24,
    "delivery_fps": 24,
    "fov_note": "Orthographic/2D world camera — no perspective FOV; framing via wide preset + zoom=1",
    "key_frames": {
        "contact": 34,
        "grip_closed": 37,
        "lift": 42,
        "lift_chest": 58,
        "place": 94,
        "release": 97,
    },
}

# PoC close-up cameras: same shared CRS / project(); view names are presets on one cam.
# Primary visual-review view = q34 ≈ S2 three_quarter body angle for the hand+bottle insert.
POC_CLOSEUP_CAMERA = CameraSpec(
    kind="orthographic",
    # Grip close-up: palm+wrap fills frame (full bottle height still in world).
    ortho_half_w=0.075,
    ortho_half_h=0.075,
    eye=(0.0, 0.0, 0.45),
    target=(0.0, 0.0, 0.0),
    up=(0.0, 1.0, 0.0),
    px_per_meter=1800.0,
)

VIEW_TO_S2 = {
    "front": "supplemental orthographic front (hand insert; S2 body is 3/4)",
    "side": "supplemental orthographic profile",
    "q34": "primary — matches S2 plan view three_quarter_right for grip judgment",
}


def world_from_svg_px(x_px: float, y_px: float, *, viewbox=(0.0, 0.0, 120.0, 160.0),
                     px_per_meter: float | None = None,
                     origin_svg=(60.0, 80.0)) -> tuple[float, float, float]:
    """Map SVG prop art px (Y down) into shared world metres near a grip origin.

    Used so library ``grips.*.at`` and bottle viewBox land in the same frame as
    hand FK — no private hand CRS.
    """
    ppm = float(px_per_meter if px_per_meter is not None else DEFAULT_CAMERA.px_per_meter)
    # SVG: +y down from viewBox top-left; world: +y up, origin at grip/art anchor
    wx = (float(x_px) - float(origin_svg[0])) / ppm
    wy = (float(origin_svg[1]) - float(y_px)) / ppm
    wz = 0.0
    return (wx, wy, wz)


def project_world_to_svg(p: tuple[float, float, float], cam: CameraSpec | None = None,
                         *, view: str = "front", width: int = 480, height: int = 480
                         ) -> tuple[float, float, float]:
    """Project shared-world point → SVG pixel (x, y) + depth (for occlusion).

    Depth is view-space Z (larger = farther from camera for front). Same function
    must be used by SVG PoC render and any Three.js path so layers agree.
    """
    cam = cam or DEFAULT_CAMERA
    x, y, z = p
    if view == "front":
        u, v, depth = x, y, z
    elif view == "side":
        u, v, depth = z, y, -x
    elif view in ("q34", "three_quarter"):
        import math
        a = math.radians(40)
        u = x * math.cos(a) + z * math.sin(a)
        v = y
        depth = -x * math.sin(a) + z * math.cos(a)
    else:
        raise ValueError(f"unsupported view {view!r} (no silent fallback)")
    cx, cy = width / 2.0, height / 2.0 + 20.0
    sx = cx + u * cam.px_per_meter
    sy = cy - v * cam.px_per_meter  # world +Y → SVG −row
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
