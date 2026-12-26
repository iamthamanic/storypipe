"""Shared scene CRS types, camera presets, and projection matrices."""
from __future__ import annotations

import math
import numpy as np
from ...errors import StoryPipeError
from dataclasses import dataclass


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
    # Perspective vertical field of view + canvas dimensions (used for projection parity)
    fov_y_deg: float = 35.0
    width_px: int = 640
    height_px: int = 640
    # Look-at: eye on +Z looking at origin for "front"
    eye: tuple[float, float, float] = (0.0, 0.0, 0.45)
    target: tuple[float, float, float] = (0.0, 0.0, 0.0)
    up: tuple[float, float, float] = (0.0, 1.0, 0.0)
    px_per_meter: float = 1400.0  # raster scale; same for SVG and Three.js paths


@dataclass(frozen=True)
class SpatialSceneSpace:
    """Unified shared 3D scene state in metres (+X right, +Y up, +Z toward camera)."""
    character_root: list[float]  # 4x4 column-major
    torso_bounds_m: tuple[tuple[float, float, float], tuple[float, float, float]]  # (min_xyz, max_xyz)
    shoulder_world: tuple[float, float, float]
    elbow_world: tuple[float, float, float]
    wrist_world: tuple[float, float, float]
    hand_world: list[float]  # 4x4 column-major wrist bone world transform
    prop_world: list[float]  # 4x4 column-major prop world transform
    table_y_m: float
    table_bounds_m: tuple[tuple[float, float, float], tuple[float, float, float]]
    camera: CameraSpec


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


def _norm_kind(kind: str) -> str:
    k = str(kind or "orthographic").strip().lower()
    if k in ("ortho", "orthographic"):
        return "orthographic"
    if k in ("persp", "perspective"):
        return "perspective"
    raise StoryPipeError("SCENE_CAMERA_INVALID", f"unsupported camera kind: {kind!r}")


def camera_view_matrix(cam: CameraSpec) -> list[float]:
    """Column-major 4x4 world-to-camera matrix matching Three.js camera.matrixWorldInverse."""
    eye = np.asarray(cam.eye, dtype=float)
    target = np.asarray(cam.target, dtype=float)
    up = np.asarray(cam.up, dtype=float)
    z_vec = eye - target
    zn = float(np.linalg.norm(z_vec))
    if zn < 1e-12:
        z_axis = np.array([0.0, 0.0, 1.0], dtype=float)
    else:
        z_axis = z_vec / zn
    x_vec = np.cross(up, z_axis)
    xn = float(np.linalg.norm(x_vec))
    if xn < 1e-12:
        # Degenerate up parallel to view axis; pick stable fallback
        alt_up = np.array([0.0, 0.0, -1.0], dtype=float) if abs(z_axis[1]) > 0.9 else np.array([0.0, 1.0, 0.0], dtype=float)
        x_vec = np.cross(alt_up, z_axis)
        xn = float(np.linalg.norm(x_vec)) or 1.0
    x_axis = x_vec / xn
    y_axis = np.cross(z_axis, x_axis)
    y_axis = y_axis / (float(np.linalg.norm(y_axis)) or 1.0)
    V = np.eye(4, dtype=float)
    V[0, :3] = x_axis
    V[1, :3] = y_axis
    V[2, :3] = z_axis
    V[0, 3] = -float(np.dot(x_axis, eye))
    V[1, 3] = -float(np.dot(y_axis, eye))
    V[2, 3] = -float(np.dot(z_axis, eye))
    return V.reshape(16, order="F").tolist()


def camera_projection_matrix(cam: CameraSpec) -> list[float]:
    """Column-major 4x4 projection matrix matching Three.js camera.projectionMatrix."""
    kind = _norm_kind(cam.kind)
    near = float(cam.near)
    far = float(cam.far)
    if near <= 0.0 or far <= near:
        raise StoryPipeError("SCENE_CAMERA_INVALID", f"invalid near/far: {near}, {far}")
    P = np.zeros((4, 4), dtype=float)
    if kind == "orthographic":
        hw = float(cam.ortho_half_w)
        hh = float(cam.ortho_half_h)
        if hw <= 0.0 or hh <= 0.0:
            raise StoryPipeError("SCENE_CAMERA_INVALID", f"invalid ortho half extents: {hw}, {hh}")
        P[0, 0] = 1.0 / hw
        P[1, 1] = 1.0 / hh
        P[2, 2] = -2.0 / (far - near)
        P[2, 3] = -(far + near) / (far - near)
        P[3, 3] = 1.0
    else:
        aspect = float(cam.width_px) / max(1.0, float(cam.height_px))
        f = 1.0 / math.tan(math.radians(float(cam.fov_y_deg)) * 0.5)
        P[0, 0] = f / aspect
        P[1, 1] = f
        P[2, 2] = -(far + near) / (far - near)
        P[2, 3] = (-2.0 * far * near) / (far - near)
        P[3, 2] = -1.0
    return P.reshape(16, order="F").tolist()


def project_world_point(world_xyz: tuple[float, float, float], cam: CameraSpec) -> dict:
    """Project shared-world 3D coordinates through ``cam`` matching Three.js pixels + depth."""
    V = np.asarray(camera_view_matrix(cam), dtype=float).reshape(4, 4, order="F")
    P = np.asarray(camera_projection_matrix(cam), dtype=float).reshape(4, 4, order="F")
    pw = np.array([float(world_xyz[0]), float(world_xyz[1]), float(world_xyz[2]), 1.0], dtype=float)
    p_view = V @ pw
    p_clip = P @ p_view
    w_clip = float(p_clip[3])
    if abs(w_clip) < 1e-12:
        ndc = np.array([0.0, 0.0, 2.0], dtype=float)
    else:
        ndc = p_clip[:3] / w_clip
    w_px = float(cam.width_px)
    h_px = float(cam.height_px)
    x_px = (float(ndc[0]) * 0.5 + 0.5) * w_px
    y_px = (0.5 - float(ndc[1]) * 0.5) * h_px
    depth_m = float(-p_view[2])
    kind = _norm_kind(cam.kind)
    if kind == "orthographic":
        px_per_meter = h_px / max(1e-9, 2.0 * float(cam.ortho_half_h))
    else:
        f = 1.0 / math.tan(math.radians(float(cam.fov_y_deg)) * 0.5)
        px_per_meter = (0.5 * h_px * f) / max(1e-6, depth_m)
    in_frustum = (
        w_clip > 0.0
        and -1.0 <= float(ndc[0]) <= 1.0
        and -1.0 <= float(ndc[1]) <= 1.0
        and -1.0 <= float(ndc[2]) <= 1.0
    )
    return {
        "x_px": float(x_px),
        "y_px": float(y_px),
        "ndc": [float(ndc[0]), float(ndc[1]), float(ndc[2])],
        "depth_m": depth_m,
        "px_per_meter_at_depth": float(px_per_meter),
        "in_frustum": bool(in_frustum),
    }
