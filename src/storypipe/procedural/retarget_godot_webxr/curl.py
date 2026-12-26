"""WebXR edge measurement and contact-curl refinement."""
from __future__ import annotations

from .math_basis import _anatomical_frame, _nodes_by_name, _qconj
from typing import Any

import json
import math

import numpy as np

from .math_basis import _mat_to_q, _q_to_mat, _qmul, _qnorm

def measure_webxr_edges(world_pos: dict[str, np.ndarray]) -> list[dict[str, float | str]]:
    """Length of each ``_WEBXR_PARENT`` edge at the joint centers. Wrist has no parent, so 24 edges."""
    rows: list[dict[str, float | str]] = []
    for name, parent in _WEBXR_PARENT.items():
        if parent is None:
            continue
        length = float(np.linalg.norm(np.asarray(world_pos[name], float) - np.asarray(world_pos[parent], float)))
        rows.append({"edge": f"{parent}->{name}", "child": name, "parent": parent, "length_m": length})
    if len(rows) != 24:
        raise RuntimeError(f"WebXR parent map has {len(rows)} edges, expected 24")
    return rows


def compare_webxr_edges(
    current: dict[str, np.ndarray],
    reference: dict[str, np.ndarray],
) -> list[dict[str, float | str]]:
    """Ist, reference, absolute and relative change for all 24 anatomical edges."""
    cur = {row["child"]: float(row["length_m"]) for row in measure_webxr_edges(current)}
    ref = {row["child"]: float(row["length_m"]) for row in measure_webxr_edges(reference)}
    out: list[dict[str, float | str]] = []
    for name, parent in _WEBXR_PARENT.items():
        if parent is None:
            continue
        ist = cur[name]
        base = ref[name]
        rel = 0.0 if base == 0.0 else (ist - base) / base
        out.append(
            {
                "edge": f"{parent}->{name}",
                "child": name,
                "length_m": ist,
                "reference_m": base,
                "abs_delta_m": ist - base,
                "rel_delta": rel,
            }
        )
    return out


_WEBXR_PARENT: dict[str, str | None] = {
    "wrist": None,
    "thumb-metacarpal": "wrist",
    "thumb-phalanx-proximal": "thumb-metacarpal",
    "thumb-phalanx-distal": "thumb-phalanx-proximal",
    "thumb-tip": "thumb-phalanx-distal",
    "index-finger-metacarpal": "wrist",
    "index-finger-phalanx-proximal": "index-finger-metacarpal",
    "index-finger-phalanx-intermediate": "index-finger-phalanx-proximal",
    "index-finger-phalanx-distal": "index-finger-phalanx-intermediate",
    "index-finger-tip": "index-finger-phalanx-distal",
    "middle-finger-metacarpal": "wrist",
    "middle-finger-phalanx-proximal": "middle-finger-metacarpal",
    "middle-finger-phalanx-intermediate": "middle-finger-phalanx-proximal",
    "middle-finger-phalanx-distal": "middle-finger-phalanx-intermediate",
    "middle-finger-tip": "middle-finger-phalanx-distal",
    "ring-finger-metacarpal": "wrist",
    "ring-finger-phalanx-proximal": "ring-finger-metacarpal",
    "ring-finger-phalanx-intermediate": "ring-finger-phalanx-proximal",
    "ring-finger-phalanx-distal": "ring-finger-phalanx-intermediate",
    "ring-finger-tip": "ring-finger-phalanx-distal",
    "pinky-finger-metacarpal": "wrist",
    "pinky-finger-phalanx-proximal": "pinky-finger-metacarpal",
    "pinky-finger-phalanx-intermediate": "pinky-finger-phalanx-proximal",
    "pinky-finger-phalanx-distal": "pinky-finger-phalanx-intermediate",
    "pinky-finger-tip": "pinky-finger-phalanx-distal",
}


def _axis_angle_mat(axis: np.ndarray, rad: float) -> np.ndarray:
    u = np.asarray(axis, dtype=float).reshape(3)
    n = float(np.linalg.norm(u))
    if n < 1e-12 or abs(rad) < 1e-12:
        return np.eye(3)
    u = u / n
    k = np.array(
        [[0.0, -u[2], u[1]], [u[2], 0.0, -u[0]], [-u[1], u[0], 0.0]],
        dtype=float,
    )
    return np.eye(3) + math.sin(rad) * k + (1.0 - math.cos(rad)) * (k @ k)


def refine_grip_contact_curl(
    pose: dict[str, Any],
    target_rig: dict[str, Any],
    *,
    side: str,
    curl_deg_by_joint: dict[str, float],
    reason: str = "Compensate Godot rest-pose PIP pre-curl offset against flat WebXR rest.",
) -> dict[str, Any]:
    """Documented FK palmar curl refinement preserving segment lengths & outgoing axes.

    Rigidly rotates each requested joint subtree around its local palmar flexion axis
    (``cross(d_out, palm_dir)``) in proximal-to-distal order so outgoing bone directions
    and anatomical segment lengths remain exact.
    """
    if side not in ("right", "left"):
        raise ValueError(f"unsupported side: {side}")

    out = json.loads(json.dumps(pose))
    tgt_nodes = _nodes_by_name(target_rig)
    arm = tgt_nodes.get("Armature")
    r_arm = (
        _q_to_mat(_qnorm(np.array(arm["local_rest_trs"]["rotation_xyzw"], dtype=float)))
        if arm is not None
        else np.eye(3)
    )
    r_arm_inv = np.linalg.inv(r_arm)

    bones_by_name = {b["name"]: b for b in out["bones"]}
    pos: dict[str, np.ndarray] = {}
    rot: dict[str, np.ndarray] = {}
    for name, b in bones_by_name.items():
        pos[name] = r_arm @ np.asarray(b["position"], dtype=float)
        rot[name] = r_arm @ _q_to_mat(_qnorm(np.asarray(b["quaternion"], dtype=float)))

    children_of: dict[str, list[str]] = {n: [] for n in bones_by_name}
    for name, parent in _WEBXR_PARENT.items():
        if name in bones_by_name and parent and parent in children_of:
            children_of[parent].append(name)

    def subtree(root: str) -> list[str]:
        stack = [root]
        res: list[str] = []
        while stack:
            cur = stack.pop()
            res.append(cur)
            stack.extend(children_of.get(cur, ()))
        return res

    f_anat = _anatomical_frame(
        pos["wrist"],
        pos["middle-finger-phalanx-proximal"],
        pos["index-finger-phalanx-proximal"],
        pos["pinky-finger-phalanx-proximal"],
    )
    # Verified empirically: f_anat[:, 2] points palmar on right (+dot) and dorsal on left (-dot).
    palm_dir = f_anat[:, 2] if side == "right" else -f_anat[:, 2]

    # Traverse in canonical WebXR order (always proximal -> distal).
    ordered_joints = [n for n in _WEBXR_PARENT if n in bones_by_name]
    for joint in ordered_joints:
        deg = float(curl_deg_by_joint.get(joint, 0.0))
        if abs(deg) <= 1e-9:
            continue
        kids = children_of.get(joint) or []
        if not kids:
            raise ValueError(f"cannot apply curl at terminal tip joint: {joint}")
        d_out = pos[kids[0]] - pos[joint]
        d_out = d_out / (float(np.linalg.norm(d_out)) or 1.0)
        u_flex = np.cross(d_out, palm_dir)
        un = float(np.linalg.norm(u_flex))
        if un < 1e-9:
            raise ValueError(f"degenerate flexion axis at joint: {joint}")
        u_flex = u_flex / un
        r_curl = _axis_angle_mat(u_flex, math.radians(deg))
        pivot = pos[joint].copy()
        for k in subtree(joint):
            pos[k] = pivot + r_curl @ (pos[k] - pivot)
            rot[k] = r_curl @ rot[k]

    for b in out["bones"]:
        name = b["name"]
        q_rest = _qnorm(np.asarray(b["restQuaternion"], dtype=float))
        q_pose = _mat_to_q(r_arm_inv @ rot[name])
        b["position"] = [float(x) for x in (r_arm_inv @ pos[name])]
        b["quaternion"] = [float(x) for x in q_pose]
        b["delta"] = [float(x) for x in _qmul(_qconj(q_rest), q_pose)]

    prov = out.setdefault("provenance", {})
    prov["contact_refinement"] = {
        "method": "fk_palmar_curl_subtree",
        "reason": reason,
        "curl_deg_by_joint": {k: float(v) for k, v in curl_deg_by_joint.items() if abs(float(v)) > 1e-9},
    }
    return out
