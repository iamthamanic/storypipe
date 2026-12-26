"""Spatial scene easing, wrist clamping, behind-body pole blending, and camera presets."""
from __future__ import annotations

from ...errors import StoryPipeError
from ..arm_ik import ArmIKSolution, ArmSpec
from ..handhold_grip import _mat_decompose_trs
from dataclasses import replace

import math

from ..handhold_grip import (
    _DEFAULT_ASSETS,
    _mat_from_trs,
)
from ..scene import (
    AXIS,
    CameraSpec,
)
from ..spatial_geometry import (
    elbow_pixel_jump,
    segment_may_intersect_torso,
)


DEFAULT_ASSETS_DIR = _DEFAULT_ASSETS


def _smoothstep(u: float) -> float:
    u = max(0.0, min(1.0, float(u)))
    return u * u * (3.0 - 2.0 * u)


def _clamp_wrist_step(
    prev: tuple[float, float, float] | None,
    wp: tuple[float, float, float],
    *,
    max_step_m: float,
) -> tuple[float, float, float]:
    if prev is None:
        return wp
    d = math.dist(prev, wp)
    if d <= max_step_m:
        return wp
    f = max_step_m / d
    return tuple(prev[j] + (wp[j] - prev[j]) * f for j in range(3))


def _lerp3(a: tuple[float, float, float], b: tuple[float, float, float], t: float) -> tuple[float, float, float]:
    return (
        a[0] + (b[0] - a[0]) * t,
        a[1] + (b[1] - a[1]) * t,
        a[2] + (b[2] - a[2]) * t,
    )


def _behind_body_pole_prev_blend(frame_i: int) -> float:
    if frame_i in (18, 19):
        return 0.93
    if frame_i == 17:
        return 0.85
    if 18 <= frame_i <= 23:
        return 0.90
    if 24 <= frame_i <= 33:
        return 0.92
    return 0.85


def _record_arm_torso_overlap(rec: dict) -> bool:
    arm = rec["arm"]
    return bool(
        segment_may_intersect_torso(arm["shoulder_world"], arm["elbow_world"])
        or segment_may_intersect_torso(arm["elbow_world"], arm["wrist_world"])
    )


def _solve_behind_body_frame_with_subbeat(
    *,
    frame_i: int,
    arm_spec: ArmSpec,
    prev_rec: dict | None,
    prev_arm: ArmIKSolution | None,
    solve_kwargs: dict,
) -> tuple[dict, ArmIKSolution]:
    scheduled = float(arm_spec.pole_prev_blend)

    def _solve(blend: float, *, wrist_dx: float = 0.0) -> tuple[dict, ArmIKSolution]:
        kw = solve_kwargs
        if wrist_dx != 0.0:
            w_pos, w_quat, w_scale = _mat_decompose_trs(solve_kwargs["wrist_mat4_target"])
            w_adj = (float(w_pos[0]) + wrist_dx, float(w_pos[1]), float(w_pos[2]))
            kw = {
                **solve_kwargs,
                "wrist_mat4_target": _mat_from_trs(w_adj, w_quat, w_scale),
            }
        from .solver import _solve_frame_record

        spec = replace(arm_spec, pole_prev_blend=blend)
        rec, sol = _solve_frame_record(arm_spec=spec, prev_arm=prev_arm, **kw)
        rec["pole_prev_blend_applied"] = blend
        if wrist_dx != 0.0:
            rec["wrist_lateral_nudge_m"] = wrist_dx
        return rec, sol

    def _jump_ok(rec: dict) -> bool:
        return prev_rec is None or elbow_pixel_jump(prev_rec, rec) < 55.0

    def _pick_with_wrist_nudge(wrist_dx: float = 0.0) -> tuple[dict, ArmIKSolution] | None:
        continuous: list[tuple[dict, ArmIKSolution]] = []
        for blend in ordered:
            rec, sol = _solve(blend, wrist_dx=wrist_dx)
            if _jump_ok(rec):
                continuous.append((rec, sol))
        for rec, sol in reversed(continuous):
            if not _record_arm_torso_overlap(rec) and rec["arm"]["within_limits"]:
                return rec, sol
        for rec, sol in reversed(continuous):
            if not _record_arm_torso_overlap(rec):
                return rec, sol
        if continuous:
            return continuous[-1]
        return None

    seen: set[float] = set()
    ordered: list[float] = []
    for b in (
        scheduled,
        0.95,
        0.94,
        0.93,
        0.92,
        0.90,
        0.88,
        0.85,
        0.82,
        0.80,
        0.78,
        0.76,
        0.74,
        0.72,
        0.70,
        0.68,
    ):
        k = round(b, 4)
        if k not in seen:
            seen.add(k)
            ordered.append(b)

    nudge_steps = (0.0, -0.010, -0.018, -0.026, -0.034, -0.042, -0.050)
    if frame_i in (18, 19, 20):
        nudge_steps = (0.0, -0.010, -0.018, -0.026, -0.034, -0.042, -0.050, -0.058, -0.066)
    for wrist_dx in nudge_steps:
        picked = _pick_with_wrist_nudge(wrist_dx)
        if picked is None:
            continue
        rec, sol = picked
        if not _record_arm_torso_overlap(rec):
            return rec, sol

    picked = _pick_with_wrist_nudge(0.0)
    if picked is not None:
        return picked

    rec, sol = _solve(scheduled)
    return rec, sol


def _eval_waypoint_chain(
    waypoints: list[tuple[float, float, float]],
    breakpoints: list[float],
    u: float,
) -> tuple[float, float, float]:
    """Piecewise wrist path through mesh-validated waypoints (``u`` in [0, 1])."""
    u = max(0.0, min(1.0, float(u)))
    if len(waypoints) != len(breakpoints):
        raise ValueError("waypoints and breakpoints length mismatch")
    if u <= breakpoints[0]:
        return waypoints[0]
    for seg in range(len(waypoints) - 1):
        b0, b1 = breakpoints[seg], breakpoints[seg + 1]
        if u <= b1 or seg == len(waypoints) - 2:
            span = b1 - b0
            local = (u - b0) / span if span > 1e-9 else 1.0
            local = max(0.0, min(1.0, local))
            return _lerp3(waypoints[seg], waypoints[seg + 1], local)
    return waypoints[-1]


def default_spatial_scene_cameras(*, kind: str = "perspective", width: int = 960, height: int = 720) -> dict[str, CameraSpec]:
    """Shared scene camera presets (primary front/perspective + Stage 8 camera cuts)."""
    if kind not in ("perspective", "orthographic", "ortho"):
        raise StoryPipeError("SCENE_CAMERA_INVALID", f"invalid kind {kind!r}")
    cam_kind = "perspective" if kind == "perspective" else "orthographic"
    front = CameraSpec(
        kind=cam_kind,
        ortho_half_w=0.44,
        ortho_half_h=0.33,
        near=0.05,
        far=5.0,
        fov_y_deg=38.0,
        width_px=width,
        height_px=height,
        eye=(0.0, 0.19, 0.96),
        target=(0.0, 0.145, -0.02),
        up=(0.0, 1.0, 0.0),
    )
    q34 = CameraSpec(
        kind=cam_kind,
        ortho_half_w=0.44,
        ortho_half_h=0.33,
        near=0.05,
        far=5.0,
        fov_y_deg=38.0,
        width_px=width,
        height_px=height,
        eye=(0.58, 0.22, 0.70),
        target=(0.0, 0.145, 0.04),
        up=(0.0, 1.0, 0.0),
    )
    profile = CameraSpec(
        kind=cam_kind,
        ortho_half_w=0.44,
        ortho_half_h=0.33,
        near=0.05,
        far=5.0,
        fov_y_deg=38.0,
        width_px=width,
        height_px=height,
        eye=(0.90, 0.19, 0.04),
        target=(0.0, 0.145, 0.04),
        up=(0.0, 1.0, 0.0),
    )
    return {"front": front, "q34": q34, "profile": profile}


def _cam_dict(cam: CameraSpec) -> dict:
    return {
        "kind": "perspective" if cam.kind == "perspective" else "ortho",
        "ortho_half_w": cam.ortho_half_w,
        "ortho_half_h": cam.ortho_half_h,
        "fov_y_deg": cam.fov_y_deg,
        "near": cam.near,
        "far": cam.far,
        "eye": list(cam.eye),
        "target": list(cam.target),
        "up": list(cam.up),
        "fixed_look_at": list(cam.target),
        "width_px": cam.width_px,
        "height_px": cam.height_px,
    }


def _katulu_scene_spec(table_y: float) -> dict:
    return {
        "axis": AXIS,
        "table_y": table_y,
        "table": {
            "y": table_y,
            "center": [0.0, table_y, 0.12],
            "width": 0.72,
            "depth": 0.36,
            "thickness": 0.024,
        },
        "character": {
            "id": "katulu",
            "torso_center": [0.0, 0.08, -0.18],
            "torso_size_m": [0.28, 0.36, 0.08],
            "head_center": [0.0, 0.37, -0.18],
            "shoulder_world": [-0.16, 0.20, -0.16],
            "other_shoulder_world": [0.16, 0.20, -0.16],
            "upper_length_m": 0.26,
            "forearm_length_m": 0.25,
        },
        "show_table": True,
    }
