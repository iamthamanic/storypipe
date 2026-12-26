"""MCP abduction splay and VTK-vs-Three.js skinning parity checks."""
from __future__ import annotations

import json
from ..hand_protocol import SkinnedHand

import numpy as np

from .geometry import _rotation_of

def vtk_vs_three_vertex_samples(
    hand: SkinnedHand,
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


def _apply_mcp_splay_search(pose: dict, hand: SkinnedHand, *, index_deg: float = 0.0, pinky_deg: float = 0.0) -> dict:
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


def _apply_mcp_splay(pose: dict, hand: SkinnedHand, *, index_deg: float = 0.0, pinky_deg: float = 0.0) -> dict:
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
