"""Quaternion, orthonormal basis, anatomical frame, and segment-delta math."""
from __future__ import annotations

import json

import math
from pathlib import Path

import numpy as np

POSE_FORMAT = "handhold-pose"
POSE_VERSION = 3


def _qnorm(q: np.ndarray) -> np.ndarray:
    q = np.asarray(q, dtype=float).reshape(4)
    n = float(np.linalg.norm(q)) or 1.0
    return q / n


def _qconj(q: np.ndarray) -> np.ndarray:
    x, y, z, w = _qnorm(q)
    return np.array([-x, -y, -z, w], dtype=float)


def _qmul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ax, ay, az, aw = _qnorm(a)
    bx, by, bz, bw = _qnorm(b)
    return _qnorm(
        np.array(
            [
                aw * bx + ax * bw + ay * bz - az * by,
                aw * by - ax * bz + ay * bw + az * bx,
                aw * bz + ax * by - ay * bx + az * bw,
                aw * bw - ax * bx - ay * by - az * bz,
            ],
            dtype=float,
        )
    )


def _q_to_mat(q: np.ndarray) -> np.ndarray:
    x, y, z, w = _qnorm(q)
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ],
        dtype=float,
    )


def _mat_to_q(r: np.ndarray) -> np.ndarray:
    r = np.asarray(r, dtype=float).reshape(3, 3)
    tr = float(r[0, 0] + r[1, 1] + r[2, 2])
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2.0
        w, x = 0.25 * s, (r[2, 1] - r[1, 2]) / s
        y, z = (r[0, 2] - r[2, 0]) / s, (r[1, 0] - r[0, 1]) / s
    elif r[0, 0] > r[1, 1] and r[0, 0] > r[2, 2]:
        s = math.sqrt(1.0 + r[0, 0] - r[1, 1] - r[2, 2]) * 2.0
        w, x = (r[2, 1] - r[1, 2]) / s, 0.25 * s
        y, z = (r[0, 1] + r[1, 0]) / s, (r[0, 2] + r[2, 0]) / s
    elif r[1, 1] > r[2, 2]:
        s = math.sqrt(1.0 + r[1, 1] - r[0, 0] - r[2, 2]) * 2.0
        w, x = (r[0, 2] - r[2, 0]) / s, (r[0, 1] + r[1, 0]) / s
        y, z = 0.25 * s, (r[1, 2] + r[2, 1]) / s
    else:
        s = math.sqrt(1.0 + r[2, 2] - r[0, 0] - r[1, 1]) * 2.0
        w, x = (r[1, 0] - r[0, 1]) / s, (r[0, 2] + r[2, 0]) / s
        y, z = (r[1, 2] + r[2, 1]) / s, 0.25 * s
    return _qnorm(np.array([x, y, z, w], dtype=float))


def _basis_cols_to_mat(cols_xyz: list) -> np.ndarray:
    return np.column_stack([np.asarray(v, dtype=float).reshape(3) for v in cols_xyz])


def _orthonormalize(r: np.ndarray) -> np.ndarray:
    u, _, vt = np.linalg.svd(np.asarray(r, dtype=float).reshape(3, 3))
    out = u @ vt
    if np.linalg.det(out) < 0:
        u[:, -1] *= -1
        out = u @ vt
    return out


def _rot_between(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a = np.asarray(a, dtype=float).reshape(3)
    b = np.asarray(b, dtype=float).reshape(3)
    a = a / (np.linalg.norm(a) or 1.0)
    b = b / (np.linalg.norm(b) or 1.0)
    v = np.cross(a, b)
    c = float(a @ b)
    if c < -0.999999:
        axis = np.cross(a, [1.0, 0.0, 0.0])
        if np.linalg.norm(axis) < 1e-6:
            axis = np.cross(a, [0.0, 1.0, 0.0])
        axis = axis / np.linalg.norm(axis)
        k = np.array(
            [[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]],
            dtype=float,
        )
        return np.eye(3) + 2 * (k @ k)
    if np.linalg.norm(v) < 1e-12:
        return np.eye(3)
    ang = math.acos(max(-1.0, min(1.0, c)))
    axis = v / np.linalg.norm(v)
    k = np.array(
        [[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]],
        dtype=float,
    )
    return np.eye(3) + np.sin(ang) * k + (1 - np.cos(ang)) * (k @ k)


def _anatomical_frame(
    wrist: np.ndarray,
    mid_prox: np.ndarray,
    idx_prox: np.ndarray,
    pky_prox: np.ndarray,
) -> np.ndarray:
    """Right-handed orthonormal palm frame: distal (u), radial->ulnar (v), normal (n)."""
    u = np.asarray(mid_prox, dtype=float) - np.asarray(wrist, dtype=float)
    un = float(np.linalg.norm(u))
    if un < 1e-9:
        raise ValueError("degenerate wrist->middle-proximal anatomical vector")
    u = u / un
    v_raw = np.asarray(pky_prox, dtype=float) - np.asarray(idx_prox, dtype=float)
    v = v_raw - float(v_raw @ u) * u
    vn = float(np.linalg.norm(v))
    if vn < 1e-9:
        raise ValueError("degenerate index->pinky anatomical vector")
    v = v / vn
    n = np.cross(u, v)
    n = n / (float(np.linalg.norm(n)) or 1.0)
    return np.column_stack([u, v, n])


def _transfer_segment_delta(
    src_rest_dir: np.ndarray,
    src_pose_dir: np.ndarray,
    tgt_rest_dir: np.ndarray,
    align: np.ndarray,
) -> np.ndarray:
    """Rest-relative segment direction onto the target rest vector.

    Map source rest/pose dirs into target space via ``align``, then rotate the
    aligned source pose by the swing that takes aligned source rest onto the
    target rest. Neutral source ⇒ ``tgt_rest_dir``; curl magnitude is preserved
    even when source and target rest segment directions disagree.
    """
    src_rest_dir = np.asarray(src_rest_dir, dtype=float).reshape(3)
    src_pose_dir = np.asarray(src_pose_dir, dtype=float).reshape(3)
    tgt_rest_dir = np.asarray(tgt_rest_dir, dtype=float).reshape(3)
    sn = float(np.linalg.norm(src_rest_dir)) or 1.0
    pn = float(np.linalg.norm(src_pose_dir)) or 1.0
    tn = float(np.linalg.norm(tgt_rest_dir)) or 1.0
    src_rest_a = align @ (src_rest_dir / sn)
    src_pose_a = align @ (src_pose_dir / pn)
    src_rest_a = src_rest_a / (np.linalg.norm(src_rest_a) or 1.0)
    src_pose_a = src_pose_a / (np.linalg.norm(src_pose_a) or 1.0)
    tgt_rest_u = tgt_rest_dir / tn
    # Swing that registers aligned source rest onto target rest; carry pose with it.
    out = _rot_between(src_rest_a, tgt_rest_u) @ src_pose_a
    return out / (np.linalg.norm(out) or 1.0)


def _nodes_by_name(rig: dict) -> dict[str, dict]:
    return {n["name"]: n for n in rig["nodes"] if n.get("name")}


def _parent_name(node: dict) -> str | None:
    p = node.get("parent")
    if p is None or p == "" or p == -1:
        return None
    return str(p)


def _target_rest_model_rotation(tn: dict, r_arm: np.ndarray) -> np.ndarray:
    if tn.get("model_space_rest_basis_cols_xyz"):
        return _orthonormalize(_basis_cols_to_mat(tn["model_space_rest_basis_cols_xyz"]))
    r_local = _q_to_mat(_qnorm(np.array(tn["local_rest_trs"]["rotation_xyzw"], dtype=float)))
    return _orthonormalize(r_arm @ r_local)


def _target_rest_model_position(tn: dict) -> np.ndarray:
    if tn.get("model_space_rest_position_m") is not None:
        return np.asarray(tn["model_space_rest_position_m"], dtype=float).reshape(3)
    return np.asarray(tn["local_rest_trs"]["translation"], dtype=float).reshape(3)


def load_mapping_pairs(mapping_path: Path) -> list[dict[str, str]]:
    doc = json.loads(Path(mapping_path).read_text(encoding="utf-8"))
    if "pairs" in doc:
        return [{"source": p["source"], "target": p["target"]} for p in doc["pairs"]]
    key = "map_right" if "map_right" in doc else "map_left"
    return [{"source": p["source"], "target": p["target"]} for p in doc[key]]


def pose_tracks_to_locals(pose_doc: dict) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for t in pose_doc.get("tracks") or []:
        bone = t.get("bone")
        keys = t.get("keys") or []
        if not bone or not keys:
            continue
        out[str(bone)] = _qnorm(np.array(keys[0]["value"], dtype=float))
    return out


def _source_fk_mats(
    src_nodes: dict[str, dict],
    local_quats: dict[str, np.ndarray],
) -> dict[str, np.ndarray]:
    """4×4 model-space mats (rotation from local_quats, translation from rest)."""
    cache: dict[str, np.ndarray] = {}

    def w(name: str) -> np.ndarray:
        if name in cache:
            return cache[name]
        n = src_nodes[name]
        r = _q_to_mat(local_quats[name])
        t = np.asarray(n["local_rest_trs"]["translation"], dtype=float)
        m = np.eye(4)
        m[:3, :3] = r
        m[:3, 3] = t
        pname = _parent_name(n)
        if pname and pname in src_nodes:
            m = w(pname) @ m
        cache[name] = m
        return m

    for name in src_nodes:
        w(name)
    return cache
