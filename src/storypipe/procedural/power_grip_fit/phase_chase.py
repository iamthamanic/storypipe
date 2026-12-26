"""Per-missing-region curl chase, left-hand deep chase, and penetration relief."""
from __future__ import annotations

import numpy as np

from ..grip_contact_metrics import REGION_BONES_15
from .context import FitContext


def run_region_chase(ctx: FitContext) -> None:
    # Last pass: per-missing-region curl chase at best OIH (physics-only gate).
    if ctx.best_regions < 11:
        for _pass in range(2):
            sdf_ch, _, _, _, _ = ctx.metrics_from_state(ctx.m_oih_new, ctx.curls)
            for bone in REGION_BONES_15:
                bm = ctx.dom_name == bone
                if not np.any(bm) or float(np.abs(sdf_ch[bm]).min()) <= 0.002:
                    continue
                joint = bone
                for extra in (1.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 16.0, 20.0):
                    tc = dict(ctx.curls)
                    tc[joint] = round(tc.get(joint, 0.0) + extra, 2)
                    sdf_t, vw_t, vp_t, pt_t, palm_t = ctx.metrics_from_state(ctx.m_oih_new, tc)
                    if not ctx.phys_ok(sdf_t, vw_t, vp_t, pt_t):
                        continue
                    reg_t = ctx.region_count(sdf_t)
                    pen_t = max(0.0, -float(sdf_t.min())) * 1000.0
                    if ctx.better(reg_t, palm_t, pen_t):
                        ctx.curls = tc
                        ctx.best_regions, ctx.best_palm, ctx.best_pen = reg_t, palm_t, pen_t
                        sdf_ch = sdf_t

    def _curl_chase_bone(sdf_ref: np.ndarray, *, max_gap_mm: float, max_extra: float) -> np.ndarray | None:
        chase_order: list[tuple[str, float]] = []
        for bone in REGION_BONES_15:
            bm = ctx.dom_name == bone
            if not np.any(bm):
                continue
            gap_mm = float(np.abs(sdf_ref[bm]).min()) * 1000.0
            if gap_mm <= 2.0 or gap_mm > max_gap_mm:
                continue
            chase_order.append((bone, gap_mm))
        chase_order.sort(key=lambda x: x[1])
        sdf_out: np.ndarray | None = None
        for bone, gap_mm in chase_order:
            bm = ctx.dom_name == bone
            joint = bone
            lo, hi, pick = 0.0, max_extra, 0.0
            for _ in range(12):
                mid = 0.5 * (lo + hi)
                tc = dict(ctx.curls)
                tc[joint] = round(tc.get(joint, 0.0) + mid, 2)
                sdf_t, vw_t, vp_t, pt_t, palm_t = ctx.metrics_from_state(ctx.m_oih_new, tc)
                if not ctx.phys_ok(sdf_t, vw_t, vp_t, pt_t):
                    hi = mid
                    continue
                g2 = float(np.abs(sdf_t[bm]).min()) * 1000.0
                if g2 <= 2.0:
                    pick = mid
                    lo = mid
                elif g2 < gap_mm:
                    pick = mid
                    lo = mid
                else:
                    hi = mid
            if pick > 0.05:
                tc = dict(ctx.curls)
                tc[joint] = round(tc.get(joint, 0.0) + pick, 2)
                sdf_t, vw_t, vp_t, pt_t, palm_t = ctx.metrics_from_state(ctx.m_oih_new, tc)
                if ctx.phys_ok(sdf_t, vw_t, vp_t, pt_t):
                    reg_t = ctx.region_count(sdf_t)
                    pen_t = max(0.0, -float(sdf_t.min())) * 1000.0
                    if ctx.better(reg_t, palm_t, pen_t):
                        ctx.curls = tc
                        ctx.best_regions, ctx.best_palm, ctx.best_pen = reg_t, palm_t, pen_t
                        sdf_out = sdf_t
        return sdf_out

    if ctx.best_regions < 11:
        sdf_b, _, _, _, _ = ctx.metrics_from_state(ctx.m_oih_new, ctx.curls)
        near_cap = 5.5 if ctx.side == "left" else 4.0
        for _ in range(2):
            updated = _curl_chase_bone(sdf_b, max_gap_mm=near_cap, max_extra=14.0)
            if updated is None:
                break
            sdf_b = updated
        if ctx.side == "left":
            for _ in range(3):
                updated = _curl_chase_bone(sdf_b, max_gap_mm=12.0, max_extra=28.0)
                if updated is None:
                    break
                sdf_b = updated

    if ctx.best_regions < 11 and ctx.side == "left":
        for joint, extra_hi in (
            ("thumb-metacarpal", 36.0),
            ("thumb-phalanx-proximal", 20.0),
            ("thumb-phalanx-distal", 14.0),
            ("middle-finger-phalanx-intermediate", 22.0),
            ("index-finger-phalanx-distal", 26.0),
            ("middle-finger-phalanx-proximal", 14.0),
            ("ring-finger-phalanx-distal", 24.0),
            ("pinky-finger-phalanx-distal", 24.0),
            ("ring-finger-phalanx-intermediate", 18.0),
            ("pinky-finger-phalanx-intermediate", 18.0),
        ):
            sdf_b, _, _, _, _ = ctx.metrics_from_state(ctx.m_oih_new, ctx.curls)
            bm = ctx.dom_name == joint
            if not np.any(bm):
                continue
            gap_mm = float(np.abs(sdf_b[bm]).min()) * 1000.0
            if gap_mm <= 2.0:
                continue
            for extra in (2.0, 4.0, 6.0, 8.0, 10.0, 12.0, extra_hi):
                tc = dict(ctx.curls)
                tc[joint] = round(tc.get(joint, 0.0) + extra, 2)
                sdf_t, vw_t, vp_t, pt_t, palm_t = ctx.metrics_from_state(ctx.m_oih_new, tc)
                if not ctx.phys_ok(sdf_t, vw_t, vp_t, pt_t):
                    continue
                reg_t = ctx.region_count(sdf_t)
                pen_t = max(0.0, -float(sdf_t.min())) * 1000.0
                if ctx.better(reg_t, palm_t, pen_t) or (
                    reg_t >= 11 and reg_t > ctx.best_regions
                ):
                    ctx.curls = tc
                    ctx.best_regions, ctx.best_palm, ctx.best_pen = reg_t, palm_t, pen_t
                    if reg_t >= 11:
                        break
            if ctx.best_regions >= 11:
                break

    if ctx.best_regions < 11 and ctx.side == "left":
        sdf_tm, _, _, _, _ = ctx.metrics_from_state(ctx.m_oih_new, ctx.curls)
        mc_m = ctx.dom_name == "thumb-metacarpal"
        if np.any(mc_m) and float(np.abs(sdf_tm[mc_m]).min()) * 1000.0 > 2.0:
            for sign in (1.0, -1.0):
                for drz_try in (ctx.oih_drz, ctx.oih_drz + 0.09, ctx.oih_drz - 0.09):
                    for mc_extra in (4.0, 8.0, 12.0, 16.0, 20.0, 24.0):
                        tc = dict(ctx.curls)
                        tc["thumb-metacarpal"] = round(
                            tc.get("thumb-metacarpal", 0.0) + sign * mc_extra, 2
                        )
                        m_try = ctx.m_oih_from_shift(
                            float(ctx.oih_shift_mm[0]),
                            float(ctx.oih_shift_mm[1]),
                            float(ctx.oih_shift_mm[2]),
                            ctx.oih_drx,
                            drz_try,
                        )
                        sdf_t, vw_t, vp_t, pt_t, palm_t = ctx.metrics_from_state(m_try, tc)
                        if not ctx.phys_ok(sdf_t, vw_t, vp_t, pt_t):
                            continue
                        reg_t = ctx.region_count(sdf_t)
                        if reg_t < ctx.best_regions:
                            continue
                        pen_t = max(0.0, -float(sdf_t.min())) * 1000.0
                        if ctx.better(reg_t, palm_t, pen_t) or reg_t >= 11:
                            ctx.m_oih_new, ctx.curls = m_try, tc
                            ctx.oih_drz = drz_try
                            ctx.best_regions, ctx.best_palm, ctx.best_pen = reg_t, palm_t, pen_t
                            if reg_t >= 11:
                                break
                    if ctx.best_regions >= 11:
                        break
                if ctx.best_regions >= 11:
                    break

    if ctx.best_palm > 0.002 and ctx.best_pen > 1.4:
        sdf_w, _, _, _, _ = ctx.metrics_from_state(ctx.m_oih_new, ctx.curls)
        pen_idx = int(np.argmin(sdf_w * 1000.0))
        worst_bone = str(ctx.dom_name[pen_idx])
        if float(sdf_w[pen_idx]) < -0.0015 and worst_bone in ctx.curls:
            for relieve in (0.5, 1.0, 1.5, 2.0):
                tc = dict(ctx.curls)
                tc[worst_bone] = round(tc.get(worst_bone, 0.0) - relieve, 2)
                for tx_mm in (-6.0, -3.0, 0.0, 3.0, 6.0):
                    m_try = ctx.m_oih_from_shift(
                        float(ctx.oih_shift_mm[0]) + tx_mm,
                        float(ctx.oih_shift_mm[1]),
                        float(ctx.oih_shift_mm[2]),
                        ctx.oih_drx,
                        ctx.oih_drz,
                    )
                    sdf_p, vw_p, vp_p, pt_p, palm_p = ctx.metrics_from_state(m_try, tc)
                    if not ctx.phys_ok(sdf_p, vw_p, vp_p, pt_p):
                        continue
                    reg_p = ctx.region_count(sdf_p)
                    pen_p = max(0.0, -float(sdf_p.min())) * 1000.0
                    if reg_p >= 11 and palm_p + 1e-6 < ctx.best_palm:
                        ctx.m_oih_new, ctx.curls = m_try, tc
                        ctx.best_regions, ctx.best_palm, ctx.best_pen = reg_p, palm_p, pen_p
                        ctx.oih_shift_mm = (float(ctx.oih_shift_mm[0]) + tx_mm, float(ctx.oih_shift_mm[1]), float(ctx.oih_shift_mm[2]))
                        break
