"""Skinned hold-lift-place-release clip sampling."""
from __future__ import annotations

import math
from .math_types import ValidatedGrip, _mat_invert, _mat_lerp_rigid

from .math_types import _mat_from_trs, _mat_mul
from .solve import blend_bones, blend_bones_staggered_release

def sample_skinned_clip(
    grip: ValidatedGrip,
    *,
    n_frames: int = 48,
    fps: int = 24,
    approach_away_radial: bool = False,
) -> list[dict]:
    """Phases approach→release with stable objectInHandBone while linked.

    Transform invariant while holding:
    ``T_world_prop = T_world_handBone @ T_handBone_prop``.
    """
    from ..motion import _phase_at

    pose = grip.pose
    oih = pose["objectInHandBone"]
    oar = pose.get("objectAtRest") or {
        "position": [0.0, 0.0, 0.0],
        "quaternion": [0.0, 0.0, 0.0, 1.0],
        "scale": [1, 1, 1],
    }

    # Handhold solved against objectAtRest (often tilted). Keep that relative grip,
    # then rigidly map the pair onto an upright table fixture at the origin so the
    # skinned contact still matches the validated solve (issue #6).
    prop_rest = _mat_from_trs([0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0], [1, 1, 1])
    t_oih = _mat_from_trs(oih["position"], oih["quaternion"], oih.get("scale", [1, 1, 1]))
    t_oih_inv = _mat_invert(t_oih)
    prop_at_solve = _mat_from_trs(
        oar["position"], oar["quaternion"], oar.get("scale", [1, 1, 1])
    )
    hand_at_solve = _mat_mul(prop_at_solve, t_oih_inv)
    align = _mat_mul(prop_rest, _mat_invert(prop_at_solve))
    hand_at_contact = _mat_mul(align, hand_at_solve)

    # Lift: translate hand (+prop) up in world Y.
    lift = 0.055
    hand_lifted = hand_at_contact[:]
    hand_lifted[13] = hand_at_contact[13] + lift  # column-major ty

    # Rotate about world Y through prop while linked.
    rot_yaw = math.radians(55)

    def yaw_mat(yaw, pivot):
        c, s = math.cos(yaw), math.sin(yaw)
        r = [
            c, 0, -s, 0,
            0, 1, 0, 0,
            s, 0, c, 0,
            0, 0, 0, 1,
        ]
        # T = T_pivot * R * T_-pivot applied to hand: hand' = T_pivot * R * T_-pivot * hand
        tp = [
            1, 0, 0, 0,
            0, 1, 0, 0,
            0, 0, 1, 0,
            pivot[0], pivot[1], pivot[2], 1,
        ]
        tm = [
            1, 0, 0, 0,
            0, 1, 0, 0,
            0, 0, 1, 0,
            -pivot[0], -pivot[1], -pivot[2], 1,
        ]
        return _mat_mul(tp, _mat_mul(r, tm))

    place_offset = (0.04, 0.0, 0.02)
    prop_place = _mat_from_trs(
        [place_offset[0], place_offset[1], place_offset[2]],
        [0.0, 0.0, 0.0, 1.0],
        [1, 1, 1],
    )
    hand_at_place = _mat_mul(prop_place, t_oih_inv)

    # Approach: start further back, move toward contact during the phase
    # (static approach was PH-REV-2316 / issue #8 RED).
    hand_approach_start = hand_at_contact[:]
    hand_approach_end = hand_at_contact[:]
    # Upright table fixture: prop base at world Y=0 after grip-first align.
    table_y = 0.0
    from ..spatial_geometry import approach_table_clearance_lift_m

    clearance_lift = approach_table_clearance_lift_m(
        table_y=table_y,
        wrist_world_y=float(hand_at_contact[13]),
        pose=pose,
        margin_mm=8.0,
    )

    if approach_away_radial:
        rx, rz = float(hand_at_contact[12]), float(hand_at_contact[14])
        rn = math.hypot(rx, rz) or 1.0
        ux, uz = rx / rn, rz / rn
        hand_approach_start[12] = hand_at_contact[12] + 0.085 * ux
        hand_approach_start[13] = hand_at_contact[13] + 0.015 + clearance_lift
        hand_approach_start[14] = hand_at_contact[14] + 0.085 * uz
        hand_approach_end[12] = hand_at_contact[12] + 0.030 * ux
        hand_approach_end[13] = hand_at_contact[13] + 0.006 + clearance_lift * 0.55
        hand_approach_end[14] = hand_at_contact[14] + 0.030 * uz
    else:
        hand_approach_start[14] = hand_at_contact[14] + 0.10  # tz further
        hand_approach_end[14] = hand_at_contact[14] + 0.04
        hand_approach_start[13] = hand_at_contact[13] + clearance_lift
        hand_approach_end[13] = hand_at_contact[13] + clearance_lift * 0.55

    frames: list[dict] = []
    for i in range(n_frames):
        t = i / max(1, n_frames - 1)
        phase, local = _phase_at(t)
        linked = phase in ("hold", "lift", "rotate", "place")
        # Bone close amount
        if phase == "approach":
            t_hold = 0.0
            hand_world = _mat_lerp_rigid(hand_approach_start, hand_approach_end, local)
            prop_world = prop_rest
            linked = False
        elif phase == "close":
            from ..spatial_geometry import wrist_hold_couple_u

            t_hold = local
            wrist_u = wrist_hold_couple_u(t_hold)
            hand_world = _mat_lerp_rigid(hand_approach_end, hand_at_contact, wrist_u)
            if local >= 0.98:
                linked = True
                prop_world = _mat_mul(hand_world, t_oih)
            else:
                linked = False
                prop_world = prop_rest
        elif phase == "hold":
            t_hold = 1.0
            hand_world = hand_at_contact
            prop_world = _mat_mul(hand_world, t_oih)
        elif phase == "lift":
            t_hold = 1.0
            hand_world = _mat_lerp_rigid(hand_at_contact, hand_lifted, local)
            prop_world = _mat_mul(hand_world, t_oih)
        elif phase == "rotate":
            t_hold = 1.0
            prop0 = _mat_mul(hand_lifted, t_oih)
            pivot = (prop0[12], prop0[13], prop0[14])
            R = yaw_mat(rot_yaw * local, pivot)
            hand_world = _mat_mul(R, hand_lifted)
            prop_world = _mat_mul(hand_world, t_oih)
        elif phase == "place":
            t_hold = 1.0
            # Rigid TRS from rotated-lifted toward place (not element-wise matrix lerp).
            prop0 = _mat_mul(hand_lifted, t_oih)
            pivot = (prop0[12], prop0[13], prop0[14])
            R = yaw_mat(rot_yaw, pivot)
            hand_from = _mat_mul(R, hand_lifted)
            hand_world = _mat_lerp_rigid(hand_from, hand_at_place, local)
            prop_world = _mat_mul(hand_world, t_oih)
        else:  # release
            from ..spatial_geometry import (
                release_finger_open_u,
                release_hand_world_ty,
                release_wrist_table_lift_m,
            )

            open_u = release_finger_open_u(local)
            wrist_u = max(0.0, (local - 0.55) / 0.45) if local > 0.55 else 0.0
            lift_open = release_wrist_table_lift_m(
                table_y=table_y,
                wrist_world_y=float(hand_at_place[13]),
                pose=pose,
                open_progress=open_u,
            )
            hand_release = hand_at_place[:]
            if approach_away_radial:
                px = float(hand_at_place[12] - prop_place[12])
                pz = float(hand_at_place[14] - prop_place[14])
                pn = math.hypot(px, pz) or 1.0
                hand_release[12] = hand_at_place[12] + 0.075 * (px / pn)
                hand_release[13] = hand_at_place[13] + 0.015
                hand_release[14] = hand_at_place[14] + 0.075 * (pz / pn)
            else:
                hand_release[14] = hand_at_place[14] + 0.05
            hand_world = _mat_lerp_rigid(hand_at_place, hand_release, wrist_u)
            hand_world[13] = release_hand_world_ty(
                place_ty=float(hand_at_place[13]),
                withdraw_ty=float(hand_release[13]),
                table_lift_m=lift_open,
                wrist_withdraw_u=wrist_u,
            )
            prop_world = prop_place
            linked = False
            bones = blend_bones_staggered_release(pose, open_progress=open_u)
            frames.append({
                "i": i,
                "phase": phase,
                "t": t,
                "t_sec": i / float(fps),
                "linked": linked,
                "bones": bones,
                "hand_world": hand_world,
                "prop_world": prop_world,
                "handBone": grip.hand_bone,
            })
            continue

        bones = blend_bones(pose, t_hold=t_hold)
        frames.append({
            "i": i,
            "phase": phase,
            "t": t,
            "t_sec": i / float(fps),
            "linked": linked,
            "bones": bones,
            "hand_world": hand_world,
            "prop_world": prop_world,
            "handBone": grip.hand_bone,
        })
    return frames
