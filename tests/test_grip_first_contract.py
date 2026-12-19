"""Contract tests for G02c/d grip-first retargeting, prop compatibility, and bundle reuse."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from storypipe.errors import StoryPipeError
from storypipe.procedural.handhold_grip import (
    load_grip_first_bundle,
    validate_pose,
    validate_prop_grip_compatibility,
)
from storypipe.procedural.prop_builder import (
    build_watertight_medicine_bottle,
    build_watertight_reagent_flask,
)
from storypipe.procedural.retarget_godot_webxr import (
    _mat_to_q,
    _q_to_mat,
    _WEBXR_PARENT,
    refine_grip_contact_curl,
    retarget_pose,
    write_pose,
)

REPO = Path(__file__).resolve().parents[1]


def _make_minimal_webxr_rig(*, side: str = "right") -> dict:
    """Minimal WebXR-like flat rig (Armature + 25 skin bones) with valid palm geometry."""
    s = 1.0 if side == "right" else -1.0
    # Armature rotation +90 X so local +Y maps cleanly
    q_id = [0.0, 0.0, 0.0, 1.0]
    coords = {
        "wrist": [0.0, 0.0, 0.0],
        "thumb-metacarpal": [-0.025 * s, 0.0, -0.02],
        "thumb-phalanx-proximal": [-0.040 * s, 0.0, -0.05],
        "thumb-phalanx-distal": [-0.045 * s, 0.0, -0.08],
        "thumb-tip": [-0.045 * s, 0.0, -0.105],
        "index-finger-metacarpal": [-0.020 * s, 0.0, -0.04],
        "index-finger-phalanx-proximal": [-0.025 * s, 0.0, -0.09],
        "index-finger-phalanx-intermediate": [-0.025 * s, 0.0, -0.13],
        "index-finger-phalanx-distal": [-0.025 * s, 0.0, -0.155],
        "index-finger-tip": [-0.025 * s, 0.0, -0.175],
        "middle-finger-metacarpal": [0.0, 0.0, -0.04],
        "middle-finger-phalanx-proximal": [0.0, 0.0, -0.095],
        "middle-finger-phalanx-intermediate": [0.0, 0.0, -0.14],
        "middle-finger-phalanx-distal": [0.0, 0.0, -0.168],
        "middle-finger-tip": [0.0, 0.0, -0.19],
        "ring-finger-metacarpal": [0.020 * s, 0.0, -0.04],
        "ring-finger-phalanx-proximal": [0.025 * s, 0.0, -0.09],
        "ring-finger-phalanx-intermediate": [0.025 * s, 0.0, -0.132],
        "ring-finger-phalanx-distal": [0.025 * s, 0.0, -0.157],
        "ring-finger-tip": [0.025 * s, 0.0, -0.176],
        "pinky-finger-metacarpal": [0.038 * s, 0.0, -0.04],
        "pinky-finger-phalanx-proximal": [0.045 * s, 0.0, -0.082],
        "pinky-finger-phalanx-intermediate": [0.045 * s, 0.0, -0.115],
        "pinky-finger-phalanx-distal": [0.045 * s, 0.0, -0.135],
        "pinky-finger-tip": [0.045 * s, 0.0, -0.152],
    }
    nodes = [
        {
            "name": "Armature",
            "is_skin_joint": False,
            "local_rest_trs": {"translation": [0.0, 0.0, 0.0], "rotation_xyzw": q_id},
        }
    ]
    for name, xyz in coords.items():
        nodes.append(
            {
                "name": name,
                "is_skin_joint": True,
                "parent": "Armature",
                "local_rest_trs": {"translation": xyz, "rotation_xyzw": q_id},
            }
        )
    return {"file": f"webxr-{side}.glb", "file_sha256": "test-sha", "nodes": nodes}


def _rig_to_pose(rig: dict, *, side: str) -> dict:
    bones = []
    for n in rig["nodes"]:
        if not n.get("is_skin_joint"):
            continue
        pos = list(n["local_rest_trs"]["translation"])
        quat = list(n["local_rest_trs"]["rotation_xyzw"])
        bones.append(
            {
                "name": n["name"],
                "position": pos,
                "restPosition": list(pos),
                "quaternion": quat,
                "restQuaternion": list(quat),
                "delta": [0.0, 0.0, 0.0, 1.0],
            }
        )
    return {
        "format": "handhold-pose",
        "version": 3,
        "skeleton": "original",
        "handedness": side,
        "object": "medicine_bottle_cup_retarget",
        "stable": False,
        "handBone": "wrist",
        "objectAtRest": {"position": [0.0, 0.0, 0.0], "quaternion": [0.0, 0.0, 0.0, 1.0], "scale": [1, 1, 1]},
        "objectInHandBone": {"position": [0.0, -0.04, -0.05], "quaternion": [0.0, 0.0, 0.0, 1.0], "scale": [1, 1, 1]},
        "bones": bones,
        "provenance": {"retargeted": True},
    }


def test_refine_grip_contact_curl_preserves_lengths_and_outgoing_axes_both_sides() -> None:
    curls = {
        "middle-finger-phalanx-proximal": 15.0,
        "middle-finger-phalanx-intermediate": 10.0,
        "pinky-finger-phalanx-proximal": 18.0,
    }
    for side in ("right", "left"):
        rig = _make_minimal_webxr_rig(side=side)
        pose0 = _rig_to_pose(rig, side=side)
        refined = refine_grip_contact_curl(pose0, rig, side=side, curl_deg_by_joint=curls)

        assert validate_pose(refined, require_stable=False) == []
        assert refined["provenance"]["contact_refinement"]["method"] == "fk_palmar_curl_subtree"

        pos0 = {b["name"]: np.asarray(b["position"], float) for b in pose0["bones"]}
        pos1 = {b["name"]: np.asarray(b["position"], float) for b in refined["bones"]}
        rot1 = {b["name"]: _q_to_mat(np.asarray(b["quaternion"], float)) for b in refined["bones"]}
        rot0 = {b["name"]: _q_to_mat(np.asarray(b["quaternion"], float)) for b in pose0["bones"]}

        children = {n: [] for n in pos0}
        for name, par in _WEBXR_PARENT.items():
            if par and par in children:
                children[par].append(name)

        # Every segment length & outgoing direction stays exact within floating-point precision
        for name, par in _WEBXR_PARENT.items():
            if not par:
                continue
            len0 = float(np.linalg.norm(pos0[name] - pos0[par]))
            len1 = float(np.linalg.norm(pos1[name] - pos1[par]))
            assert abs(len1 - len0) < 1e-9

        for name, kids in children.items():
            if not kids:
                continue
            c = kids[0]
            out0 = pos0[c] - pos0[name]
            out0 = out0 / np.linalg.norm(out0)
            out1 = pos1[c] - pos1[name]
            out1 = out1 / np.linalg.norm(out1)
            # In rigid subtree FK, rot1[name] @ (rot0[name].T @ out0) equals out1 identically
            predicted = rot1[name] @ (rot0[name].T @ out0)
            assert float(np.dot(predicted, out1)) > 0.999999

        # Both middle & pinky tips move strictly inward (toward -Y / palmar side on this flat rig)
        for tip in ("middle-finger-tip", "pinky-finger-tip"):
            dy = float(pos1[tip][1] - pos0[tip][1])
            # Curl moved the tip orthogonally out of the flat palm plane by >= 3 mm
            assert abs(dy) > 0.003


def test_validate_prop_grip_compatibility_accepts_match_and_fails_closed_on_mismatch(tmp_path: Path) -> None:
    bottle_meta = build_watertight_medicine_bottle(
        tmp_path / "medicine_bottle_cup_retarget.glb",
        body_d_mm=47.0,
        body_y_range=(-0.056, 0.036),
    )
    flask_meta = build_watertight_reagent_flask(
        tmp_path / "lab_reagent_cup_retarget.glb",
        grip_d_mm=47.0,
        body_y_range=(-0.056, 0.036),
    )

    grip_ok = {"chosen_d_mm": 47.0, "inscribed_diameter_mm": 46.8}
    assert validate_prop_grip_compatibility(grip_ok, bottle_meta, tol_mm=2.0)["compatible"] is True
    assert validate_prop_grip_compatibility(grip_ok, flask_meta, tol_mm=2.0)["compatible"] is True

    # Negative 1: chosen_d_mm 55.0 overriding real inscribed 44.0 MUST fail closed
    grip_fake_55 = {"chosen_d_mm": 55.0, "inscribed_diameter_mm": 44.0}
    bottle_55 = build_watertight_medicine_bottle(
        tmp_path / "fake55.glb",
        body_d_mm=55.0,
        body_y_range=(-0.056, 0.036),
    )
    with pytest.raises(StoryPipeError) as exc_override:
        validate_prop_grip_compatibility(grip_fake_55, bottle_55, tol_mm=2.0)
    assert exc_override.value.code == "GRIP_ZONE_MISMATCH"

    # Negative 2: mismatched 42 mm bottle against 47 mm measured grip MUST fail closed
    small_42 = build_watertight_medicine_bottle(
        tmp_path / "small42.glb",
        body_d_mm=42.0,
        body_y_range=(-0.056, 0.036),
    )
    with pytest.raises(StoryPipeError) as exc_info:
        validate_prop_grip_compatibility(grip_ok, small_42, tol_mm=2.0)
    assert exc_info.value.code == "GRIP_ZONE_MISMATCH"

    # Negative: missing grip_zone metadata MUST fail closed
    with pytest.raises(StoryPipeError) as exc_missing:
        validate_prop_grip_compatibility(grip_ok, {"asset_id": "broken_prop"}, tol_mm=2.0)
    assert exc_missing.value.code == "GRIP_ZONE_MISMATCH"


def test_load_grip_first_bundle_verifies_identical_pose_reuse_and_sha(tmp_path: Path) -> None:
    for sub in ("poses", "grip", "props"):
        (tmp_path / sub).mkdir()

    rig = _make_minimal_webxr_rig(side="right")
    pose = _rig_to_pose(rig, side="right")
    write_pose(tmp_path / "poses" / "webxr-right-cup-retarget.pose.json", pose)

    grip_doc = {"schema": "g02b.grip_measure/1", "side": "right", "chosen_d_mm": 55.0, "inscribed_diameter_mm": 55.0}
    (tmp_path / "grip" / "grip_measure_right_Cup.json").write_text(json.dumps(grip_doc), encoding="utf-8")

    b_meta = build_watertight_medicine_bottle(tmp_path / "props" / "medicine_bottle_cup_retarget.glb", body_d_mm=55.0)
    f_meta = build_watertight_reagent_flask(tmp_path / "props" / "lab_reagent_cup_retarget.glb", grip_d_mm=55.0)
    (tmp_path / "props" / "medicine_bottle_cup_retarget_manifest.json").write_text(json.dumps(b_meta), encoding="utf-8")
    (tmp_path / "props" / "lab_reagent_cup_retarget_manifest.json").write_text(json.dumps(f_meta), encoding="utf-8")

    b_bundle = load_grip_first_bundle(tmp_path, side="right", prop_asset="medicine_bottle_cup_retarget")
    f_bundle = load_grip_first_bundle(tmp_path, side="right", prop_asset="lab_reagent_cup_retarget")
    assert b_bundle["pose_sha256"] == f_bundle["pose_sha256"]
    assert b_bundle["compatibility"]["compatible"] is True
    assert f_bundle["compatibility"]["compatible"] is True

    # Negative: corrupted prop SHA fails closed
    bad_meta = dict(b_meta)
    bad_meta["sha256"] = "0" * 64
    (tmp_path / "props" / "medicine_bottle_cup_retarget_manifest.json").write_text(json.dumps(bad_meta), encoding="utf-8")
    with pytest.raises(StoryPipeError) as exc_sha:
        load_grip_first_bundle(tmp_path, side="right", prop_asset="medicine_bottle_cup_retarget")
    assert exc_sha.value.code == "GRIP_BUNDLE_SHA_MISMATCH"


def test_g02cd_private_candidate_if_present() -> None:
    work = Path.home() / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work"
    if not (work / "summary.json").is_file():
        pytest.skip("private g02cd_work not present in this environment")
    summary = json.loads((work / "summary.json").read_text(encoding="utf-8"))
    for side in ("right", "left"):
        s = summary["sides"][side]
        assert s["distal_5_digits_pass"] is True
        assert s["table_ok"] is True
        if "finger_tri_intersections" in s:
            assert s["finger_tri_intersections"]["index_middle"] == 0
            assert s["finger_tri_intersections"]["total"] == 0
        assert float(s["all_hand_max_penetration_mm"]) <= 2.0
        assert s["hand_length_within_3pct"] is True
        assert abs(float(s["hand_length_delta_pct"])) <= 3.0
        b = load_grip_first_bundle(work, side=side, prop_asset="medicine_bottle_cup_retarget")
        r = load_grip_first_bundle(work, side=side, prop_asset="lab_reagent_cup_retarget")
        assert b["pose_sha256"] == r["pose_sha256"]
        for prop in ("bottle", "reagent"):
            c_path = work / "contact" / f"{side}_{prop}_contact.json"
            assert c_path.is_file()
            c_doc = json.loads(c_path.read_text(encoding="utf-8"))
            assert c_doc["ok"] is True
            assert c_doc.get("full_hand_ok") is True
            assert float(c_doc["full_hand_max_penetration_mm"]) <= 2.0
            assert c_doc["thumb_opposition_contact"] is True
            # VTK asks for the thumb plus at least three other fingers. The live count is those others.
            assert int(c_doc["independent_finger_contacts"]) >= 3


def test_g03_katulu_style_and_g04_motion_bundle_invariants(tmp_path: Path) -> None:
    from storypipe.procedural.handhold_grip import _mat_from_trs, _mat_mul
    from storypipe.procedural.three_export import export_grip_first_clip_json

    app_js = (REPO / "experimental/procedural-hand-three/src/app.js").read_text(encoding="utf-8")
    for token in ("makeKatuluBottleTexture", "attachKatuluForearm", "uOutlineWidth", "isForearm"):
        assert token in app_js

    for sub in ("poses", "grip", "props"):
        (tmp_path / sub).mkdir()
    rig = _make_minimal_webxr_rig(side="right")
    pose = _rig_to_pose(rig, side="right")
    write_pose(tmp_path / "poses" / "webxr-right-cup-retarget.pose.json", pose)
    (tmp_path / "grip" / "grip_measure_right_Cup.json").write_text(
        json.dumps({"chosen_d_mm": 55.0, "inscribed_diameter_mm": 55.0}), encoding="utf-8"
    )
    b_meta = build_watertight_medicine_bottle(
        tmp_path / "props" / "medicine_bottle_cup_retarget.glb",
        body_d_mm=55.0,
        body_y_range=(-0.056, 0.036),
    )
    (tmp_path / "props" / "medicine_bottle_cup_retarget_manifest.json").write_text(
        json.dumps(b_meta), encoding="utf-8"
    )

    job_out = tmp_path / "job_48f.json"
    doc = export_grip_first_clip_json(tmp_path, out_path=job_out, side="right", n_frames=48, fps=24)
    assert job_out.is_file()
    assert doc["materials"]["stroke"] == "#302c32"
    assert doc["materials"]["forearm"] is True
    assert len(doc["frames"]) == 48

    oih = doc["grip"]["objectInHandBone"]
    t_oih = _mat_from_trs(oih["position"], oih["quaternion"], oih.get("scale", [1, 1, 1]))
    seen_phases: list[str] = []
    for f in doc["frames"]:
        if f["phase"] not in seen_phases:
            seen_phases.append(f["phase"])
        m = f["hand_world"]
        det = (
            m[0] * (m[5] * m[10] - m[6] * m[9])
            - m[4] * (m[1] * m[10] - m[2] * m[9])
            + m[8] * (m[1] * m[6] - m[2] * m[5])
        )
        assert abs(det - 1.0) < 1e-6
        if f["linked"]:
            expected = _mat_mul(m, t_oih)
            slip_mm = math.sqrt(sum((f["prop_world"][i] - expected[i]) ** 2 for i in (12, 13, 14))) * 1000.0
            assert slip_mm < 1e-6
    assert seen_phases == ["approach", "close", "hold", "lift", "rotate", "place", "release"]
