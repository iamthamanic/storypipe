"""MCP splay search and Phase 1 multi-start 5-DOF rigid OIH alignment."""
from __future__ import annotations

import numpy as np
from scipy.optimize import minimize

from ..grip_contact_metrics import REGION_BONES_15
from ..retarget_godot_webxr import refine_grip_contact_curl
from .context import FitContext, _fit_progress
from .geometry import RIGID_OBJECT_DOF, _rot_xz
from .intersections import _count_finger_pair_tri_intersections
from .splay_ops import _apply_mcp_splay_search


def run_splay_and_phase1(ctx: FitContext) -> dict[str, float]:
    pre_curl = {
        "index-finger-phalanx-distal": 6.0,
        "middle-finger-phalanx-proximal": 5.0,
        "middle-finger-phalanx-intermediate": 5.0,
        "middle-finger-phalanx-distal": 10.0,
        "ring-finger-phalanx-distal": 7.0,
    }
    if ctx.side == "left":
        pre_curl["pinky-finger-phalanx-distal"] = 8.0
        pre_curl["ring-finger-phalanx-intermediate"] = 4.0
    ctx.best_splay = (0.0, 0.0)
    _fit_progress(ctx.side, "splay")
    for idx_mag in (0.0, 4.0, 6.0, 7.0, 8.0, 9.0, 10.0, 12.0):
        found_idx = None
        for idx_deg in ([0.0] if idx_mag == 0.0 else [-idx_mag, idx_mag]):
            cand_p = _apply_mcp_splay_search(ctx.pose_base, ctx.hand, index_deg=idx_deg, pinky_deg=0.0)
            cand_pre = refine_grip_contact_curl(cand_p, ctx.tgt_rig, side=ctx.side, curl_deg_by_joint=pre_curl)
            loc_t = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in cand_pre["bones"]}
            Vt, _ = ctx.hand.skin(loc_t)
            if _count_finger_pair_tri_intersections(Vt, ctx.hand.idx, ctx.dom_name, "index-finger-phalanx", "middle-finger-phalanx") == 0:
                found_idx = idx_deg
                break
        if found_idx is not None:
            ctx.best_splay = (found_idx, 0.0)
            break
    for pnk_mag in (0.0, 3.0, 5.0, 6.0, 8.0, 10.0, 12.0):
        found_pnk = None
        for pnk_deg in ([0.0] if pnk_mag == 0.0 else [pnk_mag, -pnk_mag]):
            cand_p = _apply_mcp_splay_search(ctx.pose_base, ctx.hand, index_deg=ctx.best_splay[0], pinky_deg=pnk_deg)
            cand_pre = refine_grip_contact_curl(cand_p, ctx.tgt_rig, side=ctx.side, curl_deg_by_joint=pre_curl)
            loc_t = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in cand_pre["bones"]}
            Vt, _ = ctx.hand.skin(loc_t)
            if _count_finger_pair_tri_intersections(Vt, ctx.hand.idx, ctx.dom_name, "ring-finger-phalanx", "pinky-finger-phalanx") == 0:
                found_pnk = pnk_deg
                break
        if found_pnk is not None:
            ctx.best_splay = (ctx.best_splay[0], found_pnk)
            break

    _fit_progress(ctx.side, f"splay chosen index={ctx.best_splay[0]} pinky={ctx.best_splay[1]}")
    ctx.pose_base = _apply_mcp_splay_search(ctx.pose_base, ctx.hand, index_deg=ctx.best_splay[0], pinky_deg=ctx.best_splay[1])
    pose_pre = refine_grip_contact_curl(ctx.pose_base, ctx.tgt_rig, side=ctx.side, curl_deg_by_joint=pre_curl)
    loc0 = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in pose_pre["bones"]}
    Vp0, Wm0 = ctx.hand.skin(loc0)
    m_wrist0 = Wm0[ctx.hand.name["wrist"]]
    m_base = np.linalg.inv(m_wrist0 @ ctx.m_oih0)
    Vw0 = (m_base[:3, :3] @ Vp0.T).T + m_base[:3, 3]

    _fit_progress(ctx.side, "phase1")
    def loss(x: np.ndarray) -> float:
        if len(x) != len(RIGID_OBJECT_DOF):
            raise ValueError(f"rigid object state is {RIGID_OBJECT_DOF}, not scale")
        tx, ty, tz, rx, rz = [float(v) for v in x]
        if abs(rx) > 0.32 or abs(rz) > 0.32 or max(abs(tx), abs(ty), abs(tz)) > 0.03:
            return 1e9
        Vw = (_rot_xz(rx, rz) @ Vw0.T).T + np.array([tx, ty, tz])
        s_all = ctx.signed_dist(Vw)
        pen = np.maximum(0.0, -s_all - ctx.max_pen_m)
        lv = 0.0
        if float(pen.max()) > 0.0:
            lv += float((pen.max() * 20000.0) ** 2 + np.sum((pen * 4000.0) ** 2))
        lv += (float(np.abs(s_all[ctx.thumb_mask]).min()) * 9000.0) ** 2
        if np.any(ctx.thumb_mc_m):
            lv += (float(np.abs(s_all[ctx.thumb_mc_m]).min()) * 11000.0) ** 2
        lv += (float(np.abs(s_all[ctx.idx_m]).min()) * 6000.0) ** 2
        lv += (float(np.abs(s_all[ctx.mid_m]).min()) * 7500.0) ** 2
        rng_w = 5200.0 if ctx.side == "left" else 2500.0
        lv += (float(np.abs(s_all[ctx.rng_m]).min()) * rng_w) ** 2
        if np.any(ctx.pnk_m):
            pnk_w = 4800.0 if ctx.side == "left" else 2000.0
            lv += (float(np.abs(s_all[ctx.pnk_m]).min()) * pnk_w) ** 2
        for bone in REGION_BONES_15:
            if "proximal" not in bone and "metacarpal" not in bone:
                continue
            bm = ctx.dom_name == bone
            if np.any(bm):
                lv += (float(np.abs(s_all[bm]).min()) * 3500.0) ** 2
        palm_out = s_all[ctx.palm_mask]
        if np.any(palm_out > 0.0):
            lv += (float(palm_out[palm_out > 0.0].min()) * 2800.0) ** 2
        min_y = float(Vw[:, 1].min())
        if min_y < ctx.table_y + 0.001:
            lv += ((ctx.table_y + 0.001 - min_y) * 6000.0) ** 2
        return lv

    _fit_progress(ctx.side, "phase1 start 0")
    best_res = minimize(loss, np.zeros(5), method="Nelder-Mead", options={"maxiter": 3000})
    phase1_inits = [
        [0.0, 0.0, 0.0, 0.1, 0.1],
        [0.0, 0.0, 0.0, -0.1, -0.1],
        [0.005, 0.0, 0.005, 0.1, -0.1],
        [-0.005, 0.0, 0.005, -0.1, 0.1],
        [0.0, -0.004, 0.0, 0.05, 0.08],
    ]
    if ctx.side == "left":
        phase1_inits.extend(
            [
                [-0.008, 0.0, 0.006, 0.12, -0.08],
                [0.008, -0.003, -0.004, -0.11, 0.09],
            ]
        )
    for init_i, init in enumerate(phase1_inits):
        _fit_progress(ctx.side, f"phase1 start {init_i + 1}/{len(phase1_inits)}")
        cand = minimize(loss, np.array(init), method="Nelder-Mead", options={"maxiter": 2500})
        if cand.fun < best_res.fun:
            best_res = cand

    tx, ty, tz, rx, rz = [float(v) for v in best_res.x]
    ctx.base_tx, ctx.base_ty, ctx.base_tz, ctx.base_rx, ctx.base_rz = tx, ty, tz, rx, rz
    T_fit = np.eye(4, dtype=float)
    T_fit[:3, :3] = _rot_xz(rx, rz)
    T_fit[:3, 3] = np.array([tx, ty, tz], dtype=float)
    ctx.m_oih_new = ctx.m_oih0 @ np.linalg.inv(T_fit)
    return pre_curl
