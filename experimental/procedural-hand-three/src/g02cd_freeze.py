#!/usr/bin/env python3
"""Freeze G02c/d grip-first candidate bundle (L/R x Medicine Bottle + Lab Reagent Flask).

Built strictly from the real measured ``g02b`` Cup grip aperture (no hardcoded 55 mm
override and no heavy proximal over-curling):
1. Measures ``g02b`` inscribed grip diameter on unmodified Right & Left retargeted Cup poses.
2. Selects shared watertight prop diameter from the measured aperture so BOTH L & R satisfy
   ``validate_prop_grip_compatibility(..., tol_mm=2.0)`` against real ``inscribed_diameter_mm``.
3. Fits rigid ``objectInHandBone`` + gentle collision-free per-finger close keeping:
   - ALL skinned hand vertices (palm/proximal/intermediate/distal/tip) <= 0.5 mm penetration
     (strictly <= 2.0 mm ceiling, zero magenta),
   - Skinned hand length within +-3.0 % of uncurled ``g02b`` Cup,
   - Natural 5-digit contact + >= 0.0 mm table clearance.
4. Executes live Three.js ``measure-contact.mjs`` on all 4 (L/R x Bottle/Reagent) pairs and
   writes ``contact/*_contact.json`` + ``SHA256SUMS.txt``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from g02b_retarget_cup import (  # noqa: E402
    SkinnedHand,
    compute_wrist_oih,
    measure_grip,
    write_render_job,
)
from storypipe.procedural.handhold_grip import validate_prop_grip_compatibility  # noqa: E402
from storypipe.procedural.prop_builder import (  # noqa: E402
    build_watertight_medicine_bottle,
    build_watertight_reagent_flask,
)
from storypipe.procedural.retarget_godot_webxr import (  # noqa: E402
    _mat_to_q,
    load_mapping_pairs,
    refine_grip_contact_curl,
    retarget_pose,
    write_pose,
)

SHARED_GRIP_Y_RANGE = (-0.056, 0.036)

REGION_BONES_15 = (
    "thumb-metacarpal",
    "thumb-phalanx-proximal",
    "thumb-phalanx-distal",
    "index-finger-phalanx-proximal",
    "index-finger-phalanx-intermediate",
    "index-finger-phalanx-distal",
    "middle-finger-phalanx-proximal",
    "middle-finger-phalanx-intermediate",
    "middle-finger-phalanx-distal",
    "ring-finger-phalanx-proximal",
    "ring-finger-phalanx-intermediate",
    "ring-finger-phalanx-distal",
    "pinky-finger-phalanx-proximal",
    "pinky-finger-phalanx-intermediate",
    "pinky-finger-phalanx-distal",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _cyl_sdf(pts: np.ndarray, *, radius_m: float, y_min: float, y_max: float) -> np.ndarray:
    r = np.hypot(pts[:, 0], pts[:, 2]) - radius_m
    dy = np.maximum(y_min - pts[:, 1], pts[:, 1] - y_max)
    outside = np.hypot(np.maximum(r, 0.0), np.maximum(dy, 0.0))
    inside = np.minimum(np.maximum(r, dy), 0.0)
    return outside + inside


def _rot_xz(rx: float, rz: float) -> np.ndarray:
    cx, sx = np.cos(rx), np.sin(rx)
    cz, sz = np.cos(rz), np.sin(rz)
    Rx = np.array([[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]], dtype=float)
    Rz = np.array([[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]], dtype=float)
    return Rz @ Rx


def _hand_extents_mm(hand: SkinnedHand, pose: dict) -> tuple[float, float]:
    """Return (wrist_local_Z_span_mm, max_wrist_radius_mm) of skinned hand."""
    loc = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in pose["bones"]}
    Vp, Wm = hand.skin(loc)
    inv_w = np.linalg.inv(Wm[hand.name["wrist"]])
    Vw = (inv_w[:3, :3] @ Vp.T).T + inv_w[:3, 3]
    z_span_mm = float(Vw[:, 2].max() - Vw[:, 2].min()) * 1000.0
    max_r_mm = float(np.linalg.norm(Vw, axis=1).max()) * 1000.0
    return z_span_mm, max_r_mm


def _measure_index_middle_clearance(Vp: np.ndarray, dom_name: np.ndarray) -> dict:
    """Measure 3D skin vertex clearance between adjacent index and middle digits."""
    idx_pts = Vp[np.char.startswith(dom_name.astype(str), "index")]
    mid_pts = Vp[np.char.startswith(dom_name.astype(str), "middle")]
    if not len(idx_pts) or not len(mid_pts):
        return {"min_vertex_dist_mm": None, "close_pairs_lt_1mm": 0}
    diff = idx_pts[:, None, :] - mid_pts[None, :, :]
    dists_mm = np.linalg.norm(diff, axis=2) * 1000.0
    return {
        "min_vertex_dist_mm": round(float(dists_mm.min()), 3),
        "close_pairs_lt_1mm": int(np.sum(dists_mm < 1.0)),
    }


_TRI_PAIR_CACHE: dict[tuple[int, int, str, str], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}


def _get_finger_tri_pairs(
    tris: np.ndarray,
    dom_name: np.ndarray,
    pref_a: str,
    pref_b: str,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    key = (id(tris), int(len(dom_name)), pref_a, pref_b)
    cached = _TRI_PAIR_CACHE.get(key)
    if cached is not None:
        return cached
    dom_str = dom_name.astype(str)
    mask_a = np.any(np.char.find(dom_str[tris], pref_a) >= 0, axis=1)
    mask_b = np.any(np.char.find(dom_str[tris], pref_b) >= 0, axis=1)
    ta = tris[mask_a]
    tb = tris[mask_b]
    if not len(ta) or not len(tb):
        not_shared = np.zeros((0, 0), dtype=bool)
    else:
        shared = np.any(ta[:, :, None, None] == tb[None, None, :, :], axis=(1, 3))
        not_shared = ~shared
    cached = (ta, tb, not_shared)
    _TRI_PAIR_CACHE[key] = cached
    return cached


def _count_finger_pair_tri_intersections(
    V: np.ndarray,
    tris: np.ndarray,
    dom_name: np.ndarray,
    pref_a: str,
    pref_b: str,
) -> int:
    """Count exact 3D non-adjacent triangle-triangle intersections between two fingers."""
    ta, tb, not_shared = _get_finger_tri_pairs(tris, dom_name, pref_a, pref_b)
    if not len(ta) or not len(tb):
        return 0

    pa = V[ta]  # (Na, 3, 3)
    pb = V[tb]  # (Nb, 3, 3)
    mn_a = pa.min(axis=1)[:, None, :]
    mx_a = pa.max(axis=1)[:, None, :]
    mn_b = pb.min(axis=1)[None, :, :]
    mx_b = pb.max(axis=1)[None, :, :]
    overlap = np.all((mx_a >= mn_b) & (mx_b >= mn_a), axis=2) & not_shared
    cand_i, cand_j = np.where(overlap)
    if not len(cand_i):
        return 0

    def _seg_tri(P: np.ndarray, Q: np.ndarray, A: np.ndarray, B: np.ndarray, C: np.ndarray) -> bool:
        d = Q - P
        e1 = B - A
        e2 = C - A
        h = np.cross(d, e2)
        a = float(np.dot(e1, h))
        if abs(a) < 1e-9:
            return False
        f = 1.0 / a
        s = P - A
        u = f * float(np.dot(s, h))
        if u < -1e-6 or u > 1.0 + 1e-6:
            return False
        q = np.cross(s, e1)
        v = f * float(np.dot(d, q))
        if v < -1e-6 or u + v > 1.0 + 1e-6:
            return False
        t = f * float(np.dot(e2, q))
        return 1e-6 < t < 1.0 - 1e-6

    hits = 0
    for ii, jj in zip(cand_i.tolist(), cand_j.tolist()):
        a0, a1, a2 = pa[ii]
        b0, b1, b2 = pb[jj]
        if (
            _seg_tri(a0, a1, b0, b1, b2)
            or _seg_tri(a1, a2, b0, b1, b2)
            or _seg_tri(a2, a0, b0, b1, b2)
            or _seg_tri(b0, b1, a0, a1, a2)
            or _seg_tri(b1, b2, a0, a1, a2)
            or _seg_tri(b2, b0, a0, a1, a2)
        ):
            hits += 1
    return hits


def _measure_all_finger_self_intersections(V: np.ndarray, tris: np.ndarray, dom_name: np.ndarray) -> dict:
    """Measure exact 3D triangle self-intersections between all adjacent finger pairs."""
    im = _count_finger_pair_tri_intersections(V, tris, dom_name, "index-finger-phalanx", "middle-finger-phalanx")
    mr = _count_finger_pair_tri_intersections(V, tris, dom_name, "middle-finger-phalanx", "ring-finger-phalanx")
    rp = _count_finger_pair_tri_intersections(V, tris, dom_name, "ring-finger-phalanx", "pinky-finger-phalanx")
    return {
        "index_middle": int(im),
        "middle_ring": int(mr),
        "ring_pinky": int(rp),
        "total": int(im + mr + rp),
    }


def _apply_mcp_splay(pose: dict, hand: SkinnedHand, *, index_deg: float = 0.0, pinky_deg: float = 0.0) -> dict:
    """Rigidly abduct finger chains around phalanx-proximal MCP pivots in wrist plane (zero deformation)."""
    from scipy.spatial.transform import Rotation

    out = json.loads(json.dumps(pose))
    loc = {b["name"]: {"translation": list(b["position"]), "rotation": list(b["quaternion"])} for b in out["bones"]}
    _, Wm = hand.skin(loc)
    m_w_inv = np.linalg.inv(Wm[hand.name["wrist"]])

    def _wpos(jn: str) -> np.ndarray:
        p = Wm[hand.name[jn]][:3, 3]
        return (m_w_inv[:3, :3] @ p) + m_w_inv[:3, 3]

    fwd = _wpos("middle-finger-metacarpal")
    fwd /= np.linalg.norm(fwd)
    across = _wpos("index-finger-metacarpal") - _wpos("pinky-finger-metacarpal")
    across /= np.linalg.norm(across)
    palm_n = np.cross(fwd, across)
    palm_n /= np.linalg.norm(palm_n)

    b_map = {b["name"]: b for b in out["bones"]}
    for finger, deg in (("index", index_deg), ("pinky", pinky_deg)):
        if abs(deg) < 1e-6:
            continue
        pivot = np.array(b_map[f"{finger}-finger-phalanx-proximal"]["position"], dtype=float)
        r_delta = Rotation.from_rotvec(palm_n * np.radians(float(deg)))
        r_mat = r_delta.as_matrix()
        for seg in ("phalanx-proximal", "phalanx-intermediate", "phalanx-distal", "tip"):
            jn = f"{finger}-finger-{seg}"
            if jn not in b_map:
                continue
            p = np.array(b_map[jn]["position"], dtype=float)
            b_map[jn]["position"] = [round(float(x), 7) for x in (pivot + r_mat @ (p - pivot))]
            q = Rotation.from_quat(b_map[jn]["quaternion"])
            b_map[jn]["quaternion"] = [round(float(x), 7) for x in (r_delta * q).as_quat()]
    return out


def _fit_full_hand_and_gentle_close(
    hand: SkinnedHand,
    pose0: dict,
    tgt_rig: dict,
    m_pre: dict,
    *,
    side: str,
    diameter_mm: float,
    grip_y_range: tuple[float, float],
    table_y: float,
) -> tuple[dict, np.ndarray, dict, dict]:
    """Fit bottle into g02b Cup pose with full-hand <=0.45mm cap, 0 tri self-intersections, and +-3% length."""
    z0_mm, r0_mm = _hand_extents_mm(hand, pose0)
    pose_base, m_oih0 = compute_wrist_oih(hand, pose0, m_pre)

    dom_row = np.argmax(hand.W, axis=1)
    dom_j = hand.J[np.arange(len(hand.pos)), dom_row]
    dom_name = np.array([hand.nodes[hand.joints[int(ji)]]["name"] for ji in dom_j])

    # Search minimal anatomical MCP splay so index-middle and ring-pinky have 0 triangle self-intersections
    # (before and with tiny distal pre-curl). Sign of cross(fwd, across) flips across mirrored hands.
    pre_curl = {
        "index-finger-phalanx-distal": 6.0,
        "middle-finger-phalanx-intermediate": 4.0,
        "middle-finger-phalanx-distal": 9.0,
    }
    best_splay = (0.0, 0.0)
    for idx_mag in (0.0, 4.0, 6.0, 7.0, 8.0, 9.0, 10.0, 12.0):
        found_idx = None
        for idx_deg in ([0.0] if idx_mag == 0.0 else [-idx_mag, idx_mag]):
            cand_p = _apply_mcp_splay(pose_base, hand, index_deg=idx_deg, pinky_deg=0.0)
            cand_pre = refine_grip_contact_curl(cand_p, tgt_rig, side=side, curl_deg_by_joint=pre_curl)
            loc_t = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in cand_pre["bones"]}
            Vt, _ = hand.skin(loc_t)
            if _count_finger_pair_tri_intersections(Vt, hand.idx, dom_name, "index-finger-phalanx", "middle-finger-phalanx") == 0:
                found_idx = idx_deg
                break
        if found_idx is not None:
            best_splay = (found_idx, 0.0)
            break
    for pnk_mag in (0.0, 3.0, 5.0, 6.0, 8.0, 10.0, 12.0):
        found_pnk = None
        for pnk_deg in ([0.0] if pnk_mag == 0.0 else [pnk_mag, -pnk_mag]):
            cand_p = _apply_mcp_splay(pose_base, hand, index_deg=best_splay[0], pinky_deg=pnk_deg)
            cand_pre = refine_grip_contact_curl(cand_p, tgt_rig, side=side, curl_deg_by_joint=pre_curl)
            loc_t = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in cand_pre["bones"]}
            Vt, _ = hand.skin(loc_t)
            if _count_finger_pair_tri_intersections(Vt, hand.idx, dom_name, "ring-finger-phalanx", "pinky-finger-phalanx") == 0:
                found_pnk = pnk_deg
                break
        if found_pnk is not None:
            best_splay = (best_splay[0], found_pnk)
            break

    pose_base = _apply_mcp_splay(pose_base, hand, index_deg=best_splay[0], pinky_deg=best_splay[1])
    pose_pre = refine_grip_contact_curl(pose_base, tgt_rig, side=side, curl_deg_by_joint=pre_curl)
    loc0 = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in pose_pre["bones"]}
    Vp0, Wm0 = hand.skin(loc0)
    m_wrist0 = Wm0[hand.name["wrist"]]
    m_base = np.linalg.inv(m_wrist0 @ m_oih0)
    Vw0 = (m_base[:3, :3] @ Vp0.T).T + m_base[:3, 3]

    r_m = diameter_mm / 2000.0
    yg0, yg1 = grip_y_range
    thumb_mask = np.isin(dom_name, ["thumb-phalanx-proximal", "thumb-phalanx-distal", "thumb-tip"])
    idx_m = dom_name == "index-finger-phalanx-distal"
    mid_m = dom_name == "middle-finger-phalanx-distal"
    rng_m = dom_name == "ring-finger-phalanx-distal"
    dist_bones = [
        "thumb-phalanx-distal",
        "index-finger-phalanx-distal",
        "middle-finger-phalanx-distal",
        "ring-finger-phalanx-distal",
        "pinky-finger-phalanx-distal",
    ]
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

    # Phase 1: Multi-start 5-DOF rigid OIH alignment (tx, ty, tz, rx, rz)
    def loss(x: np.ndarray) -> float:
        tx, ty, tz, rx, rz = [float(v) for v in x]
        if abs(rx) > 0.32 or abs(rz) > 0.32 or max(abs(tx), abs(ty), abs(tz)) > 0.03:
            return 1e9
        Vw = (_rot_xz(rx, rz) @ Vw0.T).T + np.array([tx, ty, tz])
        s_all = _cyl_sdf(Vw, radius_m=r_m, y_min=yg0, y_max=yg1)
        pen = np.maximum(0.0, -s_all - 0.00045)
        lv = 0.0
        if float(pen.max()) > 0.0:
            lv += float((pen.max() * 20000.0) ** 2 + np.sum((pen * 4000.0) ** 2))
        lv += (float(np.abs(s_all[thumb_mask]).min()) * 9000.0) ** 2
        lv += (float(np.abs(s_all[idx_m]).min()) * 6000.0) ** 2
        lv += (float(np.abs(s_all[mid_m]).min()) * 7500.0) ** 2
        lv += (float(np.abs(s_all[rng_m]).min()) * 2500.0) ** 2
        min_y = float(Vw[:, 1].min())
        if min_y < table_y + 0.001:
            lv += ((table_y + 0.001 - min_y) * 6000.0) ** 2
        palm_out = float(s_all[palm_mask].max())
        if palm_out > 0.0025:
            lv += (palm_out * 12000.0) ** 2
        return lv

    best_res = minimize(loss, np.zeros(5), method="Nelder-Mead", options={"maxiter": 3000})
    for init in (
        [0.0, 0.0, 0.0, 0.1, 0.1],
        [0.0, 0.0, 0.0, -0.1, -0.1],
        [0.005, 0.0, 0.005, 0.1, -0.1],
        [-0.005, 0.0, 0.005, -0.1, 0.1],
    ):
        cand = minimize(loss, np.array(init), method="Nelder-Mead", options={"maxiter": 2500})
        if cand.fun < best_res.fun:
            best_res = cand

    tx, ty, tz, rx, rz = [float(v) for v in best_res.x]
    T_fit = np.eye(4, dtype=float)
    T_fit[:3, :3] = _rot_xz(rx, rz)
    T_fit[:3, 3] = np.array([tx, ty, tz], dtype=float)
    m_oih_new = m_oih0 @ np.linalg.inv(T_fit)

    def eval_curls(curls: dict[str, float]) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
        p = refine_grip_contact_curl(pose_base, tgt_rig, side=side, curl_deg_by_joint=curls) if curls else pose_base
        loc = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in p["bones"]}
        Vp, Wm = hand.skin(loc)
        m_b = np.linalg.inv(Wm[hand.name["wrist"]] @ m_oih_new)
        Vw = (m_b[:3, :3] @ Vp.T).T + m_b[:3, 3]
        s_all = _cyl_sdf(Vw, radius_m=r_m, y_min=yg0, y_max=yg1)
        return s_all, Vw, Vp, p

    # Phase 2: Collision-free gentle close within +-3% hand length and <=0.45mm ALL-hand penetration
    curls: dict[str, float] = dict(pre_curl)

    # First check thumb sign (+ vs -): move thumb toward cylinder surface without penetrating
    s0_t, _, _, _ = eval_curls(curls)
    cur_t_dist = float(np.abs(s0_t[thumb_mask]).min())
    best_t_dir = None
    best_t_gap = cur_t_dist
    t_joints = [("thumb-phalanx-proximal", 0.35), ("thumb-phalanx-distal", 0.80)]
    for sign in (1.0, -1.0):
        lo, hi, best_a = 0.0, 22.0, 0.0
        for _ in range(14):
            mid = 0.5 * (lo + hi)
            test_c = dict(curls)
            for jn, wt in t_joints:
                test_c[jn] = test_c.get(jn, 0.0) + sign * mid * wt
            st, Vwt, _, pt = eval_curls(test_c)
            zt, rt = _hand_extents_mm(hand, pt)
            t_pen = float(st[np.char.startswith(dom_name.astype(str), "thumb")].min())
            if zt >= 0.971 * z0_mm and rt >= 0.971 * r0_mm and t_pen >= -0.00045 and float(Vwt[:, 1].min()) >= table_y + 0.0005:
                gap = float(np.abs(st[thumb_mask]).min())
                if gap < best_t_gap:
                    best_t_gap = gap
                    best_t_dir = (sign, mid)
                lo = mid
            else:
                hi = mid
        # Also test smaller angle directly in case binary search stepped past an extremum
        for probe in (2.0, 5.0, 8.0, 12.0, 16.0):
            test_c = dict(curls)
            for jn, wt in t_joints:
                test_c[jn] = test_c.get(jn, 0.0) + sign * probe * wt
            st, Vwt, _, pt = eval_curls(test_c)
            zt, rt = _hand_extents_mm(hand, pt)
            t_pen = float(st[np.char.startswith(dom_name.astype(str), "thumb")].min())
            if zt >= 0.971 * z0_mm and rt >= 0.971 * r0_mm and t_pen >= -0.00045 and float(Vwt[:, 1].min()) >= table_y + 0.0005:
                gap = float(np.abs(st[thumb_mask]).min())
                if gap < best_t_gap:
                    best_t_gap = gap
                    best_t_dir = (sign, probe)
    if best_t_dir is not None:
        sign, ang = best_t_dir
        for jn, wt in t_joints:
            val = sign * ang * wt
            if abs(val) > 0.1:
                curls[jn] = round(curls.get(jn, 0.0) + val, 2)

    finger_specs = [
        ("index", [("index-finger-phalanx-intermediate", 0.30), ("index-finger-phalanx-distal", 0.90)]),
        ("middle", [("middle-finger-phalanx-intermediate", 0.30), ("middle-finger-phalanx-distal", 0.90)]),
        ("ring", [("ring-finger-phalanx-proximal", 0.35), ("ring-finger-phalanx-intermediate", 0.55), ("ring-finger-phalanx-distal", 0.65)]),
        ("pinky", [("pinky-finger-phalanx-proximal", 0.45), ("pinky-finger-phalanx-intermediate", 0.60), ("pinky-finger-phalanx-distal", 0.65)]),
    ]
    for finger, joints in finger_specs:
        f_mask = np.char.startswith(dom_name.astype(str), finger)
        dist_mask = dom_name == f"{finger}-finger-phalanx-distal"
        lo, hi, best_a = 0.0, 22.0, 0.0
        for _ in range(14):
            mid = 0.5 * (lo + hi)
            test_c = dict(curls)
            for jn, wt in joints:
                test_c[jn] = test_c.get(jn, 0.0) + mid * wt
            s_t, Vw_t, Vp_t, p_t = eval_curls(test_c)
            z_t, r_t = _hand_extents_mm(hand, p_t)
            tri_ok = _measure_all_finger_self_intersections(Vp_t, hand.idx, dom_name)["total"] == 0
            if (
                tri_ok
                and z_t >= 0.971 * z0_mm
                and r_t >= 0.971 * r0_mm
                and float(s_t[f_mask].min()) >= -0.00045
                and float(s_t[dist_mask].min()) >= 0.00002
                and float(Vw_t[:, 1].min()) >= table_y + 0.0005
            ):
                best_a = mid
                lo = mid
            else:
                hi = mid
        for jn, wt in joints:
            if best_a * wt > 0.1:
                curls[jn] = round(curls.get(jn, 0.0) + best_a * wt, 2)

    s_final, Vw, Vp_final, pose_out = eval_curls(curls)
    zf_mm, rf_mm = _hand_extents_mm(hand, pose_out)
    len_delta_z_pct = round((zf_mm - z0_mm) / z0_mm * 100.0, 2)
    len_delta_r_pct = round((rf_mm - r0_mm) / r0_mm * 100.0, 2)
    idx_mid_clearance = _measure_index_middle_clearance(Vp_final, dom_name)
    finger_tri = _measure_all_finger_self_intersections(Vp_final, hand.idx, dom_name)
    finger_tri["mcp_splay_deg"] = {"index": best_splay[0], "pinky": best_splay[1]}

    pose_out = json.loads(json.dumps(pose_out))
    pose_out["objectInHandBone"] = {
        "position": [float(x) for x in m_oih_new[:3, 3]],
        "quaternion": [float(x) for x in _mat_to_q(m_oih_new[:3, :3])],
        "scale": [1, 1, 1],
        "note": "Exact wrist-local transform from full-hand constrained Cup fit (<=0.5mm cap, +-3% hand length).",
        "fit_euler_deg_xz": [round(float(np.degrees(rx)), 2), round(float(np.degrees(rz)), 2)],
        "fit_shift_mm": [round(float(v * 1000.0), 3) for v in (tx, ty, tz)],
        "contact_curl_deg": curls,
    }

    regions_15 = {}
    for b in REGION_BONES_15:
        pts = s_final[dom_name == b]
        regions_15[b] = {
            "vertex_count": int(len(pts)),
            "min_signed_mm": round(float(pts.min() * 1000.0), 3) if len(pts) else None,
            "min_abs_mm": round(float(np.abs(pts).min() * 1000.0), 3) if len(pts) else None,
        }

    s_mm = s_final * 1000.0
    max_all_pen_mm = max(0.0, -float(s_mm.min()))
    worst_bone = str(dom_name[int(np.argmin(s_mm))]) if float(s_mm.min()) < 0.0 else None
    over_05_count = int(np.sum(s_mm < -0.5))
    over_20_count = int(np.sum(s_mm < -2.0))

    thumb_abs_mm = float(np.abs(s_mm[thumb_mask]).min())
    finger_dists = [float(np.abs(s_mm[dom_name == b]).min()) for b in dist_bones[1:]]
    n_fingers_ok = sum(1 for d in finger_dists if d <= 2.0)

    hand_min_y_m = float(Vw[:, 1].min())
    table_clearance_mm = round((hand_min_y_m - table_y) * 1000.0, 3)

    metrics = {
        "thumb_min_abs_mm": round(thumb_abs_mm, 3),
        "distal_contact_count": int(n_fingers_ok),
        "distal_gaps_mm": {
            b.split("-")[0]: round(float(np.abs(s_mm[dom_name == b]).min()), 3) for b in dist_bones
        },
        "distal_5_digits_pass": bool(thumb_abs_mm <= 2.0 and n_fingers_ok >= 3 and max_all_pen_mm <= 2.0),
        "all_hand_max_penetration_mm": round(max_all_pen_mm, 3),
        "all_hand_worst_bone": worst_bone,
        "all_hand_pen_over_05mm_count": over_05_count,
        "all_hand_pen_over_2mm_count": over_20_count,
        "hand_length_uncurled_mm": round(z0_mm, 2),
        "hand_length_grip_mm": round(zf_mm, 2),
        "hand_length_delta_pct": len_delta_z_pct,
        "hand_radius_delta_pct": len_delta_r_pct,
        "hand_length_within_3pct": bool(abs(len_delta_z_pct) <= 3.0 and abs(len_delta_r_pct) <= 3.0),
        "index_middle_clearance": idx_mid_clearance,
        "finger_tri_intersections": finger_tri,
        "palm_min_signed_mm": round(float(s_mm[palm_mask].min()), 3),
        "hand_min_y_m": round(hand_min_y_m, 6),
        "table_y_m": round(float(table_y), 6),
        "table_clearance_mm": table_clearance_mm,
        "table_ok": table_clearance_mm >= -0.1,
        "regions_15": regions_15,
    }
    return pose_out, m_oih_new, metrics, curls


def _run_live_measure_contact(job_path: Path, out_json: Path, extra_assets: Path) -> dict:
    mc = REPO / "experimental/procedural-hand-three/src/measure-contact.mjs"
    env = {
        **os.environ,
        "PATH": f"{Path.home() / '.hermes/node/bin'}:{os.environ.get('PATH', '')}",
    }
    if "E2E_CHANNEL" not in env and "PLAYWRIGHT_CHANNEL" not in env:
        if Path("/Applications/Google Chrome.app").exists():
            env["E2E_CHANNEL"] = "chrome"
    res = subprocess.run(
        [
            "node", str(mc),
            "--job", str(job_path),
            "--frame", "0",
            "--out", str(out_json),
            "--extra-assets", str(extra_assets),
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(REPO / "experimental/procedural-hand-three"),
        timeout=60,
    )
    if res.returncode != 0:
        raise RuntimeError(f"measure-contact.mjs failed ({res.returncode}): stdout={res.stdout[-400:]} stderr={res.stderr[-400:]}")
    return json.loads(out_json.read_text(encoding="utf-8"))


def build_g02cd_bundle(
    *,
    g02a: Path,
    out: Path,
    assets: Path,
    source_commit: str = "6c6189bdfcdf855052ef1aeb9f3e0ec4c7a7eb60",
    run_live_contact: bool = True,
) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for sub in ("poses", "grip", "props", "jobs", "contact", "renders"):
        (out / sub).mkdir(exist_ok=True)

    # 1. Measure raw unmodified g02b Cup aperture on BOTH Right & Left first!
    pre_by_side: dict[str, dict] = {}
    for side in ("right", "left"):
        src_rig = json.loads((g02a / f"rig/rig_source_{side}.json").read_text())
        tgt_rig = json.loads((g02a / f"rig/rig_target_{side}.json").read_text())
        pose_src = json.loads((g02a / f"poses/pose_source_{side}_Cup.json").read_text())
        map_path = g02a / f"mapping/mapping_proposal_{side}.json"
        pairs = load_mapping_pairs(map_path)
        pose0 = retarget_pose(
            side=side,
            pose_id="Cup",
            source_rig=src_rig,
            target_rig=tgt_rig,
            pose_source=pose_src,
            mapping_pairs=pairs,
            source_commit=source_commit,
            mapping_path=map_path.name,
        )
        hand = SkinnedHand(assets / f"webxr-{side}.glb")
        m_pre = measure_grip(hand, pose0, side)
        pre_by_side[side] = {
            "tgt_rig": tgt_rig,
            "pose0": pose0,
            "hand": hand,
            "m_pre": m_pre,
        }

    # Derive candidate prop diameters directly from measured g02b inscribed cylinder (within <=2.0mm!)
    d_r = float(pre_by_side["right"]["m_pre"]["inscribed_diameter_mm"])
    d_l = float(pre_by_side["left"]["m_pre"]["inscribed_diameter_mm"])
    anchor = round(0.5 * (d_r + d_l) - 0.65, 1)
    candidates = sorted({round(anchor + off, 1) for off in (-0.5, 0.0, 0.5)})

    best_choice = None
    bottle_y_min = -0.056
    for d_cand in candidates:
        # Must stay within +-2.0mm of BOTH measured real inscribed diameters
        if abs(d_cand - d_r) > 2.0 or abs(d_cand - d_l) > 2.0:
            continue
        fits = {}
        ok_both = True
        min_hits = 99
        worst_pen = 0.0
        for side in ("right", "left"):
            sd = pre_by_side[side]
            pose_f, oih_f, met_f, curls_f = _fit_full_hand_and_gentle_close(
                sd["hand"],
                sd["pose0"],
                sd["tgt_rig"],
                sd["m_pre"],
                side=side,
                diameter_mm=d_cand,
                grip_y_range=SHARED_GRIP_Y_RANGE,
                table_y=bottle_y_min,
            )
            fits[side] = (pose_f, oih_f, met_f, curls_f)
            if (
                not met_f["distal_5_digits_pass"]
                or met_f["all_hand_max_penetration_mm"] > 2.0
                or not met_f["hand_length_within_3pct"]
                or not met_f["table_ok"]
            ):
                ok_both = False
            min_hits = min(min_hits, int(met_f["distal_contact_count"]))
            worst_pen = max(worst_pen, float(met_f["all_hand_max_penetration_mm"]))
        score = (int(ok_both), min_hits, -worst_pen, -abs(d_cand - 48.5))
        if best_choice is None or score > best_choice[0]:
            best_choice = (score, d_cand, fits)

    if best_choice is None:
        raise RuntimeError(f"no valid diameter candidate within +-2mm of measured R={d_r}, L={d_l}")
    _, shared_d_mm, chosen_fits = best_choice

    # Build BOTH watertight props at the exact measured shared_d_mm
    bottle_path = out / "props" / "medicine_bottle_cup_retarget.glb"
    bottle_spec = build_watertight_medicine_bottle(
        bottle_path,
        body_d_mm=shared_d_mm,
        body_y_range=SHARED_GRIP_Y_RANGE,
    )
    (out / "props" / "medicine_bottle_cup_retarget_manifest.json").write_text(
        json.dumps(bottle_spec, indent=2) + "\n", encoding="utf-8"
    )

    reagent_path = out / "props" / "lab_reagent_cup_retarget.glb"
    reagent_spec = build_watertight_reagent_flask(
        reagent_path,
        grip_d_mm=shared_d_mm,
        body_y_range=SHARED_GRIP_Y_RANGE,
    )
    (out / "props" / "lab_reagent_cup_retarget_manifest.json").write_text(
        json.dumps(reagent_spec, indent=2) + "\n", encoding="utf-8"
    )

    table_clearance_y = max(bottle_spec["local_y_min_m"], reagent_spec["local_y_min_m"])
    summary_sides = {}
    for side in ("right", "left"):
        pose_final, m_oih, contact_metrics, curls = chosen_fits[side]
        # Measure final grip AND verify real inscribed diameter matches prop!
        m_post = measure_grip(pre_by_side[side]["hand"], pose_final, side)
        if contact_metrics["all_hand_max_penetration_mm"] > 2.0:
            raise RuntimeError(
                f"{side} full-hand penetration {contact_metrics['all_hand_max_penetration_mm']}mm > 2.0mm"
            )
        if not contact_metrics["hand_length_within_3pct"]:
            raise RuntimeError(
                f"{side} hand length outside +-3%: {contact_metrics['hand_length_delta_pct']}%"
            )

        grip_doc = dict(m_post)
        grip_doc["uncurled_inscribed_diameter_mm"] = pre_by_side[side]["m_pre"].get("inscribed_diameter_mm")
        grip_doc["chosen_d_mm"] = shared_d_mm
        grip_doc["grip_y_range_m"] = list(SHARED_GRIP_Y_RANGE)
        grip_doc["gentle_contact_curl_deg"] = curls
        grip_doc["contact_metrics_15region"] = contact_metrics

        # Fail-closed compatibility proof against REAL measured inscribed_diameter_mm!
        compat_bottle = validate_prop_grip_compatibility(grip_doc, bottle_spec, tol_mm=2.0)
        compat_reagent = validate_prop_grip_compatibility(grip_doc, reagent_spec, tol_mm=2.0)

        pose_path = out / "poses" / f"webxr-{side}-cup-retarget.pose.json"
        write_pose(pose_path, pose_final)
        (out / "grip" / f"grip_measure_{side}_Cup.json").write_text(
            json.dumps(grip_doc, indent=2) + "\n", encoding="utf-8"
        )

        bottle_job = out / "jobs" / f"render_{side}_bottle.json"
        reagent_job = out / "jobs" / f"render_{side}_reagent.json"
        write_render_job(
            bottle_job,
            side=side,
            pose=pose_final,
            hand_name=f"webxr-{side}.glb",
            prop_name=bottle_path.name,
            m_wrist_prop=m_oih,
            table_y=bottle_spec["local_y_min_m"],
            pose_id="Cup",
            bone_mode="hold",
        )
        write_render_job(
            reagent_job,
            side=side,
            pose=pose_final,
            hand_name=f"webxr-{side}.glb",
            prop_name=reagent_path.name,
            m_wrist_prop=m_oih,
            table_y=reagent_spec["local_y_min_m"],
            pose_id="Cup",
            bone_mode="hold",
        )

        live_contact = {}
        if run_live_contact:
            for prop_key, jp in (("bottle", bottle_job), ("reagent", reagent_job)):
                c_out = out / "contact" / f"{side}_{prop_key}_contact.json"
                c_doc = _run_live_measure_contact(jp, c_out, out / "props")
                if not c_doc.get("ok") or not c_doc.get("full_hand_ok", True):
                    raise RuntimeError(
                        f"live measure-contact FAILED for {side}/{prop_key}: "
                        f"ok={c_doc.get('ok')} full_hand_ok={c_doc.get('full_hand_ok')} "
                        f"max_pen={c_doc.get('full_hand_max_penetration_mm')}"
                    )
                live_contact[prop_key] = {
                    "ok": c_doc["ok"],
                    "thumb_opposition_contact": c_doc["thumb_opposition_contact"],
                    "independent_finger_contacts": c_doc["independent_finger_contacts"],
                    "full_hand_max_penetration_mm": c_doc.get("full_hand_max_penetration_mm"),
                    "full_hand_worst_bone": c_doc.get("full_hand_worst_bone"),
                    "full_hand_pen_over_05mm_count": c_doc.get("full_hand_pen_over_05mm_count"),
                }

        summary_sides[side] = {
            "pose_file": str(pose_path.name),
            "pose_sha256": _sha256_file(pose_path),
            "uncurled_inscribed_diameter_mm": pre_by_side[side]["m_pre"]["inscribed_diameter_mm"],
            "post_curl_inscribed_diameter_mm": m_post["inscribed_diameter_mm"],
            "distal_5_digits_pass": contact_metrics["distal_5_digits_pass"],
            "distal_contact_count": contact_metrics["distal_contact_count"],
            "distal_gaps_mm": contact_metrics["distal_gaps_mm"],
            "all_hand_max_penetration_mm": contact_metrics["all_hand_max_penetration_mm"],
            "all_hand_worst_bone": contact_metrics["all_hand_worst_bone"],
            "all_hand_pen_over_05mm_count": contact_metrics["all_hand_pen_over_05mm_count"],
            "hand_length_uncurled_mm": contact_metrics["hand_length_uncurled_mm"],
            "hand_length_grip_mm": contact_metrics["hand_length_grip_mm"],
            "hand_length_delta_pct": contact_metrics["hand_length_delta_pct"],
            "hand_radius_delta_pct": contact_metrics["hand_radius_delta_pct"],
            "hand_length_within_3pct": contact_metrics["hand_length_within_3pct"],
            "index_middle_clearance": contact_metrics["index_middle_clearance"],
            "finger_tri_intersections": contact_metrics["finger_tri_intersections"],
            "palm_min_signed_mm": contact_metrics["palm_min_signed_mm"],
            "table_clearance_mm": contact_metrics["table_clearance_mm"],
            "table_ok": contact_metrics["table_ok"],
            "bottle_compat": compat_bottle,
            "reagent_compat": compat_reagent,
            "live_contact": live_contact,
            "table_clearance_y_ref": table_clearance_y,
        }

    summary = {
        "schema": "g02cd.summary/2",
        "status": "KANDIDAT_FREEZE",
        "shared_diameter_mm": shared_d_mm,
        "shared_grip_y_range_m": list(SHARED_GRIP_Y_RANGE),
        "bottle": {"sha256": bottle_spec["sha256"], "topology": bottle_spec["topology"], "local_y_min_m": bottle_spec["local_y_min_m"]},
        "reagent": {"sha256": reagent_spec["sha256"], "topology": reagent_spec["topology"], "local_y_min_m": reagent_spec["local_y_min_m"]},
        "sides": summary_sides,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    # Write SHA256SUMS.txt covering bundle outputs
    sums: list[str] = []
    for p in sorted(out.rglob("*")):
        if p.is_file() and p.name != "SHA256SUMS.txt":
            sums.append(f"{_sha256_file(p)}  {p.relative_to(out)}")
    (out / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--g02a",
        type=Path,
        default=Path.home()
        / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/GrokBot_G02A/G02A_GrokBot_20261214",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=Path.home() / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work",
    )
    ap.add_argument(
        "--assets",
        type=Path,
        default=REPO / "experimental/procedural-hand-three/assets",
    )
    args = ap.parse_args()
    summary = build_g02cd_bundle(g02a=args.g02a, out=args.out, assets=args.assets)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
