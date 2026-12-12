"""0.8.1 SPX closures: analytic 2-bone IK, jaw_deg, bend drawings, seat_surface, grip lock residual, rig2 import."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from conftest import SVG, w
from test_v03 import add_puppet


def test_solve_two_bone_reachable_and_unreachable():
    from storypipe.ik import solve_two_bone
    p0 = [0.0, 0.0]
    L1, L2 = 50.0, 40.0
    # straight down reachable
    sol = solve_two_bone(p0, L1, L2, [0.0, 90.0], pole=1)
    assert sol["reachable"] and sol["residual"] <= 0.01
    assert abs(math.hypot(sol["end"][0] - 0.0, sol["end"][1] - 90.0)) <= 0.01
    # too far → clamp
    far = solve_two_bone(p0, L1, L2, [0.0, 200.0], pole=1)
    assert not far["reachable"] and far["clamped"]
    assert far["residual"] >= 0  # end on the circle of radius L1+L2
    assert abs(math.hypot(far["end"][0], far["end"][1]) - (L1 + L2)) < 1e-6
    # joint limits clamp
    lim = solve_two_bone(p0, L1, L2, [80.0, 40.0], pole=1, limit2=[0, 10])
    assert lim["clamped"] and lim["rot2"] <= 10 + 1e-9


def test_jaw_deg_alias_and_ik_pose_expansion(project):
    from storypipe.rigmotion import joint_values, pose_spec, validate_rig
    add_puppet(project)
    m = json.loads((project / "library/manifest.json").read_text())
    r = m["rigs"]["puppet"]
    r["skeleton"]["joints"] = {
        "jaw": {"part": "head", "parent": "head", "pivot": {"front": [150, 140]}},
        "upper_arm_r": {"part": "right_arm", "parent": "upper", "pivot": {"front": [100, 200]}},
        "fore_arm_r": {"part": "right_arm", "parent": "upper_arm_r", "pivot": {"front": [100, 250]}},
    }
    r["skeleton"]["ik_chains"] = {
        "arm_r": {"type": "joints", "joints": ["upper_arm_r", "fore_arm_r"], "lengths": [50, 40],
                  "root_pivot": {"front": [100, 200]}, "pole_default": 1,
                  "limits": {"parent": [-160, 160], "child": [0, 145]}},
    }
    r["poses"]["reach"] = {"ik": {"arm_r": {"target": [100, 290], "blend": 1.0}}, "joints": {"jaw": {"jaw_deg": 12}}}
    (project / "library/manifest.json").write_text(json.dumps(m))
    assert joint_values({"jaw_deg": 12})["rot"] == 12.0
    errs = validate_rig(r)
    assert not errs, errs
    spec = pose_spec(r, "reach", "front")
    assert abs(joint_values(spec["joints"]["jaw"])["rot"] - 12) < 1e-9
    assert "upper_arm_r" in spec["joints"] and "fore_arm_r" in spec["joints"]
    reps = spec.get("ik_report") or []
    assert reps and reps[0]["chain"] == "arm_r" and reps[0]["residual"] <= 0.01


def test_bend_drawings_select_by_joint_angle():
    from storypipe.rigmotion import select_bend_parts
    rig = {"skeleton": {"joints": {
        "shin_r": {"part": "shin_r", "parent": "thigh_r", "pivot": [0, 0],
                   "drawings": [{"min_deg": 0, "max_deg": 40, "variant": "a"},
                                {"min_deg": 40, "max_deg": 180, "variant": "b"}]}
    }}}
    assert select_bend_parts(rig, "front", {"shin_r": 20}) == {"shin_r": "a"}
    assert select_bend_parts(rig, "front", {"shin_r": 90}) == {"shin_r": "b"}


def test_seat_surface_contact_resolves(project, no_ml):
    from storypipe.director import make_plan
    from storypipe.library import Library
    from storypipe.project import Project
    add_puppet(project)
    m = json.loads((project / "library/manifest.json").read_text())
    m["props"]["cup"]["views"]["front"]["seat_surface"] = {"y": 120.0, "x": [20, 100]}
    (project / "library/manifest.json").write_text(json.dumps(m))
    lib = Library(project / "library")
    lib.write_index()
    ep = json.loads((project / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.7"
    ep["cast"]["HOST"].update(rig="puppet", species="human")
    ep["cast"]["HOST"].pop("character", None)
    b = ep["blocks"][0]
    b["props"] = [{"id": "cup"}]
    b["lines"][0].pop("pose", None)
    b["actors"][0]["id"] = "h"
    b["shots"][0]["events"] = [
        {"at": {"line_id": "L1", "edge": "start"}, "channel": "contact", "target": "h",
         "value": "hip@prop:cup:seat", "duration_frames": 4, "kind": "seat", "tolerance_px": 2},
    ]
    plan = make_plan(ep, Project.load(project), lib)
    ev = next(e for s in plan["shots"] for e in s["events"] if e["channel"] == "contact")
    assert ev["contact_target"] == "prop:cup:seat"
    assert ev["target_xy"] == pytest.approx([60.0, 120.0])


def test_grip_class_mismatch_fails(project):
    from storypipe.director import _check_grip
    from storypipe.errors import StoryPipeError
    from storypipe.library import Library
    add_puppet(project)
    m = json.loads((project / "library/manifest.json").read_text())
    m["props"]["cup"]["views"]["front"]["grips"] = {
        "bad": {"at": [60, 80], "class": "M", "diameter_px": 50.0},
    }
    (project / "library/manifest.json").write_text(json.dumps(m))
    lib = Library(project / "library")
    # resolve asset id the way director does: character path via library.get
    # Build a fake props row pointing at the cup asset
    aid = "prop/cup/front"
    # library.get needs the asset registered — use props path from index
    lib.write_index()
    row = {"prop_id": "cup", "requested": "cup", "asset_id": aid}
    # Patch library.get for this asset
    meta = {"grips": m["props"]["cup"]["views"]["front"]["grips"]}
    class L:
        def get(self, aid_):
            return meta
    with pytest.raises(StoryPipeError, match="PROP_GRIP_CLASS"):
        _check_grip(L(), [row], "cup", "bad", "T")


def test_rig2_import_composes_named_groups(tmp_path):
    from storypipe.rig2import import import_rig2_library
    src = tmp_path / "rigpack"
    (src / "front").mkdir(parents=True)
    w(src / "front/chest.svg", SVG.format(vb="0 0 300 460", body='<rect x="100" y="180" width="100" height="80" fill="#ccc"/>'))
    w(src / "front/head.svg", SVG.format(vb="0 0 300 460", body='<circle cx="150" cy="120" r="40" fill="#dbb"/>'))
    rig = {
        "schema": "katulu.rig2.rig.v0", "version": "test", "canvas": [300, 460], "ground_y": 434,
        "views": ["front"], "files": ["front/chest.svg", "front/head.svg"],
        "joints": {
            "chest": {"parent": "root", "id": "J06"},
            "head": {"parent": "chest", "id": "J01"},
        },
        "pivots_R": {"front": {"J01_head": [150, 150], "J07_root": [150, 280]}},
        "segment_lengths_true": {"upper_arm": 47.5, "fore_arm": 44.4, "thigh": 78, "shin": 70},
        "jaw_profile": {"hinge": [156, 118]},
    }
    (src / "rig2.json").write_text(json.dumps(rig))
    out = tmp_path / "library"
    report = import_rig2_library(src / "rig2.json", rig_id="demo_rig2", out_library=out)
    assert report["joint_count"] >= 2
    base = (out / "rigs/demo_rig2/front/base.svg").read_text()
    assert 'id="chest"' in base and 'id="head"' in base
    man = json.loads((out / "manifest.json").read_text())
    assert "jaw" in man["rigs"]["demo_rig2"]["skeleton"]["joints"]


def test_grip_lock_residual_across_hold_frames():
    from storypipe.animqa import grip_checks
    # two held frames: frame 0 locked, frame 1 drifted
    fm = {
        "0": {"prop_states": {"cup": {"mode": "held", "actor": "h", "anchor": "right_hand", "grip": "wrap",
                                      "grip_rules": {"hand_shapes": ["fist"], "sides": ["right_hand"], "lock_tolerance_px": 1.0}}},
              "landmarks": {"h:right_hand": [10.0, 20.0], "prop:cup": [10.0, 20.0]},
              "hand_shapes": {"h:right_hand": "fist"}},
        "1": {"prop_states": {"cup": {"mode": "held", "actor": "h", "anchor": "right_hand", "grip": "wrap",
                                      "grip_rules": {"hand_shapes": ["fist"], "sides": ["right_hand"], "lock_tolerance_px": 1.0}}},
              "landmarks": {"h:right_hand": [10.0, 20.0], "prop:cup": [15.0, 20.0]},
              "hand_shapes": {"h:right_hand": "fist"}},
    }
    g = grip_checks(fm)
    item = g["items"][0]
    assert item["max_lock_px"] == pytest.approx(5.0)
    assert item["status"] == "fail"
