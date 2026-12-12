"""Deterministic grasp / motion tests for the gated procedural-hand PoC."""
from __future__ import annotations

import json
import math

import pytest

from storypipe.errors import StoryPipeError
from storypipe.procedural.grasp import best_grasp, grasp_to_dict, search_grasps
from storypipe.procedural.hand import build_bones, clamp_pose, couple_fingers, fk, open_pose
from storypipe.procedural.motion import assert_no_slip, sample_clip
from storypipe.procedural.object import KATULU_MEDICINE_BOTTLE
from storypipe.procedural.poc import require_experimental
from storypipe.procedural.svg_render import render_frame


def test_experimental_gate_fail_closed():
    with pytest.raises(StoryPipeError) as ei:
        require_experimental(False)
    assert ei.value.code == "EXPERIMENTAL_REQUIRED"


def test_joint_limits_clamp():
    bones = build_bones()
    pose = open_pose()
    pose["index_1"]["flex"] = 9.0  # beyond limit
    out = clamp_pose(pose, bones)
    assert out["index_1"]["flex"] <= bones["index_1"].limit.flex_max


def test_fk_finger_order_present():
    bones = build_bones()
    joints = fk(bones, open_pose())
    names = {j.name for j in joints}
    for f in ("thumb", "index", "middle", "ring", "pinky"):
        assert f"{f}_2" in names


def test_grasp_search_deterministic():
    a = search_grasps(yaw_samples=8)
    b = search_grasps(yaw_samples=8)
    assert [round(c.score, 6) for c in a] == [round(c.score, 6) for c in b]
    assert [round(c.approach_yaw, 6) for c in a] == [round(c.approach_yaw, 6) for c in b]


def test_best_grasp_holds_or_raises():
    """Medicine bottle at Katulu scale should find at least one holding wrap."""
    g = best_grasp(yaw_samples=16)
    assert g.holds
    assert g.penetration <= 0.012
    assert g.contacts >= 3
    assert g.thumb_ok
    assert g.palm_contact
    assert "thumb" in g.contacting_fingers
    assert len(g.contacting_fingers) >= 3
    d = grasp_to_dict(g)
    assert d["holds"] is True
    assert d["thumb_ok"] is True
    assert d["palm_contact"] is True
    # JSON-serializable
    json.dumps(d)


def test_anatomically_wrong_grasp_does_not_hold():
    """Thumb opposition + palm contact are gates, not score bonuses (P2)."""
    from storypipe.procedural.grasp import _evaluate
    from storypipe.procedural.hand import HandProportions, build_bones, clamp_pose
    from storypipe.procedural.object import KATULU_MEDICINE_BOTTLE

    g = best_grasp(yaw_samples=16)
    props = HandProportions.katulu_rig2()
    bones = build_bones(props)
    bad = {k: dict(v) for k, v in g.pose.items()}
    bad["thumb_0"] = {"flex": 0.05, "abd": 0.0}
    bad["thumb_1"] = {"flex": 0.0, "abd": 0.0}
    bad["thumb_2"] = {"flex": 0.0, "abd": 0.0}
    bad = clamp_pose(bad, bones)
    ev = _evaluate(
        KATULU_MEDICINE_BOTTLE, bad, bones, props,
        g.wrist_xyz, g.wrist_yaw, g.wrist_pitch, g.wrist_roll,
    )
    assert ev["holds"] is False
    assert ev["reason"] == "thumb_not_opposed"
    assert ev["thumb_ok"] is False


def test_motion_no_slip_and_phases():
    g = best_grasp(yaw_samples=16)
    frames = sample_clip(g, n_frames=36)
    phases = {f.phase for f in frames}
    for need in ("approach", "close", "hold", "lift", "rotate", "place", "release"):
        assert need in phases
    issues = assert_no_slip(frames, g, KATULU_MEDICINE_BOTTLE, tol=0.005)
    assert issues == [], issues


def test_coupling_is_deterministic():
    p = open_pose()
    p["index_1"]["flex"] = 0.8
    p["middle_1"]["flex"] = 0.2
    a = couple_fingers(p)
    b = couple_fingers(p)
    assert a == b
    assert a["middle_1"]["flex"] > 0.2  # dragged toward index


def test_svg_render_views_fail_closed():
    g = best_grasp(yaw_samples=16)
    st = sample_clip(g, n_frames=8)[4]
    for view in ("front", "side", "q34"):
        svg = render_frame(st, view=view)
        assert 'stroke="#302c32"' in svg
        assert 'id="forearm"' in svg
        assert 'id="bottle"' in svg
    with pytest.raises(ValueError):
        render_frame(st, view="isometric_unsupported")


def test_cli_parser_has_gate(tmp_path):
    from storypipe.cli import build_parser
    ap = build_parser()
    # without --experimental, fn still runs but require_experimental fails inside
    args = ap.parse_args(["procedural-hand", "--out", str(tmp_path)])
    assert args.experimental is False
    args2 = ap.parse_args(["procedural-hand", "--experimental", "--out", str(tmp_path), "--frames", "4", "--no-mp4"])
    assert args2.experimental is True


def test_shared_scene_projection_deterministic():
    from storypipe.procedural.scene import (
        DEFAULT_CAMERA,
        project_world_to_svg,
        scene_manifest,
        world_from_svg_px,
    )
    a = project_world_to_svg((0.01, 0.02, 0.03), view="front")
    b = project_world_to_svg((0.01, 0.02, 0.03), view="front")
    assert a == b
    # SVG grip (60,80) → world origin at default origin_svg
    assert world_from_svg_px(60, 80) == (0.0, 0.0, 0.0)
    man = scene_manifest(camera=DEFAULT_CAMERA)
    assert man["schema"].startswith("storypipe.scene.shared/")
    assert "single_world_metres_right_handed" in man["commits"]
    assert "no_private_hand_crs" in man["non_goals_now"]
    with pytest.raises(ValueError):
        project_world_to_svg((0, 0, 0), view="bogus")


def test_katulu_proportions_match_series_ratio():
    from storypipe.procedural.hand import HandProportions
    from storypipe.procedural.object import KATULU_MEDICINE_BOTTLE

    p = HandProportions.katulu_rig2()
    d = 2.0 * KATULU_MEDICINE_BOTTLE.radius
    ratio = p.wrist_to_middle_tip() / d
    # series: hand_length_px 41.25 / diameter_px 23 ≈ 1.7935
    assert abs(ratio - (41.25 / 23.0)) < 1e-6
    assert p.source.get("kind") == "katulu_rig2_series"
    assert KATULU_MEDICINE_BOTTLE.svg_inner
    assert KATULU_MEDICINE_BOTTLE.source.get("diameter_px") == 23.0
