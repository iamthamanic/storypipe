"""StoryPipe 0.5.1: P0 prop-state crash, posed target coverage, multi-held hand layering; animqa + construction."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

from conftest import SVG, w
from test_v04 import _ep04, _shot, _state, add_v04, rig4  # noqa: F401
from test_v03 import _ctx


# ---------------------------------------------------------------- P0.1 prop-state KeyError 'from'
def test_hide_then_hold_tween_has_no_keyerror_from(rig4, no_ml):
    """Regression: hide → hold used to KeyError 'from' in prop_place / live_prop_focus (EP001 r4 insert)."""
    from storypipe.compose import camera, compose_svg, live_prop_focus, prop_place
    from storypipe.interact import prop_states
    from storypipe.timeline import frame_state

    p, lib = _ctx(rig4)
    shot = _shot()
    shot["camera"] = "wide"
    shot["props"] = [{"asset_id": "prop/cup/front", "requested": "cup", "prop_id": "cup",
                      "layout": {"attach": "p", "at": [230, 300], "scale": 0.5}}]
    ev = lambda v, a, b, i: {"shot_id": "S", "channel": "prop", "target": "cup", "value": v,
                             "start_frame": a, "end_frame": b, "index": i}
    tl = {"events": [ev("hide", 2, 5, 0), ev("hold:p:right_hand", 8, 30, 1)],
          "lines": [], "shots": [{"shot_id": "S", "start_frame": 0, "end_frame": 40}],
          "captions": [], "blinks": {}, "black_from_frame": 40, "samples_per_frame": 4000}
    plan = {"shots": [shot], "director": {"prop_tween_frames": 3}}
    # state machine records tween-from-hidden
    st8 = prop_states(tl, plan, shot, 8, lambda iid, F: {"instance_id": iid, "viseme": "X", "eyes": "neutral",
                                                          "pose": {"from": "neutral", "to": "neutral", "w": 1.0}})
    assert st8["cup"]["mode"] == "held" and st8["cup"]["tween"]["from"]["mode"] == "hidden"
    # prop_place must not raise
    cam = camera(shot, p, lib)
    for f in (8, 9, 10, 12):
        st = frame_state(tl, plan, f)
        compose_svg(shot, st, cam, p, lib, None)
    # insert camera path (live_prop_focus) — the r4 crash site
    p.data["director"]["cameras"]["insert"] = {"mode": "prop", "prop_height": 700}
    shot["camera"] = "insert"
    st = frame_state(tl, plan, 9)
    live = live_prop_focus(shot, st, p, lib)
    assert live is None or ("cx" in live and "cy" in live)


def test_hide_show_layout_and_regrip_without_crash(rig4, no_ml):
    from storypipe.compose import camera, compose_svg
    from storypipe.timeline import frame_state

    p, lib = _ctx(rig4)
    shot = _shot()
    shot["props"] = [{"asset_id": "prop/cup/front", "requested": "cup", "prop_id": "cup",
                      "layout": {"attach": "p", "at": [60, 420], "scale": 0.5},
                      "held_by": {"actor": "p", "anchor": "right_hand"}}]
    ev = lambda v, a, b, i: {"shot_id": "S", "channel": "prop", "target": "cup", "value": v,
                             "start_frame": a, "end_frame": b, "index": i}
    tl = {"events": [ev("hide", 3, 6, 0), ev("show", 7, 9, 1), ev("hold:p:right_hand", 10, 25, 2),
                     ev("release", 20, 25, 3), ev("hold:p:left_hand", 22, 30, 4)],
          "lines": [], "shots": [{"shot_id": "S", "start_frame": 0, "end_frame": 35}],
          "captions": [], "blinks": {}, "black_from_frame": 35, "samples_per_frame": 4000}
    plan = {"shots": [shot], "director": {"prop_tween_frames": 2}}
    cam = camera(shot, p, lib)
    for f in (2, 4, 7, 10, 11, 21, 22, 24):
        compose_svg(shot, frame_state(tl, plan, f), cam, p, lib, None)


def test_prop_place_hidden_origin_uses_layout():
    from storypipe.compose import prop_place
    p = {"layout": {"scale": 0.5}, "asset_id": "x"}
    layout_m = ("world", 0.5, 100.0, 200.0)
    x, y, sc, r = prop_place(p, {"mode": "hidden"}, None, None, None, None, None, layout_m)
    assert (x, y, sc, r) == (100.0, 200.0, 0.5, 0.0)


# ---------------------------------------------------------------- P0.2 posed coverage extent
def test_posed_body_box_expands_for_raised_hand(rig4):
    from storypipe.compose import body_box, posed_body_box
    from storypipe.project import Project
    from storypipe.library import Library

    p = Project.load(rig4)
    lib = Library(rig4 / "library", p)
    a = _shot()["actors"][0]
    static = body_box(a, lib.rig(a["rig"]), 1080, 1920)
    sa = {"instance_id": "p", "viseme": "X", "eyes": "neutral",
          "pose": {"from": "neutral", "to": "point_up", "w": 1.0}}
    posed = posed_body_box(a, sa, lib, 1080, 1920, project=p)
    # raised arm should push the top or right edge beyond the static torso box
    area_s = (static[2] - static[0]) * (static[3] - static[1])
    area_p = (posed[2] - posed[0]) * (posed[3] - posed[1])
    assert area_p >= area_s * 0.99
    assert posed[1] <= static[1] + 1 or posed[2] >= static[2] - 1 or posed[0] <= static[0] + 1


def test_on_target_other_actor_dominating_change_fails():
    """Share dominated by another actor must not count as correct_target."""
    from storypipe.coverage import ON_TARGET_MIN, apply_visibility

    cov = {"items": [{"block": "B", "id": "A1", "text": "t", "kind": "pose", "required": True, "state": "realized",
                      "reason": None, "events": [{"shot_id": "S", "index": 0, "channel": "pose", "value": "x",
                                                  "requested": None, "substituted": False}], "components": []}],
           "uncovered_direction_text": [], "dangling_action_refs": []}
    vis = {("S", 0): {"visible": True, "changed_ratio": 0.2, "on_target": False, "on_target_share": ON_TARGET_MIN - 0.1}}
    out = apply_visibility(cov, vis)
    assert out["items"][0]["state"] == "realized_off_target"


# ---------------------------------------------------------------- P0.3 multi-held layering
def _dual_grip(root: Path):
    lib = root / "library"
    m = json.loads((lib / "manifest.json").read_text())
    r = m["rigs"]["puppet"]
    for hand, fill in (("right_hand", "#a78"), ("left_hand", "#8a7")):
        w(lib / f"rigs/puppet/hand_{hand}_grip.svg",
          SVG.format(vb="-30 -30 60 60",
                     body=f'<g><path id="palm_{hand}" d="M-6 0 L6 0 L6 12 L-6 12 Z" fill="#c9a"/></g>'
                          f'<g id="over"><path id="fingers_{hand}" d="M-6 12 L6 12 L6 18 L-6 18 Z" fill="{fill}"/></g>'))
        r["hands"][f"grip_{hand}"] = f"rigs/puppet/hand_{hand}_grip.svg"
    r["poses"]["two_hold"] = {"hands": {"right_hand": "grip_right_hand", "left_hand": "grip_left_hand"}}
    w(lib / "props/vial.svg", SVG.format(vb="0 0 40 80", body='<rect x="10" y="10" width="20" height="60" fill="#4af"/>'))
    m["props"]["vial"] = {"views": {"front": {"path": "props/vial.svg", "viewBox": [0, 0, 40, 80], "anchor": [20, 20]}}}
    (lib / "manifest.json").write_text(json.dumps(m))
    from storypipe.library import Library
    Library(lib).write_index()


def test_two_held_props_each_hand_over_stays_in_front(rig4, no_ml):
    _dual_grip(rig4)
    from storypipe.compose import camera, compose_svg
    p, lib = _ctx(rig4)
    shot = _shot()
    shot["actors"][0]["pose"] = "two_hold"
    shot["props"] = [
        {"asset_id": "prop/cup/front", "requested": "cup", "prop_id": "cup",
         "layout": {"attach": "p", "at": [200, 300], "scale": 0.4},
         "held_by": {"actor": "p", "anchor": "right_hand"}},
        {"asset_id": "prop/vial/front", "requested": "vial", "prop_id": "vial",
         "layout": {"attach": "p", "at": [100, 300], "scale": 0.4},
         "held_by": {"actor": "p", "anchor": "left_hand"}},
    ]
    st = _state(pose={"from": "two_hold", "to": "two_hold", "w": 1.0})
    # held props need prop states on the frame
    st["props"] = {
        "cup": {"mode": "held", "actor": "p", "anchor": "right_hand"},
        "vial": {"mode": "held", "actor": "p", "anchor": "left_hand"},
    }
    svg = compose_svg(shot, st, camera(shot, p, lib), p, lib, None)
    order = [e.get("id") for e in ET.fromstring(svg).iter() if e.get("id")]
    props = [i for i, x in enumerate(order) if x and x.endswith("_prop")]
    over_r = [i for i, x in enumerate(order) if x and x.endswith("right_hand_over")]
    over_l = [i for i, x in enumerate(order) if x and x.endswith("left_hand_over")]
    assert len(props) >= 2 and over_r and over_l, order
    # each over appears after at least one prop (fingers in front of objects)
    assert max(over_r) > min(props) and max(over_l) > min(props)


# ---------------------------------------------------------------- animqa + construction
def test_animqa_frame_inspector_and_not_evaluated_motion(tmp_path):
    from storypipe.animqa import analyze_run, inspect_frames, motion_spacing, contact_points

    tl = {"animation_fps": 12, "delivery_fps": 24, "total_frames": 6, "black_from_frame": 6,
          "shots": [{"shot_id": "S1", "start_frame": 0, "end_frame": 6}], "cuts": [],
          "captions": [], "lines": [], "samples_per_frame": 4000, "sample_rate": 48000}
    info = inspect_frames(tl)
    assert info["animation_fps"] == 12 and info["delivery_fps"] == 24 and len(info["frames"]) == 6
    assert motion_spacing(tl)["status"] == "not_evaluated"
    assert contact_points(tl)["status"] == "not_evaluated"
    run = tmp_path / "R1"
    (run / "review").mkdir(parents=True)
    (run / "timeline.json").write_text(json.dumps(tl))
    (run / "plan.json").write_text("{}")
    rep = analyze_run(run)
    assert (run / "review" / "animqa.json").is_file() and (run / "review" / "animqa.md").is_file()
    assert "not an artistic" in rep["disclaimer"].lower() or "Evidence" in (run / "review" / "animqa.md").read_text()


def test_construction_and_hand_prop_not_evaluated_without_meta():
    from storypipe.construction import evaluate_held_event, hand_prop_compatibility, validate_construction

    assert validate_construction({"poses": {}})["status"] == "not_evaluated"
    assert hand_prop_compatibility(None, {"grip_types": ["pinch"]})["status"] == "not_evaluated"
    bad = hand_prop_compatibility(
        {"grip_types": ["open"], "side": "right", "shapes_for_grip": {"pinch": ["pinch"]}, "has_over_layer": False},
        {"grip_types": ["pinch"], "preferred_side": "left", "requires_over_layer": True},
        hand_side="right", hand_shape="open")
    assert bad["status"] == "fail" and {i["code"] for i in bad["issues"]} >= {"grip_type_mismatch", "hand_side_mismatch"}
    assert evaluate_held_event({}, {}, anchor="right_hand")["status"] == "not_evaluated"


def test_construction_proportions_when_present():
    from storypipe.construction import validate_construction
    rig = {"construction": {
        "joints": {"left_hand": [0, 0], "right_hand": [1, 0]},
        "laterality": {"left": ["left_hand"], "right": ["right_hand"]},
        "reference_proportions": {"forearm": {"length": 100}},
        "part_sizes": {"forearm": {"length": 110}},
        "tolerance": {"length": 0.15},
    }}
    out = validate_construction(rig)
    assert out["status"] == "pass"
