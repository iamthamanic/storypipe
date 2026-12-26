"""3D triangle self-intersection and finger clearance helpers."""
from __future__ import annotations

from ..hand_protocol import SkinnedHand

import numpy as np

from .splay_ops import _apply_mcp_splay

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


def finger_self_intersections(hand: SkinnedHand, pose: dict) -> dict:
    """Index/middle, middle/ring, and ring/pinky triangle hits on the skinned pose."""
    loc = {b["name"]: {"translation": b["position"], "rotation": b["quaternion"]} for b in pose["bones"]}
    vertices, _ = hand.skin(loc)
    dom_row = np.argmax(hand.W, axis=1)
    dom_j = hand.J[np.arange(len(hand.pos)), dom_row]
    dom_name = np.array([hand.nodes[hand.joints[int(ji)]]["name"] for ji in dom_j])
    return _measure_all_finger_self_intersections(vertices, hand.idx, dom_name)


def clear_index_middle_intersection(hand: SkinnedHand, pose: dict, *, max_deg: float = 8.0) -> tuple[dict, float]:
    """Spread the index chain until it no longer crosses the middle finger.

    One degree at a time, both directions. The first pose with zero adjacent-finger
    hits is returned. The caller still has to reject it if contact or penetration breaks.
    """
    current = int(finger_self_intersections(hand, pose)["total"])
    if current == 0:
        return pose, 0.0
    best_pose, best_n, best_deg = pose, current, 0.0
    for sign in (-1.0, 1.0):
        for step in range(1, int(max_deg) + 1):
            deg = sign * float(step)
            trial = _apply_mcp_splay(pose, hand, index_deg=deg, pinky_deg=0.0)
            hits = finger_self_intersections(hand, trial)
            total = int(hits["total"])
            if total < best_n:
                best_pose, best_n, best_deg = trial, total, deg
            if total == 0:
                return trial, deg
    return best_pose, best_deg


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
