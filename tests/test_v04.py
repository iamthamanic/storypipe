"""StoryPipe 0.4: outfits on a base rig, drawing changes (sit / walk cycle), interaction clips, prop interaction
(hold / release / throw without jumps), gaze, sfx bus with audibility check, cuts inside a line (multiple shots per line),
squash/stretch/smear, overshoot easing, eased zoom, contract 3.3. Generic fixture rig only (no series data)."""
from __future__ import annotations

import json
import re
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

from conftest import SVG, w
from test_v03 import _ctx, _shot, _state, add_puppet

NS = "{http://www.w3.org/2000/svg}"


def add_v04(root: Path):
    add_puppet(root)
    lib = root / "library"
    m = json.loads((lib / "manifest.json").read_text())
    r = m["rigs"]["puppet"]
    w(lib / "rigs/puppet/outfit_coat_torso.svg", SVG.format(vb="0 0 300 460", body='<path id="coat" d="M100 178 L200 178 L204 300 L96 300 Z" fill="#f4f4f4"/>'))
    w(lib / "rigs/puppet/outfit_coat_tail.svg", SVG.format(vb="0 0 300 460", body='<path id="tail" d="M100 285 L200 285 L206 350 L94 350 Z" fill="#eeeeee"/>'))
    views = {ang: {"swap": {"torso": "rigs/puppet/outfit_coat_torso.svg"},
                   "add": [{"name": "tail", "art": "rigs/puppet/outfit_coat_tail.svg", "parent": "torso", "z": "front"}]} for ang in r["angles"]}
    r["outfits"] = {"coat": {"views": views, "status": "draft"}}
    for v, d in (("sit", "M110 280 L190 280 L240 300 L240 330 L110 330 Z"), ("walk_a", "M110 280 L190 280 L210 420 L150 420 Z"),
                 ("walk_b", "M110 280 L190 280 L150 420 L90 420 Z")):
        w(lib / f"rigs/puppet/legs_{v}.svg", SVG.format(vb="0 0 300 460", body=f'<path id="legs_{v}" d="{d}" fill="#334"/>'))
    r["parts"] = {"legs": {v: f"rigs/puppet/legs_{v}.svg" for v in ("sit", "walk_a", "walk_b")}}
    r["cycles"] = {"walk": {"part": "legs", "variants": ["walk_a", "walk_b"]}}
    r["poses"]["sit"] = {"parts": {"legs": "sit"}, "root": [0, 40]}
    r["poses"]["hold_phone"] = {"limbs": {"right_arm": {"shoulder": -40, "elbow": -80}}, "front": ["right_arm", "right_hand"]}
    r["clips"] = {"scroll": {"keys": [{"pose": "hold_phone", "frames": 3}, {"pose": "point_up", "frames": 3}], "loop": True}}
    r["anchors"] = {"face": {"part": "head", "at": {a: [150, 95] for a in r["angles"]}}}
    for ang, a in r["angles"].items():  # pupils for gaze
        rel = f"rigs/puppet/{ang}/eyes_look.svg"
        w(lib / rel, SVG.format(vb="0 0 300 460", body='<ellipse cx="120" cy="100" rx="14" ry="10" fill="#fff"/><circle id="pup" cx="120" cy="100" r="4" fill="#111"/>'))
        a["eyes"]["look"] = rel
    sr = 48000
    t = np.arange(int(0.25 * sr)) / sr
    x = (0.6 * np.sin(2 * np.pi * 1200 * t) * np.exp(-t * 12) * 32767).astype("<i2")
    (lib / "sfx").mkdir(exist_ok=True)
    with wave.open(str(lib / "sfx/ding.wav"), "wb") as fh:
        fh.setnchannels(1); fh.setsampwidth(2); fh.setframerate(sr); fh.writeframes(x.tobytes())
    m["sfx"] = {"ding": {"path": "sfx/ding.wav", "gain_db": -6, "license": "fixture (synthesised)"}}
    (lib / "manifest.json").write_text(json.dumps(m))
    from storypipe.library import Library
    Library(lib).write_index()


@pytest.fixture
def rig4(project):
    add_v04(project)
    return project


def _compose(root, shot, state):
    from storypipe.compose import camera, compose_svg
    p, lib = _ctx(root)
    return compose_svg(shot, state, camera(shot, p, lib), p, lib, None), p, lib


def _ids(svg):
    return {e.get("id") for e in ET.fromstring(svg).iter() if e.get("id")}


def test_library_indexes_outfit_parts_sfx_and_validates(rig4):
    from storypipe.library import Library
    lib = Library(rig4 / "library")
    assert lib.has("character/puppet/outfit/coat/front/torso") and lib.has("character/puppet/outfit/coat/front/tail")
    assert lib.has("character/puppet/part/legs/sit") and lib.has("sfx/ding")
    assert lib.get("sfx/ding")["kind"] == "sfx"
    assert lib.validate()["status"] == "pass", lib.validate()["errors"]
    from storypipe.rigmotion import validate_rig
    bad = json.loads(json.dumps(lib.manifest["rigs"]["puppet"]))
    bad["clips"]["scroll"]["keys"][0]["pose"] = "nope"
    bad["cycles"]["walk"]["variants"].append("walk_c")
    errs = validate_rig(bad)
    assert any("clip scroll" in e for e in errs) and any("walk_c" in e for e in errs)


def test_outfit_swaps_part_adds_layer_and_still_poses(rig4):
    shot = _shot()
    shot["actors"][0]["outfit"] = "coat"
    svg, _, _ = _compose(rig4, shot, _state(pose={"from": "neutral", "to": "point_up", "w": 1.0}))
    ids = _ids(svg)
    assert any(i.endswith("_outfit_tail") for i in ids) and any(i.endswith("torso_coat") for i in ids)
    root = ET.fromstring(svg)
    torso = next(e for e in root.iter() if (e.get("id") or "").endswith("b_torso"))
    assert "#f4f4f4" in ET.tostring(torso).decode() and "#445" not in ET.tostring(torso).decode()
    plain, _, _ = _compose(rig4, _shot(), _state(pose={"from": "neutral", "to": "point_up", "w": 1.0}))
    assert not any(i.endswith("_outfit_tail") for i in _ids(plain))
    # the pose still rewrote the arm (limb path differs from rest)
    rest, _, _ = _compose(rig4, dict(_shot(), actors=[dict(shot["actors"][0])]), _state())
    arm = lambda s: next(ET.tostring(e) for e in ET.fromstring(s).iter() if (e.get("id") or "").endswith("b_right_arm"))
    assert arm(svg) != arm(rest)


def test_director_resolves_outfit_from_cast_and_flags_unknown(rig4):
    from storypipe.director import make_plan
    p, lib = _ctx(rig4)
    ep = json.loads((rig4 / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.3"
    ep["cast"]["GUEST"].update(rig="puppet", outfit="coat")
    ep["cast"]["GUEST"].pop("character", None)
    plan = make_plan(ep, p, lib)
    g = next(a for a in plan["shots"][0]["actors"] if a["instance_id"] == "g")
    assert g["outfit"] == "coat"
    from storypipe.director import required_asset_ids
    assert "character/puppet/outfit/coat/front/tail" in required_asset_ids(plan, lib)
    ep["blocks"][0]["shots"][1]["outfits"] = {"GUEST": "tux"}
    plan = make_plan(ep, p, lib)
    assert any(x["type"] == "outfit" and x["requested"] == "puppet:tux" for x in plan["coverage"]["missing"])


def test_sit_pose_and_walk_cycle_swap_drawings_and_travel(rig4):
    from storypipe.rigmotion import motion
    svg, _, _ = _compose(rig4, _shot(), _state(pose={"from": "neutral", "to": "sit", "w": 1.0}))
    assert "legs_sit" in svg.decode()
    a = _compose(rig4, _shot(), _state(body=[{"value": "walk", "t": 0, "dur": 12}]))[0].decode()
    b = _compose(rig4, _shot(), _state(body=[{"value": "walk", "t": 3, "dur": 12}]))[0].decode()
    assert "legs_walk_a" in a and "legs_walk_b" in b
    xs = [motion([{"value": "walk", "t": t, "dur": 12}], 1)["dx"] for t in range(12)]
    assert xs == sorted(xs) and xs[-1] > 60


def test_clip_cycles_pose_keys_and_blends_back():
    from storypipe.timeline import _body_state
    keys = [{"pose": "hold_phone", "frames": 3}, {"pose": "point_up", "frames": 3}]
    ev = {"shot_id": "S", "channel": "clip", "target": "p", "value": "scroll", "keys": keys, "loop": True, "start_frame": 0, "end_frame": 12}
    tl = {"events": [ev], "lines": [], "samples_per_frame": 2000}
    plan = {"director": {"pose_tween_frames": 1}}
    sh = {"shot_id": "S", "actors": [], "speaker": "p"}
    a = {"instance_id": "p", "pose": "neutral"}
    tos = [_body_state(tl, plan, sh, a, f, 0, [ev])["pose"]["to"] for f in range(12)]
    assert tos[:3] == ["hold_phone"] * 3 and tos[3:6] == ["point_up"] * 3 and tos[6] == "hold_phone"
    back = _body_state(tl, plan, sh, a, 12, 0, [])["pose"]
    assert back["to"] == "neutral" and back["from"] == "point_up" and back["w"] < 1


def test_gaze_moves_pupils_toward_target(rig4):
    other = {**_shot()["actors"][0], "instance_id": "q", "x": 0.85}
    shot = _shot(x=0.3, extra_actor=other)
    st = {"actors": [{"instance_id": "p", "viseme": "X", "eyes": "look", "gaze": {"target": "q", "dx": 1.0, "dy": 0.0}},
                     {"instance_id": "q", "viseme": "X", "eyes": "look"}], "effects": []}
    svg = _compose(rig4, shot, st)[0].decode()
    assert re.search(r'<g transform="translate\(4\.00 0\.00\)"><circle id="a0e_pup"', svg), "pupil not shifted right"
    from storypipe.timeline import gaze_of
    sh = {"speaker": "q", "actors": [{"instance_id": "p", "x": 0.3}, {"instance_id": "q", "x": 0.85}]}
    assert gaze_of(sh, sh["actors"][0], [{"channel": "look", "target": "p", "value": "q"}])["dx"] == 1.0
    assert gaze_of(sh, sh["actors"][0], [{"channel": "look", "target": "p", "value": "away"}])["dx"] == -1.0


def test_squash_stretch_smear_and_overshoot_ease():
    from storypipe.rigmotion import ease, motion
    sq = motion([{"value": "squash", "t": 4, "dur": 8}], 1)
    assert sq["sy"] < 1 < sq["sx"]
    sm = motion([{"value": "smear", "t": 0, "dur": 6}], 1)
    assert sm["sx"] > 1.2
    vals = [ease(u / 10, "overshoot") for u in range(11)]
    assert max(vals) > 1.0 and abs(vals[-1] - 1.0) < 1e-9 and ease(0.5) == 0.5


def _prop_xy(svg, prefix):
    for e in ET.fromstring(svg).iter():
        tr = e.get("transform") or ""
        if (e.get("id") or "").startswith(prefix) and (e.get("id") or "").endswith("_prop"):
            x, y = re.match(r"translate\(([-\d.]+) ([-\d.]+)\)", tr).groups()
            return float(x), float(y)
    return None


def test_prop_hold_release_throw_has_no_jumps(rig4):
    """phone starts in the right hand; pose moves the hand (prop follows); release keeps it in place; throw flies away."""
    from storypipe.timeline import frame_state
    p, lib = _ctx(rig4)
    shot = _shot()
    shot["props"] = [{"asset_id": "prop/cup/front", "requested": "cup", "layout": {"attach": "p", "at": [230, 300], "scale": 0.5},
                      "held_by": {"actor": "p", "anchor": "right_hand"}}]
    ev = lambda v, a, b, i: {"shot_id": "S", "channel": "prop", "target": "cup", "value": v, "start_frame": a, "end_frame": b, "index": i}
    tl = {"events": [{"shot_id": "S", "channel": "pose", "target": "p", "value": "point_up", "start_frame": 4, "end_frame": 40, "index": 0},
                     ev("release", 12, 40, 1), ev("throw:400,200", 16, 24, 2)],
          "lines": [], "shots": [{"shot_id": "S", "start_frame": 0, "end_frame": 40}], "captions": [], "blinks": {},
          "black_from_frame": 40, "samples_per_frame": 4000}
    plan = {"shots": [shot], "director": {"pose_tween_frames": 2}}
    from storypipe.compose import camera, compose_svg
    cam = camera(shot, p, lib)
    pos = {}
    for f in (0, 3, 8, 11, 12, 15, 16, 20, 23):
        st = frame_state(tl, plan, f)
        pos[f] = _prop_xy(compose_svg(shot, st, cam, p, lib, None), "ph" if f < 12 else "pf")
    assert all(v is not None for v in pos.values()), pos
    assert pos[8] != pos[0]                         # follows the raised hand
    assert pos[12] == pos[11] and pos[15] == pos[11]  # release: no jump, stays where it was
    assert pos[16][0] - pos[11][0] < 60             # throw starts at the release point
    assert pos[23][0] - pos[11][0] > 300            # and travels


def test_prop_hold_tweens_from_layout_to_hand(rig4):
    from storypipe.timeline import frame_state
    p, lib = _ctx(rig4)
    shot = _shot()
    shot["props"] = [{"asset_id": "prop/cup/front", "requested": "cup", "layout": {"attach": "p", "at": [60, 420], "scale": 0.5}}]
    tl = {"events": [{"shot_id": "S", "channel": "prop", "target": "cup", "value": "hold:p:right_hand", "start_frame": 5, "end_frame": 30, "index": 0}],
          "lines": [], "shots": [{"shot_id": "S", "start_frame": 0, "end_frame": 30}], "captions": [], "blinks": {},
          "black_from_frame": 30, "samples_per_frame": 4000}
    plan = {"shots": [shot], "director": {"prop_tween_frames": 3}}
    from storypipe.compose import camera, compose_svg
    cam = camera(shot, p, lib)
    # (SPX-20) hold tweens are drawn on the held path (ph*) so hand overs stay in front — not the free pf* pass.
    xs = [_prop_xy(compose_svg(shot, frame_state(tl, plan, f), cam, p, lib, None), "ph") for f in (5, 6, 7, 9)]
    assert xs[0] is not None and xs[-1] is not None
    d = [abs(xs[i + 1][0] - xs[i][0]) + abs(xs[i + 1][1] - xs[i][1]) for i in range(3)]
    assert all(x < 0.8 * sum(d) for x in d)  # spread over the tween, not one jump


def _ep04(root):
    ep = json.loads((root / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.3"
    ep["cast"]["GUEST"].update(rig="puppet")
    ep["cast"]["GUEST"].pop("character", None)
    b = ep["blocks"][0]
    b["direction"] = "Guest throws the cup, a ding sounds, host looks at the guest; reverse angle on BOOM."
    b["props"] = [{"id": "cup", "held_by": {"actor": "g", "anchor": "right_hand"}}]
    b["actions"] = [{"id": "T1", "text": "guest throws the cup", "kind": "prop"}, {"id": "D1", "text": "ding", "kind": "sound"},
                    {"id": "G1", "text": "guest scrolls", "kind": "gesture"}, {"id": "C1", "text": "cut to the host inside the line", "kind": "camera"},
                    {"id": "L1", "text": "host looks at guest", "kind": "look"}]
    s2 = b["shots"][1]
    s2["events"] += [{"at": {"line_id": "L2", "edge": "start"}, "channel": "prop", "target": "cup", "value": "throw", "action": "T1", "duration_frames": 8},
                     {"at": {"line_id": "L2", "edge": "start"}, "channel": "sfx", "value": "ding", "action": "D1"},
                     {"at": {"line_id": "L2", "edge": "start"}, "channel": "clip", "target": "g", "value": "scroll", "action": "G1", "duration_frames": 10}]
    s2["cuts"] = [{"at": {"line_id": "L2", "edge": "start", "offset_frames": 3}, "camera": "wide", "action": "C1"}]
    b["shots"][0]["events"].append({"at": {"line_id": "L1", "edge": "start"}, "channel": "look", "target": "h", "value": "g", "action": "L1"})
    (root / "episodes/T04.json").write_text(json.dumps(ep))
    return root / "episodes/T04.json"


def test_contract_33_validates_new_fields(rig4):
    from storypipe.contract import capabilities, load_schema
    from storypipe.episode import load_episode
    p, lib = _ctx(rig4)
    ep, warns = load_episode(_ep04(rig4), p, lib)
    assert ep["schema_version"] == "3.3"
    caps = capabilities()
    assert {"prop", "look", "clip", "sfx"} <= set(caps["event_channels"]) and "walk" in caps["body_motions"]
    assert caps["contract"]["episode_plan"]["schema_version"] == "3.7"  # 0.7: contract 3.7 (grips, contact phases); 3.3 plans stay valid
    assert "cuts" in load_schema("episode_plan")["properties"]["blocks"]["items"]["properties"]["shots"]["items"]["properties"]


def test_end_to_end_prop_sfx_clip_cut_look_are_verified(rig4, no_ml):
    from storypipe.produce import Production
    res = Production(rig4, _ep04(rig4), preview=True).run()
    run = Path(res["run"])
    ac = json.loads((run / "review/action_coverage.json").read_text())
    st = {i["id"]: i["state"] for i in ac["items"]}
    assert st["T1"] == "realized_visible" and st["C1"] == "realized_visible" and st["G1"] == "realized_visible", st
    assert st["D1"] == "realized_visible", json.dumps([v for v in ac["event_visibility"] if v["channel"] == "sfx"])
    aud = [v for v in ac["event_visibility"] if v["channel"] == "sfx"][0]
    assert aud["check"] == "audibility" and aud["peak_dbfs"] > -40
    tl = json.loads((run / "timeline.json").read_text())
    assert tl["cuts"][0]["camera"] == "wide"
    from storypipe.audio import read_mono
    mix, sr = read_mono(run / "audio/dialogue_dry.wav")
    s0 = [e for e in tl["events"] if e["channel"] == "sfx"][0]["start_frame"] * tl["samples_per_frame"]
    seg = mix[s0: s0 + 2400]
    spec = np.abs(np.fft.rfft(seg))
    f = np.fft.rfftfreq(len(seg), 1 / sr)
    band = spec[(f > 1150) & (f < 1250)].max()
    assert band > 20 * np.median(spec)  # the ding (1.2 kHz) is in the mix next to the dialogue tone


def test_sfx_staging_gate_accepts_wav_only_for_sfx(rig4, tmp_path):
    from storypipe.errors import StoryPipeError
    from storypipe.library import Library
    lib = Library(rig4 / "library")
    st = lib.stage(tmp_path / "staging", rig4 / "library/sfx/ding.wav", "sfx", "sfx/ding2.wav",
                   {"at": ["sfx", "ding2"], "value": {"path": "sfx/ding2.wav", "gain_db": -9}})
    lib.import_staged(Path(st["staged"]))
    assert Library(rig4 / "library").has("sfx/ding2")
    bad = tmp_path / "x.wav"
    bad.write_bytes(b"not a wav")
    with pytest.raises(StoryPipeError):
        lib.stage(tmp_path / "staging", bad, "sfx", "sfx/bad.wav", {})


def test_retired_rig_warns(rig4):
    from storypipe.director import make_plan
    p, lib = _ctx(rig4)
    lib.patch_manifest(["rigs", "puppet", "status"], "retired", note="test")
    lib.patch_manifest(["rigs", "puppet", "retired_by"], "puppet+outfit:coat", note="test")
    p, lib = _ctx(rig4)
    ep = json.loads((rig4 / "episodes/T01.json").read_text())
    ep["cast"]["GUEST"].update(rig="puppet")
    ep["cast"]["GUEST"].pop("character", None)
    plan = make_plan(ep, p, lib)
    assert any("is retired" in w and "puppet+outfit:coat" in w for w in plan["coverage"]["warnings"])


def test_gaze_scene_partner_resolves_to_other_actor():
    from storypipe.timeline import gaze_of
    sh = {"speaker": "a", "focus": "a", "actors": [{"instance_id": "a", "x": 300}, {"instance_id": "b", "x": 800}]}
    assert gaze_of(sh, {"instance_id": "a", "x": 300, "look_at": "scene_partner"}, [])["dx"] == 1.0
    assert gaze_of(sh, {"instance_id": "b", "x": 800, "look_at": "scene_partner"}, [])["dx"] == -1.0
    assert gaze_of({"speaker": "a", "actors": [{"instance_id": "a", "x": 1}]}, {"instance_id": "a", "x": 1, "look_at": "scene_partner"}, []) is None


def test_validate_rig_rejects_unknown_pose_keys():
    from storypipe.rigmotion import validate_rig
    rig = {"skeleton": {"limbs": {"right_arm": {"hand": "right_hand"}}}, "hands": {"open": "x.svg"},
           "poses": {"ok": {"torso": 5, "limbs": {"right_arm": {"shoulder": 10}}}, "bad": {"lean": 5}}}
    errs = validate_rig(rig)
    assert any("pose bad: unknown key lean" in e for e in errs) and not any("pose ok" in e for e in errs)


def test_benchmark_purpose_relaxes_line_canon(rig4):
    from storypipe.episode import validate_plan_doc
    p, lib = _ctx(rig4)
    p.data["canon"]["required_first_lines"] = ["NOT IN THIS PLAN"]
    ep = json.loads((rig4 / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.3"
    errs, _ = validate_plan_doc(ep, p, lib, None)
    assert any(e.startswith("canon: first lines") for e in errs)
    ep["purpose"] = "benchmark"
    errs, warns = validate_plan_doc(ep, p, lib, None)
    assert not any(e.startswith("canon") for e in errs) and any("purpose=benchmark" in w for w in warns)


def test_block_prop_layout_overrides(rig4):
    from storypipe.director import make_plan
    p, lib = _ctx(rig4)
    ep = json.loads((rig4 / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.3"
    pid = next(iter(lib.manifest["props"]))
    ep["blocks"][0]["props"] = [{"id": pid, "at": [10, 20], "scale": 0.3, "z": "behind", "allow_cover": True}]
    from storypipe.episode import validate_plan_doc
    assert not validate_plan_doc(ep, p, lib, None)[0]
    plan = make_plan(ep, p, lib)
    lay = plan["shots"][0]["props"][0]["layout"]
    assert lay["at"] == [10, 20] and lay["scale"] == 0.3 and lay["z"] == "behind" and lay["allow_cover"] is True


def test_finished_walk_keeps_its_travel():
    from storypipe.rigmotion import motion
    run = motion([{"value": "walk", "t": 11, "dur": 12, "intensity": 2}], -1)
    done = motion([{"value": "walk", "t": 12, "dur": 12, "intensity": 2, "done": True}], -1)
    assert done["dx"] == -180 and abs(run["dx"] - done["dx"]) < 20 and done.get("walk_phase") is None


def test_take_makes_a_new_take_only_for_providers_with_takes(project, no_ml):
    from test_v02 import produce
    (project / "adapters").mkdir()
    (project / "adapters/tone_takes.py").write_text(
        "import math, struct, wave\n"
        "from storypipe.voice import VoiceProvider\n"
        "class ToneT(VoiceProvider):\n"
        "    name = 'tonet'\n"
        "    def capabilities(self):\n"
        "        return {'languages': ['en'], 'speed_control': False, 'performances': ['neutral'], 'takes': True}\n"
        "    def identity(self, voice, params):\n"
        "        return {'provider': 'tonet', 'take': params.get('take', 0)}\n"
        "    def synthesize(self, text, voice, params, out):\n"
        "        sr = 48000; n = int(sr * (0.2 + 0.05 * len(text.split()))); k = 7 + params.get('take', 0)\n"
        "        with wave.open(str(out), 'wb') as f:\n"
        "            f.setnchannels(1); f.setsampwidth(2); f.setframerate(sr)\n"
        "            f.writeframes(b''.join(struct.pack('<h', int(6000 * math.sin(i / k))) for i in range(n)))\n"
        "        return {'model': 'tone-t', 'license': 'test', 'provenance': 'adapter', 'cost': {'amount': 0.0, 'currency': 'USD', 'basis': 'local'}}\n")
    pj = json.loads((project / "storypipe.project.json").read_text())
    pj["voice_providers"]["tonet"] = {"adapter": "tone_takes:ToneT", "adapter_path": "adapters"}
    (project / "storypipe.project.json").write_text(json.dumps(pj))
    v = json.loads((project / "registry/voices/guest.en.json").read_text())
    v.update(provider="tonet", provider_config={})
    (project / "registry/voices/guest.en.json").write_text(json.dumps(v))
    r0 = produce(project)
    assert r0["status"] == "ok", r0["error"]
    ep = json.loads((project / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.3"
    ln = next(l for b in ep["blocks"] for l in b["lines"] if l["id"] == "L2")
    ln["take"] = 2
    (project / "episodes/T01.json").write_text(json.dumps(ep))
    r1 = produce(project)
    assert r1["status"] == "ok", r1["error"]
    u0 = json.loads((Path(r0["run"]) / "utterances.json").read_text())["utterances"]["L2"]
    u1 = json.loads((Path(r1["run"]) / "utterances.json").read_text())["utterances"]["L2"]
    assert u0["take"] == 0 and u1["take"] == 2 and u0["wav_sha256"] != u1["wav_sha256"]
