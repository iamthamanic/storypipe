"""Rest-relative Godot-to-WebXR hand retargeting and pose writer."""
from __future__ import annotations

import math
from .math_basis import POSE_FORMAT, POSE_VERSION
from typing import Any

import json
from pathlib import Path

import numpy as np

from .math_basis import _anatomical_frame, _mat_to_q, _nodes_by_name, _parent_name, _q_to_mat, _qconj, _qmul, _qnorm, _rot_between, _source_fk_mats, _target_rest_model_position, _target_rest_model_rotation, _transfer_segment_delta, pose_tracks_to_locals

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
