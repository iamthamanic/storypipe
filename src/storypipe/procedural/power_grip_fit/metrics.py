"""VTK 15-region hold metrics and distal digit-shell polish."""
from __future__ import annotations

from ..hand_protocol import SkinnedHand

import numpy as np

from ..grip_contact_metrics import (
    REGION_BONES_15,
    TARGET_REGIONS_WITHIN_SHELL,
    distal_shell_pass,
    evaluate_power_grip_quality,
)
from ..retarget_godot_webxr import refine_grip_contact_curl
from .geometry import (
    _SEARCH_PEN_CAP_MM,
    CylinderGripTarget,
    _grip_sdf_fn,
    _hand_extents_mm,
    palm_samples_outside_gap_mm,
)


def evaluate_grip_hold_metrics(
    hand: SkinnedHand,
    pose_hold: dict,
    m_oih: np.ndarray,
    curls: dict[str, float],
    *,
    side: str,
    grip: CylinderGripTarget,
    z0_mm: float | None = None,
    r0_mm: float | None = None,
) -> tuple[dict, np.ndarray, dict]:
    """VTK 15-region + distal shell metrics at a hold pose (no re-fit)."""
    table_y = float(grip.table_y_m)
    if z0_mm is None or r0_mm is None:
        z0_mm, r0_mm = _hand_extents_mm(hand, pose_hold)
    dom_row = np.argmax(hand.W, axis=1)
    dom_j = hand.J[np.arange(len(hand.pos)), dom_row]
    dom_name = np.array([hand.nodes[hand.joints[int(ji)]]["name"] for ji in dom_j])
    signed_dist = _grip_sdf_fn(grip)
    dist_bones = [
        "thumb-phalanx-distal",
        "index-finger-phalanx-distal",
        "middle-finger-phalanx-distal",
        "ring-finger-phalanx-distal",
        "pinky-finger-phalanx-distal",
    ]
    thumb_mask = np.isin(dom_name, ["thumb-phalanx-proximal", "thumb-phalanx-distal", "thumb-tip"])
    palm_mask = np.isin(
        dom_name,
        [
            "wrist",
            "thumb-metacarpal",
            "index-finger-metacarpal",
            "middle-finger-metacarpal",
            "ring-finger-metacarpal",
            "pinky-finger-metacarpal",
        ],
    )
    loc = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in pose_hold["bones"]}
    vp, wm = hand.skin(loc)
    mb = np.linalg.inv(wm[hand.name["wrist"]] @ m_oih)
    vw = (mb[:3, :3] @ vp.T).T + mb[:3, 3]
    s_final = signed_dist(vw)
    zf_mm, rf_mm = _hand_extents_mm(hand, pose_hold)
    len_delta_z_pct = round((zf_mm - z0_mm) / z0_mm * 100.0, 2)
    len_delta_r_pct = round((rf_mm - r0_mm) / r0_mm * 100.0, 2)
    regions_15 = {}
    for b in REGION_BONES_15:
        pts = s_final[dom_name == b]
        regions_15[b] = {
            "vertex_count": int(len(pts)),
            "min_signed_mm": round(float(pts.min() * 1000.0), 3) if len(pts) else None,
            "min_abs_mm": round(float(np.abs(pts).min()) * 1000.0, 3) if len(pts) else None,
        }
    s_mm = s_final * 1000.0
    max_all_pen_mm = max(0.0, -float(s_mm.min()))
    thumb_abs_mm = float(np.abs(s_mm[thumb_mask]).min())
    finger_dists = [float(np.abs(s_mm[dom_name == b]).min()) for b in dist_bones[1:] if np.any(dom_name == b)]
    n_fingers_ok = sum(1 for d in finger_dists if d <= 2.0)
    hand_min_y_m = float(vw[:, 1].min())
    table_clearance_mm = round((hand_min_y_m - table_y) * 1000.0, 3)
    metrics = {
        "thumb_min_abs_mm": round(thumb_abs_mm, 3),
        "distal_contact_count": int(n_fingers_ok),
        "distal_gaps_mm": {
            b.split("-")[0]: round(float(np.abs(s_mm[dom_name == b]).min()), 3)
            for b in dist_bones
            if np.any(dom_name == b)
        },
        "distal_5_digits_pass": distal_shell_pass(
            thumb_abs_mm=thumb_abs_mm,
            other_fingers_within_2mm=n_fingers_ok,
            max_pen_mm=max_all_pen_mm,
        ),
        "all_hand_max_penetration_mm": round(max_all_pen_mm, 3),
        "hand_length_delta_pct": len_delta_z_pct,
        "hand_radius_delta_pct": len_delta_r_pct,
        "hand_length_within_3pct": bool(abs(len_delta_z_pct) <= 3.0 and abs(len_delta_r_pct) <= 3.0),
        "palm_max_outside_gap_mm": palm_samples_outside_gap_mm(
            s_final[palm_mask & ~np.isin(dom_name, ["wrist"])]
        ),
        "regions_within_2mm": int(
            sum(
                1
                for b in REGION_BONES_15
                if len(s_final[dom_name == b])
                and float(np.abs(s_final[dom_name == b]).min()) <= 0.002
            )
        ),
        "table_clearance_mm": table_clearance_mm,
        "table_ok": table_clearance_mm >= -0.1,
        "regions_15": regions_15,
        "contact_curl_deg": dict(curls),
    }
    return pose_hold, m_oih, metrics


def polish_distal_digit_shells(
    hand: SkinnedHand,
    pose_wb: dict,
    tgt_rig: dict,
    m_oih: np.ndarray,
    curls: dict[str, float],
    *,
    side: str,
    grip: CylinderGripTarget,
    z0_mm: float,
    r0_mm: float,
    max_passes: int = 8,
) -> tuple[dict, np.ndarray, dict[str, float], dict]:
    """VTK-only chase for index/middle/ring distals without re-running full OIH fit."""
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
    curls_cur = dict(curls)
    m_cur = m_oih
    pose_cur = refine_grip_contact_curl(pose_wb, tgt_rig, side=side, curl_deg_by_joint=curls_cur)
    _, _, met = evaluate_grip_hold_metrics(
        hand, pose_cur, m_cur, curls_cur, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
    )

    def _finger_hits(m: dict) -> int:
        return int(m.get("distal_contact_count", 0))

    for _ in range(max_passes):
        if met.get("distal_5_digits_pass"):
            break
        gaps = met.get("distal_gaps_mm") or {}
        improved = False
        for chain in digit_chains:
            distal_key = chain[-1].split("-")[0]
            if float(gaps.get(distal_key, 99.0)) <= 2.0 + 1e-6:
                continue
            for joint in chain:
                # Positive curl is palmar flexion. A distal that has folded past the
                # bottle only reaches the shell by opening (negative curl); more
                # flexion on that joint adds penetration without closing the gap.
                # Each candidate is measured from this joint's starting pose.
                extras = (1.0, 2.0, 3.0, 5.0, 7.0, 9.0, 12.0)
                if joint == chain[-1]:
                    extras = extras + tuple(-float(d) for d in range(2, 26, 2))
                base_pose = pose_cur
                base_curl = dict(curls_cur)
                for extra in extras:
                    tc = dict(base_curl)
                    tc[joint] = round(base_curl.get(joint, 0.0) + extra, 2)
                    # Opening a distal joint has to be an extra rotation on the
                    # curled pose. Replaying the whole curl from the open hand
                    # with a smaller angle drops the hand out of the 3% length gate.
                    if extra < 0:
                        pose_t = refine_grip_contact_curl(
                            base_pose, tgt_rig, side=side, curl_deg_by_joint={joint: extra}
                        )
                    else:
                        pose_t = refine_grip_contact_curl(
                            pose_wb, tgt_rig, side=side, curl_deg_by_joint=tc
                        )
                    _, _, met_t = evaluate_grip_hold_metrics(
                        hand, pose_t, m_cur, tc, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
                    )
                    if evaluate_power_grip_quality(met_t):
                        continue
                    if float(met_t["all_hand_max_penetration_mm"]) > _SEARCH_PEN_CAP_MM:
                        continue
                    if int(met_t.get("regions_within_2mm", 0)) < TARGET_REGIONS_WITHIN_SHELL:
                        continue
                    if not met_t.get("hand_length_within_3pct"):
                        continue
                    g_mm = float((met_t.get("distal_gaps_mm") or {}).get(distal_key, 99.0))
                    if g_mm + 1e-6 >= float(gaps.get(distal_key, 99.0)):
                        continue
                    curls_cur, pose_cur, met = tc, pose_t, met_t
                    gaps, improved = met_t.get("distal_gaps_mm") or {}, True
                    if met_t.get("distal_5_digits_pass"):
                        break
                if met.get("distal_5_digits_pass") or float(gaps.get(distal_key, 99.0)) <= 2.0 + 1e-6:
                    break
        if not improved:
            break
    return pose_cur, m_cur, curls_cur, met
