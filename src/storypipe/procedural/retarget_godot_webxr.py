"""Godot XR Tools → WebXR generic-hand retarget (grip-first G02b).

Does **not** copy local quaternions 1:1 (Godot nested +Y vs flat WebXR −Z).
Preserves target bone lengths, bind inverse-binds and skin weights.

Method (``anatomical_frame_rest_relative_twist_outgoing``):
1. FK the source rest and posed skeletons (nested) to model-space joints.
2. Align source→target model frames via the anatomical palm triad
   (``wrist → middle-proximal``, ``index-proximal → pinky-proximal``, normal),
   since Godot and WebXR wrist bone axes differ by ~90° in local convention.
3. For each anatomical parent→bone segment, map source rest/pose dirs through
   ``align``, then swing the aligned source pose by the rotation that registers
   aligned source rest onto the **target rest** segment (preserves curl when
   rests differ). Scale to the target rest length. Neutral source ⇒ target rest.
4. Orient each non-tip bone by first applying the aligned source bone rotation
   delta (preserving anatomical pronation/roll/twist) and then swinging its
   resulting outgoing vector onto the **posed outgoing** segment (tips use
   incoming). Neutral source ⇒ exact target rest.
5. Emit flat Armature locals.

Pose contract: handhold-pose v3 with ``provenance.retargeted=true``.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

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


def retarget_pose(
    *,
    side: str,
    pose_id: str,
    source_rig: dict,
    target_rig: dict,
    pose_source: dict,
    mapping_pairs: list[dict[str, str]],
    source_commit: str,
    mapping_path: str | None = None,
) -> dict[str, Any]:
    """Retarget one source pose onto the flat WebXR target rig."""
    src_nodes = _nodes_by_name(source_rig)
    tgt_nodes = _nodes_by_name(target_rig)
    src_to_tgt = {p["source"]: p["target"] for p in mapping_pairs}
    tgt_to_src = {p["target"]: p["source"] for p in mapping_pairs}

    src_tracks = pose_tracks_to_locals(pose_source)
    src_rest_q = {
        name: _qnorm(np.array(n["local_rest_trs"]["rotation_xyzw"], dtype=float))
        for name, n in src_nodes.items()
    }
    src_pose_q = dict(src_rest_q)
    src_pose_q.update(src_tracks)

    src_rest_m = _source_fk_mats(src_nodes, src_rest_q)
    src_pose_m = _source_fk_mats(src_nodes, src_pose_q)

    arm = tgt_nodes.get("Armature")
    if arm is not None:
        r_arm = _q_to_mat(_qnorm(np.array(arm["local_rest_trs"]["rotation_xyzw"], dtype=float)))
    else:
        r_arm = np.eye(3)
    r_arm_inv = np.linalg.inv(r_arm)

    # Anatomical parent on target via mapped source parents (skip Palm_*).
    anat_parent: dict[str, str | None] = {}
    for tname, sname in tgt_to_src.items():
        sp = _parent_name(src_nodes[sname])
        while sp and sp in src_nodes and sp not in src_to_tgt:
            sp = _parent_name(src_nodes[sp])
        anat_parent[tname] = src_to_tgt[sp] if (sp and sp in src_to_tgt) else None

    anat_children: dict[str, list[str]] = {t: [] for t in tgt_to_src}
    for tname, parent in anat_parent.items():
        if parent and parent in anat_children:
            anat_children[parent].append(tname)

    r_t_rest = {
        t: _target_rest_model_rotation(tgt_nodes[t], r_arm) for t in tgt_to_src
    }

    src_wrist = next((s for s, t in src_to_tgt.items() if t == "wrist"), None)
    if src_wrist is None:
        raise ValueError("mapping missing wrist pair")
    r_src_wrist_rest = src_rest_m[src_wrist][:3, :3]
    r_tgt_wrist_rest = r_t_rest["wrist"]

    # Prefer anatomical palm triad (wrist -> middle proximal, index proximal -> pinky proximal)
    # because Godot (+Y distal) and WebXR (-Z distal) wrist local bases differ by ~90 deg.
    anat_landmarks = (
        "wrist",
        "middle-finger-phalanx-proximal",
        "index-finger-phalanx-proximal",
        "pinky-finger-phalanx-proximal",
    )
    anat_meta: dict[str, Any] = {"mode": "wrist_basis_fallback"}
    if all(lm in tgt_to_src and lm in tgt_nodes and tgt_to_src[lm] in src_rest_m for lm in anat_landmarks):
        sw, sm, si, sp = (tgt_to_src[lm] for lm in anat_landmarks)
        f_src = _anatomical_frame(
            src_rest_m[sw][:3, 3],
            src_rest_m[sm][:3, 3],
            src_rest_m[si][:3, 3],
            src_rest_m[sp][:3, 3],
        )
        f_tgt = _anatomical_frame(
            _target_rest_model_position(tgt_nodes["wrist"]),
            _target_rest_model_position(tgt_nodes["middle-finger-phalanx-proximal"]),
            _target_rest_model_position(tgt_nodes["index-finger-phalanx-proximal"]),
            _target_rest_model_position(tgt_nodes["pinky-finger-phalanx-proximal"]),
        )
        align = f_tgt @ f_src.T
        s_mid = src_rest_m[sm][:3, 3] - src_rest_m[sw][:3, 3]
        t_mid = _target_rest_model_position(tgt_nodes["middle-finger-phalanx-proximal"]) - _target_rest_model_position(tgt_nodes["wrist"])
        s_palm = src_rest_m[sp][:3, 3] - src_rest_m[si][:3, 3]
        t_palm = _target_rest_model_position(tgt_nodes["pinky-finger-phalanx-proximal"]) - _target_rest_model_position(tgt_nodes["index-finger-phalanx-proximal"])
        anat_meta = {
            "mode": "anatomical_palm_triad",
            "det_align": round(float(np.linalg.det(align)), 6),
            "distal_dot": round(float((align @ (s_mid / (np.linalg.norm(s_mid) or 1.0))) @ (t_mid / (np.linalg.norm(t_mid) or 1.0))), 6),
            "ulnar_dot": round(float((align @ (s_palm / (np.linalg.norm(s_palm) or 1.0))) @ (t_palm / (np.linalg.norm(t_palm) or 1.0))), 6),
        }
    else:
        align = r_tgt_wrist_rest @ np.linalg.inv(r_src_wrist_rest)

    order: list[str] = []

    def visit(t: str) -> None:
        if t in order:
            return
        p = anat_parent.get(t)
        if p:
            visit(p)
        order.append(t)

    for t in tgt_to_src:
        visit(t)

    posed_pos: dict[str, np.ndarray] = {}
    r_t_pose: dict[str, np.ndarray] = {}
    diagnostics: list[dict[str, Any]] = []

    # Pass 1: rest-relative anatomical FK positions (axis-angle segment transfer).
    for tname in order:
        sname = tgt_to_src[tname]
        parent = anat_parent.get(tname)
        rest_p = _target_rest_model_position(tgt_nodes[tname])

        if not parent:
            posed_pos[tname] = rest_p.copy()
            diagnostics.append(
                {
                    "source": sname,
                    "target": tname,
                    "role": "root",
                    "had_source_track": sname in src_tracks,
                }
            )
            continue

        s_parent = tgt_to_src[parent]
        src_rest_dir = src_rest_m[sname][:3, 3] - src_rest_m[s_parent][:3, 3]
        src_pose_dir = src_pose_m[sname][:3, 3] - src_pose_m[s_parent][:3, 3]
        src_pose_len = float(np.linalg.norm(src_pose_dir)) or 1.0
        rest_parent_p = _target_rest_model_position(tgt_nodes[parent])
        tgt_rest_dir = rest_p - rest_parent_p
        tgt_len = float(np.linalg.norm(tgt_rest_dir))
        tgt_dir = _transfer_segment_delta(src_rest_dir, src_pose_dir, tgt_rest_dir, align)
        posed_pos[tname] = posed_pos[parent] + tgt_dir * tgt_len
        diagnostics.append(
            {
                "source": sname,
                "target": tname,
                "role": "segment",
                "had_source_track": sname in src_tracks,
                "source_segment_length_m": round(src_pose_len, 5),
                "target_segment_length_m": round(tgt_len, 5),
            }
        )

    # Pass 2: orientations from outgoing posed segments (tips: incoming).
    for tname in order:
        sname = tgt_to_src[tname]
        parent = anat_parent.get(tname)
        rest_p = _target_rest_model_position(tgt_nodes[tname])

        if not parent:
            r_t_pose[tname] = r_t_rest[tname]
            continue

        kids = anat_children.get(tname) or []
        if kids:
            child = kids[0]
            rest_aim = _target_rest_model_position(tgt_nodes[child]) - rest_p
            posed_aim = posed_pos[child] - posed_pos[tname]
            aim_role = "outgoing"
        else:
            rest_aim = rest_p - _target_rest_model_position(tgt_nodes[parent])
            posed_aim = posed_pos[tname] - posed_pos[parent]
            aim_role = "incoming_tip"
        rest_aim = rest_aim / (np.linalg.norm(rest_aim) or 1.0)
        posed_aim = posed_aim / (np.linalg.norm(posed_aim) or 1.0)
        # Preserve source anatomical roll/twist via aligned model-space bone delta,
        # then swing its outgoing aim onto the exact posed segment direction.
        r_src_delta = src_pose_m[sname][:3, :3] @ src_rest_m[sname][:3, :3].T
        r_delta_tgt = align @ r_src_delta @ align.T
        r_cand = r_delta_tgt @ r_t_rest[tname]
        cand_aim = r_delta_tgt @ rest_aim
        cand_aim = cand_aim / (np.linalg.norm(cand_aim) or 1.0)
        swing = _rot_between(cand_aim, posed_aim)
        r_t_pose[tname] = swing @ r_cand
        ang = float(
            np.degrees(math.acos(max(-1.0, min(1.0, 0.5 * (np.trace(swing) - 1.0)))))
        )
        for d in diagnostics:
            if d.get("target") == tname and d.get("role") == "segment":
                d["aim_role"] = aim_role
                d["aim_swing_deg"] = round(ang, 3)
                break
    bones_out: list[dict[str, Any]] = []
    mapped = set(r_t_pose.keys())
    for tname, r_pose_model in r_t_pose.items():
        tn = tgt_nodes[tname]
        q_pose = _mat_to_q(r_arm_inv @ r_pose_model)
        q_rest = _qnorm(np.array(tn["local_rest_trs"]["rotation_xyzw"], dtype=float))
        rest_local = [float(x) for x in tn["local_rest_trs"]["translation"]]
        pos_local = (r_arm_inv @ posed_pos[tname]).tolist()
        delta_q = _qmul(_qconj(q_rest), q_pose)
        bones_out.append(
            {
                "name": tname,
                "restQuaternion": [float(x) for x in q_rest],
                "quaternion": [float(x) for x in q_pose],
                "delta": [float(x) for x in delta_q],
                "position": [float(x) for x in pos_local],
                "restPosition": rest_local,
            }
        )

    for name, tn in tgt_nodes.items():
        if not tn.get("is_skin_joint") or name in mapped:
            continue
        q_rest = _qnorm(np.array(tn["local_rest_trs"]["rotation_xyzw"], dtype=float))
        pos = [float(x) for x in tn["local_rest_trs"]["translation"]]
        bones_out.append(
            {
                "name": name,
                "restQuaternion": [float(x) for x in q_rest],
                "quaternion": [float(x) for x in q_rest],
                "delta": [0.0, 0.0, 0.0, 1.0],
                "position": pos,
                "restPosition": pos,
            }
        )

    order_skin = [n["name"] for n in target_rig["nodes"] if n.get("is_skin_joint")]
    rank = {n: i for i, n in enumerate(order_skin)}
    bones_out.sort(key=lambda b: rank.get(b["name"], 10_000))

    return {
        "format": POSE_FORMAT,
        "version": POSE_VERSION,
        "skeleton": "original",
        "handedness": side,
        "object": "medicine_bottle_cup_retarget",
        "stable": False,
        "handBone": "wrist",
        "objectAtRest": {
            "position": [0.0, 0.0, 0.0],
            "quaternion": [0.0, 0.0, 0.0, 1.0],
            "scale": [1, 1, 1],
        },
        "objectInHandBone": {
            "position": [0.0, -0.04, -0.05],
            "quaternion": [0.0, 0.0, 0.0, 1.0],
            "scale": [1, 1, 1],
        },
        "bones": bones_out,
        "provenance": {
            "retargeted": True,
            "method": "anatomical_frame_rest_relative_twist_outgoing",
            "anatomical_alignment": anat_meta,
            "pose_id": pose_id,
            "source_repo": pose_source.get("source_repo"),
            "source_commit": source_commit,
            "source_path": pose_source.get("source_path"),
            "source_sha256": pose_source.get("source_sha256"),
            "source_sample_time_s": pose_source.get("sample_time_s", 0.0),
            "target_rig_file": target_rig.get("file"),
            "target_rig_sha256": target_rig.get("file_sha256"),
            "mapping_path": mapping_path,
            "notes": [
                "Do not copy Godot local quaternions 1:1 (nested +Y vs flat WebXR −Z).",
                "Rest-relative segment dirs (register source rest→target rest, carry pose); neutral ⇒ rest.",
                "Target segment lengths preserved; posed flat positions from anatomical FK.",
                "Non-tip bones aim along posed outgoing (bone→child), not incoming.",
                "Source translations / bone lengths never copied onto WebXR bones.",
                "KANDIDAT — not a G02 PASS / not READY_FOR_REVIEW.",
            ],
        },
        "retarget_diagnostics": diagnostics,
    }


def write_pose(path: Path, pose: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pose, indent=2) + "\n", encoding="utf-8")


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
