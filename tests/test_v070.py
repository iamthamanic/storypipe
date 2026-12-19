"""0.7 contacts, grips, walk, production landmarks and the completed animation quality suite (FR-014 to FR-022).
Generic fixtures; checks run the production path (director, timeline, compose, Production, animqa)."""
from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from conftest import SVG, w
from test_v03 import _ctx, _shot, _state, add_puppet

GRIPS = {"wrap": {"at": [60, 120], "type": "wrap", "hand_shapes": ["fist"], "sides": ["right_hand"], "rot_range": [-30, 30]},
         "pinch": {"at": [60, 40], "type": "pinch"}}


def _series(root: Path):
    """puppet host + cup with grips + room background with contact points + stepped walk cycle with planted feet."""
    add_puppet(root)
    lib = root / "library"
    m = json.loads((lib / "manifest.json").read_text())
    m["props"]["cup"]["views"]["front"]["grips"] = GRIPS
    m["backgrounds"]["room"]["contacts"] = {"establishing": {"table_edge": [420, 1500], "far": [40, 40]}}
    r = m["rigs"]["puppet"]
    for v in ("a", "b"):
        w(lib / f"rigs/puppet/legs_{v}.svg", SVG.format(vb="0 0 300 460", body=f'<path d="M110 280 L{150 if v == "a" else 170} 420" stroke="#223" stroke-width="20"/>'))
    r["parts"] = {"legs": {"a": "rigs/puppet/legs_a.svg", "b": "rigs/puppet/legs_b.svg"}}
    r["cycles"] = {"walk": {"part": "legs", "variants": ["a", "b"], "phase_frames": 3, "travel": "stepped", "stride_px": 30,
                            "feet": {"a": {"left_foot": [130, 430], "right_foot": [175, 410]},
                                     "b": {"left_foot": [120, 410], "right_foot": [170, 430]}},
                            "plant": {"a": "left_foot", "b": "right_foot"}}}
    r["anchors"] = {"earring_pt": {"part": "head", "at": {"front": [180, 60]}}}
    r["construction"] = {"sides": {"earring_pt": "left"}}
    (lib / "manifest.json").write_text(json.dumps(m))
    from storypipe.library import Library
    Library(lib).write_index()


def _ep(root, events=(), held=None, props=True):
    ep = json.loads((root / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.7"
    ep["cast"]["HOST"].update(rig="puppet", species="human")
    ep["cast"]["HOST"].pop("character", None)
    b = ep["blocks"][0]
    b["lines"][0].pop("pose", None)
    b["lines"][0]["performance"] = "neutral"
    b["props"] = ([{"id": "cup", "held_by": held} if held else {"id": "cup"}] if props else [])
    b["shots"][0]["events"] = list(events)
    p = root / "episodes/T07.json"
    p.write_text(json.dumps(ep))
    return p


def _produce(root, path):
    from storypipe.produce import Production
    res = Production(root, path, preview=True).run()
    assert res["status"] == "ok", res.get("error")
    return Path(res["run"])


def _meta(run):
    return json.loads((run / "review/frame_meta.json").read_text())


# ------------------------------------------------------------------ FR-017 landmarks (SCN-017)
def test_frame_meta_landmarks_match_the_composed_grip_and_camera(project, no_ml):
    _series(project)
    run = _produce(project, _ep(project, held={"actor": "h", "anchor": "right_hand", "grip": "wrap"}))
    meta = _meta(run)
    assert meta["schema_version"] == "1.1" and "landmarks_screen" in meta["coordinates"]
    m0 = meta["frames"]["0"]
    lm, ps = m0["landmarks"], m0["prop_states"]["cup"]
    assert ps["mode"] == "held" and ps["grip"] == "wrap"
    assert lm["prop:cup"] == pytest.approx(lm["h:right_hand"][:2], abs=0.01)  # the grip point sits on the hand anchor
    for k in ("h:hip", "h:neck", "h:ground", "h:earring_pt"):
        assert k in lm
    from storypipe.compose import to_screen
    cam = m0["camera"]
    sx, sy = to_screen(cam, 1080, 1920, *lm["h:hip"])
    k = meta["width"] / 1080
    assert m0["landmarks_screen"]["h:hip"] == pytest.approx([sx * k, sy * k], abs=0.02)
    # the non-skeleton guest has a ground point but no invented joints
    assert "g:ground" in lm and "g:hip" not in lm


# ------------------------------------------------------------------ FR-014 grips (SCN-014)
def test_grip_checks_find_the_wrong_hand_shape_in_the_frames_it_is_shown(project, no_ml):
    from storypipe.animqa import grip_checks
    _series(project)
    ev = [{"at": {"line_id": "L1", "edge": "word_start", "word_index": 1}, "channel": "hand", "target": "h", "value": "right:fist"}]
    run = _produce(project, _ep(project, ev, held={"actor": "h", "anchor": "right_hand", "grip": "wrap"}))
    fm = _meta(run)["frames"]
    g = grip_checks(fm)
    item = next(i for i in g["items"] if i["grip"] == "wrap")
    bad = {v["frame"] for v in item["violations"]}
    fist = {int(f) for f, m in fm.items() if (m.get("hand_shapes") or {}).get("h:right_hand") == "fist"}
    assert fist and bad and not (bad & fist)  # only frames without the fist violate; the fist frames pass
    assert item["status"] == "fail"
    # a grip without rules is never a pass
    assert grip_checks({"0": {"prop_states": {"cup": {"mode": "held", "actor": "h", "anchor": "right_hand", "grip": "pinch"}}}})["items"][0]["status"] == "not_evaluated"


def test_unknown_grip_fails_at_plan_time(project):
    from storypipe.director import make_plan
    from storypipe.errors import StoryPipeError
    _series(project)
    p, lib = _ctx(project)
    ep = json.loads(_ep(project, [{"at": {"line_id": "L1", "edge": "start"}, "channel": "prop", "target": "cup",
                                   "value": "hold:h:right_hand:handle"}]).read_text())
    with pytest.raises(StoryPipeError) as e:
        make_plan(ep, p, lib)
    assert e.value.code == "PROP_GRIP"


# ------------------------------------------------------------------ FR-015 contact phases (SCN-015)
def test_contact_phase_is_measured_per_frame_against_its_target(project, no_ml):
    from storypipe.animqa import contact_checks
    _series(project)
    ev = [{"at": {"line_id": "L1", "edge": "start"}, "channel": "contact", "target": "h", "value": "right_hand@prop:cup",
           "tolerance_px": 1, "kind": "carry"},
          {"at": {"line_id": "L1", "edge": "start"}, "channel": "contact", "target": "h", "value": "right_hand@bg:far",
           "tolerance_px": 5, "kind": "touch"}]
    run = _produce(project, _ep(project, ev, held={"actor": "h", "anchor": "right_hand"}))
    tl = json.loads((run / "timeline.json").read_text())
    res = contact_checks(tl, _meta(run)["frames"])
    carry, far = res["items"]
    assert carry["status"] == "pass" and carry["measured_frames"] > 0  # held prop: grip on the hand every frame
    assert far["status"] == "fail" and far["violations"][0]["distance_px"] > 100


# ------------------------------------------------------------------ FR-016 walk (SCN-016)
def _walk_meta(project, stepped=True):
    from storypipe.compose import actor_landmarks, planted_foot, pose_actor
    from storypipe.timeline import frame_state
    if not stepped:
        m = json.loads((project / "library/manifest.json").read_text())
        m["rigs"]["puppet"]["cycles"]["walk"].pop("travel")
        (project / "library/manifest.json").write_text(json.dumps(m))
        from storypipe.library import Library
        Library(project / "library").write_index()
    p, lib = _ctx(project)
    sh = _shot(angle="profile_right")
    tl = {"samples_per_frame": 4000, "black_from_frame": 30, "total_frames": 30, "captions": [], "blinks": {}, "cuts": [],
          "lines": [], "shots": [{"shot_id": "S", "start_frame": 0, "end_frame": 30}],
          "events": [{"shot_id": "S", "channel": "body", "target": "p", "value": "walk", "start_frame": 0, "end_frame": 24}]}
    plan = {"shots": [sh]}
    out = {}
    for f in range(30):
        st = frame_state(tl, plan, f)
        info = pose_actor(ET.Element("g"), sh["actors"][0], st["actors"][0], "t", p, lib, None)
        out[str(f)] = {"landmarks": {f"p:{k}": v for k, v in actor_landmarks(info).items()},
                       **({"planted": {"p": planted_foot(info)}} if planted_foot(info) else {})}
    return out


def test_stepped_walk_keeps_the_planted_foot_and_the_arrival(project):
    from storypipe.animqa import foot_slide
    _series(project)
    seg = [{"shot_id": "S", "setup": 0, "start": 0, "end": 29}]
    fm = _walk_meta(project)
    fs = foot_slide(fm, seg)
    assert fs["items"] and all(i["status"] == "pass" and i["drift_px"] == 0 for i in fs["items"])
    xs = [fm[str(f)]["landmarks"]["p:ground"][0] for f in range(30)]
    assert xs[23] == xs[29]  # finished walk stays at the arrival point (no snap back)
    assert len({round(x, 3) for x in xs[:24]}) == 8  # one stride per 3-frame phase


def test_continuous_walk_slides_the_planted_foot(project):
    from storypipe.animqa import foot_slide
    _series(project)
    fs = foot_slide(_walk_meta(project, stepped=False), [{"shot_id": "S", "setup": 0, "start": 0, "end": 23}])
    assert any(i["status"] == "fail" for i in fs["items"])  # legacy continuous travel: measured, reported, not hidden


# ------------------------------------------------------------------ FR-018 inspector / onions / flipbooks (SCN-018)
def test_selection_onions_and_flipbooks_respect_cuts_and_report_missing_frames(tmp_path):
    from PIL import Image
    from storypipe.animqa import flipbook, onion_triplets, render_onion_triplets, setup_segments
    tl = {"total_frames": 20, "black_from_frame": 20, "shots": [{"shot_id": "S", "start_frame": 0, "end_frame": 20}],
          "cuts": [{"shot_id": "S", "index": 0, "start_frame": 8}], "events": [{"shot_id": "S", "index": 3, "start_frame": 5, "end_frame": 11}]}
    segs = setup_segments(tl)
    assert [(s["start"], s["end"]) for s in segs] == [(0, 7), (8, 19)]
    assert [(s["start"], s["end"]) for s in setup_segments(tl, event="S#3")] == [(5, 7), (8, 10)]
    trips = onion_triplets(segs)
    t8 = next(t for t in trips if t["curr"] == 8)
    assert t8["prev"] == [] and next(t for t in trips if t["curr"] == 7)["next"] == []  # never across the cut
    paths = {}
    for f in range(20):
        if f == 12:
            continue  # one missing cache file
        p = tmp_path / f"{f}.png"
        Image.new("RGB", (40, 60), (f * 10, 0, 0)).save(p)
        paths[f] = str(p)
    r = render_onion_triplets(trips, paths, tmp_path / "o", limit=40)
    assert {m["curr"] for m in r["missing"]} == {11, 12, 13}
    assert all(Path(x["onion"]).is_file() for x in r["written"])
    fb = flipbook(segs, paths, tmp_path / "f", 24)
    assert fb[0]["missing_frames"] == [] and Path(fb[0]["loop"]).is_file()
    assert fb[1]["missing_frames"] == [12] and "loop" not in fb[1]  # a gap never becomes a shorter loop


# ------------------------------------------------------------------ FR-019 off-peg (SCN-019)
def test_registration_removes_rigid_translation_but_keeps_a_shape_change(tmp_path):
    from PIL import Image, ImageDraw
    from storypipe.animqa import register_pair

    def frame(path, x, y, r=12):
        im = Image.new("RGB", (200, 200), "black")
        ImageDraw.Draw(im).ellipse([x - r, y - r * 2, x + r, y + r * 2], fill="white")
        im.save(path)
    frame(tmp_path / "a.png", 60, 80)
    frame(tmp_path / "b.png", 90, 95)
    frame(tmp_path / "c.png", 90, 95, r=18)
    paths = {0: str(tmp_path / "a.png"), 1: str(tmp_path / "b.png"), 2: str(tmp_path / "c.png")}
    fm = {"0": {"landmarks_screen": {"x:c": [60, 80]}}, "1": {"landmarks_screen": {"x:c": [90, 95]}},
          "2": {"landmarks_screen": {"x:c": [90, 95]}}}
    rigid = register_pair(paths, fm, 0, 1, "x:c", None, tmp_path / "r")
    shape = register_pair(paths, fm, 0, 2, "x:c", None, tmp_path / "r")
    assert rigid["registration"]["dx"] == -30 and rigid["changed_px_before"] > 500 and rigid["changed_px_after"] < 30
    assert shape["changed_px_after"] > 300  # contour change survives registration
    assert register_pair(paths, fm, 0, 1, "x:missing", None, tmp_path / "r")["status"] == "not_evaluated"


# ------------------------------------------------------------------ FR-020 / FR-021 staging and construction (SCN-020/021)
def test_prop_over_face_allows_inserts_and_laterality_is_per_view():
    from storypipe.animqa import prop_over_face
    from storypipe.construction import laterality_checks
    fm = {"0": {"heads": {"h": [0, 0, 100, 100]}, "props": {"cup": [10, 10, 90, 90]}, "prop_states": {"cup": {"actor": "h"}},
                "camera": {"mode": "group"}},
          "1": {"heads": {"h": [0, 0, 100, 100]}, "props": {"cup": [10, 10, 90, 90]}, "prop_states": {"cup": {"actor": "h"}},
                "camera": {"mode": "prop"}}}
    hits = prop_over_face(fm)["items"]
    assert [h["frame"] for h in hits] == [0]
    rigs = {"r": {"construction": {"sides": {"ear": "left"}}}}
    plan = {"shots": [{"shot_id": "A", "actors": [{"instance_id": "h", "rig": "r", "angle": "front"}]},
                      {"shot_id": "B", "actors": [{"instance_id": "h", "rig": "r", "angle": "back"}]},
                      {"shot_id": "C", "actors": [{"instance_id": "h", "rig": "r", "angle": "profile_right"}]}]}
    meta = {"0": {"shot_id": "A", "landmarks": {"h:ear": [120, 50], "h:neck": [100, 80]}},
            "1": {"shot_id": "B", "landmarks": {"h:ear": [120, 50], "h:neck": [100, 80]}},
            "2": {"shot_id": "C", "landmarks": {"h:ear": [120, 50], "h:neck": [100, 80]}}}
    res = laterality_checks(rigs, plan, meta)
    assert [i["status"] for i in res["items"]] == ["pass", "fail", "not_evaluated"]  # back view: viewer's right = actor's right
    assert res["status"] == "fail"
    res2 = laterality_checks(rigs, {"shots": plan["shots"][::2]}, {"0": meta["0"], "2": meta["2"]})
    assert res2["status"] == "partial"  # one pass + one unmeasurable view is never a full pass


# ------------------------------------------------------------------ FR-018/020/021/022 through animqa on real runs (SCN-022)
def _manifest_sha(run):
    return hashlib.sha256((run / "run_manifest.json").read_bytes()).hexdigest()


def test_animqa_suite_and_side_by_side_on_two_runs_with_different_timing(project, no_ml):
    from storypipe.animqa import analyze_run
    _series(project)
    run_a = _produce(project, _ep(project, held={"actor": "h", "anchor": "right_hand", "grip": "wrap"}))
    ep = json.loads((project / "episodes/T07.json").read_text())
    ep["blocks"][0]["lines"][0]["after_pause_ms"] = 900  # longer first shot, same words
    (project / "episodes/T07.json").write_text(json.dumps(ep))
    run_b = _produce(project, project / "episodes/T07.json")
    before = (_manifest_sha(run_a), _manifest_sha(run_b))
    rep = analyze_run(run_a, flip=True, register="h:hip", compare_with=run_b, shot="S1")
    out = Path(rep["outputs_root"])
    assert run_a not in out.parents  # outputs outside the immutable run
    assert rep["grips"]["status"] == "evaluated" and rep["laterality"]["status"] in ("pass", "fail")
    assert rep["laterality"]["items"][0]["measured"] == "left"  # earring anchor right of the neck on screen = anatomical left
    assert rep["foot_slide"]["status"] == "not_evaluated"  # nobody walks: no plant data, no pass
    assert rep["flipbook"] and Path(rep["flipbook"][0].get("loop", "")).is_file(), json.dumps(rep["flipbook"])[:600]
    assert rep["off_peg"] and rep["off_peg"][0]["status"] == "evaluated"
    sbs = rep["side_by_side"]
    s1 = next(s for s in sbs["shots"] if s["shot_id"] == "S1")
    assert s1["basis"] == "word_anchors" and s1["length_note"] and Path(s1["sheet"]).is_file()
    assert all(p["status"] == "paired" for p in s1["pairs"][:-1])
    assert all(p["frame_b"] == p["frame_a"] for p in s1["pairs"] if p["status"] == "paired" and p["frame_a"] < 5)
    assert (_manifest_sha(run_a), _manifest_sha(run_b)) == before
    md = (out / "animqa.md").read_text()
    assert "grips:" in md and "not_evaluated" in md
