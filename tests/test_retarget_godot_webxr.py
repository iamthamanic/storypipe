"""Tests for Godot XR Tools -> WebXR anatomical frame retargeting (G02b / #6)."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import numpy as np
import pytest

from storypipe.procedural.retarget_godot_webxr import (
    _anatomical_frame,
    _mat_to_q,
    _q_to_mat,
    retarget_pose,
)

G02A_DIR = (
    Path.home()
    / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/GrokBot_G02A/G02A_GrokBot_20261214"
)


def _rot_y(deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=float)


def _rot_x(deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=float)


def _synthetic_rigs():
    """Godot (+Y distal, nested) vs WebXR (-Z distal, flat) synthetic hand pair."""
    # Source: +Y distal, +X ulnar, +Z dorsal (so palm normal is -Z)
    src_nodes = [
        {"name": "Wrist_R", "parent": None, "local_rest_trs": {"translation": [0.0, 0.0, 0.0], "rotation_xyzw": [0.0, 0.0, 0.0, 1.0]}},
        {"name": "Index_Proximal_R", "parent": "Wrist_R", "local_rest_trs": {"translation": [-0.02, 0.09, 0.0], "rotation_xyzw": [0.0, 0.0, 0.0, 1.0]}},
        {"name": "Index_Distal_R", "parent": "Index_Proximal_R", "local_rest_trs": {"translation": [0.0, 0.04, 0.0], "rotation_xyzw": [0.0, 0.0, 0.0, 1.0]}},
        {"name": "Middle_Proximal_R", "parent": "Wrist_R", "local_rest_trs": {"translation": [0.0, 0.095, 0.0], "rotation_xyzw": [0.0, 0.0, 0.0, 1.0]}},
        {"name": "Pinky_Proximal_R", "parent": "Wrist_R", "local_rest_trs": {"translation": [0.02, 0.085, 0.0], "rotation_xyzw": [0.0, 0.0, 0.0, 1.0]}},
    ]
    # Target: -Z distal, +Y ulnar, -X palm (rotated 90 deg from wrist basis!)
    tgt_wrist_q = _mat_to_q(_rot_y(90.0)).tolist()
    # Deliberately give target wrist a mismatched local basis vs anatomy to catch wrist-basis bug!
    tgt_nodes = [
        {
            "name": "wrist",
            "parent": None,
            "is_skin_joint": True,
            "local_rest_trs": {"translation": [0.0, 0.0, 0.0], "rotation_xyzw": tgt_wrist_q},
        },
        {
            "name": "index-finger-phalanx-proximal",
            "parent": None,
            "is_skin_joint": True,
            "local_rest_trs": {"translation": [0.0, -0.02, -0.09], "rotation_xyzw": [0.0, 0.0, 0.0, 1.0]},
        },
        {
            "name": "index-finger-phalanx-distal",
            "parent": None,
            "is_skin_joint": True,
            "local_rest_trs": {"translation": [0.0, -0.02, -0.13], "rotation_xyzw": [0.0, 0.0, 0.0, 1.0]},
        },
        {
            "name": "middle-finger-phalanx-proximal",
            "parent": None,
            "is_skin_joint": True,
            "local_rest_trs": {"translation": [0.0, 0.0, -0.095], "rotation_xyzw": [0.0, 0.0, 0.0, 1.0]},
        },
        {
            "name": "pinky-finger-phalanx-proximal",
            "parent": None,
            "is_skin_joint": True,
            "local_rest_trs": {"translation": [0.0, 0.02, -0.085], "rotation_xyzw": [0.0, 0.0, 0.0, 1.0]},
        },
    ]
    mapping = [
        {"source": "Wrist_R", "target": "wrist"},
        {"source": "Index_Proximal_R", "target": "index-finger-phalanx-proximal"},
        {"source": "Index_Distal_R", "target": "index-finger-phalanx-distal"},
        {"source": "Middle_Proximal_R", "target": "middle-finger-phalanx-proximal"},
        {"source": "Pinky_Proximal_R", "target": "pinky-finger-phalanx-proximal"},
    ]
    return {"nodes": src_nodes}, {"nodes": tgt_nodes}, mapping


def test_anatomical_frame_orthonormal_right_handed():
    f = _anatomical_frame(
        np.array([0.0, 0.0, 0.0]),
        np.array([0.0, 0.0, -0.1]),
        np.array([-0.02, 0.0, -0.09]),
        np.array([0.02, 0.0, -0.08]),
    )
    assert np.allclose(f.T @ f, np.eye(3), atol=1e-9)
    assert math.isclose(float(np.linalg.det(f)), 1.0, abs_tol=1e-9)


def test_synthetic_rest_identity_and_palmar_curl():
    src_rig, tgt_rig, mapping = _synthetic_rigs()
    rest_src = {"tracks": []}
    out_rest = retarget_pose(
        side="right",
        pose_id="Rest",
        source_rig=src_rig,
        target_rig=tgt_rig,
        pose_source=rest_src,
        mapping_pairs=mapping,
        source_commit="test",
    )
    assert out_rest["provenance"]["anatomical_alignment"]["mode"] == "anatomical_palm_triad"
    for b in out_rest["bones"]:
        pos_err_mm = float(np.linalg.norm(np.array(b["position"]) - np.array(b["restPosition"])) * 1000.0)
        assert pos_err_mm < 0.01, b["name"]
        q_delta = b["delta"]
        ang = 2.0 * math.degrees(math.acos(min(1.0, abs(float(q_delta[3])))))
        assert ang < 0.01, b["name"]

    # Flex index proximal -60 deg around +X moves distal +Y toward -Z (u x v in source),
    # which under anatomical alignment maps to (-Z) x (+Y) = +X in target.
    q_curl = _mat_to_q(_rot_x(-60.0)).tolist()
    pose_src = {"tracks": [{"bone": "Index_Proximal_R", "keys": [{"value": q_curl}]}]}
    out_curl = retarget_pose(
        side="right",
        pose_id="Curl",
        source_rig=src_rig,
        target_rig=tgt_rig,
        pose_source=pose_src,
        mapping_pairs=mapping,
        source_commit="test",
    )
    bones = {b["name"]: b for b in out_curl["bones"]}
    p_prox = np.array(bones["index-finger-phalanx-proximal"]["position"])
    p_dist = np.array(bones["index-finger-phalanx-distal"]["position"])
    seg = p_dist - p_prox
    # Target anatomical u x v = (-Z) x (+Y) = +X -> distal tip moves +X (not side-ways Y!).
    assert seg[0] > 0.03, f"expected +X curl in target anatomical triad, got {seg}"
    assert abs(seg[1]) < 0.005, f"unexpected lateral drift in Y: {seg}"
    assert math.isclose(float(np.linalg.norm(seg)), 0.04, abs_tol=1e-4)

    # Check outgoing bone axis matches posed segment
    r_prox = _q_to_mat(np.array(bones["index-finger-phalanx-proximal"]["quaternion"]))
    # At rest, outgoing aim was [0, 0, -1]; under posed rotation, r_prox @ r_rest.T @ [0,0,-1] == seg_u
    # Wait: target rest rotation for index_proximal is I, so r_prox @ [0,0,-1] == seg / |seg|
    aimed = r_prox @ np.array([0.0, 0.0, -1.0])
    assert float(aimed @ (seg / np.linalg.norm(seg))) > 0.9999


@pytest.mark.skipif(not G02A_DIR.is_dir(), reason="private G02A fixtures absent")
@pytest.mark.parametrize("side", ["right", "left"])
def test_private_cup_retarget_anatomical_alignment_and_rest(side: str):
    sr = json.loads((G02A_DIR / f"rig/rig_source_{side}.json").read_text())
    tr = json.loads((G02A_DIR / f"rig/rig_target_{side}.json").read_text())
    sp = json.loads((G02A_DIR / f"poses/pose_source_{side}_Cup.json").read_text())
    mp = json.loads((G02A_DIR / f"mapping/mapping_proposal_{side}.json").read_text())
    pairs = mp["pairs"] if "pairs" in mp else mp[f"map_{side}"]

    cup = retarget_pose(
        side=side,
        pose_id="Cup",
        source_rig=sr,
        target_rig=tr,
        pose_source=sp,
        mapping_pairs=pairs,
        source_commit="6c6189bdfcdf855052ef1aeb9f3e0ec4c7a7eb60",
    )
    anat = cup["provenance"]["anatomical_alignment"]
    assert anat["mode"] == "anatomical_palm_triad"
    assert anat["distal_dot"] > 0.999
    assert anat["ulnar_dot"] > 0.99
    assert math.isclose(anat["det_align"], 1.0, abs_tol=1e-5)

    # Check rest->rest identity
    neutral = copy.deepcopy(sp)
    neutral["tracks"] = []
    rest = retarget_pose(
        side=side,
        pose_id="Rest",
        source_rig=sr,
        target_rig=tr,
        pose_source=neutral,
        mapping_pairs=pairs,
        source_commit="6c6189bdfcdf855052ef1aeb9f3e0ec4c7a7eb60",
    )
    for b in rest["bones"]:
        pos_err_mm = float(np.linalg.norm(np.array(b["position"]) - np.array(b["restPosition"])) * 1000.0)
        assert pos_err_mm < 0.01, b["name"]
        ang = 2.0 * math.degrees(math.acos(min(1.0, abs(float(b["delta"][3])))))
        assert ang < 0.01, b["name"]

    # Verify fingers curl toward palm (right: -X, left: +X) vs rest, not dorsal/sideways
    bones = {b["name"]: b for b in cup["bones"]}
    rest_bones = {b["name"]: b for b in rest["bones"]}
    idx_shift = np.array(bones["index-finger-tip"]["position"]) - np.array(rest_bones["index-finger-tip"]["position"])
    if side == "right":
        assert idx_shift[0] < -0.02, f"right index tip should curl palmar (-X), got {idx_shift}"
    else:
        assert idx_shift[0] > 0.02, f"left index tip should curl palmar (+X), got {idx_shift}"


def test_bend_plane_and_curl_magnitude_preserved_across_rotated_wrist_frames():
    """Issue #6 #3: 35° palmar flexion + 25° pronation roll on Godot (+Y) transfers cleanly to WebXR (-Z)."""
    sr, tr, pairs = _synthetic_rigs()
    # Apply 35° palmar flexion (-X in +Y/+X/+Z triad) and verify curl angle + bend-plane alignment
    q_flex = _mat_to_q(_rot_x(-35.0)).tolist()
    pose_src = {
        "pose_id": "BendPlaneCheck",
        "tracks": [
            {"bone": "Index_Proximal_R", "keys": [{"value": q_flex}]},
        ],
    }
    res = retarget_pose(
        side="right",
        pose_id="BendPlaneCheck",
        source_rig=sr,
        target_rig=tr,
        pose_source=pose_src,
        mapping_pairs=pairs,
        source_commit="synthetic",
    )
    bones = {b["name"]: b for b in res["bones"]}
    p_prox = np.array(bones["index-finger-phalanx-proximal"]["position"])
    p_dist = np.array(bones["index-finger-phalanx-distal"]["position"])
    r_prox_rest = np.array(bones["index-finger-phalanx-proximal"]["restPosition"])
    r_dist_rest = np.array(bones["index-finger-phalanx-distal"]["restPosition"])

    v_rest = r_dist_rest - r_prox_rest
    v_pose = p_dist - p_prox
    v_rest_u = v_rest / np.linalg.norm(v_rest)
    v_pose_u = v_pose / np.linalg.norm(v_pose)
    curl_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(v_rest_u @ v_pose_u)))))
    assert abs(curl_deg - 35.0) < 0.5, f"expected ~35° curl, got {curl_deg}"
    # Bend plane normal (target distal=-Z, palm=+X, ulnar=+Y): must stay in X-Z palmar plane (<1° lateral Y drift)
    assert float(v_pose_u[0]) > 0.5, f"curl must flex toward +X palm, got {v_pose_u}"
    assert abs(float(v_pose_u[1])) < 0.015, f"unexpected lateral abduction in Y: {v_pose_u}"

    # Verify roll/twist around outgoing segment (+Y -> -Z) is preserved via _rot_y
    q_roll = _mat_to_q(_rot_y(25.0)).tolist()
    res_roll = retarget_pose(
        side="right",
        pose_id="RollCheck",
        source_rig=sr,
        target_rig=tr,
        pose_source={"pose_id": "RollCheck", "tracks": [{"bone": "Index_Proximal_R", "keys": [{"value": q_roll}]}]},
        mapping_pairs=pairs,
        source_commit="synthetic",
    )
    r_prox_roll = _q_to_mat(np.array({b["name"]: b for b in res_roll["bones"]}["index-finger-phalanx-proximal"]["quaternion"]))
    # Pure axial twist leaves outgoing -Z intact and rotates perpendicular local +X/+Y axes by ~25 deg
    aim_roll = r_prox_roll @ np.array([0.0, 0.0, -1.0])
    assert float(aim_roll @ np.array([0.0, 0.0, -1.0])) > 0.9999
    perp_ang = math.degrees(math.acos(max(-1.0, min(1.0, float((r_prox_roll @ np.array([1.0, 0.0, 0.0]))[0])))))
    assert abs(perp_ang - 25.0) < 1.0, f"expected ~25° roll twist preserved, got {perp_ang}"
