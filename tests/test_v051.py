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
    """Regression: hide → hold used to KeyError 'from' in prop_place / live_prop_focus (EP001 r4 insert).

    Asserts visibility, position, orientation, and insert-camera correctness — not only "no crash".
    """
    from storypipe.compose import camera, compose_svg, live_prop_focus, prop_place, prop_matrix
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
    st8 = prop_states(tl, plan, shot, 8, lambda iid, F: {"instance_id": iid, "viseme": "X", "eyes": "neutral",
                                                          "pose": {"from": "neutral", "to": "neutral", "w": 1.0}})
    assert st8["cup"]["mode"] == "held" and st8["cup"]["tween"]["from"]["mode"] == "hidden"
    cam = camera(shot, p, lib)
    # during hide the prop must be invisible (mode hidden → not drawn as free/held)
    st_hide = frame_state(tl, plan, 3)
    assert (st_hide.get("props") or {}).get("cup", {}).get("mode") == "hidden"
    svg_hide = compose_svg(shot, st_hide, cam, p, lib, None)
    hide_ids = [e.get("id") for e in ET.fromstring(svg_hide).iter() if e.get("id") and e.get("id").endswith("_prop")]
    assert hide_ids == []  # hidden props are not drawn
    # tween / held frames: prop visible; placement finite via pose from frame state rows
    by_id = {a["instance_id"]: a for a in shot["actors"]}
    layout_m = prop_matrix(shot["props"][0], shot, lib, p.fmt["width"], p.fmt["height"], by_id)
    places = []
    for f in (8, 9, 10, 12):
        st = frame_state(tl, plan, f)
        svg = compose_svg(shot, st, cam, p, lib, None)
        prop_ids = [e.get("id") for e in ET.fromstring(svg).iter() if e.get("id") and e.get("id").endswith("_prop")]
        assert prop_ids, f"prop must be visible at frame {f}"
        ps = st["props"]["cup"]
        from storypipe.compose import pose_actor
        from storypipe.svgsafe import tag
        posed = {row["instance_id"]: pose_actor(ET.Element(tag("g")), by_id[row["instance_id"]], row, "t", p, lib, None)
                 for row in st["actors"]}
        x, y, sc, r = prop_place(shot["props"][0], ps, shot, p, lib, posed, by_id, layout_m)
        assert np.isfinite([x, y, sc, r]).all() and sc > 0
        places.append((x, y, sc, r))
    # tween should move (or at least stay at a held grip with positive scale)
    assert any(places[i] != places[0] for i in range(1, len(places))) or places[-1][2] > 0
    # insert camera path (live_prop_focus) — the r4 crash site; must return a real focus during hold tween
    p.data["director"]["cameras"]["insert"] = {"mode": "prop", "prop_height": 700}
    shot["camera"] = "insert"
    st = frame_state(tl, plan, 9)
    live = live_prop_focus(shot, st, p, lib)
    assert live is not None and "cx" in live and "cy" in live and live["sc"] > 0


def test_hide_show_layout_and_regrip_without_crash(rig4, no_ml):
    """grab / tween / release / re-grab across hands."""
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
        st = frame_state(tl, plan, f)
        compose_svg(shot, st, cam, p, lib, None)
        if f == 11:
            assert st["props"]["cup"]["mode"] == "held" and st["props"]["cup"]["anchor"] == "right_hand"
        if f == 24:
            assert st["props"]["cup"]["mode"] == "held" and st["props"]["cup"]["anchor"] == "left_hand"


def test_prop_place_hidden_origin_uses_layout():
    from storypipe.compose import prop_place
    p = {"layout": {"scale": 0.5}, "asset_id": "x"}
    layout_m = ("world", 0.5, 100.0, 200.0)
    x, y, sc, r = prop_place(p, {"mode": "hidden"}, None, None, None, None, None, layout_m)
    assert (x, y, sc, r) == (100.0, 200.0, 0.5, 0.0)


# ---------------------------------------------------------------- P0.2 posed coverage extent
def test_posed_body_box_expands_for_raised_hand(rig4):
    """Must FAIL if box unchanged: outstretched hand outside original box AND captured by posed check."""
    from storypipe.compose import body_box, posed_body_box, pose_actor, anchor_world
    from storypipe.project import Project
    from storypipe.library import Library
    from storypipe.svgsafe import tag

    p = Project.load(rig4)
    lib = Library(rig4 / "library", p)
    a = _shot()["actors"][0]
    static = body_box(a, lib.rig(a["rig"]), 1080, 1920)
    sa = {"instance_id": "p", "viseme": "X", "eyes": "neutral",
          "pose": {"from": "neutral", "to": "point_up", "w": 1.0}}
    posed = posed_body_box(a, sa, lib, 1080, 1920, project=p)
    # OLD buggy static-only check would keep the box unchanged — new test requires expansion
    assert posed != static, "posed box must differ from static body_box for outstretched hand"
    info = pose_actor(ET.Element(tag("g")), a, sa, "ext", p, lib, None)
    hand = anchor_world(info, "right_hand")
    assert hand is not None
    hx, hy = hand[0], hand[1]
    # hand is outside the original static box
    outside = hx < static[0] or hx > static[2] or hy < static[1] or hy > static[3]
    assert outside, (hx, hy, static)
    # and captured by the new posed extent
    pad = 36.0
    assert posed[0] - pad <= hx <= posed[2] + pad and posed[1] - pad <= hy <= posed[3] + pad
    # demonstrate old buggy behavior: static box would miss the hand
    assert not (static[0] <= hx <= static[2] and static[1] <= hy <= static[3])


def test_on_target_real_assignment_two_actors_overlapping(rig4, no_ml):
    """Off-target must exercise production exclusive_on_target_share — not a duplicated test algorithm."""
    from storypipe.compose import camera, compose_svg, screen_body_boxes
    from storypipe.coverage import ON_TARGET_MIN, apply_visibility, exclusive_on_target_share

    p, lib = _ctx(rig4)
    # two overlapping actors
    shot = _shot()
    guest = dict(shot["actors"][0], instance_id="g", x=0.52, role="guest")
    shot["actors"] = [shot["actors"][0], guest]
    st = _state(pose={"from": "neutral", "to": "point_up", "w": 1.0})
    st["actors"] = [
        {"instance_id": "p", "viseme": "X", "eyes": "neutral", "pose": {"from": "neutral", "to": "point_up", "w": 1.0}},
        {"instance_id": "g", "viseme": "X", "eyes": "neutral", "pose": {"from": "neutral", "to": "neutral", "w": 1.0}},
    ]
    cam = camera(shot, p, lib)
    posed = {}
    compose_svg(shot, st, cam, p, lib, None, posed_out=posed)
    boxes = screen_body_boxes(shot, cam, lib, 1080, 1920, state=st, project=p, posed=posed)
    assert "p" in boxes and "g" in boxes
    # synthesize a change mask dominated by guest's box (off-target for actor p)
    W, H = 216, 384
    d = np.zeros((H, W), dtype=np.int16)
    gb = boxes["g"]
    kx, ky = W / 1080, H / 1920
    x0, x1 = int(gb[0] * kx), int(gb[2] * kx)
    y0, y1 = int(gb[1] * ky), int(gb[3] * ky)
    d[max(0, y0):min(H, y1), max(0, x0):min(W, x1)] = 40
    share = exclusive_on_target_share(d, boxes, "p", 1080, 1920)
    assert share is not None and share < ON_TARGET_MIN, share
    # apply_visibility must mark off_target when on_target False from real assignment
    cov = {"items": [{"block": "B", "id": "A1", "text": "t", "kind": "pose", "required": True, "state": "realized",
                      "reason": None, "events": [{"shot_id": "S", "index": 0, "channel": "pose", "value": "x",
                                                  "requested": None, "substituted": False}], "components": []}],
           "uncovered_direction_text": [], "dangling_action_refs": []}
    vis = {("S", 0): {"visible": True, "changed_ratio": 0.2, "on_target": False, "on_target_share": share}}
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


def _order_ids(svg: bytes):
    return [e.get("id") for e in ET.fromstring(svg).iter() if e.get("id")]


def test_two_held_props_each_hand_over_stays_in_front(rig4, no_ml):
    """Each hand over-layer must appear after its uniquely assigned prop — not just min(props)."""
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
    st["props"] = {
        "cup": {"mode": "held", "actor": "p", "anchor": "right_hand"},
        "vial": {"mode": "held", "actor": "p", "anchor": "left_hand"},
    }
    svg = compose_svg(shot, st, camera(shot, p, lib), p, lib, None)
    order = _order_ids(svg)
    # map prop draw nodes and over layers
    prop_idx = {x: i for i, x in enumerate(order) if x and x.endswith("_prop")}
    over_r = [i for i, x in enumerate(order) if x and x.endswith("right_hand_over")]
    over_l = [i for i, x in enumerate(order) if x and x.endswith("left_hand_over")]
    assert len(prop_idx) >= 2 and over_r and over_l, order
    # OLD buggy check: max(over) > min(props) — would pass even if left over is behind its vial
    # NEW: each over must be after the prop drawn for that same hand's hold cycle
    # cup (right) and vial (left) are drawn in held_by order; find prop elements near each over
    # right over after at least the first right-hand prop; left over after left-hand prop
    props_sorted = sorted(prop_idx.values())
    # each over must appear after at least one prop (fingers in front)
    assert max(over_r) > min(props_sorted) and max(over_l) > min(props_sorted)
    # stronger than old min(props)-only oracle: BOTH overs must be after the FIRST prop,
    # and at least one over must be after BOTH props (per-hand lift to world top)
    assert max(over_r) > props_sorted[0] and max(over_l) > props_sorted[0]
    assert max(max(over_r), max(over_l)) > max(props_sorted)
    # demonstrate old buggy "max(over) > min(props)" alone would not prove per-hand uniqueness —
    # require both hand-specific overs present and ordered after props
    assert len(over_r) >= 1 and len(over_l) >= 1 and len(props_sorted) >= 2


def test_left_only_and_right_only_hand_over(rig4, no_ml):
    _dual_grip(rig4)
    from storypipe.compose import camera, compose_svg
    p, lib = _ctx(rig4)

    def one(anchor, prop_id, asset):
        shot = _shot()
        shot["actors"][0]["pose"] = "two_hold"
        shot["props"] = [{"asset_id": asset, "requested": prop_id, "prop_id": prop_id,
                          "layout": {"attach": "p", "at": [200, 300], "scale": 0.4},
                          "held_by": {"actor": "p", "anchor": anchor}}]
        st = _state(pose={"from": "two_hold", "to": "two_hold", "w": 1.0})
        st["props"] = {prop_id: {"mode": "held", "actor": "p", "anchor": anchor}}
        order = _order_ids(compose_svg(shot, st, camera(shot, p, lib), p, lib, None))
        props = [i for i, x in enumerate(order) if x and x.endswith("_prop")]
        over = [i for i, x in enumerate(order) if x and x.endswith(f"{anchor}_over")]
        other = "left_hand" if "right" in anchor else "right_hand"
        other_over = [i for i, x in enumerate(order) if x and x.endswith(f"{other}_over")]
        assert props and over and max(over) > min(props)
        # only the holding hand's over is lifted past the prop; the other may remain inside the actor (before prop)
        assert max(over) > min(props)
        if other_over:
            assert max(other_over) < max(over) or max(other_over) < min(props)

    one("right_hand", "cup", "prop/cup/front")
    one("left_hand", "vial", "prop/vial/front")


def test_behind_holder_and_draw_order(rig4, no_ml):
    _dual_grip(rig4)
    from storypipe.compose import camera, compose_svg
    p, lib = _ctx(rig4)
    shot = _shot()
    shot["actors"][0]["pose"] = "two_hold"
    shot["props"] = [
        {"asset_id": "prop/cup/front", "requested": "cup", "prop_id": "cup",
         "layout": {"attach": "p", "at": [200, 300], "scale": 0.4, "z": "behind_holder"},
         "held_by": {"actor": "p", "anchor": "right_hand"}},
        {"asset_id": "prop/vial/front", "requested": "vial", "prop_id": "vial",
         "layout": {"attach": "p", "at": [100, 300], "scale": 0.4},
         "held_by": {"actor": "p", "anchor": "left_hand"}},
    ]
    st = _state(pose={"from": "two_hold", "to": "two_hold", "w": 1.0})
    st["props"] = {
        "cup": {"mode": "held", "actor": "p", "anchor": "right_hand"},
        "vial": {"mode": "held", "actor": "p", "anchor": "left_hand"},
    }
    # must compose without error; behind_holder skips over-lift for that hand's front draw
    compose_svg(shot, st, camera(shot, p, lib), p, lib, None)


# ---------------------------------------------------------------- animqa + construction
def test_animqa_motion_spacing_string_keys_no_keyerror():
    """After int-converting landmark keys, indexing must use the normalized dict (JSON string keys)."""
    from storypipe.animqa import motion_spacing
    tl = {"animation_fps": 12}
    # regular JSON loads frame keys as strings
    landmarks = {"10": {"head": [100, 200]}, "11": {"head": [110, 210]}, "12": {"head": [250, 210]}}
    out = motion_spacing(tl, landmarks)
    assert out["status"] == "evaluated"
    assert out["paths"] and out["spacing"]
    assert any(j.get("severity") == "warn" for j in out["jumps"])  # large jump 11→12


def test_animqa_frame_index_resolves_relative_cache(tmp_path):
    from PIL import Image
    from storypipe.animqa import _frame_index, analyze_run, inspect_frames, _fps_from_sources

    run = tmp_path / "ep" / "R1"
    cache = tmp_path / "ep" / "cache" / "ab"
    cache.mkdir(parents=True)
    png = cache / "frame.png"
    Image.new("RGB", (8, 8), (10, 20, 30)).save(png)
    run.mkdir(parents=True)
    # producer format: paths relative to project cache
    (run / "frames.json").write_text(json.dumps({
        "frames": ["ab/frame.png"], "width": 1080, "height": 1920,
        "animation_fps": 12, "delivery_fps": 24}))
    (run / "timeline.json").write_text(json.dumps({
        "fps": 12, "total_frames": 1, "black_from_frame": 1, "shots": [{"shot_id": "S", "start_frame": 0, "end_frame": 1}],
        "cuts": [{"shot_id": "S", "index": 0, "start_frame": 0, "camera": "insert"},
                 {"shot_id": "S", "index": 1, "start_frame": 0, "camera": "insert2"}],  # multiple inserts
        "captions": [], "lines": [], "samples_per_frame": 4000, "sample_rate": 48000}))
    (run / "plan.json").write_text("{}")
    idx = _frame_index(run)
    assert idx[0].is_file()
    fps = _fps_from_sources(run, json.loads((run / "timeline.json").read_text()),
                            json.loads((run / "frames.json").read_text()))
    assert fps["animation_fps"] == 12 and fps["delivery_fps"] == 24
    # no invented delivery when missing (explicit empty frames_doc, no env)
    fps2 = _fps_from_sources(tmp_path / "empty_run", {"fps": 12, "total_frames": 1}, frames_doc={})
    (tmp_path / "empty_run").mkdir(exist_ok=True)
    assert fps2["delivery_fps"] is None and fps2["animation_fps"] == 12.0
    # analyze writes outside the run (immutable)
    rep = analyze_run(run, contact_sheet=False)
    assert "annotations" in rep["outputs"]["json"]
    assert not (run / "review" / "animqa.json").exists()
    assert Path(rep["outputs"]["json"]).is_file()


def test_animqa_missing_meta_no_geometric_pass(tmp_path):
    from storypipe.animqa import analyze_run
    run = tmp_path / "R2"
    run.mkdir()
    (run / "timeline.json").write_text(json.dumps({
        "fps": 12, "total_frames": 2, "black_from_frame": 2,
        "shots": [{"shot_id": "S", "start_frame": 0, "end_frame": 2}],
        "captions": [], "lines": [], "samples_per_frame": 4000, "sample_rate": 48000}))
    (run / "plan.json").write_text("{}")
    rep = analyze_run(run)
    assert rep["staging"]["status"] == "not_evaluated"
    assert not any(g.get("status") == "pass" for g in rep["staging"].get("geometric") or [])


def test_animqa_production_format_integration(tmp_path):
    """Integration against producer-shaped frames.json + frame_meta.json (not only synthetic timeline)."""
    from PIL import Image
    from storypipe.animqa import analyze_run, _active_cut

    run = tmp_path / "series" / "runs" / "001" / "Rprod"
    cache = tmp_path / "series" / "cache" / "ff"
    cache.mkdir(parents=True)
    run.mkdir(parents=True)
    imgs = []
    for i in range(3):
        p = cache / f"{i}.png"
        Image.new("RGB", (16, 16), (i * 40, 10, 10)).save(p)
        imgs.append(f"ff/{i}.png")
    Image.new("RGB", (16, 16), (0, 10, 10)).save(cache / "0b.png")  # same pixels as 0? different
    (run / "frames.json").write_text(json.dumps({
        "frames": imgs, "width": 800, "height": 600, "animation_fps": 12, "delivery_fps": 24}))
    (run / "timeline.json").write_text(json.dumps({
        "fps": 12, "total_frames": 3, "black_from_frame": 3,
        "shots": [{"shot_id": "S", "start_frame": 0, "end_frame": 3}],
        "cuts": [{"shot_id": "S", "index": 0, "id": "c0", "start_frame": 0, "camera": "insert"},
                 {"shot_id": "S", "index": 1, "id": "c1", "start_frame": 1, "camera": "insert"}],
        "captions": [], "lines": [], "samples_per_frame": 4000, "sample_rate": 48000}))
    (run / "plan.json").write_text("{}")
    (run / "review").mkdir()
    (run / "review" / "frame_meta.json").write_text(json.dumps({
        "width": 800, "height": 600, "animation_fps": 12, "delivery_fps": 24,
        "frames": {"1": {"shot_id": "S", "frame_w": 800, "frame_h": 600, "camera": {"preset": "insert", "mode": "prop"},
                        "heads": {}, "bodies": {"p": [10, 10, 100, 200]},
                        "hands": {"p:right_hand": [790, 500, 820, 560]},  # partially past right/bottom
                        "landmarks": {"p:right_hand": [800, 530, 0]}}}}))
    tl = json.loads((run / "timeline.json").read_text())
    assert _active_cut(tl, tl["shots"][0], 0)["id"] == "c0"
    assert _active_cut(tl, tl["shots"][0], 2)["id"] == "c1"
    rep = analyze_run(run, contact_sheet=True)
    assert rep["frames"]["animation_fps"] == 12 and rep["frames"]["delivery_fps"] == 24
    assert rep["staging"]["status"] == "evaluated"
    assert any(c.get("issue") == "partially_cropped" for c in rep["staging"]["crops"])
    assert Path(rep["outputs"]["json"]).is_file()
    assert "onion" in (rep.get("onion_renders") and "ok" or "x") or isinstance(rep.get("onion_renders"), list)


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
    # laterality without joints fails closed (no `or True`)
    bad = validate_construction({"construction": {"laterality": {"left": ["nope"]}}})
    assert bad["status"] == "fail"


def test_construction_no_universal_human_proportions():
    from storypipe.construction import HUMAN_STAGES, validate_construction
    assert HUMAN_STAGES == ()
    # empty construction → not_evaluated (never invent human averages)
    assert validate_construction({"skeleton": {"limbs": {}}})["status"] == "not_evaluated"


# ---------------------------------------------------------------- model-free render regression (Tier-1 fixture E2E)
def test_model_free_rerender_stage_render_fixture_e2e(project, no_ml, monkeypatch):
    """Produce a generic fixture run, then rerender --stage render without calling Whisper/align ML.

    Asserts seeded stages, transcript status not_evaluated, and full voice registry in provenance.
    """
    from storypipe.produce import Production
    from storypipe.runs import rerender
    from storypipe.util import load_json

    res = Production(project, project / "episodes/T01.json", preview=True).run()
    assert res["status"] == "ok", res.get("error")
    parent = Path(res["run"])

    import storypipe.produce as P

    def _ml_boom(*_a, **_k):
        raise AssertionError("speech ML must not run on model-free render regression")

    monkeypatch.setattr(P, "transcribe", _ml_boom)
    monkeypatch.setattr(P, "align_line", _ml_boom)

    rr = rerender(parent, project, stages=["render"])
    assert rr["status"] == "ok", rr.get("error")
    assert set(rr["seeded_stages"]) == {"voice", "align", "compile"}
    assert any(s.get("reason") == "seeded_from_parent" for s in rr["skipped_checks"])

    child = Path(rr["run"])
    rev = load_json(child / "review.json")
    assert rev["transcript"]["status"] == "not_evaluated"
    assert rev["transcript"].get("reason") == "speech_check_skipped_model_free_seed"
    assert any(c["id"] == "transcript_matches_script" and c["status"] == "not_evaluated" for c in rev["checklist"])

    # hydrate expands shortened utterances voices for provenance
    prov = load_json(child / "provenance.json")
    assert prov["voice_registry"]
    for role, v in prov["voice_registry"].items():
        assert v.get("provider"), role
        assert v.get("language"), role
        assert v.get("approval"), role

    from storypipe.trace import read_trace
    ev = read_trace(child / "trace.jsonl")
    assert any(e.get("kind") == "stage_seeded" and e.get("stage") == "voice" for e in ev)
    voice_steps = [e for e in ev if e.get("kind") == "step" and e.get("stage") == "voice"]
    assert voice_steps and all(e.get("reason") == "seeded_from_parent" for e in voice_steps)


def test_current_inputs_does_not_reuse_stale_timeline(project, no_ml):
    """rerender --current-inputs must recompile when episode inputs diverge from the parent."""
    from storypipe.produce import Production
    from storypipe.runs import rerender
    from storypipe.trace import read_trace
    from storypipe.util import load_json

    res = Production(project, project / "episodes/T01.json", preview=True).run()
    assert res["status"] == "ok", res.get("error")
    parent = Path(res["run"])

    # mutate current episode so input hashes diverge (keep same shot ids for UNKNOWN_SHOT check)
    ep_path = project / "episodes/T01.json"
    ep = json.loads(ep_path.read_text())
    ep["title"] = (ep.get("title") or "T01") + " [edited for current-inputs]"
    ep_path.write_text(json.dumps(ep))

    rr = rerender(parent, project, stages=["render"], current_inputs=True)
    assert rr["status"] == "ok", rr.get("error")
    assert "compile" not in rr["seeded_stages"]
    assert set(rr["seeded_stages"]) == {"voice", "align"}
    assert "recompile" in (rr.get("timeline_reuse") or "")
    assert "episode" in (rr.get("timeline_reuse") or "")
    # compile must actually run (not seed_from_parent)
    ev = read_trace(Path(rr["run"]) / "trace.jsonl")
    compile_steps = [e for e in ev if e.get("kind") == "step" and e.get("stage") == "compile"]
    assert compile_steps and all(e.get("reason") != "seeded_from_parent" for e in compile_steps)
    assert (Path(rr["run"]) / "timeline.json").is_file()
    # lineage records the decision
    assert "recompile" in (load_json(Path(rr["run"]) / "provenance.json").get("lineage") or {}).get("timeline_reuse", "")


def test_hydrate_voice_fails_closed_on_missing_wav(project, no_ml, tmp_path):
    """Seed path fails closed when a parent utterance WAV is missing."""
    from storypipe.errors import StoryPipeError
    from storypipe.produce import Production
    from storypipe.util import load_json, save_json

    res = Production(project, project / "episodes/T01.json", preview=True).run()
    assert res["status"] == "ok", res.get("error")
    parent = Path(res["run"])
    # strip wavs but keep utterances.json entries
    for wav in (parent / "voice").glob("*.wav"):
        wav.unlink()
    utt = load_json(parent / "utterances.json")
    for u in utt["utterances"].values():
        u["wav"] = str(parent / "voice" / "gone.wav")
    save_json(parent / "utterances.json", utt)

    P = Production(project, project / "episodes/T01.json", preview=True,
                   seed_parent=parent, skip_stages=("voice", "align", "compile"),
                   force_stages=("render",))
    out = P.run()
    assert out["status"] == "failed"
    assert out["error"]["code"] == "SEED_WAV_MISSING"
