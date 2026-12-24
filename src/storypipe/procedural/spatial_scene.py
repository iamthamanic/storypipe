"""Shared spatial Katulu + Arm + Grip-first Test Scene builders (10-stage + behind-body occlusion).

Produces deterministic Three.js jobs driven by one shared metre world CRS,
analytic 3D arm IK (shoulder->elbow->wrist), validated ``GripZoneSpec`` transforms,
and shared perspective or orthographic cameras.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from ..errors import StoryPipeError
from .arm_ik import ArmIKSolution, ArmJointLimits, ArmSpec, solve_arm_ik_3d
from .handhold_grip import (
    _DEFAULT_ASSETS as DEFAULT_ASSETS_DIR,
    GripZoneSpec,
    _mat_decompose_trs,
    _mat_mul,
    _quat_slerp,
    _sha256,
    blend_bones,
    grip_zone_from_bundle,
    load_grip_first_bundle,
    prop_world_from_reference,
    solve_wrist_from_prop_grip,
    verify_hold_binding_invariant,
)
from .scene import (
    AXIS,
    SCENE_SCHEMA,
    CameraSpec,
    SpatialSceneSpace,
    project_world_point,
    scene_manifest,
)
from .three_export import JOB_SCHEMA


def _smoothstep(u: float) -> float:
    u = max(0.0, min(1.0, float(u)))
    return u * u * (3.0 - 2.0 * u)


def _lerp3(a: tuple[float, float, float], b: tuple[float, float, float], t: float) -> tuple[float, float, float]:
    return (
        a[0] + (b[0] - a[0]) * t,
        a[1] + (b[1] - a[1]) * t,
        a[2] + (b[2] - a[2]) * t,
    )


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


def _solve_frame_record(
    *,
    i: int,
    phase: str,
    stage_num: int,
    fps: int,
    n_frames: int,
    arm_spec: ArmSpec,
    wrist_mat4_target: list[float],
    prop_world_mat4: list[float],
    bones: list[dict],
    linked: bool,
    grip_zone: GripZoneSpec,
    cam: CameraSpec,
    prev_arm: ArmIKSolution | None,
    camera_cut: str = "front",
) -> tuple[dict, ArmIKSolution]:
    w_pos, w_quat, _ = _mat_decompose_trs(wrist_mat4_target)
    arm_sol = solve_arm_ik_3d(
        arm_spec,
        tuple(w_pos),
        w_quat,
        prev_solution=prev_arm,
        clamp_reachable=True,
    )
    # Use achieved (reachability-safe) wrist transform for rendering & binding
    hand_world = arm_sol.wrist_mat4
    if linked:
        prop_world = _mat_mul(hand_world, grip_zone.object_in_hand_bone_mat4)
    else:
        prop_world = prop_world_mat4

    bind_check = verify_hold_binding_invariant(hand_world, prop_world, grip_zone) if linked else None
    p_pos, _, _ = _mat_decompose_trs(prop_world)
    table_y = -0.06
    prop_bottom_y = float(p_pos[1]) + float(grip_zone.local_y_min_m)
    clearance_mm = (prop_bottom_y - table_y) * 1000.0

    # Shared torso AABB for analytical occlusion tagging: x in [-0.14, 0.14], y in [-0.10, 0.26], z_back = -0.22
    hand_behind_torso = (
        -0.14 <= arm_sol.wrist_world[0] <= 0.14
        and -0.10 <= arm_sol.wrist_world[1] <= 0.26
        and arm_sol.wrist_world[2] < -0.22
    )

    proj_wrist = project_world_point(arm_sol.wrist_world, cam)
    proj_elbow = project_world_point(arm_sol.elbow_world, cam)
    proj_shoulder = project_world_point(arm_sol.shoulder_world, cam)
    proj_prop = project_world_point((float(p_pos[0]), float(p_pos[1]), float(p_pos[2])), cam)

    rec = {
        "i": i,
        "phase": phase,
        "stage_num": stage_num,
        "t": i / max(1, n_frames - 1),
        "t_sec": i / float(fps),
        "linked": bool(linked),
        "bones": bones,
        "hand_world": hand_world,
        "prop_world": prop_world,
        "handBone": "wrist",
        "camera_cut": camera_cut,
        "camera": _cam_dict(cam),
        "arm": {
            "side": arm_sol.side,
            "shoulder_world": list(arm_sol.shoulder_world),
            "elbow_world": list(arm_sol.elbow_world),
            "wrist_world": list(arm_sol.wrist_world),
            "upper_mat4": arm_sol.upper_mat4,
            "forearm_mat4": arm_sol.forearm_mat4,
            "upper_length_actual_m": arm_sol.upper_length_actual_m,
            "forearm_length_actual_m": arm_sol.forearm_length_actual_m,
            "reachable": arm_sol.reachable,
            "clamped": arm_sol.clamped,
            "elbow_flex_deg": round(arm_sol.elbow_flex_deg, 3),
            "shoulder_angle_deg": round(arm_sol.shoulder_angle_deg, 3),
            "wrist_flex_deg": round(arm_sol.wrist_flex_deg, 3),
            "wrist_twist_deg": round(arm_sol.wrist_twist_deg, 3),
            "within_limits": arm_sol.within_limits,
            "limit_violations": list(arm_sol.limit_violations),
        },
        "projected": {
            "shoulder": [proj_shoulder["x_px"], proj_shoulder["y_px"]],
            "elbow": [proj_elbow["x_px"], proj_elbow["y_px"]],
            "wrist": [proj_wrist["x_px"], proj_wrist["y_px"]],
            "prop": [proj_prop["x_px"], proj_prop["y_px"]],
        },
        "depth_m": proj_wrist["depth_m"],
        "prop_table_clearance_mm": round(clearance_mm, 3),
        "hold_binding": bind_check,
        "hand_behind_torso": bool(hand_behind_torso),
    }
    return rec, arm_sol


def build_ten_stage_spatial_job(
    bundle_dir: Path,
    *,
    camera_kind: str = "perspective",
    fps: int = 24,
    width: int = 960,
    height: int = 720,
    assets_dir: Path | None = None,
) -> dict:
    """Build the mandatory 10-stage Katulu + Table + Medicine Bottle spatial Three.js job.

    Stages:
      1. Frontal idle (0..11)
      2. Lateral reach toward bottle (12..25)
      3. Close fingers around bottle (26..35)
      4. Lift bottle off table (36..47)
      5. Hold bottle in front of chest (48..59)
      6. Extend arm toward camera (60..73)
      7. Rotate wrist continuously (roll/twist) (74..89)
      8. Camera cuts Front -> 3/4 -> Profile on frozen pose (90..101)
      9. Place bottle back on table (102..111)
     10. Release & withdraw arm (112..119)
    """
    bundle = load_grip_first_bundle(bundle_dir, side="right", prop_asset="medicine_bottle_cup_retarget")
    adir = Path(assets_dir) if assets_dir else DEFAULT_ASSETS_DIR
    hand_glb = adir / "webxr-right.glb"
    if not hand_glb.is_file():
        raise StoryPipeError("SPATIAL_ASSET_MISSING", f"missing hand glb: {hand_glb}")

    grip_zone = grip_zone_from_bundle(bundle, side="right")
    pose = bundle["pose"]
    cams = default_spatial_scene_cameras(kind=camera_kind, width=width, height=height)
    table_y = -0.06
    rest_y = table_y - float(grip_zone.local_y_min_m)

    # Bottle rests upright at front-right-center of table, yaw aligned for natural shoulder->wrist approach
    yaw_rest_rad = math.radians(148.0)
    facing_rest = (math.sin(yaw_rest_rad), 0.0, math.cos(yaw_rest_rad))
    prop_rest_pos = (0.00, rest_y, 0.06)
    t_prop_rest = prop_world_from_reference(prop_rest_pos, up_dir=(0.0, 1.0, 0.0), facing_dir=facing_rest)
    t_wrist_grasp = solve_wrist_from_prop_grip(t_prop_rest, grip_zone, side="right")
    w_grasp_pos, w_grasp_quat, _ = _mat_decompose_trs(t_wrist_grasp)

    # Approach vector in world space derived from prop rotation * grip_zone.approach_direction_local
    p_rot = (
        facing_rest[2] * grip_zone.approach_direction_local[0] + facing_rest[0] * grip_zone.approach_direction_local[2],
        0.0,
        -facing_rest[0] * grip_zone.approach_direction_local[0] + facing_rest[2] * grip_zone.approach_direction_local[2],
    )
    an = math.hypot(p_rot[0], p_rot[2]) or 1.0
    approach_world = (p_rot[0] / an, 0.0, p_rot[2] / an)

    arm_spec = ArmSpec(
        side="right",
        shoulder_world=(-0.16, 0.20, -0.16),
        upper_length_m=0.26,
        forearm_length_m=0.25,
        pole_hint_world=(-0.36, -0.02, -0.20),
        neutral_arm_dir=(0.0, -1.0, 0.2),
        limits=ArmJointLimits(),
    )

    # Keyframe poses (all explicit reference orientations)
    w_idle_pos = (-0.23, 0.045, -0.02)
    w_idle_quat = w_grasp_quat
    w_pregrasp_pos = (
        w_grasp_pos[0] + 0.055 * approach_world[0],
        w_grasp_pos[1] + 0.015,
        w_grasp_pos[2] + 0.055 * approach_world[2],
    )

    t_prop_lift = prop_world_from_reference((0.00, rest_y + 0.11, 0.06), up_dir=(0.0, 1.0, 0.0), facing_dir=facing_rest)
    w_lift_pos, w_lift_quat, _ = _mat_decompose_trs(solve_wrist_from_prop_grip(t_prop_lift, grip_zone, side="right"))

    t_prop_chest = prop_world_from_reference((0.00, 0.145, 0.05), up_dir=(0.0, 1.0, 0.0), facing_dir=facing_rest)
    w_chest_pos, w_chest_quat, _ = _mat_decompose_trs(solve_wrist_from_prop_grip(t_prop_chest, grip_zone, side="right"))

    t_prop_extend = prop_world_from_reference((-0.02, 0.145, 0.235), up_dir=(0.0, 1.0, 0.0), facing_dir=facing_rest)
    w_ext_pos, w_ext_quat, _ = _mat_decompose_trs(solve_wrist_from_prop_grip(t_prop_extend, grip_zone, side="right"))

    def _rolled_wrist(yaw_deg: float, pitch_deg: float = 0.0):
        pr = math.radians(pitch_deg)
        yr = math.radians(yaw_deg)
        tp = prop_world_from_reference(
            (-0.02, 0.145, 0.22),
            up_dir=(0.0, math.cos(pr), math.sin(pr)),
            facing_dir=(math.sin(yr), 0.0, math.cos(yr)),
        )
        tw = solve_wrist_from_prop_grip(tp, grip_zone, side="right")
        return _mat_decompose_trs(tw)

    # Frozen presentation pose for Stage 8 camera cuts
    w_cut_pos, w_cut_quat = _rolled_wrist(125.0, 10.0)[:2]

    def _mat_from(pos, quat):
        from .handhold_grip import _mat_from_trs
        return _mat_from_trs(pos, quat, (1.0, 1.0, 1.0))

    stages = [
        ("01_frontal_idle", 1, 12),
        ("02_lateral_reach", 2, 14),
        ("03_close_fingers", 3, 10),
        ("04_lift", 4, 12),
        ("05_hold_chest", 5, 12),
        ("06_extend_to_camera", 6, 14),
        ("07_wrist_roll", 7, 16),
        ("08_camera_cuts", 8, 12),
        ("09_place_back", 9, 10),
        ("10_release", 10, 8),
    ]
    n_frames = sum(c for _, _, c in stages)

    frames: list[dict] = []
    prev_arm: ArmIKSolution | None = None
    idx = 0
    for phase_name, stage_num, count in stages:
        for k in range(count):
            u = k / max(1, count - 1)
            s = _smoothstep(u)
            cam = cams["front"]
            cam_cut = "front"
            linked = False
            t_hold = 0.0
            prop_m = t_prop_rest

            if stage_num == 1:
                w_m = _mat_from(w_idle_pos, w_idle_quat)
                t_hold = 0.0
            elif stage_num == 2:
                # Approach idle -> pregrasp (0..0.55) -> grasp (0.55..1.0)
                if u < 0.55:
                    t1 = _smoothstep(u / 0.55)
                    wp = _lerp3(w_idle_pos, w_pregrasp_pos, t1)
                else:
                    t2 = _smoothstep((u - 0.55) / 0.45)
                    wp = _lerp3(w_pregrasp_pos, tuple(w_grasp_pos), t2)
                w_m = _mat_from(wp, w_grasp_quat)
                t_hold = 0.0
            elif stage_num == 3:
                w_m = t_wrist_grasp
                t_hold = s
                linked = k == count - 1
            elif stage_num == 4:
                linked = True
                t_hold = 1.0
                wp = _lerp3(tuple(w_grasp_pos), tuple(w_lift_pos), s)
                wq = _quat_slerp(w_grasp_quat, w_lift_quat, s)
                w_m = _mat_from(wp, wq)
            elif stage_num == 5:
                linked = True
                t_hold = 1.0
                wp = _lerp3(tuple(w_lift_pos), tuple(w_chest_pos), s)
                wq = _quat_slerp(w_lift_quat, w_chest_quat, s)
                w_m = _mat_from(wp, wq)
            elif stage_num == 6:
                linked = True
                t_hold = 1.0
                wp = _lerp3(tuple(w_chest_pos), tuple(w_ext_pos), s)
                wq = _quat_slerp(w_chest_quat, w_ext_quat, s)
                w_m = _mat_from(wp, wq)
            elif stage_num == 7:
                linked = True
                t_hold = 1.0
                # Smooth wrist pronation/supination sweep: 148 -> 192 (dorsal) -> 106 (palm-turning) -> 125 (cut pose)
                if u < 0.28:
                    yaw_d = 148.0 + (192.0 - 148.0) * _smoothstep(u / 0.28)
                    pitch_d = 0.0
                    wp0, wq0, _ = _rolled_wrist(yaw_d, pitch_d)
                    wp = _lerp3(tuple(w_ext_pos), tuple(wp0), _smoothstep(u / 0.28))
                    wq = _quat_slerp(w_ext_quat, wq0, _smoothstep(u / 0.28))
                elif u < 0.78:
                    k7 = _smoothstep((u - 0.28) / 0.50)
                    yaw_d = 192.0 + (106.0 - 192.0) * k7
                    pitch_d = 14.0 * k7
                    wp, wq, _ = _rolled_wrist(yaw_d, pitch_d)
                else:
                    k7b = _smoothstep((u - 0.78) / 0.22)
                    yaw_d = 106.0 + (125.0 - 106.0) * k7b
                    pitch_d = 14.0 + (10.0 - 14.0) * k7b
                    wp, wq, _ = _rolled_wrist(yaw_d, pitch_d)
                w_m = _mat_from(wp, wq)
            elif stage_num == 8:
                linked = True
                t_hold = 1.0
                # Character, arm, hand, and bottle are FROZEN identical across Front -> 3/4 -> Profile!
                w_m = _mat_from(w_cut_pos, w_cut_quat)
                if k < 4:
                    cam = cams["front"]
                    cam_cut = "front"
                elif k < 8:
                    cam = cams["q34"]
                    cam_cut = "q34"
                else:
                    cam = cams["profile"]
                    cam_cut = "profile"
            elif stage_num == 9:
                linked = True
                t_hold = 1.0
                # Smoothly lift-arc back onto exact table resting pose
                wp = _lerp3(tuple(w_cut_pos), tuple(w_grasp_pos), s)
                # Ensure slight clearance arc so bottle bottom stays safely above table until landing
                arc_y = 0.025 * math.sin(math.pi * s)
                wp = (wp[0], wp[1] + arc_y, wp[2])
                wq = _quat_slerp(w_cut_quat, w_grasp_quat, s)
                w_m = _mat_from(wp, wq)
            else:
                linked = False
                t_hold = 1.0 - s
                if u < 0.4:
                    wp = _lerp3(tuple(w_grasp_pos), w_pregrasp_pos, _smoothstep(u / 0.4))
                else:
                    wp = _lerp3(w_pregrasp_pos, w_idle_pos, _smoothstep((u - 0.4) / 0.6))
                w_m = _mat_from(wp, w_grasp_quat)

            bones = blend_bones(pose, t_hold=t_hold)
            rec, prev_arm = _solve_frame_record(
                i=idx,
                phase=phase_name,
                stage_num=stage_num,
                fps=fps,
                n_frames=n_frames,
                arm_spec=arm_spec,
                wrist_mat4_target=w_m,
                prop_world_mat4=prop_m,
                bones=bones,
                linked=linked,
                grip_zone=grip_zone,
                cam=cam,
                prev_arm=prev_arm,
                camera_cut=cam_cut,
            )
            frames.append(rec)
            idx += 1

    pm = bundle["prop_manifest"]
    return {
        "schema": JOB_SCHEMA,
        "renderer": "skinned_glb",
        "fps": fps,
        "scene": _katulu_scene_spec(table_y),
        "axis": AXIS,
        "scene_schema": SCENE_SCHEMA,
        "scene_contract": scene_manifest(camera=cams["front"]),
        "camera": _cam_dict(cams["front"]),
        "views": {"front": _cam_dict(cams["front"])},
        "materials": {
            "profile": "katulu_flat_toon",
            "fill": "#aab494",
            "stroke": "#302c32",
            "stroke_width_px": 2.5,
            "bottle_body": "#c98e4d",
            "bottle_cap": "#ede5d7",
            "bottle_label": "#f3eddf",
            "bottle_cross": "#ab4545",
            "sleeve": "#556e76",
            "table_color": "#a4805c",
            "forearm": True,
        },
        "assets": {
            "hand_glb": hand_glb.name,
            "prop_glb": bundle["prop_path"].name,
            "pose_json": bundle["pose_path"].name,
            "sha256": {
                "hand": _sha256(hand_glb),
                "prop": bundle["prop_sha256"],
                "pose": bundle["pose_sha256"],
            },
            "webxr_profile": "generic-hand",
        },
        "grip": {
            "format": pose.get("format"),
            "version": pose.get("version"),
            "handedness": "right",
            "handBone": str(pose["handBone"]),
            "stable": bool(pose.get("stable", False)),
            "objectInHandBone": pose.get("objectInHandBone"),
            "objectAtRest": pose.get("objectAtRest"),
            "bones": pose.get("bones"),
            "grip_zone": {
                "grip_id": grip_zone.grip_id,
                "prop_id": grip_zone.prop_id,
                "diameter_mm": grip_zone.diameter_mm,
                "allowed_sides": list(grip_zone.allowed_sides),
                "approach_direction_local": list(grip_zone.approach_direction_local),
            },
        },
        "prop": {
            "id": pm.get("asset_id", "medicine_bottle_cup_retarget"),
            "diameter_mm": pm.get("body_diameter_mm"),
            "local_y_min_m": float(pm.get("local_y_min_m", -0.056)),
            "units": "m",
            "mesh": "glb",
            "allow_parametric": False,
        },
        "frames": frames,
        "notes": {
            "spatial_hand_arm": True,
            "ten_stage_acceptance_scene": True,
            "camera_kind": camera_kind,
            "transform_invariant": "T_world_prop = T_world_handBone @ T_handBone_prop",
        },
    }


def build_behind_body_occlusion_job(
    bundle_dir: Path,
    *,
    fps: int = 24,
    width: int = 960,
    height: int = 720,
    assets_dir: Path | None = None,
) -> dict:
    """Build a separate occlusion test job where Katulu's right hand sweeps behind Katulu's torso."""
    from .handhold_grip import _mat_from_trs

    bundle = load_grip_first_bundle(bundle_dir, side="right", prop_asset="medicine_bottle_cup_retarget")
    adir = Path(assets_dir) if assets_dir else DEFAULT_ASSETS_DIR
    hand_glb = adir / "webxr-right.glb"
    grip_zone = grip_zone_from_bundle(bundle, side="right")
    pose = bundle["pose"]
    cam = default_spatial_scene_cameras(kind="perspective", width=width, height=height)["front"]
    table_y = -0.06
    rest_y = table_y - float(grip_zone.local_y_min_m)

    # Place bottle statically on left side of table so it never occludes torso occlusion test
    t_prop_static = prop_world_from_reference((0.20, rest_y, 0.08), up_dir=(0.0, 1.0, 0.0), facing_dir=(0.0, 0.0, 1.0))

    # Sample reference wrist orientations: front-facing vs natural behind-back sweep
    t_prop_ref = prop_world_from_reference((0.0, 0.10, 0.05), up_dir=(0.0, 1.0, 0.0), facing_dir=(math.sin(math.radians(150.0)), 0.0, math.cos(math.radians(150.0))))
    _, w_quat_front, _ = _mat_decompose_trs(solve_wrist_from_prop_grip(t_prop_ref, grip_zone, side="right"))
    t_prop_back = prop_world_from_reference(
        (0.0, 0.10, -0.31),
        up_dir=(0.0, 1.0, 0.0),
        facing_dir=(math.sin(math.radians(190.0)), 0.0, math.cos(math.radians(190.0))),
        roll_deg=75.0,
        roll_axis_world=(1.0, 0.0, 0.0),
    )
    _, w_quat_back, _ = _mat_decompose_trs(solve_wrist_from_prop_grip(t_prop_back, grip_zone, side="right"))

    n_frames = 36
    # Waypoints: front chest -> lateral flank -> strictly behind torso (z=-0.31 < back=-0.22) -> return
    frames: list[dict] = []
    prev_arm: ArmIKSolution | None = None
    open_bones = blend_bones(pose, t_hold=0.15)
    for i in range(n_frames):
        if i <= 7:
            wp = (-0.01, 0.11, 0.05)
            pole = (-0.36, -0.02, -0.18)
            wq = w_quat_front
        elif i <= 14:
            t = _smoothstep((i - 7) / 7.0)
            wq = _quat_slerp(w_quat_front, w_quat_back, t)
            if t < 0.5:
                u = t / 0.5
                wp = _lerp3((-0.01, 0.11, 0.05), (-0.33, 0.08, -0.14), u)
                pole = _lerp3((-0.36, -0.02, -0.18), (-0.46, -0.04, -0.24), u)
            else:
                u = (t - 0.5) / 0.5
                wp = _lerp3((-0.33, 0.08, -0.14), (-0.02, 0.09, -0.31), u)
                pole = _lerp3((-0.46, -0.04, -0.24), (-0.38, -0.02, -0.38), u)
        elif i <= 23:
            wp = (-0.02, 0.09, -0.31)
            pole = (-0.38, -0.02, -0.38)
            wq = w_quat_back
        else:
            t = _smoothstep((i - 23) / 12.0)
            wq = _quat_slerp(w_quat_back, w_quat_front, t)
            if t < 0.5:
                u = t / 0.5
                wp = _lerp3((-0.02, 0.09, -0.31), (-0.33, 0.08, -0.14), u)
                pole = _lerp3((-0.38, -0.02, -0.38), (-0.46, -0.04, -0.24), u)
            else:
                u = (t - 0.5) / 0.5
                wp = _lerp3((-0.33, 0.08, -0.14), (-0.01, 0.11, 0.05), u)
                pole = _lerp3((-0.46, -0.04, -0.24), (-0.36, -0.02, -0.18), u)

        arm_spec = ArmSpec(
            side="right",
            shoulder_world=(-0.16, 0.20, -0.16),
            upper_length_m=0.26,
            forearm_length_m=0.25,
            pole_hint_world=pole,
            neutral_arm_dir=(0.0, -1.0, 0.0),
            limits=ArmJointLimits(),
        )
        phase = "front_visible" if (i <= 7 or i >= 29) else ("behind_torso_occluded" if 15 <= i <= 23 else "flank_sweep")
        rec, prev_arm = _solve_frame_record(
            i=i,
            phase=phase,
            stage_num=1 if phase == "front_visible" else (2 if phase == "flank_sweep" else 3),
            fps=fps,
            n_frames=n_frames,
            arm_spec=arm_spec,
            wrist_mat4_target=_mat_from_trs(wp, wq, (1.0, 1.0, 1.0)),
            prop_world_mat4=t_prop_static,
            bones=open_bones,
            linked=False,
            grip_zone=grip_zone,
            cam=cam,
            prev_arm=prev_arm,
            camera_cut="front",
        )
        frames.append(rec)

    pm = bundle["prop_manifest"]
    return {
        "schema": JOB_SCHEMA,
        "renderer": "skinned_glb",
        "fps": fps,
        "scene": _katulu_scene_spec(table_y),
        "axis": AXIS,
        "scene_schema": SCENE_SCHEMA,
        "camera": _cam_dict(cam),
        "views": {"front": _cam_dict(cam)},
        "materials": {
            "profile": "katulu_flat_toon",
            "fill": "#aab494",
            "stroke": "#302c32",
            "stroke_width_px": 2.5,
            "bottle_body": "#c98e4d",
            "bottle_cap": "#ede5d7",
            "bottle_label": "#f3eddf",
            "bottle_cross": "#ab4545",
            "sleeve": "#556e76",
            "table_color": "#a4805c",
            "forearm": True,
        },
        "assets": {
            "hand_glb": hand_glb.name,
            "prop_glb": bundle["prop_path"].name,
            "pose_json": bundle["pose_path"].name,
            "sha256": {
                "hand": _sha256(hand_glb),
                "prop": bundle["prop_sha256"],
                "pose": bundle["pose_sha256"],
            },
            "webxr_profile": "generic-hand",
        },
        "grip": {
            "format": pose.get("format"),
            "version": pose.get("version"),
            "handedness": "right",
            "handBone": str(pose["handBone"]),
            "stable": bool(pose.get("stable", False)),
            "objectInHandBone": pose.get("objectInHandBone"),
            "objectAtRest": pose.get("objectAtRest"),
            "bones": pose.get("bones"),
        },
        "prop": {
            "id": pm.get("asset_id", "medicine_bottle_cup_retarget"),
            "diameter_mm": pm.get("body_diameter_mm"),
            "local_y_min_m": float(pm.get("local_y_min_m", -0.056)),
            "units": "m",
            "mesh": "glb",
            "allow_parametric": False,
        },
        "frames": frames,
        "notes": {
            "spatial_hand_arm": True,
            "behind_body_occlusion_test": True,
        },
    }
