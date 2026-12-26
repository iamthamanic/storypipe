"""Ten-stage spatial hand/arm test animation builder."""
from __future__ import annotations

from ...errors import StoryPipeError
from ..arm_ik import ArmJointLimits, ArmSpec
from ..handhold_grip import _DEFAULT_ASSETS as DEFAULT_ASSETS_DIR, _mat_decompose_trs, _sha256, grip_zone_from_bundle, load_grip_first_bundle, prop_world_from_reference, solve_wrist_from_prop_grip
from ..scene import AXIS, SCENE_SCHEMA, scene_manifest
from ..spatial_geometry import approach_table_clearance_lift_m
from ..three_export import JOB_SCHEMA

import math
from pathlib import Path

from .helpers import _cam_dict, _katulu_scene_spec, default_spatial_scene_cameras
from .ten_stage_loop import run_ten_stage_loop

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
    approach_lift = approach_table_clearance_lift_m(
        table_y=table_y,
        wrist_world_y=float(w_grasp_pos[1]),
        pose=pose,
        margin_mm=8.0,
    )
    w_pregrasp_pos = (
        w_grasp_pos[0] + 0.055 * approach_world[0],
        w_grasp_pos[1] + 0.015 + approach_lift,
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
        from ..handhold_grip import _mat_from_trs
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


    pm = bundle["prop_manifest"]
    frames = run_ten_stage_loop(_mat_from=_mat_from, _rolled_wrist=_rolled_wrist, arm_spec=arm_spec, cams=cams, fps=fps, grip_zone=grip_zone, n_frames=n_frames, pose=pose, stages=stages, t_prop_rest=t_prop_rest, table_y=table_y, w_chest_pos=w_chest_pos, w_chest_quat=w_chest_quat, w_cut_pos=w_cut_pos, w_cut_quat=w_cut_quat, w_ext_pos=w_ext_pos, w_ext_quat=w_ext_quat, w_grasp_pos=w_grasp_pos, w_grasp_quat=w_grasp_quat, w_idle_pos=w_idle_pos, w_idle_quat=w_idle_quat, w_lift_pos=w_lift_pos, w_lift_quat=w_lift_quat, w_pregrasp_pos=w_pregrasp_pos)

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
