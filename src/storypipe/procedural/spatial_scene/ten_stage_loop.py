"""Frame loop for the ten-stage spatial hand/arm acceptance animation."""
from __future__ import annotations

from ..arm_ik import ArmIKSolution
from ..handhold_grip import _mat_decompose_trs, _quat_slerp, blend_bones, blend_bones_staggered_release
from ..scene import project_world_point
from ..spatial_geometry import release_finger_open_u, release_hand_world_ty, release_wrist_table_lift_m, wrist_hold_couple_u

import math

from .helpers import _clamp_wrist_step, _lerp3, _smoothstep
from .solver import _solve_frame_record


def run_ten_stage_loop(
    *,
    _mat_from,
    _rolled_wrist,
    arm_spec,
    cams,
    fps,
    grip_zone,
    n_frames,
    pose,
    stages,
    t_prop_rest,
    table_y,
    w_chest_pos,
    w_chest_quat,
    w_cut_pos,
    w_cut_quat,
    w_ext_pos,
    w_ext_quat,
    w_grasp_pos,
    w_grasp_quat,
    w_idle_pos,
    w_idle_quat,
    w_lift_pos,
    w_lift_quat,
    w_pregrasp_pos,
) -> list[dict]:
    frames: list[dict] = []
    prev_arm: ArmIKSolution | None = None
    prev_wp_target: tuple[float, float, float] | None = None
    s8_frozen: dict | None = None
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
                # Reach pregrasp with open hand; final close+inward wrist is stage 3.
                t1 = _smoothstep(u)
                wp = _lerp3(w_idle_pos, w_pregrasp_pos, t1)
                w_m = _mat_from(wp, w_grasp_quat)
                t_hold = 0.0
            elif stage_num == 3:
                t_hold = s
                wrist_u = _smoothstep(wrist_hold_couple_u(t_hold))
                wp = _lerp3(w_pregrasp_pos, tuple(w_grasp_pos), wrist_u)
                # Thumb tip otherwise passes 2.5 mm into the bottle on one
                # close sample. 1.2 mm back along Z clears it; ends stay put.
                bump = math.exp(-((u - 0.78) / 0.04) ** 2)
                wp = (wp[0], wp[1], wp[2] - 0.0012 * bump)
                w_m = _mat_from(wp, w_grasp_quat)
                linked = (k == count - 1) and t_hold >= 0.98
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
                open_u = release_finger_open_u(u)
                wrist_u = max(0.0, (u - 0.55) / 0.45) if u > 0.55 else 0.0
                if wrist_u < 1e-6:
                    wp = tuple(w_grasp_pos)
                elif wrist_u < 0.4:
                    wp = _lerp3(tuple(w_grasp_pos), w_pregrasp_pos, _smoothstep(wrist_u / 0.4))
                else:
                    wp = _lerp3(w_pregrasp_pos, w_idle_pos, _smoothstep((wrist_u - 0.4) / 0.6))
                lift = release_wrist_table_lift_m(
                    table_y=table_y,
                    wrist_world_y=float(w_grasp_pos[1]),
                    pose=pose,
                    open_progress=open_u,
                )
                withdraw_ty = float(wp[1])
                wp = (
                    wp[0],
                    release_hand_world_ty(
                        place_ty=float(w_grasp_pos[1]),
                        withdraw_ty=withdraw_ty,
                        table_lift_m=lift,
                        wrist_withdraw_u=wrist_u,
                    ),
                    wp[2],
                )
                wp = _clamp_wrist_step(prev_wp_target, wp, max_step_m=0.034)
                prev_wp_target = wp
                w_m = _mat_from(wp, w_grasp_quat)
                bones = blend_bones_staggered_release(pose, open_progress=open_u)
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
                continue

            bones = blend_bones(pose, t_hold=t_hold)
            pos, _, _ = _mat_decompose_trs(w_m)
            prev_wp_target = tuple(pos)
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
            if stage_num == 8:
                if k == 0:
                    s8_frozen = {
                        "arm": rec["arm"],
                        "hand_world": rec["hand_world"],
                        "prop_world": rec["prop_world"],
                        "hold_binding": rec["hold_binding"],
                        "depth_m": rec["depth_m"],
                    }
                elif s8_frozen is not None:
                    rec["arm"] = s8_frozen["arm"]
                    rec["hand_world"] = s8_frozen["hand_world"]
                    rec["prop_world"] = s8_frozen["prop_world"]
                    rec["hold_binding"] = s8_frozen["hold_binding"]
                    rec["depth_m"] = s8_frozen["depth_m"]
                    proj_wrist = project_world_point(rec["arm"]["wrist_world"], cam)
                    proj_elbow = project_world_point(rec["arm"]["elbow_world"], cam)
                    proj_shoulder = project_world_point(rec["arm"]["shoulder_world"], cam)
                    p_pos, _, _ = _mat_decompose_trs(rec["prop_world"])
                    proj_prop = project_world_point((float(p_pos[0]), float(p_pos[1]), float(p_pos[2])), cam)
                    rec["projected"] = {
                        "shoulder": [proj_shoulder["x_px"], proj_shoulder["y_px"]],
                        "elbow": [proj_elbow["x_px"], proj_elbow["y_px"]],
                        "wrist": [proj_wrist["x_px"], proj_wrist["y_px"]],
                        "prop": [proj_prop["x_px"], proj_prop["y_px"]],
                    }
            frames.append(rec)
            idx += 1


    return frames
