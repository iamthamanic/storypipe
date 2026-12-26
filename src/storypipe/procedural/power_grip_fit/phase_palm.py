"""Incremental and Nelder-Mead palm-closure optimization passes."""
from __future__ import annotations

import numpy as np
from scipy.optimize import minimize

from ..grip_contact_metrics import REGION_BONES_15
from .context import COVERAGE_JOINTS, FitContext
from .geometry import _SEARCH_PEN_CAP_MM, choose_lower_loss, search_continues


def run_palm_closure(ctx: FitContext) -> None:
    # Final palm closure: incremental OIH nudge from current best (after all polish).
    for dx in np.linspace(-8.0, 8.0, 17):
        for dy in (-6.0, -3.0, 0.0, 3.0, 6.0):
            for dz in (-4.0, 0.0, 4.0):
                m_try = ctx.nudge_oih(ctx.m_oih_new, float(dx), dy, dz)
                sdf_f, vw_f, vp_f, pt_f, palm_f = ctx.metrics_from_state(m_try, ctx.curls)
                if not ctx.phys_ok(sdf_f, vw_f, vp_f, pt_f):
                    continue
                reg_f = ctx.region_count(sdf_f)
                pen_f = max(0.0, -float(sdf_f.min())) * 1000.0
                if reg_f < ctx.best_regions - 1:
                    continue
                if ctx.better(reg_f, palm_f, pen_f) or (reg_f >= ctx.best_regions - 1 and palm_f + 1e-6 < ctx.best_palm):
                    ctx.m_oih_new = m_try
                    ctx.best_regions, ctx.best_palm, ctx.best_pen = reg_f, palm_f, pen_f

    if ctx.best_regions < 11:
        miss_fin = ctx.joints_missing_shell(ctx.metrics_from_state(ctx.m_oih_new, ctx.curls)[0])
        fin = ctx.polish_curls_for_oih(ctx.m_oih_new, ctx.curls, joints=miss_fin or COVERAGE_JOINTS)
        if fin is not None:
            test_c, regions, palm_gap_m, pen = fin
            sdf_f, vw_f, vp_f, pt_f, _ = ctx.metrics_from_state(ctx.m_oih_new, test_c)
            if ctx.phys_ok(sdf_f, vw_f, vp_f, pt_f) and ctx.better(regions, palm_gap_m, pen):
                ctx.curls = test_c
                ctx.best_regions, ctx.best_palm, ctx.best_pen = regions, palm_gap_m, pen

    if ctx.best_regions >= 10 and ctx.best_palm > 0.002:

        def _palm_only_loss(x: np.ndarray) -> float:
            m_try = ctx.m_oih_from_shift(float(x[0]), float(x[1]), float(x[2]), ctx.oih_drx, ctx.oih_drz)
            sdf, vw, vp, pt, palm_g = ctx.metrics_from_state(m_try, ctx.curls)
            if not ctx.phys_ok(sdf, vw, vp, pt):
                return 1e9
            reg = ctx.region_count(sdf)
            if reg + 1 < ctx.best_regions:
                return 1e8 + float(ctx.best_regions - reg) * 1e5
            pen = max(0.0, -float(sdf.min())) * 1000.0
            palm_mm = palm_g * 1000.0
            miss = sum(
                1
                for b in REGION_BONES_15
                if np.any(ctx.dom_name == b) and float(np.abs(sdf[ctx.dom_name == b]).min()) > 0.002
            )
            return palm_mm * 8e4 + miss * 2e4 + pen * 200.0 - float(reg) * 500.0

        x_palm = np.array([ctx.oih_shift_mm[0], ctx.oih_shift_mm[1], ctx.oih_shift_mm[2]], dtype=float)
        best_pl = _palm_only_loss(x_palm)
        for x0 in (
            x_palm,
            x_palm + np.array([6.0, -4.0, 0.0]),
            x_palm + np.array([-6.0, 4.0, 0.0]),
            x_palm + np.array([0.0, 0.0, 4.0]),
        ):
            res = minimize(_palm_only_loss, x0, method="Nelder-Mead", options={"maxiter": 120, "adaptive": True})
            if float(res.fun) < best_pl:
                best_pl = float(res.fun)
                x_palm = res.x
        m_p = ctx.m_oih_from_shift(float(x_palm[0]), float(x_palm[1]), float(x_palm[2]), ctx.oih_drx, ctx.oih_drz)
        sdf_p, vw_p, vp_p, pt_p, palm_p = ctx.metrics_from_state(m_p, ctx.curls)
        if ctx.phys_ok(sdf_p, vw_p, vp_p, pt_p):
            reg_p = ctx.region_count(sdf_p)
            pen_p = max(0.0, -float(sdf_p.min())) * 1000.0
            if ctx.better(reg_p, palm_p, pen_p):
                ctx.m_oih_new = m_p
                ctx.best_regions, ctx.best_palm, ctx.best_pen = reg_p, palm_p, pen_p
                ctx.oih_shift_mm = (float(x_palm[0]), float(x_palm[1]), float(x_palm[2]))

    if ctx.best_regions >= 11 and ctx.best_palm > 0.002:
        for dx in np.linspace(-14.0, 14.0, 29):
            for dy in np.linspace(-10.0, 10.0, 21):
                for dz in (-6.0, -3.0, 0.0, 3.0, 6.0):
                    m_try = ctx.m_oih_from_shift(float(dx), float(dy), float(dz), ctx.oih_drx, ctx.oih_drz)
                    sdf_p, vw_p, vp_p, pt_p, palm_p = ctx.metrics_from_state(m_try, ctx.curls)
                    if not ctx.phys_ok(sdf_p, vw_p, vp_p, pt_p):
                        continue
                    reg_p = ctx.region_count(sdf_p)
                    if reg_p + 1 < ctx.best_regions:
                        continue
                    pen_p = max(0.0, -float(sdf_p.min())) * 1000.0
                    if ctx.better(reg_p, palm_p, pen_p):
                        ctx.m_oih_new = m_try
                        ctx.best_regions, ctx.best_palm, ctx.best_pen = reg_p, palm_p, pen_p
                        ctx.oih_shift_mm = (float(dx), float(dy), float(dz))

    # Palm gap uses min positive SDF on metacarpals (often pinky MC while 15-region quota is met).
    palm_shell_m = 0.002
    if ctx.best_regions >= 11 and ctx.best_palm > palm_shell_m + 1e-6:

        def _palm_closure_loss(x: np.ndarray) -> float:
            dx, dy, dz, drx, drz, pnk_extra = (float(v) for v in x)
            if max(abs(dx), abs(dy), abs(dz)) > 28.0 or max(abs(drx), abs(drz)) > 0.22:
                return 1e9
            m_try = ctx.m_oih_from_shift(dx, dy, dz, drx, drz)
            test_c = dict(ctx.curls)
            if abs(pnk_extra) > 1e-6:
                test_c["pinky-finger-phalanx-proximal"] = round(
                    test_c.get("pinky-finger-phalanx-proximal", 0.0) + pnk_extra, 2
                )
            sdf, vw, vp, pt, palm_m = ctx.metrics_from_state(m_try, test_c)
            pen_mm = max(0.0, -float(sdf.min())) * 1000.0
            palm_mm = palm_m * 1000.0
            if not ctx.phys_ok(sdf, vw, vp, pt):
                return 1e8 + pen_mm * 3e5 + palm_mm * 8e4
            regions = ctx.region_count(sdf)
            if regions < 11:
                return 1e7 + (11 - regions) * 6e6 + palm_mm * 2e3
            over = max(0.0, palm_mm - 2.0)
            return palm_mm * 1e6 + over * 8e6 + pen_mm * 80.0

        x_palm = np.array(
            [
                float(ctx.oih_shift_mm[0]),
                float(ctx.oih_shift_mm[1]),
                float(ctx.oih_shift_mm[2]),
                float(ctx.oih_drx),
                float(ctx.oih_drz),
                0.0,
            ],
            dtype=float,
        )
        best_pl = _palm_closure_loss(x_palm)
        best_xp = x_palm.copy()
        palm_inits = [
            x_palm,
            np.array([14.0, -3.0, 2.0, 0.04, -0.05, 6.0]),
            np.array([-14.0, 3.0, -2.0, -0.05, 0.05, 8.0]),
            np.array([0.0, -6.0, 4.0, 0.0, 0.0, 12.0]),
            np.concatenate([x_palm[:5], [10.0]]),
        ]
        for x0 in palm_inits:
            res = minimize(
                _palm_closure_loss,
                np.asarray(x0, dtype=float),
                method="Nelder-Mead",
                options={"maxiter": 450, "adaptive": True, "fatol": 50.0},
            )
            best_pl, best_xp = choose_lower_loss(best_pl, best_xp, float(res.fun), res.x)
        m_pc, c_pc = ctx.m_oih_from_shift(
            float(best_xp[0]),
            float(best_xp[1]),
            float(best_xp[2]),
            float(best_xp[3]),
            float(best_xp[4]),
        ), dict(ctx.curls)
        if abs(float(best_xp[5])) > 1e-6:
            c_pc["pinky-finger-phalanx-proximal"] = round(
                c_pc.get("pinky-finger-phalanx-proximal", 0.0) + float(best_xp[5]), 2
            )
        sdf_pc, vw_pc, vp_pc, pt_pc, palm_pc = ctx.metrics_from_state(m_pc, c_pc)
        if ctx.phys_ok(sdf_pc, vw_pc, vp_pc, pt_pc):
            reg_pc = ctx.region_count(sdf_pc)
            pen_pc = max(0.0, -float(sdf_pc.min())) * 1000.0
            if reg_pc >= ctx.best_regions and reg_pc >= 11 and palm_pc + 1e-6 < ctx.best_palm:
                ctx.m_oih_new, ctx.curls = m_pc, c_pc
                ctx.best_regions, ctx.best_palm, ctx.best_pen = reg_pc, palm_pc, pen_pc
                ctx.oih_shift_mm = (float(best_xp[0]), float(best_xp[1]), float(best_xp[2]))
                ctx.oih_drx, ctx.oih_drz = float(best_xp[3]), float(best_xp[4])

        palm_squeeze_joints = (
            "pinky-finger-phalanx-proximal",
            "pinky-finger-phalanx-intermediate",
            "ring-finger-phalanx-proximal",
            "middle-finger-phalanx-proximal",
            "index-finger-phalanx-proximal",
        )
        for _ in range(24):
            if ctx.best_palm <= palm_shell_m + 1e-6:
                break
            stepped = False
            for joint in palm_squeeze_joints:
                for extra in (1.5, 2.5, 4.0):
                    tc = dict(ctx.curls)
                    tc[joint] = round(tc.get(joint, 0.0) + extra, 2)
                    sdf_g, vw_g, vp_g, pt_g, palm_g = ctx.metrics_from_state(ctx.m_oih_new, tc)
                    if not ctx.phys_ok(sdf_g, vw_g, vp_g, pt_g):
                        continue
                    reg_g = ctx.region_count(sdf_g)
                    pen_g = max(0.0, -float(sdf_g.min())) * 1000.0
                    if reg_g >= 11 and reg_g >= ctx.best_regions - 1 and palm_g + 1e-6 < ctx.best_palm:
                        ctx.curls = tc
                        ctx.best_regions, ctx.best_palm, ctx.best_pen = max(ctx.best_regions, reg_g), palm_g, pen_g
                        stepped = True
                        break
                if stepped:
                    break
            if not search_continues(stepped):
                break

    if ctx.best_regions >= 11 and ctx.best_palm > palm_shell_m + 1e-6:
        for dx in np.linspace(-10.0, 10.0, 21):
            for dy in np.linspace(-8.0, 8.0, 17):
                for dz in (-5.0, -2.5, 0.0, 2.5, 5.0):
                    m_try = ctx.m_oih_from_shift(float(dx), float(dy), float(dz), ctx.oih_drx, ctx.oih_drz)
                    sdf_pf, vw_pf, vp_pf, pt_pf, palm_pf = ctx.metrics_from_state(m_try, ctx.curls)
                    if not ctx.phys_ok(sdf_pf, vw_pf, vp_pf, pt_pf):
                        continue
                    reg_pf = ctx.region_count(sdf_pf)
                    if reg_pf + 1 < ctx.best_regions:
                        continue
                    pen_pf = max(0.0, -float(sdf_pf.min())) * 1000.0
                    if ctx.better(reg_pf, palm_pf, pen_pf) or (
                        reg_pf >= ctx.best_regions and palm_pf + 1e-6 < ctx.best_palm and pen_pf <= _SEARCH_PEN_CAP_MM
                    ):
                        ctx.m_oih_new = m_try
                        ctx.best_regions, ctx.best_palm, ctx.best_pen = reg_pf, palm_pf, pen_pf
                        ctx.oih_shift_mm = (float(dx), float(dy), float(dz))
