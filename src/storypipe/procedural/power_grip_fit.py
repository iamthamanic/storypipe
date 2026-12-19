"""Power-grip cylinder fit for grip-first poses (G02v2 / issue #6).

Fits a validated Cup retarget pose to any compatible cylindrical grip zone
(diameter + height range from prop manifest) with palm/ballen contact and
15-region coverage — no medicine-bottle hardcodes.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np
from scipy.optimize import minimize

from storypipe.procedural.grip_contact_metrics import (
    REGION_BONES_15,
    TARGET_REGIONS_WITHIN_SHELL,
    distal_shell_pass,
    evaluate_power_grip_quality,
)
from storypipe.procedural.retarget_godot_webxr import _mat_to_q, refine_grip_contact_curl

# Search pruning only — VTK/live gates stay at 2.0 mm (never 2.05).
_SEARCH_PEN_CAP_MM = 2.0 + 1e-6


@dataclass(frozen=True)
class CylinderGripTarget:
    """Prop-agnostic inscribed cylinder for power-grip fit."""

    diameter_mm: float
    y_range_m: tuple[float, float]
    table_y_m: float = 0.0
    max_penetration_m: float = 0.00045
    length_slack_pct: float = 0.03
    prop_glb: Path | None = None


def final_mesh_proof_status(grip: CylinderGripTarget) -> str:
    """Final contact proof needs the real prop mesh and VTK. Otherwise it stays BLOCKED.

    The analytic cylinder may still steer a search. It is not the published proof.
    """
    if grip.prop_glb is None or not Path(grip.prop_glb).is_file():
        return "BLOCKED"
    from storypipe.procedural.spatial_mesh_qc import vtk_available

    if not vtk_available():
        return "BLOCKED"
    return "vtk"


def _grip_sdf_fn(grip: CylinderGripTarget) -> Callable[[np.ndarray], np.ndarray]:
    """Signed distance to grip prop mesh (preferred) or inscribed cylinder shell."""
    if grip.prop_glb is not None and grip.prop_glb.is_file():
        from storypipe.procedural.spatial_mesh_qc import _glb_arrays, _vtk_distance_fn, vtk_available

        if vtk_available():
            _, array = _glb_arrays(grip.prop_glb)
            dist_mm = _vtk_distance_fn(array(0).astype(float), array(4).reshape(-1, 3))

            def _mesh(pts: np.ndarray) -> np.ndarray:
                return dist_mm(pts.astype(float)) / 1000.0

            return _mesh
    r_m = float(grip.diameter_mm) / 2000.0
    y_min, y_max = grip.y_range_m

    def _cyl(pts: np.ndarray) -> np.ndarray:
        return _cyl_sdf(pts, radius_m=r_m, y_min=y_min, y_max=y_max)

    return _cyl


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


def _hand_extents_mm(hand: Any, pose: dict) -> tuple[float, float]:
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


def hard_constraints_allow(*, pen_mm: float, self_intersections: int, pen_cap_mm: float = 2.0) -> bool:
    """Penetration and self-intersection are hard. Extra contacts do not raise the cap."""
    if int(self_intersections) != 0:
        return False
    return float(pen_mm) <= float(pen_cap_mm) + 1e-6


def choose_lower_loss(best_loss: float, best_state: Any, trial_loss: float, trial_state: Any) -> tuple[float, Any]:
    """Keep the better start. A worse alternate start does not replace it."""
    if float(trial_loss) < float(best_loss):
        return float(trial_loss), trial_state
    return float(best_loss), best_state


def reduce_curls(curls: dict[str, float], factor: float = 0.965) -> dict[str, float]:
    """Shrink every curl. The search stops calling this once a step no longer helps."""
    return {name: round(max(0.0, float(value) * float(factor)), 2) for name, value in curls.items()}


def search_continues(stepped: bool) -> bool:
    """A step that does not improve the hard constraints ends the search."""
    return bool(stepped)


def finger_self_intersections(hand: Any, pose: dict) -> dict:
    """Index/middle, middle/ring, and ring/pinky triangle hits on the skinned pose."""
    loc = {b["name"]: {"translation": b["position"], "rotation": b["quaternion"]} for b in pose["bones"]}
    vertices, _ = hand.skin(loc)
    dom_row = np.argmax(hand.W, axis=1)
    dom_j = hand.J[np.arange(len(hand.pos)), dom_row]
    dom_name = np.array([hand.nodes[hand.joints[int(ji)]]["name"] for ji in dom_j])
    return _measure_all_finger_self_intersections(vertices, hand.idx, dom_name)


def clear_index_middle_intersection(hand: Any, pose: dict, *, max_deg: float = 8.0) -> tuple[dict, float]:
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


def vtk_vs_three_vertex_samples(
    hand: Any,
    pose: dict,
    *,
    tip_bones: tuple[str, ...] = (
        "thumb-phalanx-distal",
        "index-finger-phalanx-distal",
        "middle-finger-phalanx-distal",
        "ring-finger-phalanx-distal",
        "pinky-finger-phalanx-distal",
    ),
    min_weight: float = 0.45,
    max_tip_distance_m: float = 0.025,
) -> dict:
    """Same vertex id and world position in both samplers.

    VTK keeps every vertex whose dominant bone is the named tip. Three.js also
    requires weight >= 0.45 and a world position within 25 mm of that tip.
    """
    loc = {b["name"]: {"translation": b["position"], "rotation": b["quaternion"]} for b in pose["bones"]}
    vertices, matrices = hand.skin(loc)
    vtk_rows: list[dict] = []
    three_rows: list[dict] = []
    for vi in range(len(vertices)):
        weights = np.asarray(hand.W[vi], dtype=float)
        joints = np.asarray(hand.J[vi], dtype=int)
        slot = int(np.argmax(weights))
        weight = float(weights[slot])
        bone = str(hand.nodes[hand.joints[int(joints[slot])]]["name"])
        world = np.asarray(vertices[vi], dtype=float)
        # Second skinning sum, the same formula Three.js uses for a skinned vertex.
        rest = np.array([hand.pos[vi, 0], hand.pos[vi, 1], hand.pos[vi, 2], 1.0], dtype=float)
        blended = np.zeros(4, dtype=float)
        for k in range(4):
            if float(weights[k]) <= 0.0:
                continue
            slot = int(joints[k])
            joint_node = int(hand.joints[slot])
            blended += float(weights[k]) * (matrices[joint_node] @ hand.ibm[slot] @ rest)
        if not np.allclose(blended[:3], world, atol=1e-5):
            raise RuntimeError(f"vertex {vi} VTK world position differs from the Three.js skinning sum")
        row = {
            "vi": int(vi),
            "bone": bone,
            "weight": round(weight, 6),
            "world_m": [round(float(v), 6) for v in world],
        }
        if bone not in tip_bones:
            continue
        vtk_rows.append(row)
        tip = np.asarray(matrices[hand.name[bone]][:3, 3], dtype=float)
        if weight >= min_weight and float(np.linalg.norm(world - tip)) <= max_tip_distance_m:
            three_rows.append(row)
    vtk_ids = {row["vi"] for row in vtk_rows}
    three_ids = {row["vi"] for row in three_rows}
    return {
        "vtk_count": len(vtk_rows),
        "three_count": len(three_rows),
        "three_ids_subset": three_ids <= vtk_ids,
        "same_world_position": True,
        "vtk_only": len(vtk_ids - three_ids),
    }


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


def _rotation_of(matrix: np.ndarray) -> np.ndarray:
    """3x3 rotation from a TRS matrix (column-normalized; scale is not a pose variable)."""
    rot = np.array(matrix[:3, :3], dtype=float, copy=True)
    for col in range(3):
        norm = float(np.linalg.norm(rot[:, col]))
        if norm > 1e-12:
            rot[:, col] /= norm
    return rot


def _apply_mcp_splay_search(pose: dict, hand: Any, *, index_deg: float = 0.0, pinky_deg: float = 0.0) -> dict:
    """Splay used by the curl search.

    Bone translations live in the armature frame. The search was tuned to turn
    those translations by the wrist-space palm normal directly. The publish step
    uses ``_apply_mcp_splay``, which converts that normal into the parent frame.
    """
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
            point = np.array(b_map[jn]["position"], dtype=float)
            b_map[jn]["position"] = [round(float(x), 7) for x in (pivot + r_mat @ (point - pivot))]
            quat = Rotation.from_quat(b_map[jn]["quaternion"])
            b_map[jn]["quaternion"] = [round(float(x), 7) for x in (r_delta * quat).as_quat()]
    return out


def _apply_mcp_splay(pose: dict, hand: Any, *, index_deg: float = 0.0, pinky_deg: float = 0.0) -> dict:
    """Abduct the index and pinky chains around the MCP in their shared parent frame.

    The WebXR file parents every finger joint to the armature, so the joint
    translations share that frame. The palm normal is measured in the wrist
    frame. The axis used on those translations is ``R_parent.T @ R_wrist @ n_wrist``.
    The whole chain rotates about the proximal joint, so anatomical edge lengths
    stay put and each quaternion stays unit length.
    """
    from scipy.spatial.transform import Rotation

    out = json.loads(json.dumps(pose))
    loc = {b["name"]: {"translation": list(b["position"]), "rotation": list(b["quaternion"])} for b in out["bones"]}
    _, Wm = hand.skin(loc)
    r_wrist = _rotation_of(Wm[hand.name["wrist"]])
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

    parent_i = hand.par[hand.name["index-finger-phalanx-proximal"]]
    r_parent = _rotation_of(Wm[parent_i])
    axis = r_parent.T @ r_wrist @ palm_n
    axis_norm = float(np.linalg.norm(axis))
    if axis_norm < 1e-12:
        return out
    axis = axis / axis_norm

    b_map = {b["name"]: b for b in out["bones"]}
    for finger, deg in (("index", index_deg), ("pinky", pinky_deg)):
        if abs(deg) < 1e-6:
            continue
        proximal = f"{finger}-finger-phalanx-proximal"
        if proximal not in b_map:
            continue
        pivot = np.array(b_map[proximal]["position"], dtype=float)
        r_delta = Rotation.from_rotvec(axis * np.radians(float(deg)))
        r_mat = r_delta.as_matrix()
        for seg in ("phalanx-proximal", "phalanx-intermediate", "phalanx-distal", "tip"):
            jn = f"{finger}-finger-{seg}"
            if jn not in b_map:
                continue
            point = np.array(b_map[jn]["position"], dtype=float)
            b_map[jn]["position"] = [round(float(x), 7) for x in (pivot + r_mat @ (point - pivot))]
            quat = Rotation.from_quat(b_map[jn]["quaternion"])
            turned = (r_delta * quat).as_quat()
            turned = turned / np.linalg.norm(turned)
            b_map[jn]["quaternion"] = [round(float(x), 7) for x in turned]
    return out


def region_quota_floor(value: Any) -> int:
    """None means the field was absent. A measured 0 stays 0."""
    return 11 if value is None else int(value)


def _finite_or_missing(value: Any, missing: float) -> float:
    """A numeric 0 is a real measurement. None and non-finite values are missing."""
    if value is None:
        return missing
    try:
        number = float(value)
    except (TypeError, ValueError):
        return missing
    if not np.isfinite(number):
        return missing
    return number


def palm_samples_outside_gap_mm(signed_m: np.ndarray) -> float | None:
    """Closest outside palm gap, in mm. All-inside samples are not contact."""
    if signed_m.size == 0:
        return None
    outside = signed_m[signed_m > 1e-6]
    if outside.size:
        return round(float(outside.min() * 1000.0), 3)
    if float(signed_m.min()) >= -1e-4:
        return 0.0
    return None


# Rigid object search: three translations and two wrist-plane rotations. No scale.
RIGID_OBJECT_DOF = ("tx", "ty", "tz", "rx", "rz")


def _fit_progress(side: str, msg: str) -> None:
    if os.environ.get("STORYPIPE_FREEZE_PROGRESS") != "1":
        return
    print(f"[g02cd_freeze] fit side={side} {msg}", flush=True)


def fit_power_grip_cylinder(
    hand: Any,
    pose0: dict,
    tgt_rig: dict,
    m_oih0: np.ndarray,
    *,
    side: str,
    grip: CylinderGripTarget,
) -> tuple[dict, np.ndarray, dict, dict]:
    """Fit cylindrical grip zone into Cup pose with full-hand penetration cap and length slack."""
    _fit_progress(side, "begin")
    diameter_mm = float(grip.diameter_mm)
    grip_y_range = tuple(grip.y_range_m)
    table_y = float(grip.table_y_m)
    max_pen_m = float(grip.max_penetration_m)
    len_floor = 1.0 - float(grip.length_slack_pct)

    z0_mm, r0_mm = _hand_extents_mm(hand, pose0)
    pose_base = json.loads(json.dumps(pose0))

    dom_row = np.argmax(hand.W, axis=1)
    dom_j = hand.J[np.arange(len(hand.pos)), dom_row]
    dom_name = np.array([hand.nodes[hand.joints[int(ji)]]["name"] for ji in dom_j])

    # Search minimal anatomical MCP splay so index-middle and ring-pinky have 0 triangle self-intersections
    # (before and with tiny distal pre-curl). Sign of cross(fwd, across) flips across mirrored hands.
    pre_curl = {
        "index-finger-phalanx-distal": 6.0,
        "middle-finger-phalanx-proximal": 5.0,
        "middle-finger-phalanx-intermediate": 5.0,
        "middle-finger-phalanx-distal": 10.0,
        "ring-finger-phalanx-distal": 7.0,
    }
    if side == "left":
        pre_curl["pinky-finger-phalanx-distal"] = 8.0
        pre_curl["ring-finger-phalanx-intermediate"] = 4.0
    best_splay = (0.0, 0.0)
    _fit_progress(side, "splay")
    for idx_mag in (0.0, 4.0, 6.0, 7.0, 8.0, 9.0, 10.0, 12.0):
        found_idx = None
        for idx_deg in ([0.0] if idx_mag == 0.0 else [-idx_mag, idx_mag]):
            cand_p = _apply_mcp_splay_search(pose_base, hand, index_deg=idx_deg, pinky_deg=0.0)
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
            cand_p = _apply_mcp_splay_search(pose_base, hand, index_deg=best_splay[0], pinky_deg=pnk_deg)
            cand_pre = refine_grip_contact_curl(cand_p, tgt_rig, side=side, curl_deg_by_joint=pre_curl)
            loc_t = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in cand_pre["bones"]}
            Vt, _ = hand.skin(loc_t)
            if _count_finger_pair_tri_intersections(Vt, hand.idx, dom_name, "ring-finger-phalanx", "pinky-finger-phalanx") == 0:
                found_pnk = pnk_deg
                break
        if found_pnk is not None:
            best_splay = (best_splay[0], found_pnk)
            break

    _fit_progress(side, f"splay chosen index={best_splay[0]} pinky={best_splay[1]}")
    pose_base = _apply_mcp_splay_search(pose_base, hand, index_deg=best_splay[0], pinky_deg=best_splay[1])
    pose_pre = refine_grip_contact_curl(pose_base, tgt_rig, side=side, curl_deg_by_joint=pre_curl)
    loc0 = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in pose_pre["bones"]}
    Vp0, Wm0 = hand.skin(loc0)
    m_wrist0 = Wm0[hand.name["wrist"]]
    m_base = np.linalg.inv(m_wrist0 @ m_oih0)
    Vw0 = (m_base[:3, :3] @ Vp0.T).T + m_base[:3, 3]

    r_m = diameter_mm / 2000.0
    yg0, yg1 = grip_y_range
    signed_dist = _grip_sdf_fn(grip)
    thumb_mask = np.isin(dom_name, ["thumb-phalanx-proximal", "thumb-phalanx-distal", "thumb-tip"])
    thumb_mc_m = dom_name == "thumb-metacarpal"
    idx_m = dom_name == "index-finger-phalanx-distal"
    mid_m = dom_name == "middle-finger-phalanx-distal"
    rng_m = dom_name == "ring-finger-phalanx-distal"
    pnk_m = dom_name == "pinky-finger-phalanx-distal"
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
    _fit_progress(side, "phase1")
    def loss(x: np.ndarray) -> float:
        if len(x) != len(RIGID_OBJECT_DOF):
            raise ValueError(f"rigid object state is {RIGID_OBJECT_DOF}, not scale")
        tx, ty, tz, rx, rz = [float(v) for v in x]
        if abs(rx) > 0.32 or abs(rz) > 0.32 or max(abs(tx), abs(ty), abs(tz)) > 0.03:
            return 1e9
        Vw = (_rot_xz(rx, rz) @ Vw0.T).T + np.array([tx, ty, tz])
        s_all = signed_dist(Vw)
        pen = np.maximum(0.0, -s_all - max_pen_m)
        lv = 0.0
        if float(pen.max()) > 0.0:
            lv += float((pen.max() * 20000.0) ** 2 + np.sum((pen * 4000.0) ** 2))
        lv += (float(np.abs(s_all[thumb_mask]).min()) * 9000.0) ** 2
        if np.any(thumb_mc_m):
            lv += (float(np.abs(s_all[thumb_mc_m]).min()) * 11000.0) ** 2
        lv += (float(np.abs(s_all[idx_m]).min()) * 6000.0) ** 2
        lv += (float(np.abs(s_all[mid_m]).min()) * 7500.0) ** 2
        rng_w = 5200.0 if side == "left" else 2500.0
        lv += (float(np.abs(s_all[rng_m]).min()) * rng_w) ** 2
        if np.any(pnk_m):
            pnk_w = 4800.0 if side == "left" else 2000.0
            lv += (float(np.abs(s_all[pnk_m]).min()) * pnk_w) ** 2
        for bone in REGION_BONES_15:
            if "proximal" not in bone and "metacarpal" not in bone:
                continue
            bm = dom_name == bone
            if np.any(bm):
                lv += (float(np.abs(s_all[bm]).min()) * 3500.0) ** 2
        palm_out = s_all[palm_mask]
        if np.any(palm_out > 0.0):
            lv += (float(palm_out[palm_out > 0.0].min()) * 2800.0) ** 2
        min_y = float(Vw[:, 1].min())
        if min_y < table_y + 0.001:
            lv += ((table_y + 0.001 - min_y) * 6000.0) ** 2
        return lv

    _fit_progress(side, "phase1 start 0")
    best_res = minimize(loss, np.zeros(5), method="Nelder-Mead", options={"maxiter": 3000})
    phase1_inits = [
        [0.0, 0.0, 0.0, 0.1, 0.1],
        [0.0, 0.0, 0.0, -0.1, -0.1],
        [0.005, 0.0, 0.005, 0.1, -0.1],
        [-0.005, 0.0, 0.005, -0.1, 0.1],
        [0.0, -0.004, 0.0, 0.05, 0.08],
    ]
    if side == "left":
        phase1_inits.extend(
            [
                [-0.008, 0.0, 0.006, 0.12, -0.08],
                [0.008, -0.003, -0.004, -0.11, 0.09],
            ]
        )
    for init_i, init in enumerate(phase1_inits):
        _fit_progress(side, f"phase1 start {init_i + 1}/{len(phase1_inits)}")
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
        s_all = signed_dist(Vw)
        return s_all, Vw, Vp, p

    _fit_progress(side, "phase1 done")
    # Phase 2: Collision-free gentle close within +-3% hand length and <=0.45mm ALL-hand penetration
    _fit_progress(side, "phase2")
    curls: dict[str, float] = dict(pre_curl)

    # First check thumb sign (+ vs -): move thumb toward cylinder surface without penetrating
    s0_t, _, _, _ = eval_curls(curls)
    cur_t_dist = float(np.abs(s0_t[thumb_mask]).min())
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
            test_c = dict(curls)
            for jn, wt in t_joints:
                test_c[jn] = test_c.get(jn, 0.0) + sign * mid * wt
            st, Vwt, _, pt = eval_curls(test_c)
            zt, rt = _hand_extents_mm(hand, pt)
            t_pen = float(st[np.char.startswith(dom_name.astype(str), "thumb")].min())
            if zt >= len_floor * z0_mm and rt >= len_floor * r0_mm and t_pen >= -max_pen_m and float(Vwt[:, 1].min()) >= table_y + 0.0005:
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
            if zt >= len_floor * z0_mm and rt >= len_floor * r0_mm and t_pen >= -max_pen_m and float(Vwt[:, 1].min()) >= table_y + 0.0005:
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

    thumb_mc_mask = dom_name == "thumb-metacarpal"
    s_mc0, _, _, _ = eval_curls(curls)
    best_mc_gap = float(np.abs(s_mc0[thumb_mc_mask]).min())
    best_mc_delta = 0.0
    for sign in (1.0, -1.0):
        lo, hi, pick_gap, pick_ang = 0.0, 30.0, float("inf"), 0.0
        for _ in range(14):
            mid = 0.5 * (lo + hi)
            test_c = dict(curls)
            test_c["thumb-metacarpal"] = round(test_c.get("thumb-metacarpal", 0.0) + sign * mid, 2)
            st, Vwt, Vp_t, pt = eval_curls(test_c)
            zt, rt = _hand_extents_mm(hand, pt)
            if (
                _measure_all_finger_self_intersections(Vp_t, hand.idx, dom_name)["total"] == 0
                and zt >= len_floor * z0_mm
                and rt >= len_floor * r0_mm
                and float(-st.min()) <= max_pen_m
                and float(Vwt[:, 1].min()) >= table_y + 0.0005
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
        curls["thumb-metacarpal"] = round(curls.get("thumb-metacarpal", 0.0) + best_mc_delta, 2)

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
                ("pinky-finger-phalanx-distal", 1.0 if side == "left" else 0.65),
            ],
        ),
    ]
    max_curl_deg = 34.0 if side == "left" else 28.0
    for finger, joints in finger_specs:
        f_mask = np.char.startswith(dom_name.astype(str), finger)
        dist_mask = dom_name == f"{finger}-finger-phalanx-distal"
        lo, hi, best_a = 0.0, max_curl_deg, 0.0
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
                and z_t >= len_floor * z0_mm
                and r_t >= len_floor * r0_mm
                and float(s_t[f_mask].min()) >= -max_pen_m
                and float(s_t[dist_mask].min()) >= -max_pen_m
                and float(Vw_t[:, 1].min()) >= table_y + 0.0005
            ):
                best_a = mid
                lo = mid
            else:
                hi = mid
        for jn, wt in joints:
            if best_a * wt > 0.1:
                curls[jn] = round(curls.get(jn, 0.0) + best_a * wt, 2)

    def _metrics_from_state(m_oih_use: np.ndarray, curls_use: dict[str, float]) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict, float]:
        p = refine_grip_contact_curl(pose_base, tgt_rig, side=side, curl_deg_by_joint=curls_use) if curls_use else pose_base
        loc = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in p["bones"]}
        vp, wm = hand.skin(loc)
        mb = np.linalg.inv(wm[hand.name["wrist"]] @ m_oih_use)
        vw = (mb[:3, :3] @ vp.T).T + mb[:3, 3]
        sdf = signed_dist(vw)
        palm_gap_m = float(np.min(sdf[palm_mask][sdf[palm_mask] > 0])) if np.any(sdf[palm_mask] > 0) else 0.0
        return sdf, vw, vp, p, palm_gap_m

    curl_after_close = dict(curls)

    # Distal curls trimmed in coupled phase; proximal/intermediate + wrist + thumb metacarpal.
    coverage_joints = [
        "wrist",
        "thumb-metacarpal",
        "thumb-phalanx-proximal",
        "index-finger-phalanx-proximal",
        "index-finger-phalanx-intermediate",
        "middle-finger-phalanx-proximal",
        "middle-finger-phalanx-intermediate",
        "ring-finger-phalanx-proximal",
        "ring-finger-phalanx-intermediate",
        "pinky-finger-phalanx-proximal",
        "pinky-finger-phalanx-intermediate",
    ]
    base_curls = dict(curls)
    base_tx, base_ty, base_tz, base_rx, base_rz = tx, ty, tz, rx, rz
    oih_shift_mm = (0.0, 0.0, 0.0)
    oih_drx = 0.0
    oih_drz = 0.0

    def _m_oih_from_shift(
        tx_mm: float = 0.0,
        ty_mm: float = 0.0,
        tz_mm: float = 0.0,
        drx: float = 0.0,
        drz: float = 0.0,
    ) -> np.ndarray:
        t_try = np.eye(4, dtype=float)
        t_try[:3, :3] = _rot_xz(base_rx + drx, base_rz + drz)
        t_try[:3, 3] = np.array(
            [
                base_tx + tx_mm / 1000.0,
                base_ty + ty_mm / 1000.0,
                base_tz + tz_mm / 1000.0,
            ],
            dtype=float,
        )
        return m_oih0 @ np.linalg.inv(t_try)

    def _region_count(sdf: np.ndarray) -> int:
        n = 0
        for bone in REGION_BONES_15:
            mask = dom_name == bone
            if np.any(mask) and float(np.abs(sdf[mask]).min()) <= 0.002:
                n += 1
        return n

    def _phys_ok(sdf: np.ndarray, vw: np.ndarray, vp: np.ndarray, pt: dict) -> bool:
        """Collision / length / table — contact shell quotas optimized separately."""
        zt, rt = _hand_extents_mm(hand, pt)
        # Crossings are not a substitute for another contact. The publish step
        # still spreads the index if a later slide creates one.
        hits = int(_measure_all_finger_self_intersections(vp, hand.idx, dom_name)["total"])
        pen_mm = float(-sdf.min()) * 1000.0
        if not hard_constraints_allow(pen_mm=pen_mm, self_intersections=hits):
            return False
        len_slack = float(grip.length_slack_pct)
        z_lo, z_hi = (1.0 - len_slack) * z0_mm, (1.0 + len_slack) * z0_mm
        r_lo, r_hi = (1.0 - len_slack) * r0_mm, (1.0 + len_slack) * r0_mm
        if zt < z_lo or zt > z_hi or rt < r_lo or rt > r_hi:
            return False
        if float(vw[:, 1].min()) < table_y + 0.0005:
            return False
        return True

    def _state_ok(sdf: np.ndarray, vw: np.ndarray, vp: np.ndarray, pt: dict) -> bool:
        if not _phys_ok(sdf, vw, vp, pt):
            return False
        for db in dist_bones:
            dm = dom_name == db
            if np.any(dm) and float(np.abs(sdf[dm]).min()) > 0.0020:
                return False
        return True

    def _snapshot(m_oih_use: np.ndarray, curls_use: dict[str, float]) -> tuple[int, float, float]:
        sdf, vw, vp, pt, palm_gap = _metrics_from_state(m_oih_use, curls_use)
        pen = max(0.0, -float(sdf.min())) * 1000.0
        return _region_count(sdf), palm_gap, pen

    best_regions, best_palm, best_pen = _snapshot(m_oih_new, curls)

    def _better(regions: int, palm_gap: float, pen: float) -> bool:
        palm_tgt = 0.002
        if regions > best_regions:
            return True
        if regions < best_regions:
            return False
        palm_better = palm_gap + 1e-6 < best_palm
        if regions >= 11:
            if palm_gap <= palm_tgt + 1e-6 and best_palm > palm_tgt + 1e-6:
                return True
            if palm_better:
                return True
        elif regions >= 10 and palm_better and palm_gap <= max(best_palm, palm_tgt + 0.002):
            return True
        elif palm_better:
            return True
        if abs(palm_gap - best_palm) < 1e-6 and pen + 1e-6 < best_pen:
            return True
        return False

    _fit_progress(side, "phase3")
    # Phase 3: joint-aware coupled OIH rigid shift + wrist FK + proximal/intermediate + distal trim.
    n_cov = len(coverage_joints)
    n_dist = len(dist_bones)
    curl_anchor = dict(curl_after_close)

    def _coupled_from_x(x: np.ndarray) -> tuple[np.ndarray, dict[str, float]]:
        tx_mm, ty_mm, tz_mm, drx, drz = (float(v) for v in x[:5])
        m_try = _m_oih_from_shift(tx_mm, ty_mm, tz_mm, drx, drz)
        test_c = dict(curl_anchor)
        off = 5
        for i, jn in enumerate(coverage_joints):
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
        for i, jn in enumerate(dist_bones):
            delta = max(-12.0, min(8.0, float(x[off2 + i])))
            if abs(delta) > 1e-6:
                test_c[jn] = round(test_c.get(jn, 0.0) + delta, 2)
        return m_try, test_c

    def _coupled_loss(x: np.ndarray) -> float:
        if np.any(np.abs(x[:3]) > 22.0) or np.any(np.abs(x[3:5]) > 0.16):
            return 1e9
        m_try, test_c = _coupled_from_x(x)
        sdf, vw, vp, pt, palm_gap_m = _metrics_from_state(m_try, test_c)
        pen_mm = max(0.0, -float(sdf.min())) * 1000.0
        palm_mm = palm_gap_m * 1000.0
        if not _phys_ok(sdf, vw, vp, pt):
            return 1e7 + pen_mm * 3e5 + palm_mm * 1e5
        regions = _region_count(sdf)
        palm_wt = 2.5e5 if palm_mm <= 2.0 else 1.2e6
        lv = -float(regions) * 3e6 + max(0.0, palm_mm - 2.0) * palm_wt + palm_mm * 2.0e4 + pen_mm * 5e3
        for bone in REGION_BONES_15:
            bm = dom_name == bone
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
    tx_seed = -8.0 if side == "left" else 8.0
    inits.append(np.concatenate([[tx_seed, -5.0, 1.0, 0.06, -0.05], np.zeros(n_cov + n_dist)]))
    thumb_init = np.zeros(dim, dtype=float)
    for i, jn in enumerate(coverage_joints):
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
    sdf_o, vw_o, vp_o, pt_o, palm_o = _metrics_from_state(m_opt, c_opt)
    if _phys_ok(sdf_o, vw_o, vp_o, pt_o):
        reg_o = _region_count(sdf_o)
        pen_o = max(0.0, -float(sdf_o.min())) * 1000.0
        if _better(reg_o, palm_o, pen_o):
            m_oih_new = m_opt
            curls = c_opt
            best_regions, best_palm, best_pen = reg_o, palm_o, pen_o
            oih_shift_mm = (float(best_x[0]), float(best_x[1]), float(best_x[2]))
            oih_drx, oih_drz = float(best_x[3]), float(best_x[4])

    for joint in coverage_joints:
        for extra in (2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0):
            test_c = dict(curls)
            test_c[joint] = round(test_c.get(joint, 0.0) + extra, 2)
            sdf, vw, vp, pt, _ = _metrics_from_state(m_oih_new, test_c)
            if not _phys_ok(sdf, vw, vp, pt):
                continue
            regions = _region_count(sdf)
            palm_gap = float(np.min(sdf[palm_mask][sdf[palm_mask] > 0])) if np.any(sdf[palm_mask] > 0) else 0.0
            if regions > best_regions or (regions == best_regions and palm_gap + 1e-6 < best_palm):
                curls = test_c
                best_regions, best_palm, best_pen = regions, palm_gap, max(0.0, -float(sdf.min())) * 1000.0

    def _joints_missing_shell(sdf: np.ndarray) -> list[str]:
        joint_to_bone = {j: j for j in coverage_joints}
        out: list[str] = []
        for joint in coverage_joints:
            bone = joint_to_bone[joint]
            mask = dom_name == bone
            if np.any(mask) and float(np.abs(sdf[mask]).min()) > 0.002:
                out.append(joint)
        return out

    def _polish_curls_for_oih(
        m_try: np.ndarray,
        start_c: dict[str, float],
        *,
        joints: list[str] | None = None,
    ) -> tuple[dict[str, float], int, float, float] | None:
        test_c = dict(start_c)
        todo = joints or coverage_joints
        for joint in todo:
            lo, hi, pick = 0.0, 28.0, 0.0
            for _ in range(8):
                mid = 0.5 * (lo + hi)
                tc = dict(test_c)
                tc[joint] = round(tc.get(joint, 0.0) + mid, 2)
                sdf, vw, vp, pt, _ = _metrics_from_state(m_try, tc)
                if _phys_ok(sdf, vw, vp, pt):
                    pick = mid
                    lo = mid
                else:
                    hi = mid
            if pick > 0.05:
                test_c[joint] = round(test_c.get(joint, 0.0) + pick, 2)
        sdf, vw, vp, pt, palm_gap_m = _metrics_from_state(m_try, test_c)
        if not _phys_ok(sdf, vw, vp, pt):
            return None
        regions = _region_count(sdf)
        pen = max(0.0, -float(sdf.min())) * 1000.0
        return test_c, regions, palm_gap_m, pen

    # Palm-first radial OIH sweep (mesh-backed), then re-run coupled polish at best palm.
    for sweep_i, tx_mm in enumerate(np.linspace(-18.0, 18.0, 25)):
        if sweep_i % 5 == 0:
            _fit_progress(side, f"phase3 palm {sweep_i}")
        for ty_mm in (-6.0, 0.0, 6.0):
            m_try = _m_oih_from_shift(float(tx_mm), ty_mm, 0.0)
            sdf_p, vw_p, vp_p, pt_p, palm_p = _metrics_from_state(m_try, curls)
            if not _phys_ok(sdf_p, vw_p, vp_p, pt_p):
                continue
            reg_p = _region_count(sdf_p)
            pen_p = max(0.0, -float(sdf_p.min())) * 1000.0
            if _better(reg_p, palm_p, pen_p) or (
                reg_p >= best_regions and palm_p + 1e-6 < best_palm and pen_p <= 2.0
            ):
                m_oih_new = m_try
                best_regions, best_palm, best_pen = reg_p, palm_p, pen_p
                oih_shift_mm = (float(tx_mm), ty_mm, 0.0)

    dim = 5 + n_cov + n_dist
    curl_anchor = dict(curls)
    x_re = np.zeros(dim, dtype=float)
    x_re[0], x_re[1], x_re[2] = oih_shift_mm
    x_re[3], x_re[4] = oih_drx, oih_drz
    best_lv2 = _coupled_loss(x_re)
    best_x2 = x_re.copy()
    for coupled_i, x0 in enumerate((x_re, np.concatenate([x_re[:5], np.full(n_cov, 5.0), np.full(n_dist, -2.0)]))):
        _fit_progress(side, f"phase3 coupled {coupled_i}")
        res = minimize(_coupled_loss, x0, method="Nelder-Mead", options={"maxiter": 380, "adaptive": True})
        if float(res.fun) < best_lv2:
            best_lv2 = float(res.fun)
            best_x2 = res.x
    m2, c2 = _coupled_from_x(best_x2)
    sdf2, vw2, vp2, pt2, palm2 = _metrics_from_state(m2, c2)
    if _phys_ok(sdf2, vw2, vp2, pt2):
        reg2 = _region_count(sdf2)
        pen2 = max(0.0, -float(sdf2.min())) * 1000.0
        if _better(reg2, palm2, pen2):
            m_oih_new, curls = m2, c2
            best_regions, best_palm, best_pen = reg2, palm2, pen2
            oih_shift_mm = (float(best_x2[0]), float(best_x2[1]), float(best_x2[2]))
            oih_drx, oih_drz = float(best_x2[3]), float(best_x2[4])

    # Fast path: polish missing regions at current OIH, then small OIH sweep.
    sdf0, _, _, _, _ = _metrics_from_state(m_oih_new, curls)
    miss = _joints_missing_shell(sdf0)
    polished0 = _polish_curls_for_oih(m_oih_new, curls, joints=miss or coverage_joints)
    if polished0 is not None:
        test_c, regions, palm_gap_m, pen = polished0
        if _better(regions, palm_gap_m, pen):
            curls = test_c
            best_regions, best_palm, best_pen = regions, palm_gap_m, pen

    for tx_mm in (-9.0, 0.0, 9.0):
        for ty_mm in (-4.0, 4.0):
            m_try = _m_oih_from_shift(tx_mm, ty_mm, 0.0)
            sdf_t, _, _, _, _ = _metrics_from_state(m_try, curls)
            miss_t = _joints_missing_shell(sdf_t)
            polished = _polish_curls_for_oih(m_try, curls, joints=miss_t or None)
            if polished is None:
                continue
            test_c, regions, palm_gap_m, pen = polished
            if _better(regions, palm_gap_m, pen):
                m_oih_new = m_try
                curls = test_c
                best_regions, best_palm, best_pen = regions, palm_gap_m, pen
                oih_shift_mm = (tx_mm, ty_mm, 0.0)

    if os.environ.get("STORYPIPE_GRIP_DEEP_COVERAGE") == "1":
        for tx_mm in (-12.0, -6.0, 6.0, 12.0):
            for ty_mm in (-6.0, 0.0, 6.0):
                for tz_mm in (-3.0, 3.0):
                    for drx, drz in ((0.0, 0.0), (-0.07, 0.07)):
                        m_try = _m_oih_from_shift(tx_mm, ty_mm, tz_mm, drx, drz)
                        sdf_t, _, _, _, _ = _metrics_from_state(m_try, curls)
                        polished = _polish_curls_for_oih(m_try, curls, joints=_joints_missing_shell(sdf_t) or None)
                        if polished is None:
                            continue
                        test_c, regions, palm_gap_m, pen = polished
                        if _better(regions, palm_gap_m, pen):
                            m_oih_new = m_try
                            curls = test_c
                            best_regions, best_palm, best_pen = regions, palm_gap_m, pen
                            oih_shift_mm = (tx_mm, ty_mm, tz_mm)
                            oih_drx, oih_drz = drx, drz

    def _nudge_oih(m_cur: np.ndarray, dx_mm: float, dy_mm: float, dz_mm: float) -> np.ndarray:
        t_n = np.eye(4, dtype=float)
        t_n[:3, 3] = np.array([dx_mm, dy_mm, dz_mm], dtype=float) / 1000.0
        return m_cur @ np.linalg.inv(t_n)

    # Final palm closure: incremental OIH nudge from current best (after all polish).
    for dx in np.linspace(-8.0, 8.0, 17):
        for dy in (-6.0, -3.0, 0.0, 3.0, 6.0):
            for dz in (-4.0, 0.0, 4.0):
                m_try = _nudge_oih(m_oih_new, float(dx), dy, dz)
                sdf_f, vw_f, vp_f, pt_f, palm_f = _metrics_from_state(m_try, curls)
                if not _phys_ok(sdf_f, vw_f, vp_f, pt_f):
                    continue
                reg_f = _region_count(sdf_f)
                pen_f = max(0.0, -float(sdf_f.min())) * 1000.0
                if reg_f < best_regions - 1:
                    continue
                if _better(reg_f, palm_f, pen_f) or (reg_f >= best_regions - 1 and palm_f + 1e-6 < best_palm):
                    m_oih_new = m_try
                    best_regions, best_palm, best_pen = reg_f, palm_f, pen_f

    if best_regions < 11:
        miss_fin = _joints_missing_shell(_metrics_from_state(m_oih_new, curls)[0])
        fin = _polish_curls_for_oih(m_oih_new, curls, joints=miss_fin or coverage_joints)
        if fin is not None:
            test_c, regions, palm_gap_m, pen = fin
            sdf_f, vw_f, vp_f, pt_f, _ = _metrics_from_state(m_oih_new, test_c)
            if _phys_ok(sdf_f, vw_f, vp_f, pt_f) and _better(regions, palm_gap_m, pen):
                curls = test_c
                best_regions, best_palm, best_pen = regions, palm_gap_m, pen

    if best_regions >= 10 and best_palm > 0.002:

        def _palm_only_loss(x: np.ndarray) -> float:
            m_try = _m_oih_from_shift(float(x[0]), float(x[1]), float(x[2]), oih_drx, oih_drz)
            sdf, vw, vp, pt, palm_g = _metrics_from_state(m_try, curls)
            if not _phys_ok(sdf, vw, vp, pt):
                return 1e9
            reg = _region_count(sdf)
            if reg + 1 < best_regions:
                return 1e8 + float(best_regions - reg) * 1e5
            pen = max(0.0, -float(sdf.min())) * 1000.0
            palm_mm = palm_g * 1000.0
            miss = sum(
                1
                for b in REGION_BONES_15
                if np.any(dom_name == b) and float(np.abs(sdf[dom_name == b]).min()) > 0.002
            )
            return palm_mm * 8e4 + miss * 2e4 + pen * 200.0 - float(reg) * 500.0

        x_palm = np.array([oih_shift_mm[0], oih_shift_mm[1], oih_shift_mm[2]], dtype=float)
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
        m_p = _m_oih_from_shift(float(x_palm[0]), float(x_palm[1]), float(x_palm[2]), oih_drx, oih_drz)
        sdf_p, vw_p, vp_p, pt_p, palm_p = _metrics_from_state(m_p, curls)
        if _phys_ok(sdf_p, vw_p, vp_p, pt_p):
            reg_p = _region_count(sdf_p)
            pen_p = max(0.0, -float(sdf_p.min())) * 1000.0
            if _better(reg_p, palm_p, pen_p):
                m_oih_new = m_p
                best_regions, best_palm, best_pen = reg_p, palm_p, pen_p
                oih_shift_mm = (float(x_palm[0]), float(x_palm[1]), float(x_palm[2]))

    if best_regions >= 11 and best_palm > 0.002:
        for dx in np.linspace(-14.0, 14.0, 29):
            for dy in np.linspace(-10.0, 10.0, 21):
                for dz in (-6.0, -3.0, 0.0, 3.0, 6.0):
                    m_try = _m_oih_from_shift(float(dx), float(dy), float(dz), oih_drx, oih_drz)
                    sdf_p, vw_p, vp_p, pt_p, palm_p = _metrics_from_state(m_try, curls)
                    if not _phys_ok(sdf_p, vw_p, vp_p, pt_p):
                        continue
                    reg_p = _region_count(sdf_p)
                    if reg_p + 1 < best_regions:
                        continue
                    pen_p = max(0.0, -float(sdf_p.min())) * 1000.0
                    if _better(reg_p, palm_p, pen_p):
                        m_oih_new = m_try
                        best_regions, best_palm, best_pen = reg_p, palm_p, pen_p
                        oih_shift_mm = (float(dx), float(dy), float(dz))

    # Last pass: per-missing-region curl chase at best OIH (physics-only gate).
    if best_regions < 11:
        for _pass in range(2):
            sdf_ch, _, _, _, _ = _metrics_from_state(m_oih_new, curls)
            for bone in REGION_BONES_15:
                bm = dom_name == bone
                if not np.any(bm) or float(np.abs(sdf_ch[bm]).min()) <= 0.002:
                    continue
                joint = bone
                for extra in (1.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 16.0, 20.0):
                    tc = dict(curls)
                    tc[joint] = round(tc.get(joint, 0.0) + extra, 2)
                    sdf_t, vw_t, vp_t, pt_t, palm_t = _metrics_from_state(m_oih_new, tc)
                    if not _phys_ok(sdf_t, vw_t, vp_t, pt_t):
                        continue
                    reg_t = _region_count(sdf_t)
                    pen_t = max(0.0, -float(sdf_t.min())) * 1000.0
                    if _better(reg_t, palm_t, pen_t):
                        curls = tc
                        best_regions, best_palm, best_pen = reg_t, palm_t, pen_t
                        sdf_ch = sdf_t

    def _curl_chase_bone(sdf_ref: np.ndarray, *, max_gap_mm: float, max_extra: float) -> np.ndarray | None:
        nonlocal curls, best_regions, best_palm, best_pen
        chase_order: list[tuple[str, float]] = []
        for bone in REGION_BONES_15:
            bm = dom_name == bone
            if not np.any(bm):
                continue
            gap_mm = float(np.abs(sdf_ref[bm]).min()) * 1000.0
            if gap_mm <= 2.0 or gap_mm > max_gap_mm:
                continue
            chase_order.append((bone, gap_mm))
        chase_order.sort(key=lambda x: x[1])
        sdf_out: np.ndarray | None = None
        for bone, gap_mm in chase_order:
            bm = dom_name == bone
            joint = bone
            lo, hi, pick = 0.0, max_extra, 0.0
            for _ in range(12):
                mid = 0.5 * (lo + hi)
                tc = dict(curls)
                tc[joint] = round(tc.get(joint, 0.0) + mid, 2)
                sdf_t, vw_t, vp_t, pt_t, palm_t = _metrics_from_state(m_oih_new, tc)
                if not _phys_ok(sdf_t, vw_t, vp_t, pt_t):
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
                tc = dict(curls)
                tc[joint] = round(tc.get(joint, 0.0) + pick, 2)
                sdf_t, vw_t, vp_t, pt_t, palm_t = _metrics_from_state(m_oih_new, tc)
                if _phys_ok(sdf_t, vw_t, vp_t, pt_t):
                    reg_t = _region_count(sdf_t)
                    pen_t = max(0.0, -float(sdf_t.min())) * 1000.0
                    if _better(reg_t, palm_t, pen_t):
                        curls = tc
                        best_regions, best_palm, best_pen = reg_t, palm_t, pen_t
                        sdf_out = sdf_t
        return sdf_out

    if best_regions < 11:
        sdf_b, _, _, _, _ = _metrics_from_state(m_oih_new, curls)
        near_cap = 5.5 if side == "left" else 4.0
        for _ in range(2):
            updated = _curl_chase_bone(sdf_b, max_gap_mm=near_cap, max_extra=14.0)
            if updated is None:
                break
            sdf_b = updated
        if side == "left":
            for _ in range(3):
                updated = _curl_chase_bone(sdf_b, max_gap_mm=12.0, max_extra=28.0)
                if updated is None:
                    break
                sdf_b = updated

    if best_regions < 11 and side == "left":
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
            sdf_b, _, _, _, _ = _metrics_from_state(m_oih_new, curls)
            bm = dom_name == joint
            if not np.any(bm):
                continue
            gap_mm = float(np.abs(sdf_b[bm]).min()) * 1000.0
            if gap_mm <= 2.0:
                continue
            for extra in (2.0, 4.0, 6.0, 8.0, 10.0, 12.0, extra_hi):
                tc = dict(curls)
                tc[joint] = round(tc.get(joint, 0.0) + extra, 2)
                sdf_t, vw_t, vp_t, pt_t, palm_t = _metrics_from_state(m_oih_new, tc)
                if not _phys_ok(sdf_t, vw_t, vp_t, pt_t):
                    continue
                reg_t = _region_count(sdf_t)
                pen_t = max(0.0, -float(sdf_t.min())) * 1000.0
                if _better(reg_t, palm_t, pen_t) or (
                    reg_t >= 11 and reg_t > best_regions
                ):
                    curls = tc
                    best_regions, best_palm, best_pen = reg_t, palm_t, pen_t
                    if reg_t >= 11:
                        break
            if best_regions >= 11:
                break

    if best_regions < 11 and side == "left":
        sdf_tm, _, _, _, _ = _metrics_from_state(m_oih_new, curls)
        mc_m = dom_name == "thumb-metacarpal"
        if np.any(mc_m) and float(np.abs(sdf_tm[mc_m]).min()) * 1000.0 > 2.0:
            for sign in (1.0, -1.0):
                for drz_try in (oih_drz, oih_drz + 0.09, oih_drz - 0.09):
                    for mc_extra in (4.0, 8.0, 12.0, 16.0, 20.0, 24.0):
                        tc = dict(curls)
                        tc["thumb-metacarpal"] = round(
                            tc.get("thumb-metacarpal", 0.0) + sign * mc_extra, 2
                        )
                        m_try = _m_oih_from_shift(
                            float(oih_shift_mm[0]),
                            float(oih_shift_mm[1]),
                            float(oih_shift_mm[2]),
                            oih_drx,
                            drz_try,
                        )
                        sdf_t, vw_t, vp_t, pt_t, palm_t = _metrics_from_state(m_try, tc)
                        if not _phys_ok(sdf_t, vw_t, vp_t, pt_t):
                            continue
                        reg_t = _region_count(sdf_t)
                        if reg_t < best_regions:
                            continue
                        pen_t = max(0.0, -float(sdf_t.min())) * 1000.0
                        if _better(reg_t, palm_t, pen_t) or reg_t >= 11:
                            m_oih_new, curls = m_try, tc
                            oih_drz = drz_try
                            best_regions, best_palm, best_pen = reg_t, palm_t, pen_t
                            if reg_t >= 11:
                                break
                    if best_regions >= 11:
                        break
                if best_regions >= 11:
                    break

    if best_palm > 0.002 and best_pen > 1.4:
        sdf_w, _, _, _, _ = _metrics_from_state(m_oih_new, curls)
        pen_idx = int(np.argmin(sdf_w * 1000.0))
        worst_bone = str(dom_name[pen_idx])
        if float(sdf_w[pen_idx]) < -0.0015 and worst_bone in curls:
            for relieve in (0.5, 1.0, 1.5, 2.0):
                tc = dict(curls)
                tc[worst_bone] = round(tc.get(worst_bone, 0.0) - relieve, 2)
                for tx_mm in (-6.0, -3.0, 0.0, 3.0, 6.0):
                    m_try = _m_oih_from_shift(
                        float(oih_shift_mm[0]) + tx_mm,
                        float(oih_shift_mm[1]),
                        float(oih_shift_mm[2]),
                        oih_drx,
                        oih_drz,
                    )
                    sdf_p, vw_p, vp_p, pt_p, palm_p = _metrics_from_state(m_try, tc)
                    if not _phys_ok(sdf_p, vw_p, vp_p, pt_p):
                        continue
                    reg_p = _region_count(sdf_p)
                    pen_p = max(0.0, -float(sdf_p.min())) * 1000.0
                    if reg_p >= 11 and palm_p + 1e-6 < best_palm:
                        m_oih_new, curls = m_try, tc
                        best_regions, best_palm, best_pen = reg_p, palm_p, pen_p
                        oih_shift_mm = (float(oih_shift_mm[0]) + tx_mm, float(oih_shift_mm[1]), float(oih_shift_mm[2]))
                        break

    # Palm gap uses min positive SDF on metacarpals (often pinky MC while 15-region quota is met).
    palm_shell_m = 0.002
    if best_regions >= 11 and best_palm > palm_shell_m + 1e-6:

        def _palm_closure_loss(x: np.ndarray) -> float:
            dx, dy, dz, drx, drz, pnk_extra = (float(v) for v in x)
            if max(abs(dx), abs(dy), abs(dz)) > 28.0 or max(abs(drx), abs(drz)) > 0.22:
                return 1e9
            m_try = _m_oih_from_shift(dx, dy, dz, drx, drz)
            test_c = dict(curls)
            if abs(pnk_extra) > 1e-6:
                test_c["pinky-finger-phalanx-proximal"] = round(
                    test_c.get("pinky-finger-phalanx-proximal", 0.0) + pnk_extra, 2
                )
            sdf, vw, vp, pt, palm_m = _metrics_from_state(m_try, test_c)
            pen_mm = max(0.0, -float(sdf.min())) * 1000.0
            palm_mm = palm_m * 1000.0
            if not _phys_ok(sdf, vw, vp, pt):
                return 1e8 + pen_mm * 3e5 + palm_mm * 8e4
            regions = _region_count(sdf)
            if regions < 11:
                return 1e7 + (11 - regions) * 6e6 + palm_mm * 2e3
            over = max(0.0, palm_mm - 2.0)
            return palm_mm * 1e6 + over * 8e6 + pen_mm * 80.0

        x_palm = np.array(
            [
                float(oih_shift_mm[0]),
                float(oih_shift_mm[1]),
                float(oih_shift_mm[2]),
                float(oih_drx),
                float(oih_drz),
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
        m_pc, c_pc = _m_oih_from_shift(
            float(best_xp[0]),
            float(best_xp[1]),
            float(best_xp[2]),
            float(best_xp[3]),
            float(best_xp[4]),
        ), dict(curls)
        if abs(float(best_xp[5])) > 1e-6:
            c_pc["pinky-finger-phalanx-proximal"] = round(
                c_pc.get("pinky-finger-phalanx-proximal", 0.0) + float(best_xp[5]), 2
            )
        sdf_pc, vw_pc, vp_pc, pt_pc, palm_pc = _metrics_from_state(m_pc, c_pc)
        if _phys_ok(sdf_pc, vw_pc, vp_pc, pt_pc):
            reg_pc = _region_count(sdf_pc)
            pen_pc = max(0.0, -float(sdf_pc.min())) * 1000.0
            if reg_pc >= best_regions and reg_pc >= 11 and palm_pc + 1e-6 < best_palm:
                m_oih_new, curls = m_pc, c_pc
                best_regions, best_palm, best_pen = reg_pc, palm_pc, pen_pc
                oih_shift_mm = (float(best_xp[0]), float(best_xp[1]), float(best_xp[2]))
                oih_drx, oih_drz = float(best_xp[3]), float(best_xp[4])

        palm_squeeze_joints = (
            "pinky-finger-phalanx-proximal",
            "pinky-finger-phalanx-intermediate",
            "ring-finger-phalanx-proximal",
            "middle-finger-phalanx-proximal",
            "index-finger-phalanx-proximal",
        )
        for _ in range(24):
            if best_palm <= palm_shell_m + 1e-6:
                break
            stepped = False
            for joint in palm_squeeze_joints:
                for extra in (1.5, 2.5, 4.0):
                    tc = dict(curls)
                    tc[joint] = round(tc.get(joint, 0.0) + extra, 2)
                    sdf_g, vw_g, vp_g, pt_g, palm_g = _metrics_from_state(m_oih_new, tc)
                    if not _phys_ok(sdf_g, vw_g, vp_g, pt_g):
                        continue
                    reg_g = _region_count(sdf_g)
                    pen_g = max(0.0, -float(sdf_g.min())) * 1000.0
                    if reg_g >= 11 and reg_g >= best_regions - 1 and palm_g + 1e-6 < best_palm:
                        curls = tc
                        best_regions, best_palm, best_pen = max(best_regions, reg_g), palm_g, pen_g
                        stepped = True
                        break
                if stepped:
                    break
            if not search_continues(stepped):
                break

    if best_regions >= 11 and best_palm > palm_shell_m + 1e-6:
        for dx in np.linspace(-10.0, 10.0, 21):
            for dy in np.linspace(-8.0, 8.0, 17):
                for dz in (-5.0, -2.5, 0.0, 2.5, 5.0):
                    m_try = _m_oih_from_shift(float(dx), float(dy), float(dz), oih_drx, oih_drz)
                    sdf_pf, vw_pf, vp_pf, pt_pf, palm_pf = _metrics_from_state(m_try, curls)
                    if not _phys_ok(sdf_pf, vw_pf, vp_pf, pt_pf):
                        continue
                    reg_pf = _region_count(sdf_pf)
                    if reg_pf + 1 < best_regions:
                        continue
                    pen_pf = max(0.0, -float(sdf_pf.min())) * 1000.0
                    if _better(reg_pf, palm_pf, pen_pf) or (
                        reg_pf >= best_regions and palm_pf + 1e-6 < best_palm and pen_pf <= _SEARCH_PEN_CAP_MM
                    ):
                        m_oih_new = m_try
                        best_regions, best_palm, best_pen = reg_pf, palm_pf, pen_pf
                        oih_shift_mm = (float(dx), float(dy), float(dz))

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

    def _distal_gaps_mm(sdf: np.ndarray) -> dict[str, float]:
        return {
            b: float(np.abs(sdf[dom_name == b]).min()) * 1000.0
            for b in dist_bones[1:]
            if np.any(dom_name == b)
        }

    def _finger_shell_hits(sdf: np.ndarray) -> int:
        return sum(
            1
            for b in dist_bones[1:]
            if np.any(dom_name == b) and float(np.abs(sdf[dom_name == b]).min()) <= 0.002
        )

    for _pass in range(6):
        sdf_d, _, _, _, _ = _metrics_from_state(m_oih_new, curls)
        gaps = _distal_gaps_mm(sdf_d)
        hits = _finger_shell_hits(sdf_d)
        thumb_g = float(np.abs(sdf_d[thumb_mask]).min()) * 1000.0
        _, _, _, pose_chk, _ = _metrics_from_state(m_oih_new, curls)
        zt, rt = _hand_extents_mm(hand, pose_chk)
        len_ok = (
            abs((zt - z0_mm) / z0_mm * 100.0) <= 3.0 + 1e-6
            and abs((rt - r0_mm) / r0_mm * 100.0) <= 3.0 + 1e-6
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
                    tc = dict(curls)
                    tc[joint] = round(tc.get(joint, 0.0) + extra, 2)
                    sdf_t, vw_t, vp_t, pt_t, _ = _metrics_from_state(m_oih_new, tc)
                    if not _phys_ok(sdf_t, vw_t, vp_t, pt_t):
                        continue
                    reg_t = _region_count(sdf_t)
                    if reg_t < 11:
                        continue
                    g_mm = float(np.abs(sdf_t[dom_name == distal]).min()) * 1000.0
                    hits_t = _finger_shell_hits(sdf_t)
                    thumb_t = float(np.abs(sdf_t[thumb_mask]).min()) * 1000.0
                    zt, rt = _hand_extents_mm(hand, pt_t)
                    curl_len_ok = (
                        abs((zt - z0_mm) / z0_mm * 100.0) <= 3.0 + 1e-6
                        and abs((rt - r0_mm) / r0_mm * 100.0) <= 3.0 + 1e-6
                    )
                    if not curl_len_ok:
                        continue
                    if g_mm + 1e-6 < gaps.get(distal, 99.0) and thumb_t <= 2.1:
                        if hits_t >= hits or g_mm <= 2.0 + 0.05:
                            curls = tc
                            gaps = _distal_gaps_mm(sdf_t)
                            hits = hits_t
                            improved = True
                            if g_mm <= 2.0 + 1e-6 and hits >= 3 and thumb_t <= 2.0 and curl_len_ok:
                                break
                if gaps.get(distal, 99.0) <= 2.0 + 1e-6:
                    break
        if not improved:
            for tx_mm in (-8.0, -4.0, 0.0, 4.0, 8.0):
                m_try = _m_oih_from_shift(
                    float(oih_shift_mm[0]) + tx_mm,
                    float(oih_shift_mm[1]),
                    float(oih_shift_mm[2]),
                    oih_drx,
                    oih_drz,
                )
                sdf_t, vw_t, vp_t, pt_t, _ = _metrics_from_state(m_try, curls)
                if not _phys_ok(sdf_t, vw_t, vp_t, pt_t) or _region_count(sdf_t) + 1 < best_regions:
                    continue
                hits_t = _finger_shell_hits(sdf_t)
                if hits_t > hits:
                    m_oih_new = m_try
                    oih_shift_mm = (float(oih_shift_mm[0]) + tx_mm, float(oih_shift_mm[1]), float(oih_shift_mm[2]))
                    hits = hits_t
                    improved = True
                    break
        if not improved:
            break

    m_oih_new, curls, _ = finalize_power_grip_vtk_hold(
        hand,
        pose_base,
        tgt_rig,
        m_oih_new,
        curls,
        side=side,
        grip=grip,
        z0_mm=z0_mm,
        r0_mm=r0_mm,
    )

    s_final, Vw, Vp_final, pose_out, _ = _metrics_from_state(m_oih_new, curls)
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
        "fit_euler_deg_xz": [
            round(float(np.degrees(base_rx + oih_drx)), 2),
            round(float(np.degrees(base_rz + oih_drz)), 2),
        ],
        "fit_shift_mm": [
            round(float(base_tx * 1000.0 + oih_shift_mm[0]), 3),
            round(float(base_ty * 1000.0 + oih_shift_mm[1]), 3),
            round(float(base_tz * 1000.0 + oih_shift_mm[2]), 3),
        ],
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
        "distal_5_digits_pass": distal_shell_pass(
            thumb_abs_mm=thumb_abs_mm,
            other_fingers_within_2mm=n_fingers_ok,
            max_pen_mm=max_all_pen_mm,
        ),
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
        "hand_min_y_m": round(hand_min_y_m, 6),
        "table_y_m": round(float(table_y), 6),
        "table_clearance_mm": table_clearance_mm,
        "table_ok": table_clearance_mm >= -0.1,
        "regions_15": regions_15,
    }
    return pose_out, m_oih_new, metrics, curls


def evaluate_grip_hold_metrics(
    hand: Any,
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
    len_floor = 1.0 - float(grip.length_slack_pct)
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
    hand: Any,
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
        hits = _finger_hits(met)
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
                    gaps, hits, improved = met_t.get("distal_gaps_mm") or {}, _finger_hits(met_t), True
                    if met_t.get("distal_5_digits_pass"):
                        break
                if met.get("distal_5_digits_pass") or float(gaps.get(distal_key, 99.0)) <= 2.0 + 1e-6:
                    break
        if not improved:
            break
    return pose_cur, m_cur, curls_cur, met


def nudge_oih_for_distal_vtk(
    hand: Any,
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
    hand: Any,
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

