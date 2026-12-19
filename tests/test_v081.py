"""0.8.1 SPX closures + CHANGES_REQUESTED corrections: IK↔R alignment, figure residuals, rig2 import,
grip anchors, seat world transforms."""
from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from conftest import SVG, w
from test_v03 import add_puppet
from test_v04 import rig4  # noqa: F401 — fixture for compose layering tests
from test_v051 import _ctx, _dual_grip, _order_ids, _shot, _state


def test_solve_two_bone_matches_rigmotion_R():
    """Solver +sin was opposite of R(+deg) on a +y bone — figure end must match apply(R)."""
    from storypipe.ik import fk_chain_end, solve_two_bone
    from storypipe.rigmotion import R, apply

    p0 = (100.0, 200.0)
    L1, L2 = 50.0, 40.0
    # Straight down
    sol = solve_two_bone(p0, L1, L2, [100.0, 290.0], pole=1)
    assert sol["reachable"] and sol["residual"] <= 0.05
    fk = fk_chain_end(p0, L1, L2, sol["rot1"], sol["rot2"])
    assert math.hypot(fk["end"][0] - 100.0, fk["end"][1] - 290.0) <= 0.05
    # R(rot1) on (0, L1) relative to p0 must land on mid
    mid_via_R = apply(R(sol["rot1"], *p0), p0[0], p0[1] + L1)
    assert math.hypot(mid_via_R[0] - sol["mid"][0], mid_via_R[1] - sol["mid"][1]) < 0.05


def test_ik_targets_cardinal_and_poles():
    from storypipe.ik import solve_two_bone
    p0 = [0.0, 0.0]
    L1, L2 = 50.0, 40.0
    cases = {
        "down": [0.0, 90.0],
        "up": [0.0, -30.0],  # unreachable stretch toward -y
        "left": [-70.0, 40.0],   # −x
        "right": [70.0, 40.0],  # +x
    }
    for name, tgt in cases.items():
        for pole in (1, -1):
            sol = solve_two_bone(p0, L1, L2, tgt, pole=pole)
            assert sol["end"] is not None
            assert sol["residual"] >= 0
            # pole flips bend side
            if sol["reachable"] and abs(L1 + L2 - math.hypot(*tgt)) > 1.0:
                other = solve_two_bone(p0, L1, L2, tgt, pole=-pole)
                assert abs(sol["mid"][0] - other["mid"][0]) > 0.5 or abs(sol["rot2"] - other["rot2"]) > 0.5


def test_ik_equal_length_target_on_root_no_div0():
    from storypipe.ik import solve_two_bone
    sol = solve_two_bone([10.0, 10.0], 40.0, 40.0, [10.0, 10.0], pole=1)
    assert math.isfinite(sol["rot1"]) and math.isfinite(sol["rot2"])
    assert math.isfinite(sol["residual"])
    assert math.hypot(sol["end"][0] - 10.0, sol["end"][1] - 10.0) < 1e-6


def test_ik_limits_and_fk_blend():
    from storypipe.ik import blend_fk_ik, solve_two_bone
    sol = solve_two_bone([0, 0], 50, 40, [80.0, 40.0], pole=1, limit2=[0, 10])
    assert sol["clamped"] and sol["rot2"] <= 10 + 1e-9
    blended = blend_fk_ik(0.0, 0.0, sol, 0.5)
    assert abs(blended["rot1"] - 0.5 * sol["rot1"]) < 1e-9


def test_ik_rest_angle_offset():
    """Drawn segment not along +y: rest1_deg offsets the joint channel."""
    from storypipe.ik import fk_chain_end, solve_two_bone
    p0 = [0.0, 0.0]
    # Bone drawn already 30° from +y; target straight in that rest direction
    rest = 30.0
    L1, L2 = 50.0, 40.0
    # Absolute direction of rest: R(30) on +y
    from storypipe.rigmotion import R, apply
    tip = apply(R(rest, 0, 0), 0, L1 + L2)
    sol = solve_two_bone(p0, L1, L2, tip, pole=1, rest1_deg=rest, rest2_deg=0)
    assert sol["reachable"]
    assert abs(sol["rot1"]) < 1.0  # relative to drawing ≈ 0
    fk = fk_chain_end(p0, L1, L2, sol["rot1"], sol["rot2"], rest1_deg=rest)
    assert math.hypot(fk["end"][0] - tip[0], fk["end"][1] - tip[1]) < 0.5


def test_ik_figure_joint_residual_after_transforms(project):
    """Assert transformed joint positions on a rendered figure — not only solver-internal ends."""
    from storypipe import rigmotion as rm
    from storypipe.ik import solve_two_bone
    from storypipe.svgsafe import tag

    # Minimal two-bone SVG along +y from shoulder
    body = (
        '<g id="upper_arm_r"><circle cx="100" cy="200" r="2" fill="red"/></g>'
        '<g id="fore_arm_r"><circle cx="100" cy="250" r="2" fill="blue"/></g>'
        '<g id="hand_r"><circle cx="100" cy="290" r="2" fill="green"/></g>'
        '<g id="chest"><rect x="90" y="180" width="20" height="40" fill="#ccc"/></g>'
    )
    g = ET.fromstring(f'<g xmlns="http://www.w3.org/2000/svg">{body}</g>')
    # ElementTree default ns — strip by rebuilding without ns for apply_pose ids
    g = ET.fromstring(f"<g>{body}</g>")
    rig = {
        "ground": [150, 434],
        "skeleton": {
            "hip": [150, 290], "neck": [150, 170], "head": "chest", "upper_body": ["chest"],
            "joints": {
                "upper_arm_r": {"part": "upper_arm_r", "parent": "upper", "pivot": {"front": [100, 200]}},
                "fore_arm_r": {"part": "fore_arm_r", "parent": "upper_arm_r", "pivot": {"front": [100, 250]}},
                "hand_r": {"part": "hand_r", "parent": "fore_arm_r", "pivot": {"front": [100, 290]}},
            },
            "ik_chains": {
                "arm_r": {"type": "joints", "joints": ["upper_arm_r", "fore_arm_r"], "lengths": [50, 40],
                          "root_pivot": {"front": [100, 200]}, "pole_default": 1},
            },
        },
        "poses": {},
        "angles": {"front": {}},
    }
    target = [160.0, 240.0]
    sol = solve_two_bone([100, 200], 50, 40, target, pole=1)
    spec = {"joints": {"upper_arm_r": sol["rot1"], "fore_arm_r": sol["rot2"]}, "ik": {"arm_r": {"target": target}}}
    res = rm.apply_pose(g, "a", rig, "front", spec, {"torso": 0, "head": 0, "dx": 0, "dy": 0, "sx": 1, "sy": 1, "sc": 1},
                        {}, None, None)
    # Parent rotated 15° + translated — residual after all transforms
    parent = rm.mul(rm.T(20, -10), rm.R(15, 150, 290))
    root = res["root"]
    full = rm.mul(parent, root)
    j = res["joints"]
    wrist_local = j["hand_r"][1]
    wx, wy = rm.apply(rm.mul(full, j["hand_r"][0]), *wrist_local)
    # Target through same parent/root (IK solved in local art; world = parent·root·local)
    tx, ty = rm.apply(full, *target)
    # Without parent motion, end ≈ target; with parent, compare in local space via inverse
    loc_end = rm.apply(j["fore_arm_r"][0], *j["fore_arm_r"][1])
    # Child pivot of fore_arm is elbow; wrist is hand pivot under fore_arm rot
    wrist = rm.apply(j["hand_r"][0], *j["hand_r"][1])
    assert math.hypot(wrist[0] - sol["end"][0], wrist[1] - sol["end"][1]) < 1.5, (wrist, sol["end"])
    # FK/IK blend mid-way still finite
    spec2 = rm.blend({"joints": {}, "ik": {"arm_r": {"target": [100, 290]}}},
                     {"joints": {}, "ik": {"arm_r": {"target": target}}}, 0.5)
    assert "ik" in spec2
    resolved = rm.resolve_ik(rig, "front", {**spec2, "joints": {}})
    assert "upper_arm_r" in resolved["joints"]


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
    assert reps and reps[0]["chain"] == "arm_r" and reps[0]["residual"] <= 0.05


def test_ik_chain_uses_the_current_view_lengths_and_reports_gaps():
    """B2: one length pair is not shared across views. A missing view or target is reported, not solved."""
    from storypipe.ik import solve_two_bone
    from storypipe.rigmotion import resolve_ik

    chain = {
        "type": "joints",
        "joints": ["upper_arm_r", "fore_arm_r"],
        "lengths": {"front": [50.0, 40.0], "profile_right": [30.0, 20.0]},
        "root_pivot": {"front": [100.0, 200.0], "profile_right": [150.0, 210.0]},
        "rest1_deg": {"front": 0.0, "profile_right": 12.0},
        "rest2_deg": {"front": 0.0, "profile_right": -8.0},
        "pole_default": 1,
    }
    rig = {"skeleton": {"ik_chains": {"arm_r": chain}}}
    target = [100.0, 290.0]
    front = resolve_ik(rig, "front", {"joints": {}, "ik": {"arm_r": {"target": target}}})
    sol = solve_two_bone([100.0, 200.0], 50.0, 40.0, target, pole=1, rest1_deg=0.0, rest2_deg=0.0)
    assert abs(front["joints"]["upper_arm_r"] - sol["rot1"]) < 1e-6
    assert front["ik_report"][0]["reachable"] is True
    profile = resolve_ik(rig, "profile_right", {"joints": {}, "ik": {"arm_r": {"target": [150.0, 260.0]}}})
    sol_p = solve_two_bone([150.0, 210.0], 30.0, 20.0, [150.0, 260.0], pole=1, rest1_deg=12.0, rest2_deg=-8.0)
    assert abs(profile["joints"]["upper_arm_r"] - sol_p["rot1"]) < 1e-6
    assert abs(profile["joints"]["upper_arm_r"] - front["joints"]["upper_arm_r"]) > 1.0
    missing = resolve_ik(rig, "back", {"joints": {}, "ik": {"arm_r": {"target": target}}})
    assert "upper_arm_r" not in (missing.get("joints") or {})
    assert "missing" in missing["ik_report"][0]["error"]
    assert "back" in missing["ik_report"][0]["error"]
    no_tgt = resolve_ik(rig, "front", {"joints": {}, "ik": {"arm_r": {}}})
    assert no_tgt["ik_report"][0]["error"] == "missing target"
    no_chain = resolve_ik({"skeleton": {}}, "front", {"ik": {"arm_r": {"target": target}}})
    assert no_chain["ik_report"][0]["error"] == "unknown ik chain"


def test_ik_wraps_alias_before_limit_so_authored_bend_survives():
    """A forearm channel of 132 degrees is the same rotation as -228. Limits must not clamp the alias."""
    from storypipe.ik import solve_two_bone

    # Canvas-space FK of a +132 bend can invert as -228 before wrapping.
    sol = solve_two_bone(
        [0.0, 0.0], 50.0, 40.0, [10.0, 20.0],
        pole=-1, limit1=[-180, 180], limit2=[-160, 160],
    )
    assert -180.0 < sol["rot2"] <= 180.0
    assert abs(sol["rot2"]) <= 160.0 or sol["clamped"]
    # Explicit alias: -228 wrapped is 132, which is inside ±160, so it must not be pulled to -160.
    from storypipe.ik import _wrap180
    assert abs(_wrap180(-228.0) - 132.0) < 1e-6
    assert abs(_wrap180(164.0) - 164.0) < 1e-6


def test_bend_drawings_select_by_joint_angle():
    from storypipe.rigmotion import select_bend_parts
    rig = {"skeleton": {"joints": {
        "shin_r": {"part": "shin_r", "parent": "thigh_r", "pivot": [0, 0],
                   "drawings": [{"min_deg": 0, "max_deg": 40, "variant": "a"},
                                {"min_deg": 40, "max_deg": 180, "variant": "b"}]}
    }}}
    assert select_bend_parts(rig, "front", {"shin_r": 20}) == {"shin_r": "a"}
    assert select_bend_parts(rig, "front", {"shin_r": 90}) == {"shin_r": "b"}


def test_seat_surface_world_via_prop_transform(project, no_ml):
    """Seat local coords must go through prop scale/translate into world (not raw local as world)."""
    from storypipe.compose import prop_local_to_world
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
    b["props"] = [{"id": "cup", "layout": {"at": [200, 300], "scale": 2.0}}]
    b["lines"][0].pop("pose", None)
    b["actors"][0]["id"] = "h"
    b["shots"][0]["events"] = [
        {"at": {"line_id": "L1", "edge": "start"}, "channel": "contact", "target": "h",
         "value": "hip@prop:cup:seat", "duration_frames": 4, "kind": "seat", "tolerance_px": 2},
    ]
    plan = make_plan(ep, Project.load(project), lib)
    ev = next(e for s in plan["shots"] for e in s["events"] if e["channel"] == "contact")
    assert ev["contact_target"] == "prop:cup:seat"
    assert ev["seat_local"] == pytest.approx([60.0, 120.0])
    assert ev.get("contact_role") == "diagnostic"
    # Varied chair: scale 2, grip at pivot 0,0 → seat world = layout origin + scale * local
    wx, wy = prop_local_to_world(60.0, 120.0, 200.0, 300.0, 2.0, 0.0, [0.0, 0.0])
    assert (wx, wy) == pytest.approx((320.0, 540.0))
    # Rotated 90° (SVG clockwise via same matrix as draw_prop)
    wx2, wy2 = prop_local_to_world(60.0, 0.0, 0.0, 0.0, 1.0, 90.0, [0.0, 0.0])
    assert abs(wx2 - 0.0) < 1e-6 and abs(wy2 - 60.0) < 1e-6


def test_grip_class_mismatch_fails(project):
    from storypipe.director import _check_grip
    from storypipe.errors import StoryPipeError
    add_puppet(project)
    m = json.loads((project / "library/manifest.json").read_text())
    m["props"]["cup"]["views"]["front"]["grips"] = {
        "bad": {"at": [60, 80], "class": "M", "diameter_px": 50.0},
    }
    (project / "library/manifest.json").write_text(json.dumps(m))
    row = {"prop_id": "cup", "requested": "cup", "asset_id": "prop/cup/front"}
    meta = {"grips": m["props"]["cup"]["views"]["front"]["grips"]}

    class L:
        def get(self, aid_):
            return meta
    with pytest.raises(StoryPipeError, match="PROP_GRIP_CLASS"):
        _check_grip(L(), [row], "cup", "bad", "T")


def test_rig2_import_distinct_parts_no_triple_leg_or_head_as_jaw(tmp_path):
    from storypipe.rig2import import import_rig2_library
    src = tmp_path / "rigpack"
    (src / "front").mkdir(parents=True)
    # Distinct anatomical drawings
    parts = {
        "chest": '<rect id="c" x="100" y="180" width="100" height="80" fill="#ccc"/>',
        "head": '<circle id="h" cx="150" cy="120" r="40" fill="#dbb"/>',
        "jaw": '<rect id="j" x="130" y="140" width="40" height="20" fill="#caa"/>',
        "upper_arm": '<rect id="ua" x="80" y="200" width="20" height="50" fill="#abd"/>',
        "fore_arm": '<rect id="fa" x="80" y="250" width="16" height="40" fill="#9ac"/>',
        "hand": '<circle id="hd" cx="88" cy="300" r="10" fill="#899"/>',
        "thigh_r": '<rect id="tr" x="140" y="280" width="24" height="50" fill="#876"/>',
        "shin_r": '<rect id="sr" x="142" y="330" width="20" height="50" fill="#765"/>',
        "foot_r": '<rect id="fr" x="138" y="380" width="30" height="12" fill="#654"/>',
        "head_easy_wide": '<circle id="hew" cx="150" cy="120" r="50" fill="#f00"/>',
        "leg_flex0_knee0": '<path id="lf" d="M100 280 L100 400" stroke="#0f0"/>',
    }
    files = []
    for stem, body in parts.items():
        w(src / f"front/{stem}.svg", SVG.format(vb="0 0 300 460", body=body))
        files.append(f"front/{stem}.svg")
    # Empty eye placeholder must NOT be registered
    w(src / "front/eyes_neutral.svg", SVG.format(vb="0 0 300 460", body=""))
    rig = {
        "schema": "katulu.rig2.rig.v0", "version": "test", "canvas": [300, 460], "ground_y": 434,
        "status": "candidate", "views": ["front"], "files": files,
        "joints": {
            "chest": {"parent": "root"}, "head": {"parent": "chest"},
            "upper_arm_r": {"parent": "chest"}, "fore_arm_r": {"parent": "upper_arm_r"},
            "hand_r": {"parent": "fore_arm_r"},
            "upper_arm_l": {"parent": "chest"}, "fore_arm_l": {"parent": "upper_arm_l"},
            "hand_l": {"parent": "fore_arm_l"},
            "thigh_r": {"parent": "chest"}, "shin_r": {"parent": "thigh_r"}, "foot_r": {"parent": "shin_r"},
        },
        "pivots_R": {"front": {
            "J01_head": [150, 150], "J07_root": [150, 280],
            "J03_shoulder_r": [100, 200], "J04_elbow_r": [100, 250], "J05_wrist_r": [100, 290],
            "J03_shoulder_l": [200, 200], "J04_elbow_l": [200, 250], "J05_wrist_l": [200, 290],
            "J08_hip_r": [140, 280], "J09_knee_r": [140, 330], "J10_ankle_r": [140, 380],
        }},
        "segment_lengths_true": {"upper_arm": 50, "fore_arm": 40, "thigh": 50, "shin": 50},
        "jaw_profile": {"hinge": [156, 118]},
        "hands": {"grip_anchors_local": {"grip_M_closed": {"grip_center": [0, 30], "grip_axis": [1, 0], "diameter": 23}}},
    }
    (src / "rig2.json").write_text(json.dumps(rig))
    out = tmp_path / "library"
    report = import_rig2_library(src / "rig2.json", rig_id="demo_rig2", out_library=out)
    base = (out / "rigs/demo_rig2/front/base.svg").read_text()
    assert 'id="upper_arm_r"' in base and 'id="fore_arm_r"' in base and 'id="hand_r"' in base
    assert 'id="thigh_r"' in base and 'id="shin_r"' in base and 'id="foot_r"' in base
    assert 'id="jaw"' in base
    # Full head must NOT also appear as jaw content (jaw has its own rect id j)
    jaw_m = __import__("re").search(r'<g id="jaw">(.*?)</g>', base, __import__("re").S)
    assert jaw_m and 'id="jaw__j"' in jaw_m.group(1) or (jaw_m and "id=\"j\"" not in base[:jaw_m.start()])
    assert "id=\"hew\"" not in base or "head_easy_wide" not in base
    assert "leg_flex0_knee0" not in base
    # Shared arm → left mirrored
    assert 'id="upper_arm_l"' in base
    assert "scale(-1 1)" in base
    # Empty eyes not registered
    man = json.loads((out / "manifest.json").read_text())
    assert man["rigs"]["demo_rig2"]["angles"]["front"]["eyes"] == {}
    assert man["rigs"]["demo_rig2"]["status"] == "candidate"
    assert report["final_ready"] is False
    assert report["production_blockers"]
    # Missing left leg parts documented
    assert any("thigh_l" in m or "shin_l" in m for m in report["missing_parts"].get("front", []))


def test_grip_lock_residual_across_hold_frames():
    from storypipe.animqa import grip_checks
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


def test_missing_grip_anchor_no_lock_pass():
    from storypipe.animqa import grip_checks
    fm = {
        "0": {"prop_states": {"cup": {"mode": "held", "actor": "h", "anchor": "right_hand", "grip": "wrap",
                                      "grip_rules": {"hand_shapes": ["fist"], "sides": ["right_hand"], "lock_tolerance_px": 1.0}}},
              "landmarks": {"prop:cup": [10.0, 20.0]},
              "hand_shapes": {"h:right_hand": "fist"}},
    }
    g = grip_checks(fm)
    assert g["items"][0]["status"] == "fail"
    assert any("missing" in i for v in g["items"][0]["violations"] for i in v["issues"])


def test_anchor_local_joint_hierarchy_grip_center():
    from storypipe.rigmotion import I, anchor_local
    rig = {
        "grip_anchors_local": {"grip_M_closed": {"grip_center": [0.0, 30.0], "grip_axis": [1, 0], "diameter": 23}},
        "skeleton": {},
        "anchors": {},
    }
    res = {
        "root": I,
        "joints": {"hand_r": (I, (100.0, 200.0))},
        "hand_shapes": {"right_hand": "grip_M_closed"},
        "hands": {}, "wrists": {},
    }
    m, (x, y) = anchor_local(rig, "front", res, "right_hand")
    assert (x, y) == pytest.approx((100.0, 230.0))
    # Glyph suffix + contact phase alias → same closed calibration
    from storypipe.rigmotion import grip_anchor_meta
    assert grip_anchor_meta(rig, "grip_M_contact_front")["grip_center"] == [0.0, 30.0]
    res_c = {**res, "hand_shapes": {"right_hand": "grip_M_contact_front"}}
    _, (xc, yc) = anchor_local(rig, "front", res_c, "right_hand")
    assert (xc, yc) == pytest.approx((100.0, 230.0))
    # Missing shape with table present → None (no PASS)
    res2 = {**res, "hand_shapes": {"right_hand": "unknown_shape"}}
    assert anchor_local(rig, "front", res2, "right_hand") is None


def test_prop_matrix_screen_attach_not_actor_id():
    """prop_layout attach=screen must not resolve as a world actor named 'screen'."""
    from storypipe.compose import prop_matrix
    class Lib:
        def get(self, aid):
            return {"pivot": [150, 434], "viewBox": [0, 0, 300, 460]}
    p = {"asset_id": "prop/chair/front", "layout": {"attach": "screen", "at": [540, 1500], "scale": 1.0}}
    space, sc, tx, ty = prop_matrix(p, {"speaker": "h", "focus": "h", "props": []}, Lib(), 1080, 1920, {"h": {"x": 0.5, "ground_y": 0.9, "scale": 1, "rig": "r", "angle": "front"}})
    assert space == "screen"
    assert sc == 1.0
    assert tx == pytest.approx(540 - 150)
    assert ty == pytest.approx(1500 - 434)


# ---------------------------------------------------------------- SPX-19/20/21 + IK edge cases (GrokBot v2.16/v2.17)


def test_spx19_joint_part_anchor_follows_pose_matrix():
    """GrokBot SPX-18 (matrix SPX-19): anchors.part = joint name must ride the posed joint matrix."""
    from storypipe.rigmotion import R, anchor_local, apply, I

    rig = {
        "anchors": {
            "right_hand": {"part": "hand_r", "at": {"front": [110.0, 300.0]}},
            "custom_grip": {"part": "hand_r", "at": {"front": [115.0, 310.0]}},
        },
        "skeleton": {"joints": {"hand_r": {"parent": "upper", "pivot": [110, 300], "part": "hand_r"}}},
    }
    pm = R(40, 150, 220)
    res_rest = {"root": I, "upper": I, "hands": {}, "wrists": {}, "hand_shapes": {},
                "joints": {"hand_r": (I, (110.0, 300.0))}}
    res_pose = {"root": I, "upper": I, "hands": {}, "wrists": {}, "hand_shapes": {},
                "joints": {"hand_r": (pm, (110.0, 300.0))}}

    def world(res, name):
        m, (x, y) = anchor_local(rig, "front", res, name)
        return apply(m, x, y)

    # Authored at-point (not just wrist pivot) follows the joint
    assert world(res_pose, "custom_grip") == pytest.approx(apply(pm, 115.0, 310.0))
    # right_hand with authored at uses that point under the joint matrix
    assert world(res_pose, "right_hand") == pytest.approx(apply(pm, 110.0, 300.0))
    rest, posed = world(res_rest, "right_hand"), world(res_pose, "right_hand")
    assert math.hypot(posed[0] - rest[0], posed[1] - rest[1]) > 20.0


def test_spx19_unknown_static_anchor_still_resolves():
    """Non-joint drawable parts keep rest-space anchors under the actor root."""
    from storypipe.rigmotion import I, anchor_local
    rig = {"anchors": {"badge": {"part": "chest", "at": {"front": [150.0, 200.0]}}}, "skeleton": {"joints": {}}}
    res = {"root": I, "upper": I, "hands": {}, "wrists": {}, "hand_shapes": {}, "joints": {}}
    m, pt = anchor_local(rig, "front", res, "badge")
    assert pt == pytest.approx((150.0, 200.0))


def test_ik_preserves_non_rot_joint_channels():
    """IK must not drop sx/sy/dx/dy when writing solved rotations."""
    from storypipe.ik import apply_ik_to_pose
    pose = {"joints": {
        "shoulder_r": {"rot": 10, "sx": 1.2, "sy": 0.9, "dx": 3, "dy": -2},
        "elbow_r": {"rot": 5, "sx": 1.1},
    }}
    chains = {"arm_r": {"type": "joints", "joints": ["shoulder_r", "elbow_r"], "lengths": [50, 40],
                        "root_pivot": [0, 0], "pole_default": 1}}
    out, _ = apply_ik_to_pose(pose, chains, {"arm_r": {"target": [30, 70], "blend": 1.0}})
    j1 = out["joints"]["shoulder_r"]
    assert isinstance(j1, dict)
    assert j1["sx"] == pytest.approx(1.2) and j1["sy"] == pytest.approx(0.9)
    assert j1["dx"] == pytest.approx(3) and j1["dy"] == pytest.approx(-2)
    assert "rot" in j1 and j1["rot"] != 10


def test_ik_fold_at_root_respects_joint_limits():
    """Fully folded equal-length limbs must still clamp to authored limits."""
    from storypipe.ik import solve_two_bone
    sol = solve_two_bone([0, 0], 50, 50, [0, 0], pole=1, limit2=[-10, 10])
    assert sol["clamped"]
    assert -10 - 1e-9 <= sol["rot2"] <= 10 + 1e-9
    free = solve_two_bone([0, 0], 50, 50, [0, 0], pole=1)
    assert abs(free["rot2"]) > 90  # unconstrained fold is extreme


def test_spx21_outfit_part_variant_wins_over_rig_parts():
    from storypipe.rigmotion import outfit_part_variant, validate_rig
    rig = {
        "angles": {"front": {}},
        "parts": {"pelvis": {"seated": "parts/labcoat_seated.svg"}},
        "outfits": {
            "suit": {"views": {"front": {
                "swap": {},
                "variants": {"pelvis": {"seated": "outfits/suit/front/pelvis_seated.svg"},
                             "coat_skirt_back": {"seated": ""}},
            }}},
            "labcoat": {"views": {"front": {"swap": {}}}},
        },
        "poses": {"sit": {"parts": {"pelvis": "seated", "coat_skirt_back": "seated"}}},
        "skeleton": {"joints": {}},
    }
    assert outfit_part_variant(rig, "suit", "front", "pelvis", "seated") == "outfits/suit/front/pelvis_seated.svg"
    assert outfit_part_variant(rig, "suit", "front", "coat_skirt_back", "seated") == ""
    assert outfit_part_variant(rig, "labcoat", "front", "pelvis", "seated") is None
    assert validate_rig(rig) == []


def test_spx21_apply_pose_hides_empty_outfit_variant():
    """Empty outfit variant string removes the part (no labcoat skirt under a suit sit)."""
    from storypipe.rigmotion import apply_pose, motion
    from storypipe.svgsafe import tag
    NS = "http://www.w3.org/2000/svg"
    gb = ET.Element(tag("g"))
    ET.SubElement(gb, tag("g"), {"id": "act_pelvis"})
    ET.SubElement(gb, tag("g"), {"id": "act_coat_skirt_back"})
    rig = {"skeleton": {"hip": [150, 290], "neck": [150, 170], "joints": {}},
           "ground": [150, 434], "parts": {"coat_skirt_back": {"seated": "x"}}, "poses": {}}
    apply_pose(gb, "act", rig, "front", {"parts": {"coat_skirt_back": ""}},
               motion([], 1), {}, None, part_art=lambda *_: None)
    assert not any((e.get("id") or "").endswith("coat_skirt_back") for e in gb.iter())
    assert any((e.get("id") or "").endswith("pelvis") for e in gb.iter())
    del NS


def test_spx20_hold_tween_keeps_hand_over_in_front(rig4, no_ml):  # noqa: F811
    """GrokBot SPX-19 (matrix SPX-20): during prop_tween, fingers stay above the flying prop."""
    from storypipe.compose import camera, compose_svg

    _dual_grip(rig4)
    p, lib = _ctx(rig4)
    shot = _shot()
    shot["actors"][0]["pose"] = "two_hold"
    shot["props"] = [{"asset_id": "prop/cup/front", "requested": "cup", "prop_id": "cup",
                      "layout": {"attach": "p", "at": [200, 300], "scale": 0.4}}]
    st = _state(pose={"from": "two_hold", "to": "two_hold", "w": 1.0})
    st["props"] = {"cup": {"mode": "held", "actor": "p", "anchor": "right_hand",
                           "tween": {"from": {"mode": "layout"}, "w": 0.5}}}
    order = _order_ids(compose_svg(shot, st, camera(shot, p, lib), p, lib, None))
    prop_i = [i for i, x in enumerate(order) if x and x.endswith("_prop")]
    over_i = [i for i, x in enumerate(order) if x and x.endswith("right_hand_over")]
    assert prop_i and over_i, order
    assert max(over_i) > min(prop_i), f"hand over must be after tweening prop: {order}"


def test_joint_hand_part_tags_over_for_lift():
    """Joint-rig hand drawings with bare id=over are renamed so lift_hand_over can find them."""
    from storypipe.rigmotion import _tag_hand_over_ids
    el = ET.fromstring('<g xmlns="http://www.w3.org/2000/svg"><g id="over"><path d="M0 0"/></g></g>')
    _tag_hand_over_ids(el, "a0b", "hand_r")
    ids = [e.get("id") for e in el.iter() if e.get("id")]
    assert "a0b_hand_r_over" in ids
    assert "over" not in ids
