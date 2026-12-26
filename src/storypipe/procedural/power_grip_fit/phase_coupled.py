"""Phase 3 joint-aware coupled OIH + curl Nelder-Mead and radial sweeps."""
from __future__ import annotations

import os

import numpy as np
from scipy.optimize import minimize

from ..grip_contact_metrics import REGION_BONES_15
from .context import COVERAGE_JOINTS, DIST_BONES, FitContext, _fit_progress


def run_phase3_coupled(ctx: FitContext) -> None:
    curl_after_close = dict(ctx.curls)
    _fit_progress(ctx.side, "phase3")
    # Phase 3: joint-aware coupled OIH rigid shift + wrist FK + proximal/intermediate + distal trim.
    n_cov = len(COVERAGE_JOINTS)
    n_dist = len(DIST_BONES)
    curl_anchor = dict(curl_after_close)

    def _coupled_from_x(x: np.ndarray) -> tuple[np.ndarray, dict[str, float]]:
        tx_mm, ty_mm, tz_mm, drx, drz = (float(v) for v in x[:5])
        m_try = ctx.m_oih_from_shift(tx_mm, ty_mm, tz_mm, drx, drz)
        test_c = dict(curl_anchor)
        off = 5
        for i, jn in enumerate(COVERAGE_JOINTS):
            delta = float(x[off + i])
            if jn == "wrist":
                delta = max(-18.0, min(18.0, delta))
            elif jn.startswith("thumb"):
                delta = max(-22.0, min(28.0, delta))
            else:
                delta = max(0.0, min(26.0, delta))
            if abs(delta) > 1e-6:
                test_c[jn] = round(test_c.get(jn, 0.0) + delta, 2)
        off2 = off + n_cov
        for i, jn in enumerate(DIST_BONES):
            delta = max(-12.0, min(8.0, float(x[off2 + i])))
            if abs(delta) > 1e-6:
                test_c[jn] = round(test_c.get(jn, 0.0) + delta, 2)
        return m_try, test_c

    def _coupled_loss(x: np.ndarray) -> float:
        if np.any(np.abs(x[:3]) > 22.0) or np.any(np.abs(x[3:5]) > 0.16):
            return 1e9
        m_try, test_c = _coupled_from_x(x)
        sdf, vw, vp, pt, palm_gap_m = ctx.metrics_from_state(m_try, test_c)
        pen_mm = max(0.0, -float(sdf.min())) * 1000.0
        palm_mm = palm_gap_m * 1000.0
        if not ctx.phys_ok(sdf, vw, vp, pt):
            return 1e7 + pen_mm * 3e5 + palm_mm * 1e5
        regions = ctx.region_count(sdf)
        palm_wt = 2.5e5 if palm_mm <= 2.0 else 1.2e6
        lv = -float(regions) * 3e6 + max(0.0, palm_mm - 2.0) * palm_wt + palm_mm * 2.0e4 + pen_mm * 5e3
        for bone in REGION_BONES_15:
            bm = ctx.dom_name == bone
            if not np.any(bm):
                continue
            g_mm = float(np.abs(sdf[bm]).min()) * 1000.0
            if g_mm > 2.0:
                wt = 8e5 if bone == "thumb-metacarpal" else (6e5 if ("proximal" in bone or "metacarpal" in bone) else 3e5)
                lv += ((g_mm - 2.0) * wt) ** 2
        return lv

    dim = 5 + n_cov + n_dist
    x_coupled = np.zeros(dim, dtype=float)
    best_lv = _coupled_loss(x_coupled)
    best_x = x_coupled.copy()
    inits = [x_coupled]
    tx_seed = -8.0 if ctx.side == "left" else 8.0
    inits.append(np.concatenate([[tx_seed, -5.0, 1.0, 0.06, -0.05], np.zeros(n_cov + n_dist)]))
    thumb_init = np.zeros(dim, dtype=float)
    for i, jn in enumerate(COVERAGE_JOINTS):
        if jn == "thumb-metacarpal":
            thumb_init[5 + i] = 14.0
        elif jn == "thumb-phalanx-proximal":
            thumb_init[5 + i] = 10.0
    inits.append(thumb_init)
    w0 = np.zeros(dim, dtype=float)
    w0[5] = -10.0
    inits.append(w0)  # wrist pronation/supination only
    inits.append(np.concatenate([[0.0, 0.0, 0.0, 0.0, 0.0], np.full(n_cov, 6.0), np.full(n_dist, -3.0)]))
    inits.append(np.concatenate([[-10.0, 6.0, 0.0, -0.07, 0.06], np.full(n_cov, 10.0), np.zeros(n_dist)]))
    for x0 in inits:
        res = minimize(
            _coupled_loss,
            np.asarray(x0, dtype=float),
            method="Nelder-Mead",
            options={"maxiter": 520, "xatol": 0.2, "fatol": 4e3, "adaptive": True},
        )
        if float(res.fun) < best_lv:
            best_lv = float(res.fun)
            best_x = res.x
    m_opt, c_opt = _coupled_from_x(best_x)
    sdf_o, vw_o, vp_o, pt_o, palm_o = ctx.metrics_from_state(m_opt, c_opt)
    if ctx.phys_ok(sdf_o, vw_o, vp_o, pt_o):
        reg_o = ctx.region_count(sdf_o)
        pen_o = max(0.0, -float(sdf_o.min())) * 1000.0
        if ctx.better(reg_o, palm_o, pen_o):
            ctx.m_oih_new = m_opt
            ctx.curls = c_opt
            ctx.best_regions, ctx.best_palm, ctx.best_pen = reg_o, palm_o, pen_o
            ctx.oih_shift_mm = (float(best_x[0]), float(best_x[1]), float(best_x[2]))
            ctx.oih_drx, ctx.oih_drz = float(best_x[3]), float(best_x[4])

    for joint in COVERAGE_JOINTS:
        for extra in (2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0):
            test_c = dict(ctx.curls)
            test_c[joint] = round(test_c.get(joint, 0.0) + extra, 2)
            sdf, vw, vp, pt, _ = ctx.metrics_from_state(ctx.m_oih_new, test_c)
            if not ctx.phys_ok(sdf, vw, vp, pt):
                continue
            regions = ctx.region_count(sdf)
            palm_gap = float(np.min(sdf[ctx.palm_mask][sdf[ctx.palm_mask] > 0])) if np.any(sdf[ctx.palm_mask] > 0) else 0.0
            if regions > ctx.best_regions or (regions == ctx.best_regions and palm_gap + 1e-6 < ctx.best_palm):
                ctx.curls = test_c
                ctx.best_regions, ctx.best_palm, ctx.best_pen = regions, palm_gap, max(0.0, -float(sdf.min())) * 1000.0

    # Palm-first radial OIH sweep (mesh-backed), then re-run coupled polish at best palm.
    for sweep_i, tx_mm in enumerate(np.linspace(-18.0, 18.0, 25)):
        if sweep_i % 5 == 0:
            _fit_progress(ctx.side, f"phase3 palm {sweep_i}")
        for ty_mm in (-6.0, 0.0, 6.0):
            m_try = ctx.m_oih_from_shift(float(tx_mm), ty_mm, 0.0)
            sdf_p, vw_p, vp_p, pt_p, palm_p = ctx.metrics_from_state(m_try, ctx.curls)
            if not ctx.phys_ok(sdf_p, vw_p, vp_p, pt_p):
                continue
            reg_p = ctx.region_count(sdf_p)
            pen_p = max(0.0, -float(sdf_p.min())) * 1000.0
            if ctx.better(reg_p, palm_p, pen_p) or (
                reg_p >= ctx.best_regions and palm_p + 1e-6 < ctx.best_palm and pen_p <= 2.0
            ):
                ctx.m_oih_new = m_try
                ctx.best_regions, ctx.best_palm, ctx.best_pen = reg_p, palm_p, pen_p
                ctx.oih_shift_mm = (float(tx_mm), ty_mm, 0.0)

    dim = 5 + n_cov + n_dist
    curl_anchor = dict(ctx.curls)
    x_re = np.zeros(dim, dtype=float)
    x_re[0], x_re[1], x_re[2] = ctx.oih_shift_mm
    x_re[3], x_re[4] = ctx.oih_drx, ctx.oih_drz
    best_lv2 = _coupled_loss(x_re)
    best_x2 = x_re.copy()
    for coupled_i, x0 in enumerate((x_re, np.concatenate([x_re[:5], np.full(n_cov, 5.0), np.full(n_dist, -2.0)]))):
        _fit_progress(ctx.side, f"phase3 coupled {coupled_i}")
        res = minimize(_coupled_loss, x0, method="Nelder-Mead", options={"maxiter": 380, "adaptive": True})
        if float(res.fun) < best_lv2:
            best_lv2 = float(res.fun)
            best_x2 = res.x
    m2, c2 = _coupled_from_x(best_x2)
    sdf2, vw2, vp2, pt2, palm2 = ctx.metrics_from_state(m2, c2)
    if ctx.phys_ok(sdf2, vw2, vp2, pt2):
        reg2 = ctx.region_count(sdf2)
        pen2 = max(0.0, -float(sdf2.min())) * 1000.0
        if ctx.better(reg2, palm2, pen2):
            ctx.m_oih_new, ctx.curls = m2, c2
            ctx.best_regions, ctx.best_palm, ctx.best_pen = reg2, palm2, pen2
            ctx.oih_shift_mm = (float(best_x2[0]), float(best_x2[1]), float(best_x2[2]))
            ctx.oih_drx, ctx.oih_drz = float(best_x2[3]), float(best_x2[4])

    # Fast path: polish missing regions at current OIH, then small OIH sweep.
    sdf0, _, _, _, _ = ctx.metrics_from_state(ctx.m_oih_new, ctx.curls)
    miss = ctx.joints_missing_shell(sdf0)
    polished0 = ctx.polish_curls_for_oih(ctx.m_oih_new, ctx.curls, joints=miss or COVERAGE_JOINTS)
    if polished0 is not None:
        test_c, regions, palm_gap_m, pen = polished0
        if ctx.better(regions, palm_gap_m, pen):
            ctx.curls = test_c
            ctx.best_regions, ctx.best_palm, ctx.best_pen = regions, palm_gap_m, pen

    for tx_mm in (-9.0, 0.0, 9.0):
        for ty_mm in (-4.0, 4.0):
            m_try = ctx.m_oih_from_shift(tx_mm, ty_mm, 0.0)
            sdf_t, _, _, _, _ = ctx.metrics_from_state(m_try, ctx.curls)
            miss_t = ctx.joints_missing_shell(sdf_t)
            polished = ctx.polish_curls_for_oih(m_try, ctx.curls, joints=miss_t or None)
            if polished is None:
                continue
            test_c, regions, palm_gap_m, pen = polished
            if ctx.better(regions, palm_gap_m, pen):
                ctx.m_oih_new = m_try
                ctx.curls = test_c
                ctx.best_regions, ctx.best_palm, ctx.best_pen = regions, palm_gap_m, pen
                ctx.oih_shift_mm = (tx_mm, ty_mm, 0.0)

    if os.environ.get("STORYPIPE_GRIP_DEEP_COVERAGE") == "1":
        for tx_mm in (-12.0, -6.0, 6.0, 12.0):
            for ty_mm in (-6.0, 0.0, 6.0):
                for tz_mm in (-3.0, 3.0):
                    for drx, drz in ((0.0, 0.0), (-0.07, 0.07)):
                        m_try = ctx.m_oih_from_shift(tx_mm, ty_mm, tz_mm, drx, drz)
                        sdf_t, _, _, _, _ = ctx.metrics_from_state(m_try, ctx.curls)
                        polished = ctx.polish_curls_for_oih(m_try, ctx.curls, joints=ctx.joints_missing_shell(sdf_t) or None)
                        if polished is None:
                            continue
                        test_c, regions, palm_gap_m, pen = polished
                        if ctx.better(regions, palm_gap_m, pen):
                            ctx.m_oih_new = m_try
                            ctx.curls = test_c
                            ctx.best_regions, ctx.best_palm, ctx.best_pen = regions, palm_gap_m, pen
                            ctx.oih_shift_mm = (tx_mm, ty_mm, tz_mm)
                            ctx.oih_drx, ctx.oih_drz = drx, drz
