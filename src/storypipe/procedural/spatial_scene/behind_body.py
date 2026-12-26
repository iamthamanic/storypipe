"""Behind-body occlusion test job builder."""
from __future__ import annotations

from ..arm_ik import ArmIKSolution, ArmJointLimits, ArmSpec
from ..handhold_grip import _DEFAULT_ASSETS as DEFAULT_ASSETS_DIR, _mat_decompose_trs, _quat_slerp, _sha256, blend_bones, grip_zone_from_bundle, load_grip_first_bundle, prop_world_from_reference, solve_wrist_from_prop_grip
from ..scene import AXIS, SCENE_SCHEMA
from ..three_export import JOB_SCHEMA
from .helpers import _behind_body_pole_prev_blend, _clamp_wrist_step, _eval_waypoint_chain, _solve_behind_body_frame_with_subbeat

import math
from pathlib import Path

from .helpers import _cam_dict, _katulu_scene_spec, _lerp3, _smoothstep, default_spatial_scene_cameras
from .solver import _solve_frame_record

def build_behind_body_occlusion_job(
    bundle_dir: Path,
    *,
    fps: int = 24,
    width: int = 960,
    height: int = 720,
    assets_dir: Path | None = None,
) -> dict:
    """Build a separate occlusion test job where Katulu's right hand sweeps behind Katulu's torso."""
    from ..handhold_grip import _mat_from_trs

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
        roll_deg=42.0,
        roll_axis_world=(1.0, 0.0, 0.0),
    )
    _, w_quat_back, _ = _mat_decompose_trs(solve_wrist_from_prop_grip(t_prop_back, grip_zone, side="right"))

    n_frames = 48
    pole_front = (-0.36, -0.02, -0.18)
    pole_flank = (-0.420, -0.006, -0.270)
    pole_behind = (-0.42, -0.01, -0.40)
    wp_front = (-0.01, 0.11, 0.05)
    wp_flank = (-0.38, 0.102, -0.17)
    wp_tuck_flank = (-0.42, 0.118, -0.215)
    wp_lat_behind = (-0.39, 0.161, -0.278)
    wp_deep_behind = (-0.405, 0.155, -0.355)
    wp_tuck_peak = (-0.17, 0.149, -0.324)
    pole_lat = (-0.50, -0.01, -0.30)
    pole_lat_tuck = (-0.72, 0.02, -0.29)
    pole_deep = (-0.52, 0.0, -0.38)
    path_u_in = [0.0, 0.30, 0.44, 0.52, 0.58, 1.0]
    path_u_pole_in = [0.0, 0.32, 0.50, 0.54, 0.88, 1.0]
    path_u_out = [0.0, 0.30, 0.56, 0.74, 1.0]
    path_u_pole_out = [0.0, 0.22, 0.42, 0.58, 0.76, 1.0]
    wps_in = [wp_front, wp_flank, wp_tuck_flank, wp_lat_behind, wp_deep_behind, wp_tuck_peak]
    wps_out = [wp_tuck_peak, wp_deep_behind, wp_lat_behind, wp_flank, wp_front]
    poles_in = [pole_front, pole_flank, pole_lat, pole_lat_tuck, pole_lat_tuck, pole_behind]
    poles_out = [pole_behind, pole_deep, pole_lat_tuck, pole_lat, pole_flank, pole_front]

    def _path_state(i: int) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple]:
        if i <= 7:
            return wp_front, pole_front, w_quat_front
        if i <= 23:
            u = _smoothstep((i - 7) / 16.0)
            u_pole = _smoothstep((i - 7) / 19.0)
            wp = _eval_waypoint_chain(wps_in, path_u_in, u)
            pole = _eval_waypoint_chain(poles_in, path_u_pole_in, u_pole)
            wq = _quat_slerp(w_quat_front, w_quat_back, u)
            return wp, pole, wq
        u = _smoothstep((i - 23) / 25.0)
        u_pole = _smoothstep((i - 23) / 25.0)
        wp = _eval_waypoint_chain(wps_out, path_u_out, u)
        pole = _eval_waypoint_chain(poles_out, path_u_pole_out, u_pole)
        # Homing wrist quat to front faster than wrist path so return flank passes flex cap.
        u_wq = _smoothstep(min(1.0, u / 0.38))
        wq = _quat_slerp(w_quat_back, w_quat_front, u_wq)
        return wp, pole, wq

    arm_base = ArmSpec(
        side="right",
        shoulder_world=(-0.16, 0.20, -0.16),
        upper_length_m=0.26,
        forearm_length_m=0.25,
        pole_hint_world=pole_front,
        neutral_arm_dir=(0.0, -1.0, 0.0),
        limits=ArmJointLimits(),
    )
    frames: list[dict] = []
    prev_arm: ArmIKSolution | None = None
    open_bones = blend_bones(pose, t_hold=0.15)
    prev_wp_target: tuple[float, float, float] | None = None
    prev_pole: tuple[float, float, float] | None = None
    prev_rec: dict | None = None
    for i in range(n_frames):
        wp, pole, wq = _path_state(i)
        if prev_pole is not None:
            pole = _lerp3(prev_pole, pole, 0.322)
        prev_pole = pole
        if i <= 7:
            max_step = 0.040
        elif i <= 16:
            max_step = 0.042 + 0.014 * ((i - 7) / 16.0)
        elif i <= 22:
            max_step = 0.055 + 0.0146 * _smoothstep((i - 16) / 6.0)
        elif i <= 23:
            max_step = 0.060
        elif i <= 28:
            max_step = 0.046
        else:
            max_step = 0.052
        wp = _clamp_wrist_step(prev_wp_target, wp, max_step_m=max_step)
        prev_wp_target = wp
        arm_spec = ArmSpec(
            side=arm_base.side,
            shoulder_world=arm_base.shoulder_world,
            upper_length_m=arm_base.upper_length_m,
            forearm_length_m=arm_base.forearm_length_m,
            pole_hint_world=pole,
            neutral_arm_dir=arm_base.neutral_arm_dir,
            limits=arm_base.limits,
            pole_prev_blend=_behind_body_pole_prev_blend(i) if 17 <= i <= 20 else 0.85,
        )
        phase = "front_visible" if (i <= 7 or i >= 38) else ("behind_torso_occluded" if 15 <= i <= 23 else "flank_sweep")
        solve_kwargs = {
            "i": i,
            "phase": phase,
            "stage_num": 1 if phase == "front_visible" else (2 if phase == "flank_sweep" else 3),
            "fps": fps,
            "n_frames": n_frames,
            "wrist_mat4_target": _mat_from_trs(wp, wq, (1.0, 1.0, 1.0)),
            "prop_world_mat4": t_prop_static,
            "bones": open_bones,
            "linked": False,
            "grip_zone": grip_zone,
            "cam": cam,
            "camera_cut": "front",
        }
        if 17 <= i <= 24 or i in (38, 39, 40):
            rec, prev_arm = _solve_behind_body_frame_with_subbeat(
                frame_i=i,
                arm_spec=arm_spec,
                prev_rec=prev_rec,
                prev_arm=prev_arm,
                solve_kwargs=solve_kwargs,
            )
        else:
            rec, prev_arm = _solve_frame_record(arm_spec=arm_spec, prev_arm=prev_arm, **solve_kwargs)
            rec["pole_prev_blend_applied"] = float(arm_spec.pole_prev_blend)
        prev_rec = rec
        frames.append(rec)

    scene = _katulu_scene_spec(table_y)

    pm = bundle["prop_manifest"]
    return {
        "schema": JOB_SCHEMA,
        "renderer": "skinned_glb",
        "fps": fps,
        "scene": scene,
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
