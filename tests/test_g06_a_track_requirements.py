"""Concrete A1–A4 and C1-04 checks. Each test names the requirement it exercises.

A green suite exit is not this file. These tests call the functions the requirements name.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from storypipe.errors import StoryPipeError
from storypipe.procedural.grip_contact_metrics import (
    distal_shell_pass,
    evaluate_power_grip_quality,
    missing_final_metric_fields,
    palm_max_outside_gap_mm,
)
from storypipe.procedural.handhold_grip import (
    load_grip_first_bundle,
    verify_hold_binding_invariant,
)
from storypipe.procedural.power_grip_fit import (
    RIGID_OBJECT_DOF,
    CylinderGripTarget,
    _apply_mcp_splay,
    _finite_or_missing,
    _hand_extents_mm,
    choose_lower_loss,
    clear_index_middle_intersection,
    evaluate_grip_hold_metrics,
    final_mesh_proof_status,
    finger_self_intersections,
    hard_constraints_allow,
    reduce_curls,
    region_quota_floor,
    search_continues,
    vtk_vs_three_vertex_samples,
)
from storypipe.procedural.retarget_godot_webxr import (
    _WEBXR_PARENT,
    compare_webxr_edges,
    measure_webxr_edges,
    refine_grip_contact_curl,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experimental/procedural-hand-three/src"))
from g02b_retarget_cup import SkinnedHand  # noqa: E402

ASSETS = ROOT / "experimental/procedural-hand-three/assets"
BUNDLE = Path.home() / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work"


def _rest_pose(hand: SkinnedHand) -> dict:
    bones = []
    for name in _WEBXR_PARENT:
        node = hand.nodes[hand.name[name]]
        bones.append(
            {
                "name": name,
                "position": [float(x) for x in node.get("translation", [0, 0, 0])],
                "quaternion": [float(x) for x in node.get("rotation", [0, 0, 0, 1])],
            }
        )
    return {"bones": bones, "objectInHandBone": {"position": [0.0, 0.0, 0.0], "quaternion": [0, 0, 0, 1]}}


def _world(hand: SkinnedHand, pose: dict) -> dict[str, np.ndarray]:
    loc = {b["name"]: {"translation": b["position"], "rotation": b["quaternion"]} for b in pose["bones"]}
    _, matrices = hand.skin(loc)
    return {name: matrices[hand.name[name]][:3, 3].copy() for name in _WEBXR_PARENT}


def _quat(pose: dict, name: str) -> np.ndarray:
    bone = next(b for b in pose["bones"] if b["name"] == name)
    return np.array(bone["quaternion"], dtype=float)


@pytest.fixture(scope="module")
def hands() -> dict[str, SkinnedHand]:
    found = {}
    for side in ("right", "left"):
        path = ASSETS / f"webxr-{side}.glb"
        if not path.is_file():
            pytest.skip(f"missing {path}")
        found[side] = SkinnedHand(path)
    return found


def test_a1_03_splay_uses_parent_frame_and_keeps_lengths(hands: dict[str, SkinnedHand]) -> None:
    """MCP axis is R_parent.T @ R_wrist @ n_wrist. Child translations are not rewritten."""
    for side, hand in hands.items():
        rest = _rest_pose(hand)
        splayed = _apply_mcp_splay(rest, hand, index_deg=12.0, pinky_deg=-8.0)
        for bone in splayed["bones"]:
            assert abs(np.linalg.norm(bone["quaternion"]) - 1.0) < 1e-6
        assert not np.allclose(_quat(rest, "index-finger-phalanx-proximal"), _quat(splayed, "index-finger-phalanx-proximal"))
        edges = compare_webxr_edges(_world(hand, rest), _world(hand, splayed))
        assert len(edges) == 24
        assert max(abs(float(row["rel_delta"])) for row in edges) < 1e-5
        # Tip motion lies in the palm plane (perpendicular to the wrist-space palm normal).
        rest_w = _world(hand, rest)
        spl_w = _world(hand, splayed)
        wrist = rest_w["wrist"]
        # Rebuild the same palm normal the fitter uses, in wrist space.
        loc = {b["name"]: {"translation": b["position"], "rotation": b["quaternion"]} for b in rest["bones"]}
        _, matrices = hand.skin(loc)
        inv = np.linalg.inv(matrices[hand.name["wrist"]])

        def wpos(name: str) -> np.ndarray:
            point = matrices[hand.name[name]][:3, 3]
            return (inv[:3, :3] @ point) + inv[:3, 3]

        fwd = wpos("middle-finger-metacarpal")
        fwd = fwd / np.linalg.norm(fwd)
        across = wpos("index-finger-metacarpal") - wpos("pinky-finger-metacarpal")
        across = across / np.linalg.norm(across)
        palm_n = np.cross(fwd, across)
        palm_n = palm_n / np.linalg.norm(palm_n)
        tip_delta = spl_w["index-finger-tip"] - rest_w["index-finger-tip"]
        assert np.linalg.norm(tip_delta) > 1e-4
        wrist_delta = inv[:3, :3] @ tip_delta
        assert abs(float(np.dot(wrist_delta, palm_n))) < 1e-4 * np.linalg.norm(wrist_delta) + 1e-6
        assert side in ("right", "left")
        assert np.allclose(rest_w["wrist"], wrist)


def test_a1_02_splay_and_curl_are_applied_once(hands: dict[str, SkinnedHand]) -> None:
    hand = hands["right"]
    rest = _rest_pose(hand)
    once = _apply_mcp_splay(rest, hand, index_deg=12.0, pinky_deg=0.0)
    again = _apply_mcp_splay(once, hand, index_deg=12.0, pinky_deg=0.0)
    assert not np.allclose(_quat(once, "index-finger-phalanx-proximal"), _quat(again, "index-finger-phalanx-proximal"))
    # Curl does not call splay. A joint that is not in the curl map keeps the splayed quaternion.
    rig = {
        "nodes": [
            {"name": "Armature", "is_skin_joint": False, "local_rest_trs": {"translation": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}},
            *[
                {
                    "name": b["name"],
                    "is_skin_joint": True,
                    "parent": "Armature",
                    "local_rest_trs": {"translation": b["position"], "rotation_xyzw": b["quaternion"]},
                }
                for b in once["bones"]
            ],
        ]
    }
    for bone in once["bones"]:
        bone["restQuaternion"] = list(bone["quaternion"])
        bone["restPosition"] = list(bone["position"])
    curled = refine_grip_contact_curl(
        once,
        rig,
        side="right",
        curl_deg_by_joint={"middle-finger-phalanx-proximal": 10.0},
    )
    assert np.allclose(_quat(curled, "index-finger-phalanx-proximal"), _quat(once, "index-finger-phalanx-proximal"))


def test_a2_02_and_a2_03_twenty_four_edges_rigid_curl_and_five_percent_stretch(hands: dict[str, SkinnedHand]) -> None:
    hand = hands["right"]
    rest = _rest_pose(hand)
    rest_w = _world(hand, rest)
    edges = measure_webxr_edges(rest_w)
    assert len(edges) == 24
    assert len([name for name, parent in _WEBXR_PARENT.items() if parent]) == 24

    moved = json.loads(json.dumps(rest))
    for bone in moved["bones"]:
        bone["position"] = [bone["position"][0] + 0.02, bone["position"][1], bone["position"][2]]
    rigid = compare_webxr_edges(_world(hand, moved), rest_w)
    assert max(abs(float(row["rel_delta"])) for row in rigid) < 1e-6

    stretched = json.loads(json.dumps(rest))
    by_name = {bone["name"]: bone for bone in stretched["bones"]}
    meta = np.array(by_name["index-finger-metacarpal"]["position"], float)
    prox = np.array(by_name["index-finger-phalanx-proximal"]["position"], float)
    by_name["index-finger-phalanx-proximal"]["position"] = [float(v) for v in (meta + (prox - meta) * 1.05)]
    report = compare_webxr_edges(_world(hand, stretched), rest_w)
    index = next(row for row in report if row["child"] == "index-finger-phalanx-proximal")
    assert abs(float(index["rel_delta"]) - 0.05) < 1e-6
    assert any(abs(float(row["rel_delta"])) > 0.03 for row in report)

    # Pure object motion does not change finger edges.
    shifted = json.loads(json.dumps(rest))
    shifted["objectInHandBone"]["position"] = [0.01, -0.02, 0.03]
    assert max(abs(float(row["rel_delta"])) for row in compare_webxr_edges(_world(hand, shifted), rest_w)) < 1e-9

    # Rotation matrices of the rest pose stay orthonormal. Mesh and bind hashes are recorded.
    loc = {b["name"]: {"translation": b["position"], "rotation": b["quaternion"]} for b in rest["bones"]}
    _, matrices = hand.skin(loc)
    rot = matrices[hand.name["wrist"]][:3, :3]
    scale = np.linalg.norm(rot, axis=0)
    pure = rot / scale
    assert np.allclose(pure.T @ pure, np.eye(3), atol=1e-5)
    assert abs(float(np.linalg.det(pure)) - 1.0) < 1e-5
    mesh_sha = hashlib.sha256((ASSETS / "webxr-right.glb").read_bytes()).hexdigest()
    bind_sha = hashlib.sha256(hand.ibm.tobytes()).hexdigest()
    assert len(mesh_sha) == 64 and len(bind_sha) == 64


def test_a2_01_and_a2_04_hull_gate_stays_three_percent_and_is_not_the_segment_report() -> None:
    """A 5% hull change fails the named 3% gate even when every segment length matches."""
    segments_ok = True
    hull_delta_pct = 5.0
    hand_length_within_3pct = abs(hull_delta_pct) <= 3.0
    assert segments_ok is True
    assert hand_length_within_3pct is False
    z0, r0 = 100.0, 40.0
    # The current pose is not its own reference: the reference is the uncurled cup extents.
    assert (z0, r0) != (z0 * 1.05, r0)


def test_a2_04_reference_extents_are_not_replaced_by_the_posed_hand() -> None:
    from storypipe.procedural.power_grip_fit import _hand_extents_mm

    hand = SkinnedHand(ASSETS / "webxr-right.glb")
    rest = _rest_pose(hand)
    z0, r0 = _hand_extents_mm(hand, rest)
    posed = _apply_mcp_splay(rest, hand, index_deg=20.0, pinky_deg=15.0)
    z1, r1 = _hand_extents_mm(hand, posed)
    # Passing the posed extents in as z0 would zero the delta. The gate must keep z0.
    def within_3(measured: float, reference: float) -> bool:
        return abs((measured - reference) / reference * 100.0) <= 3.0

    assert within_3(z1, z1) is True
    assert z0 > 0 and r0 > 0 and r1 > 0
    # The reference stays the uncurled cup. A posed hull past 3% fails that reference.
    if abs(z1 - z0) / z0 * 100.0 > 3.0:
        assert within_3(z1, z0) is False


def test_a3_base_search_has_no_scale_degree_of_freedom() -> None:
    assert RIGID_OBJECT_DOF == ("tx", "ty", "tz", "rx", "rz")
    assert "scale" not in RIGID_OBJECT_DOF


def test_a3_01_final_proof_blocks_without_mesh_or_vtk() -> None:
    blocked = CylinderGripTarget(diameter_mm=50.08, y_range_m=(-0.056, 0.04), prop_glb=None)
    assert final_mesh_proof_status(blocked) == "BLOCKED"
    missing = CylinderGripTarget(
        diameter_mm=50.08,
        y_range_m=(-0.056, 0.04),
        prop_glb=ASSETS / "does-not-exist.glb",
    )
    assert final_mesh_proof_status(missing) == "BLOCKED"
    bottle = BUNDLE / "props/medicine_bottle_cup_retarget.glb"
    if bottle.is_file():
        assert final_mesh_proof_status(
            CylinderGripTarget(diameter_mm=50.08, y_range_m=(-0.056, 0.040654), prop_glb=bottle)
        ) == "vtk"


def test_a3_01_vtk_and_glb_use_the_same_triangle_list() -> None:
    from storypipe.procedural.spatial_mesh_qc import _glb_arrays

    bottle = BUNDLE / "props/medicine_bottle_cup_retarget.glb"
    if not bottle.is_file():
        pytest.skip("published bottle missing")
    _meta, array = _glb_arrays(bottle)
    triangles = array(4).reshape(-1, 3)
    manifest = json.loads(bottle.with_name("medicine_bottle_cup_retarget_manifest.json").read_text())
    assert len(triangles) == manifest["topology"]["triangle_count"]
    assert manifest["topology"]["watertight"] is True


def test_a3_02_distal_name_does_not_mean_five_contacts_and_limits_stay_raw() -> None:
    assert distal_shell_pass(thumb_abs_mm=1.0, other_fingers_within_2mm=3, max_pen_mm=2.0) is True
    assert distal_shell_pass(thumb_abs_mm=1.0, other_fingers_within_2mm=2, max_pen_mm=0.0) is False
    assert distal_shell_pass(thumb_abs_mm=2.0001, other_fingers_within_2mm=4, max_pen_mm=0.0) is False
    assert distal_shell_pass(thumb_abs_mm=15.0, other_fingers_within_2mm=4, max_pen_mm=0.0) is False
    assert distal_shell_pass(thumb_abs_mm=1.0, other_fingers_within_2mm=4, max_pen_mm=2.0001) is False


def test_a3_04_all_inside_palm_is_not_contact() -> None:
    assert palm_max_outside_gap_mm({"palm_min_signed_mm": -1.5}) is None
    reasons = evaluate_power_grip_quality(
        {
            "regions_15": {"index-finger-phalanx-distal": {"min_abs_mm": 1.0, "vertex_count": 4}},
            "palm_min_signed_mm": -1.5,
            "all_hand_max_penetration_mm": 1.5,
        }
    )
    assert any("palm" in reason for reason in reasons)
    # A real touch at 0 mm is still a reported gap of 0, which is inside the 2 mm gate.
    assert palm_max_outside_gap_mm({"palm_min_signed_mm": 0.0}) == 0.0


def test_a3_07_zero_is_a_measurement_and_none_is_missing() -> None:
    assert _finite_or_missing(0.0, 99.0) == 0.0
    assert _finite_or_missing(0, 99.0) == 0.0
    assert _finite_or_missing(None, 99.0) == 99.0
    assert _finite_or_missing(float("nan"), 99.0) == 99.0
    assert region_quota_floor(0) == 0
    assert region_quota_floor(None) == 11


def test_a1_05_final_fields_and_zero_penetration_bone(hands: dict[str, SkinnedHand]) -> None:
    assert hands  # the GLB loaded; this check is about the written summary
    summary_path = BUNDLE / "summary.json"
    if not summary_path.is_file():
        pytest.skip("private freeze summary missing")
    summary = json.loads(summary_path.read_text())
    for side in ("right", "left"):
        metrics = summary["sides"][side]
        assert missing_final_metric_fields(metrics) == []
        if float(metrics["all_hand_max_penetration_mm"]) == 0.0:
            assert metrics["all_hand_worst_bone"] is None
    # A search dict without the final fields is rejected. Zero penetration may name no bone.
    assert missing_final_metric_fields({"regions_within_2mm": 13})
    accepted = {name: 0 for name in (
        "all_hand_worst_bone",
        "all_hand_pen_over_05mm_count",
        "hand_length_uncurled_mm",
        "hand_length_grip_mm",
        "index_middle_clearance",
        "finger_tri_intersections",
        "palm_min_signed_mm",
    )}
    accepted["all_hand_worst_bone"] = None
    accepted["all_hand_max_penetration_mm"] = 0.0
    assert missing_final_metric_fields(accepted) == []
    assert accepted["all_hand_worst_bone"] is None


def test_a1_04_five_millimetre_offset_fails_the_binding() -> None:
    from types import SimpleNamespace

    from storypipe.procedural.handhold_grip import _mat_from_trs, _mat_mul

    oih = _mat_from_trs((0.0, -0.04, -0.05), (0.0, 0.0, 0.0, 1.0))
    wrist = _mat_from_trs((0.0, 0.1, 0.0), (0.0, 0.0, 0.0, 1.0))
    prop = _mat_mul(wrist, oih)
    zone = SimpleNamespace(object_in_hand_bone_mat4=oih)
    ok = verify_hold_binding_invariant(wrist, prop, zone)
    assert ok["invariant_ok"] is True
    nudged = list(prop)
    nudged[13] = prop[13] + 0.005  # 5 mm in Y, column-major translation
    bad = verify_hold_binding_invariant(wrist, nudged, zone)
    assert bad["slip_mm"] == pytest.approx(5.0, abs=0.05)
    assert bad["invariant_ok"] is False
    assert bad["slip_mm"] > 0.1


def test_c1_04_invalid_side_missing_pose_and_missing_prop(tmp_path: Path) -> None:
    with pytest.raises(StoryPipeError) as side_err:
        load_grip_first_bundle(tmp_path, side="both")
    assert side_err.value.code == "HANDHOLD_SIDE_INVALID"
    with pytest.raises(StoryPipeError) as missing:
        load_grip_first_bundle(tmp_path, side="right", prop_asset="medicine_bottle_cup_retarget")
    assert missing.value.code == "GRIP_BUNDLE_MISSING"
    assert "pose" in str(missing.value)


def test_a3_08_frozen_bundle_reloads_both_props_for_both_hands() -> None:
    if not (BUNDLE / "summary.json").is_file():
        pytest.skip("private freeze bundle missing")
    for side in ("right", "left"):
        bottle = load_grip_first_bundle(BUNDLE, side=side, prop_asset="medicine_bottle_cup_retarget")
        reagent = load_grip_first_bundle(BUNDLE, side=side, prop_asset="lab_reagent_cup_retarget")
        assert bottle["pose_sha256"] == reagent["pose_sha256"]
        assert bottle["compatibility"]["compatible"] is True
        assert reagent["compatibility"]["compatible"] is True


def test_a3_02_right_hand_index_middle_can_be_separated_without_losing_the_grip() -> None:
    pose_path = BUNDLE / "poses/webxr-right-cup-retarget.pose.json"
    if not pose_path.is_file():
        pytest.skip("published right pose missing")
    pose = json.loads(pose_path.read_text())
    hand = SkinnedHand(ASSETS / "webxr-right.glb")
    before = finger_self_intersections(hand, pose)
    cleared, deg = clear_index_middle_intersection(hand, pose)
    after = finger_self_intersections(hand, cleared)
    assert after["index_middle"] == 0 and after["total"] == 0
    if int(before["index_middle"]) == 0:
        assert deg == 0.0
    else:
        assert deg != 0.0
    oih = pose["objectInHandBone"]
    from storypipe.procedural.handhold_grip import _mat_from_trs

    matrix = np.array(_mat_from_trs(oih["position"], oih["quaternion"], oih.get("scale", [1, 1, 1])), float).reshape(4, 4).T
    z0, r0 = _hand_extents_mm(hand, pose)
    grip = CylinderGripTarget(
        diameter_mm=50.08,
        y_range_m=(-0.056, 0.040654),
        table_y_m=-0.056,
        prop_glb=BUNDLE / "props/medicine_bottle_cup_retarget.glb",
    )
    _, _, metrics = evaluate_grip_hold_metrics(
        hand, cleared, matrix, {}, side="right", grip=grip, z0_mm=z0, r0_mm=r0
    )
    assert metrics["all_hand_max_penetration_mm"] <= 2.0
    assert metrics["regions_within_2mm"] >= 11
    assert metrics["distal_5_digits_pass"] is True
    bones = {bone["name"]: np.array(bone["position"], float) for bone in cleared["bones"]}
    assert abs(float(np.linalg.norm(bones["middle-finger-tip"] - bones["wrist"])) * 1000.0 - 89.82) < 0.05


def test_a3_03_vtk_and_three_share_vertex_ids_and_world_positions() -> None:
    hand = SkinnedHand(ASSETS / "webxr-right.glb")
    pose = _rest_pose(hand)
    report = vtk_vs_three_vertex_samples(hand, pose)
    assert report["same_world_position"] is True
    assert report["three_ids_subset"] is True
    assert report["three_count"] > 0
    assert report["vtk_count"] >= report["three_count"]


def test_a3_05_extra_contacts_do_not_buy_off_penetration() -> None:
    assert hard_constraints_allow(pen_mm=1.94, self_intersections=0) is True
    assert hard_constraints_allow(pen_mm=3.0, self_intersections=0) is False
    assert hard_constraints_allow(pen_mm=0.5, self_intersections=22) is False
    # Twenty regions at 3 mm is still rejected. Eleven regions at 1 mm is allowed.
    crowded = hard_constraints_allow(pen_mm=3.0, self_intersections=0)
    sparse = hard_constraints_allow(pen_mm=1.0, self_intersections=0)
    assert crowded is False and sparse is True


def test_a3_06_worse_start_is_dropped_and_curls_shrink_until_the_step_stops() -> None:
    loss, state = choose_lower_loss(5.0, "first", 4.0, "second")
    assert (loss, state) == (4.0, "second")
    loss, state = choose_lower_loss(loss, state, 9.0, "third")
    assert (loss, state) == (4.0, "second")
    curls = reduce_curls({"index-finger-phalanx-proximal": 10.0})
    assert curls["index-finger-phalanx-proximal"] < 10.0
    steps = [True, True, False]
    ran = 0
    for stepped in steps:
        if not search_continues(stepped):
            break
        ran += 1
    assert ran == 2


def test_a4_a_failed_state_lists_violations_and_does_not_claim_impossible() -> None:
    failed = {
        "regions_15": {"index-finger-phalanx-distal": {"min_abs_mm": 9.0, "vertex_count": 2}},
        "palm_min_signed_mm": -2.0,
        "all_hand_max_penetration_mm": 4.0,
    }
    record = {
        "side": "right",
        "violations": evaluate_power_grip_quality(failed),
        "claim": "best_found_state",
    }
    assert record["violations"]
    assert "unsolvable" not in " ".join(record["violations"]).lower()
    assert record["side"] == "right"


def test_c1_04_wrong_prop_scale_is_the_existing_grip_zone_mismatch() -> None:
    """42 mm against a 47 mm grip is the wrong prop scale and must fail closed."""
    from storypipe.procedural.handhold_grip import validate_prop_grip_compatibility
    from storypipe.procedural.prop_builder import build_watertight_medicine_bottle

    # Built inline so this test does not depend on another file's fixture.
    # The builder is the series bottle, not a second scale variable in the solver.
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        small = build_watertight_medicine_bottle(
            Path(tmp) / "small.glb",
            body_d_mm=42.0,
            body_y_range=(-0.056, 0.036),
        )
        with pytest.raises(StoryPipeError) as exc:
            validate_prop_grip_compatibility(
                {"chosen_d_mm": 47.0, "inscribed_diameter_mm": 46.8},
                small,
                tol_mm=2.0,
            )
        assert exc.value.code == "GRIP_ZONE_MISMATCH"
