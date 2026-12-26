"""Distal shell polish, VTK hold finalization, and fit result assembly."""
from __future__ import annotations

import json

import numpy as np

from ..grip_contact_metrics import REGION_BONES_15, distal_shell_pass
from ..retarget_godot_webxr import _mat_to_q
from .context import DIST_BONES, FitContext
from .geometry import _hand_extents_mm, palm_samples_outside_gap_mm
from .intersections import _measure_all_finger_self_intersections, _measure_index_middle_clearance
from .vtk_hold import finalize_power_grip_vtk_hold


def run_distal_and_finalize(ctx: FitContext) -> tuple[dict, np.ndarray, dict, dict]:
    # Live Three.js measure-contact needs thumb + two non-thumb digit shells within 2 mm.
    # Proximal-only polish can hit 11/15 regions while index/middle/ring distals stay open.
    digit_chains: tuple[tuple[str, ...], ...] = (
        (
            "middle-finger-phalanx-proximal",
            "middle-finger-phalanx-intermediate",
            "middle-finger-phalanx-distal",
        ),
        (
            "index-finger-phalanx-proximal",
            "index-finger-phalanx-intermediate",
            "index-finger-phalanx-distal",
        ),
        (
            "ring-finger-phalanx-proximal",
            "ring-finger-phalanx-intermediate",
            "ring-finger-phalanx-distal",
        ),
    )

    for _pass in range(6):
        sdf_d, _, _, _, _ = ctx.metrics_from_state(ctx.m_oih_new, ctx.curls)
        gaps = ctx.distal_gaps_mm(sdf_d)
        hits = ctx.finger_shell_hits(sdf_d)
        thumb_g = float(np.abs(sdf_d[ctx.thumb_mask]).min()) * 1000.0
        _, _, _, pose_chk, _ = ctx.metrics_from_state(ctx.m_oih_new, ctx.curls)
        zt, rt = _hand_extents_mm(ctx.hand, pose_chk)
        len_ok = (
            abs((zt - ctx.z0_mm) / ctx.z0_mm * 100.0) <= 3.0 + 1e-6
            and abs((rt - ctx.r0_mm) / ctx.r0_mm * 100.0) <= 3.0 + 1e-6
        )
        pen_ok = float(-sdf_d.min()) * 1000.0 <= 2.0 + 1e-6
        if thumb_g <= 2.0 + 1e-6 and hits >= 3 and len_ok and pen_ok:
            break
        improved = False
        for chain in digit_chains:
            distal = chain[-1]
            if gaps.get(distal, 99.0) <= 2.0 + 1e-6:
                continue
            for joint in chain:
                for extra in (1.0, 2.0, 3.0, 5.0, 7.0, 9.0, 12.0, 16.0, 20.0, 24.0, 28.0, 32.0):
                    tc = dict(ctx.curls)
                    tc[joint] = round(tc.get(joint, 0.0) + extra, 2)
                    sdf_t, vw_t, vp_t, pt_t, _ = ctx.metrics_from_state(ctx.m_oih_new, tc)
                    if not ctx.phys_ok(sdf_t, vw_t, vp_t, pt_t):
                        continue
                    reg_t = ctx.region_count(sdf_t)
                    if reg_t < 11:
                        continue
                    g_mm = float(np.abs(sdf_t[ctx.dom_name == distal]).min()) * 1000.0
                    hits_t = ctx.finger_shell_hits(sdf_t)
                    thumb_t = float(np.abs(sdf_t[ctx.thumb_mask]).min()) * 1000.0
                    zt, rt = _hand_extents_mm(ctx.hand, pt_t)
                    curl_len_ok = (
                        abs((zt - ctx.z0_mm) / ctx.z0_mm * 100.0) <= 3.0 + 1e-6
                        and abs((rt - ctx.r0_mm) / ctx.r0_mm * 100.0) <= 3.0 + 1e-6
                    )
                    if not curl_len_ok:
                        continue
                    if g_mm + 1e-6 < gaps.get(distal, 99.0) and thumb_t <= 2.1:
                        if hits_t >= hits or g_mm <= 2.0 + 0.05:
                            ctx.curls = tc
                            gaps = ctx.distal_gaps_mm(sdf_t)
                            hits = hits_t
                            improved = True
                            if g_mm <= 2.0 + 1e-6 and hits >= 3 and thumb_t <= 2.0 and curl_len_ok:
                                break
                if gaps.get(distal, 99.0) <= 2.0 + 1e-6:
                    break
        if not improved:
            for tx_mm in (-8.0, -4.0, 0.0, 4.0, 8.0):
                m_try = ctx.m_oih_from_shift(
                    float(ctx.oih_shift_mm[0]) + tx_mm,
                    float(ctx.oih_shift_mm[1]),
                    float(ctx.oih_shift_mm[2]),
                    ctx.oih_drx,
                    ctx.oih_drz,
                )
                sdf_t, vw_t, vp_t, pt_t, _ = ctx.metrics_from_state(m_try, ctx.curls)
                if not ctx.phys_ok(sdf_t, vw_t, vp_t, pt_t) or ctx.region_count(sdf_t) + 1 < ctx.best_regions:
                    continue
                hits_t = ctx.finger_shell_hits(sdf_t)
                if hits_t > hits:
                    ctx.m_oih_new = m_try
                    ctx.oih_shift_mm = (float(ctx.oih_shift_mm[0]) + tx_mm, float(ctx.oih_shift_mm[1]), float(ctx.oih_shift_mm[2]))
                    hits = hits_t
                    improved = True
                    break
        if not improved:
            break

    ctx.m_oih_new, ctx.curls, _ = finalize_power_grip_vtk_hold(
        ctx.hand,
        ctx.pose_base,
        ctx.tgt_rig,
        ctx.m_oih_new,
        ctx.curls,
        side=ctx.side,
        grip=ctx.grip,
        z0_mm=ctx.z0_mm,
        r0_mm=ctx.r0_mm,
    )

    s_final, Vw, Vp_final, pose_out, _ = ctx.metrics_from_state(ctx.m_oih_new, ctx.curls)
    zf_mm, rf_mm = _hand_extents_mm(ctx.hand, pose_out)
    len_delta_z_pct = round((zf_mm - ctx.z0_mm) / ctx.z0_mm * 100.0, 2)
    len_delta_r_pct = round((rf_mm - ctx.r0_mm) / ctx.r0_mm * 100.0, 2)
    idx_mid_clearance = _measure_index_middle_clearance(Vp_final, ctx.dom_name)
    finger_tri = _measure_all_finger_self_intersections(Vp_final, ctx.hand.idx, ctx.dom_name)
    finger_tri["mcp_splay_deg"] = {"index": ctx.best_splay[0], "pinky": ctx.best_splay[1]}

    pose_out = json.loads(json.dumps(pose_out))
    pose_out["objectInHandBone"] = {
        "position": [float(x) for x in ctx.m_oih_new[:3, 3]],
        "quaternion": [float(x) for x in _mat_to_q(ctx.m_oih_new[:3, :3])],
        "scale": [1, 1, 1],
        "note": "Exact wrist-local transform from full-ctx.hand constrained Cup fit (<=0.5mm cap, +-3% ctx.hand length).",
        "fit_euler_deg_xz": [
            round(float(np.degrees(ctx.base_rx + ctx.oih_drx)), 2),
            round(float(np.degrees(ctx.base_rz + ctx.oih_drz)), 2),
        ],
        "fit_shift_mm": [
            round(float(ctx.base_tx * 1000.0 + ctx.oih_shift_mm[0]), 3),
            round(float(ctx.base_ty * 1000.0 + ctx.oih_shift_mm[1]), 3),
            round(float(ctx.base_tz * 1000.0 + ctx.oih_shift_mm[2]), 3),
        ],
        "contact_curl_deg": ctx.curls,
    }

    regions_15 = {}
    for b in REGION_BONES_15:
        pts = s_final[ctx.dom_name == b]
        regions_15[b] = {
            "vertex_count": int(len(pts)),
            "min_signed_mm": round(float(pts.min() * 1000.0), 3) if len(pts) else None,
            "min_abs_mm": round(float(np.abs(pts).min() * 1000.0), 3) if len(pts) else None,
        }

    s_mm = s_final * 1000.0
    max_all_pen_mm = max(0.0, -float(s_mm.min()))
    worst_bone = str(ctx.dom_name[int(np.argmin(s_mm))]) if float(s_mm.min()) < 0.0 else None
    over_05_count = int(np.sum(s_mm < -0.5))
    over_20_count = int(np.sum(s_mm < -2.0))

    thumb_abs_mm = float(np.abs(s_mm[ctx.thumb_mask]).min())
    finger_dists = [float(np.abs(s_mm[ctx.dom_name == b]).min()) for b in DIST_BONES[1:]]
    n_fingers_ok = sum(1 for d in finger_dists if d <= 2.0)

    hand_min_y_m = float(Vw[:, 1].min())
    table_clearance_mm = round((hand_min_y_m - ctx.table_y) * 1000.0, 3)

    metrics = {
        "thumb_min_abs_mm": round(thumb_abs_mm, 3),
        "distal_contact_count": int(n_fingers_ok),
        "distal_gaps_mm": {
            b.split("-")[0]: round(float(np.abs(s_mm[ctx.dom_name == b]).min()), 3) for b in DIST_BONES
        },
        "distal_5_digits_pass": distal_shell_pass(
            thumb_abs_mm=thumb_abs_mm,
            other_fingers_within_2mm=n_fingers_ok,
            max_pen_mm=max_all_pen_mm,
        ),
        "all_hand_max_penetration_mm": round(max_all_pen_mm, 3),
        "all_hand_worst_bone": worst_bone,
        "all_hand_pen_over_05mm_count": over_05_count,
        "all_hand_pen_over_2mm_count": over_20_count,
        "hand_length_uncurled_mm": round(ctx.z0_mm, 2),
        "hand_length_grip_mm": round(zf_mm, 2),
        "hand_length_delta_pct": len_delta_z_pct,
        "hand_radius_delta_pct": len_delta_r_pct,
        "hand_length_within_3pct": bool(abs(len_delta_z_pct) <= 3.0 and abs(len_delta_r_pct) <= 3.0),
        "index_middle_clearance": idx_mid_clearance,
        "finger_tri_intersections": finger_tri,
        "palm_min_signed_mm": round(float(s_mm[ctx.palm_mask].min()), 3),
        "palm_max_outside_gap_mm": palm_samples_outside_gap_mm(
            s_final[ctx.palm_mask & ~np.isin(ctx.dom_name, ["wrist"])]
        ),
        "regions_within_2mm": int(
            sum(
                1
                for b in REGION_BONES_15
                if len(s_final[ctx.dom_name == b])
                and float(np.abs(s_final[ctx.dom_name == b]).min()) <= 0.002
            )
        ),
        "hand_min_y_m": round(hand_min_y_m, 6),
        "table_y_m": round(float(ctx.table_y), 6),
        "table_clearance_mm": table_clearance_mm,
        "table_ok": table_clearance_mm >= -0.1,
        "regions_15": regions_15,
    }
    return pose_out, ctx.m_oih_new, metrics, ctx.curls
