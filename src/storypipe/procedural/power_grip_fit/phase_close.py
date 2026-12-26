"""Phase 2 collision-free gentle thumb and finger close."""
from __future__ import annotations

import numpy as np

from .context import FitContext, _fit_progress
from .geometry import _hand_extents_mm
from .intersections import _measure_all_finger_self_intersections


def run_phase2_close(ctx: FitContext, pre_curl: dict[str, float]) -> None:
    # Phase 2: Collision-free gentle close within +-3% ctx.hand length and <=0.45mm ALL-ctx.hand penetration
    _fit_progress(ctx.side, "phase2")
    ctx.curls: dict[str, float] = dict(pre_curl)

    # First check thumb sign (+ vs -): move thumb toward cylinder surface without penetrating
    s0_t, _, _, _ = ctx.eval_curls(ctx.curls)
    cur_t_dist = float(np.abs(s0_t[ctx.thumb_mask]).min())
    best_t_dir = None
    best_t_gap = cur_t_dist
    t_joints = [
        ("thumb-metacarpal", 0.55),
        ("thumb-phalanx-proximal", 0.35),
        ("thumb-phalanx-distal", 0.80),
    ]
    for sign in (1.0, -1.0):
        lo, hi, best_a = 0.0, 22.0, 0.0
        for _ in range(14):
            mid = 0.5 * (lo + hi)
            test_c = dict(ctx.curls)
            for jn, wt in t_joints:
                test_c[jn] = test_c.get(jn, 0.0) + sign * mid * wt
            st, Vwt, _, pt = ctx.eval_curls(test_c)
            zt, rt = _hand_extents_mm(ctx.hand, pt)
            t_pen = float(st[np.char.startswith(ctx.dom_name.astype(str), "thumb")].min())
            if zt >= ctx.len_floor * ctx.z0_mm and rt >= ctx.len_floor * ctx.r0_mm and t_pen >= -ctx.max_pen_m and float(Vwt[:, 1].min()) >= ctx.table_y + 0.0005:
                gap = float(np.abs(st[ctx.thumb_mask]).min())
                if gap < best_t_gap:
                    best_t_gap = gap
                    best_t_dir = (sign, mid)
                lo = mid
            else:
                hi = mid
        # Also test smaller angle directly in case binary search stepped past an extremum
        for probe in (2.0, 5.0, 8.0, 12.0, 16.0):
            test_c = dict(ctx.curls)
            for jn, wt in t_joints:
                test_c[jn] = test_c.get(jn, 0.0) + sign * probe * wt
            st, Vwt, _, pt = ctx.eval_curls(test_c)
            zt, rt = _hand_extents_mm(ctx.hand, pt)
            t_pen = float(st[np.char.startswith(ctx.dom_name.astype(str), "thumb")].min())
            if zt >= ctx.len_floor * ctx.z0_mm and rt >= ctx.len_floor * ctx.r0_mm and t_pen >= -ctx.max_pen_m and float(Vwt[:, 1].min()) >= ctx.table_y + 0.0005:
                gap = float(np.abs(st[ctx.thumb_mask]).min())
                if gap < best_t_gap:
                    best_t_gap = gap
                    best_t_dir = (sign, probe)
    if best_t_dir is not None:
        sign, ang = best_t_dir
        for jn, wt in t_joints:
            val = sign * ang * wt
            if abs(val) > 0.1:
                ctx.curls[jn] = round(ctx.curls.get(jn, 0.0) + val, 2)

    thumb_mc_mask = ctx.dom_name == "thumb-metacarpal"
    s_mc0, _, _, _ = ctx.eval_curls(ctx.curls)
    best_mc_gap = float(np.abs(s_mc0[thumb_mc_mask]).min())
    best_mc_delta = 0.0
    for sign in (1.0, -1.0):
        lo, hi, pick_gap, pick_ang = 0.0, 30.0, float("inf"), 0.0
        for _ in range(14):
            mid = 0.5 * (lo + hi)
            test_c = dict(ctx.curls)
            test_c["thumb-metacarpal"] = round(test_c.get("thumb-metacarpal", 0.0) + sign * mid, 2)
            st, Vwt, Vp_t, pt = ctx.eval_curls(test_c)
            zt, rt = _hand_extents_mm(ctx.hand, pt)
            if (
                _measure_all_finger_self_intersections(Vp_t, ctx.hand.idx, ctx.dom_name)["total"] == 0
                and zt >= ctx.len_floor * ctx.z0_mm
                and rt >= ctx.len_floor * ctx.r0_mm
                and float(-st.min()) <= ctx.max_pen_m
                and float(Vwt[:, 1].min()) >= ctx.table_y + 0.0005
            ):
                gap_mc = float(np.abs(st[thumb_mc_mask]).min())
                if gap_mc < pick_gap:
                    pick_gap = gap_mc
                    pick_ang = sign * mid
                lo = mid
            else:
                hi = mid
        if pick_gap + 1e-6 < best_mc_gap and abs(pick_ang) > 0.1:
            best_mc_gap = pick_gap
            best_mc_delta = pick_ang
    if abs(best_mc_delta) > 0.1:
        ctx.curls["thumb-metacarpal"] = round(ctx.curls.get("thumb-metacarpal", 0.0) + best_mc_delta, 2)

    finger_specs = [
        (
            "index",
            [
                ("index-finger-phalanx-proximal", 0.35),
                ("index-finger-phalanx-intermediate", 0.30),
                ("index-finger-phalanx-distal", 0.90),
            ],
        ),
        (
            "middle",
            [
                ("middle-finger-phalanx-proximal", 0.35),
                ("middle-finger-phalanx-intermediate", 0.30),
                ("middle-finger-phalanx-distal", 1.0),
            ],
        ),
        (
            "ring",
            [
                ("ring-finger-phalanx-proximal", 0.40),
                ("ring-finger-phalanx-intermediate", 0.55),
                ("ring-finger-phalanx-distal", 0.95),
            ],
        ),
        (
            "pinky",
            [
                ("pinky-finger-phalanx-proximal", 0.45),
                ("pinky-finger-phalanx-intermediate", 0.60),
                ("pinky-finger-phalanx-distal", 1.0 if ctx.side == "left" else 0.65),
            ],
        ),
    ]
    max_curl_deg = 34.0 if ctx.side == "left" else 28.0
    for finger, joints in finger_specs:
        f_mask = np.char.startswith(ctx.dom_name.astype(str), finger)
        dist_mask = ctx.dom_name == f"{finger}-finger-phalanx-distal"
        lo, hi, best_a = 0.0, max_curl_deg, 0.0
        for _ in range(14):
            mid = 0.5 * (lo + hi)
            test_c = dict(ctx.curls)
            for jn, wt in joints:
                test_c[jn] = test_c.get(jn, 0.0) + mid * wt
            s_t, Vw_t, Vp_t, p_t = ctx.eval_curls(test_c)
            z_t, r_t = _hand_extents_mm(ctx.hand, p_t)
            tri_ok = _measure_all_finger_self_intersections(Vp_t, ctx.hand.idx, ctx.dom_name)["total"] == 0
            if (
                tri_ok
                and z_t >= ctx.len_floor * ctx.z0_mm
                and r_t >= ctx.len_floor * ctx.r0_mm
                and float(s_t[f_mask].min()) >= -ctx.max_pen_m
                and float(s_t[dist_mask].min()) >= -ctx.max_pen_m
                and float(Vw_t[:, 1].min()) >= ctx.table_y + 0.0005
            ):
                best_a = mid
                lo = mid
            else:
                hi = mid
        for jn, wt in joints:
            if best_a * wt > 0.1:
                ctx.curls[jn] = round(ctx.curls.get(jn, 0.0) + best_a * wt, 2)
    ctx.best_regions, ctx.best_palm, ctx.best_pen = ctx.snapshot(ctx.m_oih_new, ctx.curls)
