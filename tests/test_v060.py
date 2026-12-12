"""0.6 animation control (contract 3.6): exposure, holds, key poses, arcs, cut policy, views, rig joints, secondary pass,
expressive keys, camera curves. Generic fixtures only; every check runs the production functions (frame_state, compose_svg,
director.make_plan, Production)."""
from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from test_v03 import _ctx, _matrix_chain, _shot, _state, add_puppet, puppet  # noqa: F401 (fixture)

STEP = 2000  # 48 kHz at 24 fps


def _tl(events=(), n=48, cuts=(), cues=None, fps=24):
    step = 48000 // fps
    cues = cues if cues is not None else [{"start_sample": i * step, "end_sample": (i + 1) * step, "viseme": "BD"[i % 2]} for i in range(n)]
    return {"samples_per_frame": step, "fps": fps, "black_from_frame": n, "total_frames": n, "events": list(events),
            "cuts": list(cuts), "captions": [], "blinks": {},
            "lines": [{"line_id": "L", "shot_id": "S", "speaker": "p", "start_sample": 0, "end_sample": n * step, "words": [], "mouth_cues": cues}],
            "shots": [{"shot_id": "S", "line_id": "L", "start_frame": 0, "end_frame": n}]}


def _plan(animation=None, actor=None, director=None, **shot_kw):
    a = actor or {"instance_id": "p", "rig": "puppet", "angle": "front", "x": 0.5, "ground_y": 0.85, "scale": 2.0,
                  "expression": "neutral", "pose": "neutral"}
    p = {"shots": [{"shot_id": "S", "actors": [a], "props": [], "speaker": "p", "focus": "p", **shot_kw}],
         "director": director or {"pose_tween_frames": 3}}
    if animation:
        p["animation"] = animation
    return p


def _ev(channel, value, a, b, target="p", **kw):
    return {"shot_id": "S", "channel": channel, "target": target, "value": value, "start_frame": a, "end_frame": b, **kw}


def _row(tl, plan, f):
    from storypipe.timeline import frame_state
    return frame_state(tl, plan, f)["actors"][0]


# ------------------------------------------------------------------ FR-006 exposure / holds (SCN-006)
def test_body_on_twos_keeps_lipsync_on_ones():
    tl = _tl([_ev("pose", "point_up", 4, 30)])
    plan = _plan({"exposure": {"body": 2}})
    rows = [_row(tl, plan, f) for f in range(4, 12)]
    for f0 in range(0, 8, 2):  # cells of two: both frames show the drawing of the first frame of the cell
        assert rows[f0]["pose"] == rows[f0 + 1]["pose"]
    assert rows[0]["pose"]["w"] < rows[2]["pose"]["w"] < rows[4]["pose"]["w"]
    assert [r["viseme"] for r in rows] == ["B", "D"] * 4  # lip-sync stays on ones
    assert rows[1]["exposed_from"] == 4 and "exposed_from" not in rows[0]


def test_exposure_cells_restart_at_a_cut_and_face_on_twos_is_explicit():
    tl = _tl([_ev("pose", "point_up", 2, 40)], cuts=[{"shot_id": "S", "index": 0, "start_frame": 5, "camera": "wide"}])
    plan = _plan({"exposure": {"body": 4, "face": 2}})
    assert _row(tl, plan, 3)["exposed_from"] == 0 and "exposed_from" not in _row(tl, plan, 4)
    r5, r6 = _row(tl, plan, 5), _row(tl, plan, 6)
    assert "exposed_from" not in r5 and r6["exposed_from"] == 5  # cell of the new set-up starts at the cut frame, not frame 4
    assert r5["pose"] != _row(tl, plan, 4)["pose"]
    # face on twos with cells from the cut (5-6, 7-8, 9-10): every cell shows its odd first frame ("D"); cells counted
    # from frame 0 would show "B" on frames 6 and 8
    assert [_row(tl, plan, f)["viseme"] for f in (6, 7, 8, 9)] == ["D", "D", "D", "D"]


def test_hold_channel_freezes_exactly_ten_frames():
    tl = _tl([_ev("pose", "point_up", 0, 40), _ev("hold", "body", 10, 20)])
    plan = _plan()
    held = [_row(tl, plan, f)["pose"] for f in range(10, 20)]
    assert all(h == held[0] for h in held)
    assert _row(tl, plan, 20)["pose"] != held[0] or _row(tl, plan, 9)["pose"] == held[0]
    assert _row(tl, plan, 9)["viseme"] != _row(tl, plan, 10)["viseme"]  # face keeps moving during a body hold


def test_legacy_plan_frame_states_unchanged_without_animation_block():
    from storypipe.timeline import frame_state
    tl = _tl([_ev("pose", "point_up", 4, 30), _ev("camera_zoom", 1.5, 6, 30, target=None, ease_frames=4)],
             cuts=[{"shot_id": "S", "index": 0, "start_frame": 12, "camera": "wide"}])
    a, b = _plan(), _plan({"exposure": {}})
    for f in range(0, 48):
        assert frame_state(tl, a, f) == frame_state(tl, b, f)


# ------------------------------------------------------------------ FR-007 keys (SCN-007)
KEYS = [{"pose": "neutral", "frames": 3, "kind": "anticipation", "tween": 2, "ease": "ease_out"},
        {"pose": "point_up", "frames": 2, "kind": "switch", "tween": 0},
        {"pose": "point_up", "frames": 1, "kind": "impact", "tween": 0},
        {"pose": "neutral", "frames": 6, "kind": "recovery", "tween": 4, "ease": "ease_in_out"}]


def test_each_key_lands_on_its_frame_and_tween0_is_an_exact_change():
    tl = _tl([_ev("clip", "act", 10, 22, keys=KEYS, end="hold")])
    plan = _plan()
    starts = {10: 0, 13: 1, 15: 2, 16: 3}
    for f, ki in starts.items():
        assert _row(tl, plan, f)["pose"]["key"] == ki
    assert _row(tl, plan, 13)["pose"] == {"from": "neutral", "to": "point_up", "w": 1.0, "key": 1, "kind": "switch"}
    rec = [_row(tl, plan, f)["pose"]["w"] for f in range(16, 21)]
    assert rec == sorted(rec) and rec[-1] == 1.0
    # end hold: the last key stays after the clip (no snap back, no blend to rest)
    for f in (22, 30, 47):
        p = _row(tl, plan, f)["pose"]
        assert p["to"] == "neutral" and p["w"] == 1.0 and p.get("held")


def test_clip_end_hold_keeps_last_key_pose_not_rest():
    keys = [{"pose": "neutral", "frames": 2}, {"pose": "point_up", "frames": 3, "tween": 1}]
    tl = _tl([_ev("clip", "c", 5, 10, keys=keys, end="hold")])
    p = _row(tl, _plan(), 20)["pose"]
    assert (p["from"], p["to"], p["w"]) == ("point_up", "point_up", 1.0)
    tl2 = _tl([_ev("clip", "c", 5, 10, keys=keys)])  # legacy end: blends back to the resting pose
    assert _row(tl2, _plan(), 20).get("pose", {}).get("to", "neutral") == "neutral"


def test_key_swaps_at_key_change_drawings_on_first_transition_frame():
    from storypipe import rigmotion as rm
    a, b = {"hands": {"right_hand": "fist"}}, {"hands": {"right_hand": "point"}, "torso": 10}
    assert rm.blend(a, b, 0.25)["hands"] == {"right_hand": "fist"}  # legacy: switches at w >= 0.5
    assert rm.blend(a, b, 0.25, swap_at_key=True)["hands"] == {"right_hand": "point"}
    tl = _tl([_ev("pose", "point_up", 4, 30)])
    assert _row(tl, _plan({"key_swaps": "at_key"}), 4)["pose"]["swap"] == "at_key"


def test_plan_keys_are_validated_by_the_director(puppet):
    from storypipe.director import make_plan
    from storypipe.errors import StoryPipeError
    p, lib = _ctx(puppet)
    ep = _episode(puppet, events=[{"at": {"line_id": "L1", "edge": "start"}, "channel": "clip", "target": "h", "value": "act",
                                   "keys": [{"pose": "point_up", "frames": 2, "kind": "bounce"}]}])
    with pytest.raises(StoryPipeError) as e:
        make_plan(ep, p, lib)
    assert e.value.code == "CLIP_KEYS"


# ------------------------------------------------------------------ FR-008 arcs / easing / cut leaks (SCN-008)
def test_arc_bends_the_root_path_and_keeps_exact_endpoints():
    from storypipe import rigmotion as rm
    a, b = {"root": [0, 0]}, {"root": [100, 0]}
    straight = rm.blend(a, b, 0.5)["root"]
    arc = rm.blend(a, b, 0.5, via=[0, -40])["root"]
    assert straight == [50.0, 0.0] and arc[0] == pytest.approx(50.0) and arc[1] == pytest.approx(-20.0)
    assert rm.blend(a, b, 1.0, via=[0, -40])["root"] == pytest.approx([100.0, 0.0])
    assert rm.blend(a, b, 0.0, via=[0, -40])["root"] == [0, 0]
    # timing is separate from space: ease_in is slow first, ease_out fast first, both exact at the ends
    assert rm.ease(0.5, "ease_in") == 0.25 and rm.ease(0.5, "ease_out") == 0.75
    assert rm.ease(1.0, "ease_in") == rm.ease(1.0, "ease_out") == 1.0


def test_cut_policy_snap_completes_a_transition_at_the_cut():
    ev = [_ev("pose", "point_up", 4, 30)]
    cuts = [{"shot_id": "S", "index": 0, "start_frame": 5, "camera": "wide"}]
    tl = _tl(ev, cuts=cuts)
    assert _row(tl, _plan(), 5)["pose"]["w"] < 1.0  # legacy: continuity of action across the cut
    assert _row(tl, _plan({"cut_policy": "snap"}), 5)["pose"]["w"] == 1.0
    assert _row(tl, _plan({"cut_policy": "snap"}), 4)["pose"]["w"] < 1.0  # before the cut the tween is unchanged


def test_arc_key_moves_a_hand_landmark_off_the_straight_line(puppet):
    from storypipe.compose import anchor_world, pose_actor
    p, lib = _ctx(puppet)
    m = json.loads((puppet / "library/manifest.json").read_text())
    m["rigs"]["puppet"]["poses"]["step_r"] = {"root": [60, 0]}
    (puppet / "library/manifest.json").write_text(json.dumps(m))
    from storypipe.library import Library
    Library(puppet / "library").write_index()
    p, lib = _ctx(puppet)
    sh = _shot()

    def hand(w, via=None):
        st = _state(pose={"from": "neutral", "to": "step_r", "w": w, **({"via": via} if via else {})})
        info = pose_actor(ET.Element("g"), sh["actors"][0], st["actors"][0], "t", p, lib, None)
        return anchor_world(info, "right_hand")[:2]
    h0, h1 = hand(0.0), hand(1.0)
    mid_straight, mid_arc = hand(0.5), hand(0.5, via=[0, -50])
    assert mid_straight[1] == pytest.approx((h0[1] + h1[1]) / 2, abs=0.01)
    assert mid_arc[1] < mid_straight[1] - 20  # lifted on the arc (y down)
    assert hand(1.0, via=[0, -50]) == pytest.approx(h1)


# ------------------------------------------------------------------ FR-009 independent views (SCN-009)
def _views_rig(root: Path):
    add_puppet(root)
    m = json.loads((root / "library/manifest.json").read_text())
    r = m["rigs"]["puppet"]
    r["view_combinations"] = {"front": ["three_quarter_right"], "three_quarter_right": ["front", "profile_right"]}
    r["skeleton"]["necks"] = {"front": [150, 175], "three_quarter_right": [150, 175], "profile_right": [150, 175]}
    (root / "library/manifest.json").write_text(json.dumps(m))
    from storypipe.library import Library
    Library(root / "library").write_index()


def test_head_view_transplants_the_other_views_head_at_the_neck(project):
    from storypipe.compose import compose_svg, pose_actor
    _views_rig(project)
    p, lib = _ctx(project)
    sh = _shot()
    st = _state(view={"body": "front", "head": "three_quarter_right"})
    info = pose_actor(ET.Element("g"), sh["actors"][0], st["actors"][0], "t", p, lib, None)
    assert info["angle"] == "front" and info["head_view"] == "three_quarter_right"
    svg = compose_svg(sh, st, {"zoom": 1.0, "tx": 0, "ty": 0}, p, lib)
    root = ET.fromstring(svg)
    # the head shape comes from the mirrored 3/4 drawing: its world x is mirrored about the canvas centre, at the same height
    ell = [(e, m) for e, m in _matrix_chain(root, lambda e: e.tag.endswith("ellipse") and e.get("rx") == "80")]
    assert len(ell) == 1
    from storypipe.rigmotion import apply
    e, mat = ell[0]
    cx, cy = apply(mat, float(e.get("cx")), float(e.get("cy")))
    st_front = _state()
    root_f = ET.fromstring(compose_svg(sh, st_front, {"zoom": 1.0, "tx": 0, "ty": 0}, p, lib))
    ef, mf = [(e, m) for e, m in _matrix_chain(root_f, lambda e: e.tag.endswith("ellipse") and e.get("rx") == "80")][0]
    fx, fy = apply(mf, float(ef.get("cx")), float(ef.get("cy")))
    assert cy == pytest.approx(fy, abs=0.01)  # registered at the neck: no jump in height or size
    assert abs(mat[0]) == pytest.approx(abs(mf[0]), abs=1e-4)
    assert mat[0] * mf[0] < 0  # the 3/4 right drawing is the mirrored art: anatomical side follows that view
    # body stays the front drawing: torso unchanged
    tor = lambda r: [m for e, m in _matrix_chain(r, lambda e: (e.get("id") or "").endswith("b_torso"))][0]
    assert tor(root) == tor(root_f)


def test_head_leads_the_body_turn_and_unlisted_combinations_fail_before_render(project):
    from storypipe.director import make_plan
    from storypipe.errors import StoryPipeError
    from storypipe.timeline import view_of
    a = {"instance_id": "p", "angle": "front"}
    evs = [_ev("view", "head:three_quarter_right", 4, 48), _ev("view", "body:three_quarter_right", 6, 48)]
    assert view_of(a, []) is None
    assert view_of(a, evs[:1]) == {"body": "front", "head": "three_quarter_right"}
    assert view_of(a, evs) == {"body": "three_quarter_right", "head": "three_quarter_right"}
    _views_rig(project)
    p, lib = _ctx(project)
    ep = _episode(project, events=[{"at": {"line_id": "L1", "edge": "start"}, "channel": "view", "target": "h", "value": "head:profile_right"}])
    with pytest.raises(StoryPipeError) as e:
        make_plan(ep, p, lib)
    assert e.value.code == "VIEW_COMBINATION"
    ep = _episode(project, events=[{"at": {"line_id": "L1", "edge": "start"}, "channel": "view", "target": "h", "value": "head:back"}])
    with pytest.raises(StoryPipeError) as e:
        make_plan(ep, p, lib)
    assert e.value.code == "MISSING_VIEW"


# ------------------------------------------------------------------ FR-010 rig 2.0 joints (SCN-010)
def _joint_rig(root: Path, nested=True):
    add_puppet(root)
    m = json.loads((root / "library/manifest.json").read_text())
    r = m["rigs"]["puppet"]
    body = Path(root / "library/rigs/puppet/front/base.svg").read_text()
    tie = '<g id="tie"><path d="M150 180 L150 240" stroke="#a00" stroke-width="8"/></g>'
    body = body.replace('<g id="head"', tie + '<g id="head"')
    if nested:  # a part nested inside the head part (earring drop) with its own pivot
        body = body.replace('<g id="earring"><circle cx="20" cy="20" r="6" fill="gold"/></g>',
                            '<g id="earring"><g id="drop"><circle cx="20" cy="40" r="4" fill="gold"/></g></g>')
    Path(root / "library/rigs/puppet/front/base.svg").write_text(body)
    r.pop("attachments", None)
    r["skeleton"]["joints"] = {"tie": {"part": "tie", "parent": "upper", "pivot": {"front": [150, 180]}}}
    r["poses"]["swing"] = {"joints": {"tie": 20}, "head": 8}
    if nested:
        r["skeleton"]["joints"]["drop"] = {"part": "drop", "parent": "head", "pivot": {"front": [20, 34]}}
        r["poses"]["swing"]["joints"]["drop"] = {"rot": -30}
    (root / "library/manifest.json").write_text(json.dumps(m))
    from storypipe.library import Library
    Library(root / "library").write_index()


def test_joint_hierarchy_rotates_about_pivots_without_double_transform(project):
    from storypipe.compose import compose_svg
    from storypipe.rigmotion import R, apply, mul
    _joint_rig(project)
    p, lib = _ctx(project)
    assert lib.validate()["status"] == "pass", lib.validate()["errors"]
    sh = _shot()
    cam = {"zoom": 1.0, "tx": 0, "ty": 0}

    def world(svg, pid, x, y):
        root = ET.fromstring(svg)
        el, m = [(e, m) for e, m in _matrix_chain(root, lambda e: (e.get("id") or "").endswith("b_" + pid))][0]
        return apply(m, x, y)
    rest = compose_svg(sh, _state(), cam, p, lib)
    sw = compose_svg(sh, _state(pose={"from": "swing", "to": "swing", "w": 1.0}), cam, p, lib)
    # tie: the pivot stays put (sibling part, parent upper = identity torso here), the free end swings by 20 degrees
    assert world(sw, "tie", 150, 180) == pytest.approx(world(rest, "tie", 150, 180), abs=1e-3)
    end_r, end_s = world(rest, "tie", 150, 240), world(sw, "tie", 150, 240)
    piv = world(rest, "tie", 150, 180)
    ang = math.degrees(math.atan2(end_s[1] - piv[1], end_s[0] - piv[0]) - math.atan2(end_r[1] - piv[1], end_r[0] - piv[0]))
    assert ang == pytest.approx(20.0, abs=0.01)
    # drop (nested in the head part): head rotation + its own -30 deg about its pivot, applied exactly once
    head_el = lambda svg: [(e, m) for e, m in _matrix_chain(ET.fromstring(svg), lambda e: (e.get("id") or "").endswith("b_head"))][0]
    _, hm_rest = head_el(rest)
    _, hm_sw = head_el(sw)
    drop_rest = world(rest, "drop", 20, 40)
    # expected: the head's own placement (translate/scale) inside the composed head matrix, then the joint about its pivot
    expect = apply(mul(hm_sw, R(-30, 20, 34)), 20, 40)
    assert world(sw, "drop", 20, 40) == pytest.approx(expect, abs=1e-3)
    assert world(sw, "drop", 20, 40) != pytest.approx(drop_rest, abs=0.5)


def test_rig_without_joints_renders_byte_identical(project):
    from storypipe.compose import compose_svg
    add_puppet(project)
    p, lib = _ctx(project)
    sh = _shot()
    st = _state(pose={"from": "neutral", "to": "point_up", "w": 0.5})
    a = compose_svg(sh, st, {"zoom": 1.0, "tx": 0, "ty": 0}, p, lib)
    m = json.loads((project / "library/manifest.json").read_text())
    m["rigs"]["puppet"]["skeleton"]["joints"] = {}
    (project / "library/manifest.json").write_text(json.dumps(m))
    from storypipe.library import Library
    Library(project / "library").write_index()
    p, lib = _ctx(project)
    assert compose_svg(sh, st, {"zoom": 1.0, "tx": 0, "ty": 0}, p, lib) == a


def test_joint_validation_rejects_cycles_unknown_parents_and_secondary_hands():
    from storypipe.rigmotion import validate_rig
    sk = {"hip": [150, 285], "neck": [150, 175], "limbs": {"right_arm": {"hand": "right_hand"}},
          "joints": {"a": {"parent": "b", "pivot": [0, 0]}, "b": {"parent": "a", "pivot": [0, 0]},
                     "c": {"parent": "nowhere"}, "right_hand": {"parent": "upper", "secondary": {"driver": "torso"}}}}
    errs = " | ".join(validate_rig({"skeleton": sk, "poses": {"neutral": {}}, "angles": {}}))
    assert "joint cycle" in errs and "parent nowhere" in errs and "a hand cannot be a secondary joint" in errs


# ------------------------------------------------------------------ FR-011 secondary pass (SCN-011)
SEC = {"joints": {"tie": {"driver": "torso", "gain": 1.5, "delay": 2, "decay": 2.0, "max_deg": 30}}, "facing": 0,
       "poses": {"neutral": {}, "lean": {"torso": 12}}}


def test_secondary_trails_the_main_motion_and_settles_to_rest():
    actor = {"instance_id": "p", "rig": "puppet", "angle": "front", "x": 0.5, "ground_y": 0.85, "scale": 2.0,
             "expression": "neutral", "pose": "neutral", "secondary": SEC}
    tl = _tl([_ev("pose", "lean", 10, 40)])
    on, off = _plan({"secondary": True}, actor=actor), _plan(actor=actor)
    rows_on = [_row(tl, on, f) for f in range(48)]
    rows_off = [_row(tl, off, f) for f in range(48)]
    for a, b in zip(rows_on, rows_off):  # main pass identical with or without the secondary layer
        assert {k: v for k, v in a.items() if k != "secondary"} == b
    sec = [r.get("secondary", {}).get("tie", 0.0) for r in rows_on]
    first_main, first_sec = 10, next(i for i, v in enumerate(sec) if v)
    assert first_sec == first_main + 2  # delayed by `delay` frames after the driver starts moving
    assert min(sec) < -1.0  # follows through against the lean
    assert all(v == 0.0 for v in sec[30:40])  # the driver is still (held lean): back at rest, no endless wobble


def test_secondary_history_does_not_cross_a_cut():
    actor = {"instance_id": "p", "rig": "puppet", "angle": "front", "x": 0.5, "ground_y": 0.85, "scale": 2.0,
             "expression": "neutral", "pose": "neutral", "secondary": SEC}
    tl = _tl([_ev("pose", "lean", 10, 40)], cuts=[{"shot_id": "S", "index": 0, "start_frame": 14, "camera": "wide"}])
    plan = _plan({"secondary": True}, actor=actor)
    assert "secondary" not in _row(tl, plan, 14)  # the first frame of a set-up has no history from the previous one


def test_secondary_joint_rotates_in_compose(project):
    from storypipe.compose import compose_svg
    _joint_rig(project, nested=False)
    p, lib = _ctx(project)
    sh = _shot()
    cam = {"zoom": 1.0, "tx": 0, "ty": 0}
    a = compose_svg(sh, _state(), cam, p, lib)
    b = compose_svg(sh, _state(secondary={"tie": 12.0}), cam, p, lib)
    assert a != b
    ida = lambda s: {e.get("id") for e in ET.fromstring(s).iter() if e.get("id")}
    assert ida(a) == ida(b)


# ------------------------------------------------------------------ FR-012 expressive keys (SCN-012)
def test_moving_hold_drifts_to_its_offset_and_head_squash_is_local(project):
    keys = [{"pose": "point_up", "frames": 10, "tween": 2, "kind": "impact", "moving_hold": {"torso": 3, "head": -4}}]
    tl = _tl([_ev("clip", "c", 0, 10, keys=keys, end="hold")])
    plan = _plan()
    drift = [(_row(tl, plan, f)["pose"].get("drift") or {}).get("torso", 0) for f in range(0, 10)]
    assert drift[:2] == [0, 0] and drift[-1] == pytest.approx(3.0) and drift == sorted(drift)
    assert _row(tl, plan, 30)["pose"]["drift"] == {"torso": 3.0, "head": -4.0}  # the held end keeps the drift (no snap)
    from storypipe import rigmotion as rm
    b = rm.blend({"head_scale": [1, 1]}, {"head_scale": [1.2, 0.8]}, 0.5)
    assert b["head_scale"] == pytest.approx([1.1, 0.9])
    from storypipe.compose import compose_svg
    add_puppet(project)
    m = json.loads((project / "library/manifest.json").read_text())
    m["rigs"]["puppet"]["poses"]["squash_head"] = {"head_scale": [1.25, 0.8]}
    (project / "library/manifest.json").write_text(json.dumps(m))
    from storypipe.library import Library
    Library(project / "library").write_index()
    p, lib = _ctx(project)
    sh = _shot()
    cam = {"zoom": 1.0, "tx": 0, "ty": 0}
    st = _state(pose={"from": "squash_head", "to": "squash_head", "w": 1.0})
    sq, rest = ET.fromstring(compose_svg(sh, st, cam, p, lib)), ET.fromstring(compose_svg(sh, _state(), cam, p, lib))
    tor = lambda r: [m for e, m in _matrix_chain(r, lambda e: (e.get("id") or "").endswith("b_torso"))][0]
    head = lambda r: [m for e, m in _matrix_chain(r, lambda e: (e.get("id") or "").endswith("b_head"))][0]
    assert tor(sq) == tor(rest) and head(sq) != head(rest)


# ------------------------------------------------------------------ FR-013 camera (SCN-013)
def test_zoom_curve_cut_policy_and_persist():
    from storypipe.timeline import frame_state
    cuts = [{"shot_id": "S", "index": 0, "start_frame": 20, "camera": "wide"}]
    z = lambda ev, anim, f: frame_state(_tl([ev], cuts=cuts), _plan(anim), f)["zoom"]
    ev = _ev("camera_zoom", 2.0, 10, 30, target=None, ease_frames=8, curve="ease_in")
    assert z(ev, None, 10) < z(ev, None, 14) < z(ev, None, 18) <= 2.0
    assert z(ev, None, 14) - 1.0 < 0.5  # ease_in: slow start
    assert z(ev, None, 22) == pytest.approx(2.0)  # legacy: zoom carries over the cut
    assert z(ev, {"cut_policy": "snap"}, 22) == 1.0  # snap: the zoom belongs to its set-up
    assert z(dict(ev, persist=True), {"cut_policy": "snap"}, 22) == pytest.approx(2.0)
    assert z(dict(ev, persist=True), None, 40) == pytest.approx(2.0)  # persist also keeps it after the event window


# ------------------------------------------------------------------ plan contract 3.6, warnings, redaction
def _episode(root, events=(), animation=None):
    ep = json.loads((root / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.6"
    ep["cast"]["HOST"]["rig"] = "puppet"
    ep["cast"]["HOST"]["species"] = "human"
    ep["cast"]["HOST"].pop("character", None)
    ep["blocks"][0]["lines"][0].pop("pose", None)
    ep["blocks"][0]["lines"][0]["performance"] = "neutral"  # the puppet rig has no 'happy' eyes
    ep["blocks"][0]["shots"][0]["events"] = list(events)
    if animation:
        ep["animation"] = animation
    return ep


def test_contract_36_validates_and_resolves_animation(puppet):
    from storypipe.contract import load_schema
    from storypipe.director import make_plan
    import jsonschema
    ep = _episode(puppet, animation={"exposure": {"body": 2}, "cut_policy": "snap", "key_swaps": "at_key", "secondary": True},
                  events=[{"at": {"line_id": "L1", "edge": "start"}, "channel": "hold", "value": "body", "target": "h", "duration_frames": 4},
                          {"at": {"line_id": "L1", "edge": "start"}, "channel": "camera_zoom", "value": 1.3, "ease_frames": 3,
                           "curve": "ease_out", "persist": True}])
    ep["blocks"][0]["shots"][0]["exposure"] = {"face": 2}
    jsonschema.validate(ep, load_schema("episode_plan"))
    p, lib = _ctx(puppet)
    plan = make_plan(ep, p, lib)
    assert plan["animation"] == {"exposure": {"body": 2}, "cut_policy": "snap", "key_swaps": "at_key", "secondary": True}
    assert plan["shots"][0]["exposure"] == {"face": 2}
    legacy = make_plan(_episode(puppet), p, lib)
    assert "animation" not in legacy  # nothing set -> no animation block -> legacy resolution and frame hashes
    bad = _episode(puppet, animation={"exposure": {"legs": 2}})
    from storypipe.errors import StoryPipeError
    with pytest.raises(StoryPipeError):
        make_plan(bad, p, lib)


def test_list_order_shadowing_warns_and_channel_order_start_resolves_by_start():
    from storypipe.director import overlap_warnings
    from storypipe.timeline import frame_state
    ep = {"blocks": [{"shots": [{"id": "S", "events": [
        {"at": {"line_id": "L", "edge": "word_start", "word_index": 5}, "channel": "expression", "value": "extreme"},
        {"at": {"line_id": "L", "edge": "start"}, "channel": "expression", "value": "calm"}]}]}]}
    assert len(overlap_warnings(ep, {})) == 1 and overlap_warnings(ep, {"channel_order": "start"}) == []
    tl = _tl([_ev("expression", "extreme", 20, 40, index=0), _ev("expression", "calm", 5, 40, index=1)])
    assert frame_state(tl, _plan(), 25)["actors"][0]["eyes"] == "calm"  # legacy list order (Benchmark F F02.a6 pattern)
    assert frame_state(tl, _plan({"channel_order": "start"}), 25)["actors"][0]["eyes"] == "extreme"


def test_redaction_keeps_requirement_pins_but_masks_tokens():
    from storypipe.redact import redact_text
    assert redact_text("tokenizers==0.23.3", []) == "tokenizers==0.23.3"
    assert redact_text("tokenizers>=0.20", []) == "tokenizers>=0.20"
    assert redact_text("token=abcd1234efgh", []) == "token=[REDACTED]"
    assert redact_text("API_KEY: s3cr3tvalue", []) == "API_KEY=[REDACTED]"


# ------------------------------------------------------------------ E2E: 24 fps project, exposures, determinism (SCN-006 / NFR-001/2)
def test_24fps_production_with_exposure_keeps_audio_captions_and_is_deterministic(project, no_ml):
    from storypipe.produce import Production
    from storypipe.util import load_json
    base = Production(project, project / "episodes/T01.json", preview=True).run()
    assert base["status"] == "ok", base.get("error")
    pj = json.loads((project / "storypipe.project.json").read_text())
    pj["format"] = {"animation_fps": 24, "delivery_fps": 24}
    (project / "storypipe.project.json").write_text(json.dumps(pj))
    ep = json.loads((project / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.6"
    ep["animation"] = {"exposure": {"body": 2}}
    ep["blocks"][0]["shots"][0]["events"].append({"at": {"line_id": "L1", "edge": "start"}, "channel": "hold", "value": "all", "duration_frames": 10})
    (project / "episodes/T24.json").write_text(json.dumps(ep))
    r1 = Production(project, project / "episodes/T24.json", preview=True).run()
    r2 = Production(project, project / "episodes/T24.json", preview=True).run()
    assert r1["status"] == "ok" and r2["status"] == "ok", (r1.get("error"), r2.get("error"))
    t12, t24 = load_json(Path(base["run"]) / "timeline.json"), load_json(Path(r1["run"]) / "timeline.json")
    assert t24["fps"] == 24 and t24["samples_per_frame"] == 2000 and t12["samples_per_frame"] == 4000
    assert t24["speech_end_sample"] == t12["speech_end_sample"]  # no doubled audio / runtime
    assert [c["start_sample"] for c in t24["captions"]] == [c["start_sample"] for c in t12["captions"]]
    assert abs(t24["total_frames"] - 2 * t12["total_frames"]) <= 1
    assert load_json(Path(r1["run"]) / "frames.json") == load_json(Path(r2["run"]) / "frames.json")  # same frame keys twice
    v = load_json(Path(r1["run"]) / "verify.json")
    assert v["status"] == "pass", v


def test_composition_gate_all_06_features_through_production(project, no_ml):
    """Plan -> director -> timeline -> frame state -> compose -> render -> encode -> verify with every 0.6 feature at once."""
    from storypipe.library import Library
    from storypipe.produce import Production
    from storypipe.util import load_json
    _joint_rig(project, nested=False)
    m = json.loads((project / "library/manifest.json").read_text())
    r = m["rigs"]["puppet"]
    r["view_combinations"] = {"front": ["three_quarter_right"], "three_quarter_right": ["front"]}
    r["skeleton"]["joints"]["tie"]["secondary"] = {"driver": "torso", "gain": 1.2, "delay": 1, "decay": 2.0}
    r["poses"]["lean"] = {"torso": 10, "head": 4}
    (project / "library/manifest.json").write_text(json.dumps(m))
    Library(project / "library").write_index()
    keys = [{"pose": "neutral", "frames": 2, "kind": "anticipation", "tween": 1},
            {"pose": "lean", "frames": 3, "kind": "impact", "tween": 0},
            {"pose": "swing", "frames": 4, "kind": "recovery", "tween": 2, "ease": "ease_out", "via": [0, -10],
             "moving_hold": {"torso": 2}}]
    ep = _episode(project, animation={"exposure": {"body": 2}, "key_swaps": "at_key", "cut_policy": "snap", "secondary": True}, events=[
        {"at": {"line_id": "L1", "edge": "start"}, "channel": "clip", "target": "h", "value": "hook", "keys": keys, "end": "hold"},
        {"at": {"line_id": "L1", "edge": "start", "offset_frames": 2}, "channel": "view", "target": "h", "value": "head:three_quarter_right"},
        {"at": {"line_id": "L1", "edge": "start", "offset_frames": 4}, "channel": "view", "target": "h", "value": "body:three_quarter_right"},
        {"at": {"line_id": "L1", "edge": "end"}, "channel": "hold", "value": "body", "target": "h", "duration_frames": 3}])
    ep["blocks"][0]["shots"][0]["cuts"] = [{"at": {"line_id": "L1", "edge": "word_start", "word_index": 1}, "camera": "cu"}]
    (project / "episodes/T06.json").write_text(json.dumps(ep))
    res = Production(project, project / "episodes/T06.json", preview=True).run()
    assert res["status"] == "ok", res.get("error")
    run = Path(res["run"])
    plan, tl = load_json(run / "plan.json"), load_json(run / "timeline.json")
    assert plan["animation"]["secondary"] is True
    assert {e["channel"] for e in tl["events"]} >= {"clip", "view", "hold"}
    used = {a.get("asset_id") or a.get("id") for a in load_json(run / "provenance.json")["assets_used"]}
    assert "character/puppet/three_quarter_right/base" in used  # the turned head / body drawing is recorded in provenance
    fm = load_json(run / "review/frame_meta.json")["frames"]
    s1 = tl["shots"][0]
    meta = [fm[str(f)] for f in range(s1["start_frame"], s1["end_frame"])]
    assert all(mt["shot_id"] == "S1" for mt in meta)
    frames = load_json(run / "frames.json")["frames"]
    shot_frames = frames[s1["start_frame"]:s1["end_frame"]]
    assert len(set(shot_frames)) < len(shot_frames)  # body on twos + holds reuse identical frames (same cache key)
    assert load_json(run / "verify.json")["status"] == "pass"
