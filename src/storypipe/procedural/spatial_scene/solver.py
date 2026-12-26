"""Single-frame spatial arm/wrist/prop solver."""
from __future__ import annotations

from ..arm_ik import ArmIKSolution, ArmSpec, solve_arm_ik_3d
from ..handhold_grip import GripZoneSpec, _mat_decompose_trs, _mat_mul, verify_hold_binding_invariant
from ..scene import CameraSpec, project_world_point
from ..spatial_geometry import segment_may_intersect_torso
from .helpers import _cam_dict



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

    # Torso occlusion volume: sternum box plus right-flank sweep (behind-body job).
    hand_behind_torso = (
        -0.44 <= arm_sol.wrist_world[0] <= 0.14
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
        "arm_torso_overlap": segment_may_intersect_torso(
            arm_sol.shoulder_world,
            arm_sol.elbow_world,
        )
        or segment_may_intersect_torso(arm_sol.elbow_world, arm_sol.wrist_world),
    }
    return rec, arm_sol
