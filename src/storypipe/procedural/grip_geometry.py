"""Pure grip-zone SDF, triangle self-intersection, splay, and contact-metric helpers
(extracted from power_grip_fit.py).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np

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



