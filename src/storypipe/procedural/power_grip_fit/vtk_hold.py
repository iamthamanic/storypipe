"""Rigid OIH distal nudge and final VTK hold coherence pass."""
from __future__ import annotations

from ..hand_protocol import SkinnedHand

import numpy as np

from ..grip_contact_metrics import (
    TARGET_REGIONS_WITHIN_SHELL,
    evaluate_power_grip_quality,
)
from ..retarget_godot_webxr import refine_grip_contact_curl
from .geometry import (
    _SEARCH_PEN_CAP_MM,
    CylinderGripTarget,
    _finite_or_missing,
    reduce_curls,
    region_quota_floor,
)
from .metrics import evaluate_grip_hold_metrics, polish_distal_digit_shells


def nudge_oih_for_distal_vtk(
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
    min_regions: int = 11,
    require_length_ok: bool = True,
) -> tuple[dict, np.ndarray, dict[str, float], dict]:
    """Rigid OIH translation only — close VTK distal shells without curling (keeps Agent C quota)."""
    curls_fx = dict(curls)
    pose_fx = refine_grip_contact_curl(pose_wb, tgt_rig, side=side, curl_deg_by_joint=curls_fx)
    _, _, met_best = evaluate_grip_hold_metrics(
        hand, pose_fx, m_oih, curls_fx, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
    )
    m_best = m_oih.copy()

    def _score(m: dict) -> tuple[int, ...]:
        gaps = m.get("distal_gaps_mm") or {}
        gap_sum = sum(float(v) for v in gaps.values())
        lz = abs(_finite_or_missing(m.get("hand_length_delta_pct"), 99.0))
        rz = abs(_finite_or_missing(m.get("hand_radius_delta_pct"), 99.0))
        return (
            int(bool(m.get("distal_5_digits_pass"))),
            int(bool(m.get("hand_length_within_3pct"))),
            int(m.get("distal_contact_count", 0)),
            -gap_sum,
            int(m.get("regions_within_2mm", 0)),
            -lz,
            -rz,
        )

    best_sc = _score(met_best)
    if met_best.get("distal_5_digits_pass") and met_best.get("hand_length_within_3pct"):
        return pose_fx, m_best, curls_fx, met_best

    tx_vals = (
        (-8.0, -6.0, -5.0, -4.0, -3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0)
        if not require_length_ok
        else (-5.0, -3.5, -2.0, -1.0, 0.0, 1.0, 2.0, 3.5, 5.0)
    )
    for tx in tx_vals:
        for ty in (-2.5, 0.0, 2.5):
            for tz in (-2.5, 0.0, 2.5):
                tweak = np.eye(4)
                tweak[:3, 3] = np.array([tx, ty, tz], dtype=float) / 1000.0
                m_try = m_oih @ tweak
                _, _, met = evaluate_grip_hold_metrics(
                    hand, pose_fx, m_try, curls_fx, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
                )
                if evaluate_power_grip_quality(met):
                    continue
                if int(met.get("regions_within_2mm", 0)) < min_regions:
                    continue
                if float(met["all_hand_max_penetration_mm"]) > _SEARCH_PEN_CAP_MM:
                    continue
                if require_length_ok and not met.get("hand_length_within_3pct"):
                    continue
                sc = _score(met)
                if sc > best_sc:
                    m_best, met_best, best_sc = m_try, met, sc
                    if met_best.get("distal_5_digits_pass"):
                        return pose_fx, m_best, curls_fx, met_best
    return pose_fx, m_best, curls_fx, met_best


def _vtk_hold_coherent(met: dict) -> bool:
    """VTK gates aligned with freeze live refine (_vtk_hold_ok)."""
    return bool(
        met.get("distal_5_digits_pass")
        and float(met.get("all_hand_max_penetration_mm", 99.0)) <= 2.0
        and met.get("hand_length_within_3pct")
        and not evaluate_power_grip_quality(met)
    )


def finalize_power_grip_vtk_hold(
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
) -> tuple[np.ndarray, dict[str, float], dict]:
    """Close distal shells and ±3% length before Three.js measure-contact refine."""
    curls = dict(curls)
    m_cur = m_oih
    pose_cur = refine_grip_contact_curl(pose_wb, tgt_rig, side=side, curl_deg_by_joint=curls)
    _, m_cur, met = evaluate_grip_hold_metrics(
        hand, pose_cur, m_cur, curls, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
    )
    if _vtk_hold_coherent(met):
        return m_cur, curls, met

    # Over-curl shrinks hand extent; relax before distal chase so polish does not steal Agent C quota.
    for _ in range(28):
        if met.get("hand_length_within_3pct"):
            break
        curls = reduce_curls(curls)
        pose_cur = refine_grip_contact_curl(pose_wb, tgt_rig, side=side, curl_deg_by_joint=curls)
        _, m_cur, met = evaluate_grip_hold_metrics(
            hand, pose_cur, m_cur, curls, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
        )
        if int(met.get("regions_within_2mm", 0)) < 11:
            break

    if not met.get("distal_5_digits_pass"):
        _, m_cur, curls, met = polish_distal_digit_shells(
            hand,
            pose_wb,
            tgt_rig,
            m_cur,
            curls,
            side=side,
            grip=grip,
            z0_mm=z0_mm,
            r0_mm=r0_mm,
            max_passes=14,
        )

    if not _vtk_hold_coherent(met):
        _, m_cur, curls, met = nudge_oih_for_distal_vtk(
            hand,
            pose_wb,
            tgt_rig,
            m_cur,
            curls,
            side=side,
            grip=grip,
            z0_mm=z0_mm,
            r0_mm=r0_mm,
            min_regions=min(11, region_quota_floor(met.get("regions_within_2mm"))),
        )

    if not met.get("distal_5_digits_pass"):
        thumb_g = _finite_or_missing(met.get("thumb_min_abs_mm"), 99.0)
        if thumb_g > 2.0:
            for jn in ("thumb-phalanx-distal", "thumb-phalanx-proximal", "thumb-metacarpal"):
                for extra in (1.0, 2.0, 3.0, 5.0, 8.0, 12.0, 16.0):
                    tc = dict(curls)
                    tc[jn] = round(tc.get(jn, 0.0) + extra, 2)
                    pose_t = refine_grip_contact_curl(pose_wb, tgt_rig, side=side, curl_deg_by_joint=tc)
                    _, _, met_t = evaluate_grip_hold_metrics(
                        hand, pose_t, m_cur, tc, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
                    )
                    if evaluate_power_grip_quality(met_t):
                        continue
                    if not met_t.get("hand_length_within_3pct"):
                        continue
                    if float(met_t["all_hand_max_penetration_mm"]) > _SEARCH_PEN_CAP_MM:
                        continue
                    if int(met_t.get("regions_within_2mm", 0)) < TARGET_REGIONS_WITHIN_SHELL:
                        continue
                    new_thumb = _finite_or_missing(met_t.get("thumb_min_abs_mm"), 99.0)
                    if new_thumb + 1e-6 < thumb_g or met_t.get("distal_5_digits_pass"):
                        curls, met = tc, met_t
                        thumb_g = new_thumb
                    if met.get("distal_5_digits_pass"):
                        break
                if met.get("distal_5_digits_pass"):
                    break

    if not met.get("hand_length_within_3pct"):
        for _ in range(20):
            curls = reduce_curls(curls, 0.97)
            pose_cur = refine_grip_contact_curl(pose_wb, tgt_rig, side=side, curl_deg_by_joint=curls)
            _, m_cur, met = evaluate_grip_hold_metrics(
                hand, pose_cur, m_cur, curls, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
            )
            if met.get("hand_length_within_3pct") and int(met.get("regions_within_2mm", 0)) >= 11:
                break

    if not met.get("distal_5_digits_pass"):
        _, m_cur, curls, met = polish_distal_digit_shells(
            hand,
            pose_wb,
            tgt_rig,
            m_cur,
            curls,
            side=side,
            grip=grip,
            z0_mm=z0_mm,
            r0_mm=r0_mm,
            max_passes=10,
        )

    if not _vtk_hold_coherent(met):
        _, m_cur, curls, met = nudge_oih_for_distal_vtk(
            hand,
            pose_wb,
            tgt_rig,
            m_cur,
            curls,
            side=side,
            grip=grip,
            z0_mm=z0_mm,
            r0_mm=r0_mm,
            min_regions=min(TARGET_REGIONS_WITHIN_SHELL, int(met.get("regions_within_2mm") or TARGET_REGIONS_WITHIN_SHELL)),
        )

    return m_cur, curls, met
