"""v0.3 regression tests: part-rig posing, anchored attachments (earring), staging solver, camera transforms,
caption placement/plate, delivery fx, contract 3.2."""
from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

from conftest import SVG, w

NS = "{http://www.w3.org/2000/svg}"

PUPPET_BODY = (
    '<g id="legs"><path d="M110 280 L190 280 L185 420 L115 420 Z" fill="#334"/></g>'
    '<g id="left_arm"><path d="M100 190 L85 232 L90 274" stroke="#000" stroke-width="30" fill="none"/>'
    '<path d="M100 190 L85 232 L90 274" stroke="#666" stroke-width="24" fill="none"/></g>'
    '<g id="right_arm"><path d="M200 190 L215 232 L208 274" stroke="#000" stroke-width="30" fill="none"/></g>'
    '<g id="torso"><path d="M105 180 L195 180 L195 285 L105 285 Z" fill="#445"/></g>'
    '<g id="head" transform="translate(65 17) scale(0.88)">'
    '<g id="ears"><path d="M44 76 Q23 69 3 48 Q8 101 36 117 L47 114 Z" fill="#9a9"/>'
    '<path d="M156 76 Q177 69 197 48 Q192 101 164 117 L153 114 Z" fill="#9a9"/></g>'
    '<g id="head_shape"><ellipse cx="100" cy="90" rx="80" ry="85" fill="#aba"/></g>'
    '<g id="earring"><circle cx="20" cy="20" r="6" fill="gold"/></g></g>'
    '<g id="left_hand"><g transform="translate(90 281) rotate(-10)"><circle r="12" fill="#aba"/></g></g>'
    '<g id="right_hand"><g transform="translate(208 281) rotate(14)"><circle r="12" fill="#aba"/></g></g>'
)


def add_puppet(root: Path):
    lib = root / "library"
    m = json.loads((lib / "manifest.json").read_text())
    angles = {}
    for angle, wrap in (("front", None), ("three_quarter_right", "translate(300 0) scale(-1 1)"), ("profile_right", "translate(300 0) scale(-1 1)")):
        body = PUPPET_BODY if not wrap else f'<g transform="{wrap}">{PUPPET_BODY}</g>'
        base = f"rigs/puppet/{angle}/base.svg"
        w(lib / base, SVG.format(vb="0 0 300 460", body=body))
        a = {"base": base, "eyes": {}, "mouths": {}, "head_box": [60, 20, 240, 180]}
        for e in ("neutral", "blink"):
            rel = f"rigs/puppet/{angle}/eyes_{e}.svg"
            inner = '<g transform="translate(65 17) scale(0.88)"><ellipse id="eye" cx="70" cy="80" rx="10" ry="8"/></g>'
            w(lib / rel, SVG.format(vb="0 0 300 460", body=inner if not wrap else f'<g transform="{wrap}">{inner}</g>'))
            a["eyes"][e] = rel
        for v in "XABCDEFGH":
            rel = f"rigs/puppet/{angle}/mouth_{v}.svg"
            w(lib / rel, SVG.format(vb="0 0 300 460", body='<ellipse cx="150" cy="140" rx="15" ry="5"/>'))
            a["mouths"][v] = rel
        angles[angle] = a
    for shape in ("point", "fist"):
        w(lib / f"rigs/puppet/hand_{shape}.svg", SVG.format(vb="-30 -30 60 60", body=f'<path id="glyph_{shape}" d="M0 0 L0 -25" stroke="#000"/>'))
    w(lib / "rigs/puppet/earring.svg", SVG.format(vb="-30 -30 60 60", body='<circle id="hoop" cx="0" cy="8" r="7" fill="none" stroke="gold"/>'))
    m["rigs"]["puppet"] = {
        "species": "human", "fang_count": 0, "canvas": [0, 0, 300, 460], "ground": [150, 434], "angles": angles,
        "skeleton": {"hip": [150, 285], "neck": [150, 175], "head": "head", "upper_body": ["torso"],
                     "limbs": {"left_arm": {"hand": "left_hand"}, "right_arm": {"hand": "right_hand"}}},
        "hands": {"point": "rigs/puppet/hand_point.svg", "fist": "rigs/puppet/hand_fist.svg"},
        "poses": {"neutral": {}, "point_up": {"limbs": {"right_arm": {"shoulder": -120, "elbow": -20}}, "hands": {"right_hand": "point"},
                                              "front": ["right_arm", "right_hand"], "torso": -3, "head": 4}},
        "attachments": {"earring": {"art": "rigs/puppet/earring.svg", "replaces": ["earring"], "views": {
            "front": {"parent": "head", "anchor": {"part": "ears", "path": 1, "point": "lowest"}, "z": "front"},
            "three_quarter_right": {"parent": "head", "anchor": {"part": "ears", "path": 0, "point": "lowest"}, "z": {"before": "head_shape"}},
            "profile_right": {"hidden": True}}}},
    }
    (lib / "manifest.json").write_text(json.dumps(m))
    from storypipe.library import Library
    Library(lib).write_index()


@pytest.fixture
def puppet(project):
    add_puppet(project)
    return project


def _ctx(root):
    from storypipe.library import Library
    from storypipe.project import Project
    p = Project.load(root) if hasattr(Project, "load") else Project(root)
    return p, Library(root / "library", p)


def _shot(angle="front", x=0.5, extra_actor=None):
    a = {"instance_id": "p", "role": "P", "rig": "puppet", "angle": angle, "x": x, "ground_y": 0.85, "scale": 2.0, "z": 10,
         "expression": "neutral", "pose": "neutral", "base": f"character/puppet/{angle}/base"}
    actors = [a] + ([extra_actor] if extra_actor else [])
    return {"shot_id": "S", "speaker": "p", "focus": "p", "actors": actors, "props": [], "effects": [], "background": None, "camera": "wide"}


def _state(**kw):
    return {"actors": [{"instance_id": "p", "viseme": "X", "eyes": "neutral", **kw}], "effects": []}


def _matrix_chain(root, target_pred):
    """Yield (element, cumulative matrix) for elements matching target_pred."""
    from storypipe.rigmotion import I, mul, parse_transform
    out = []

    def walk(el, m):
        m2 = mul(m, parse_transform(el.get("transform")))
        if target_pred(el):
            out.append((el, m2))
        for c in el:
            walk(c, m2)
    walk(root, I)
    return out


def _world_of_attachment_and_lobe(svg_bytes, ear_path_index):
    from storypipe.rigmotion import apply, path_points
    root = ET.fromstring(svg_bytes)
    att = _matrix_chain(root, lambda e: (e.get("id") or "").endswith("_att_earring"))
    if not att:
        return None, None
    el, m = att[0]
    origin = apply(m, 0, 0)
    ears = _matrix_chain(root, lambda e: (e.get("id") or "").endswith("b_ears"))
    eel, em = ears[0]
    paths = list(eel.iter(NS + "path"))
    pts = path_points(paths[ear_path_index].get("d"))
    lobe_local = max(pts, key=lambda t: (t[1], -abs(t[0])))
    # ears group itself has no transform; em already includes it
    return origin, apply(em, *lobe_local)


def test_earring_anchored_to_ear_in_every_view_and_follows_head(puppet):
    from storypipe.compose import compose_svg
    p, lib = _ctx(puppet)
    cam = {"zoom": 1.0, "tx": 0.0, "ty": 0.0, "preset": "wide", "mode": "world"}
    for angle, path_i in (("front", 1), ("three_quarter_right", 0)):
        for st in (_state(), _state(body=[{"value": "head_tilt", "t": 5, "dur": 12}]), _state(body=[{"value": "jump", "t": 4, "dur": 10}])):
            svg = compose_svg(_shot(angle), st, cam, p, lib, set())
            o, lobe = _world_of_attachment_and_lobe(svg, path_i)
            assert o is not None, angle
            assert math.dist(o, lobe) < 0.5, (angle, o, lobe)
            assert b"b_earring" not in svg  # inline (unanchored) art removed
    # mirrored view: the earring sits on the screen-right half of the head (local left ear mirrored)
    svg = compose_svg(_shot("three_quarter_right"), _state(), cam, p, lib, set())
    o, _ = _world_of_attachment_and_lobe(svg, 0)
    from storypipe.compose import actor_matrix
    s, tx, ty = actor_matrix(_shot("three_quarter_right")["actors"][0], lib.rig("puppet"), 1080, 1920)
    assert o[0] > tx + 150 * s
    # z: before head_shape (behind the head) in the three-quarter view
    root = ET.fromstring(svg)
    head = [e for e in root.iter() if (e.get("id") or "").endswith("b_head")][0]
    ids = [c.get("id") or "" for c in head]
    assert ids.index(next(i for i in ids if i.endswith("att_earring"))) < ids.index(next(i for i in ids if i.endswith("head_shape")))
    # hidden view: no earring at all
    svg = compose_svg(_shot("profile_right"), _state(), cam, p, lib, set())
    assert b"att_earring" not in svg and b"b_earring" not in svg


def test_attachment_validation_flags_bad_anchor(puppet):
    from storypipe.library import Library
    from storypipe.svgsafe import read_svg
    from storypipe import rigmotion as rm
    lib = Library(puppet / "library")
    rig = json.loads(json.dumps(lib.rig("puppet")))
    roots = {a: read_svg(lib.file(v["base"])) for a, v in rig["angles"].items()}
    assert rm.validate_attachments(rig, roots) == []
    rig["attachments"]["earring"]["views"]["front"]["anchor"] = {"part": "ears", "at": [400, 400]}
    assert any("off its part" in e for e in rm.validate_attachments(rig, roots))
    rig["attachments"]["earring"]["views"]["front"]["anchor"] = {"part": "ears", "path": 9}
    assert any("missing" in e for e in rm.validate_attachments(rig, roots))


def test_limb_rewrite_keeps_shoulder_and_segment_lengths():
    from storypipe.rigmotion import _rewrite_limb, LIMB_RE
    g = ET.fromstring('<g xmlns="http://www.w3.org/2000/svg"><path d="M200 190 L215 232 L208 274"/></g>')
    old, new, ang = _rewrite_limb(g, -120, -20)
    m = LIMB_RE.match(g[0].get("d"))
    pts = [(float(m.group(1)), float(m.group(2)))]
    import re
    pts += [(float(a), float(b)) for a, b in re.findall(r"L\s*(-?[\d.]+)[ ,]+(-?[\d.]+)", m.group(3))]
    assert pts[0] == (200.0, 190.0)
    assert abs(math.dist(pts[0], pts[1]) - math.dist((200, 190), (215, 232))) < 0.2
    assert abs(math.dist(pts[1], pts[2]) - math.dist((215, 232), (208, 274))) < 0.2
    assert pts[2][1] < 190  # hand raised above the shoulder
    assert ang == -140


def test_pose_changes_art_and_swaps_hand_glyph(puppet):
    from storypipe.compose import compose_svg
    p, lib = _ctx(puppet)
    cam = {"zoom": 1.0, "tx": 0.0, "ty": 0.0, "preset": "wide", "mode": "world"}
    rest = compose_svg(_shot(), _state(), cam, p, lib, set())
    used = set()
    posed = compose_svg(_shot(), _state(pose={"from": "neutral", "to": "point_up", "w": 1.0}), cam, p, lib, used)
    assert rest != posed
    assert b"glyph_point" in posed and b"glyph_point" not in rest
    assert "character/puppet/hand/point" in used
    # z override: right arm drawn after the head
    root = ET.fromstring(posed)
    order = [e.get("id") for e in root.iter() if e.get("id") and e.get("id").startswith("a0b_")]
    assert order.index("a0b_right_arm") > order.index("a0b_head")
    # tween halfway differs from both ends
    half = compose_svg(_shot(), _state(pose={"from": "neutral", "to": "point_up", "w": 0.5}), cam, p, lib, set())
    assert half not in (rest, posed)
    # hand event override without pose
    fist = compose_svg(_shot(), _state(hands={"left_hand": "fist"}), cam, p, lib, set())
    assert b"glyph_fist" in fist


def test_body_motions_are_deterministic_and_bounded():
    from storypipe.rigmotion import MOTIONS, motion
    for v in MOTIONS:
        for f in (-1, 0, 1):
            seq = [motion([{"value": v, "t": t, "dur": 12}], f) for t in range(12)]
            assert seq == [motion([{"value": v, "t": t, "dur": 12}], f) for t in range(12)]
            assert all(abs(m["dx"]) < (100 if v == "walk" else 40) and abs(m["dy"]) < 80 and abs(m["torso"]) < 20 and abs(m["head"]) < 20 for m in seq)
            assert any(m != {"dx": 0.0, "dy": 0.0, "torso": 0.0, "head": 0.0, "scale": 1.0} for m in seq), v


def test_staging_solver_keeps_bodies_in_frame_and_limits_overlap(project):
    from storypipe.director import solve_staging
    from storypipe.compose import body_box
    p, lib = _ctx(project)
    acts = [{"instance_id": i, "rig": "bob", "angle": "front", "x": x, "ground_y": 0.85, "scale": 2.0} for i, x in (("a", 0.02), ("b", 0.1), ("c", 0.5))]
    corr = solve_staging("B", acts, lib, 1080, 1920, {"enabled": True, "margin_px": 16, "max_overlap": 0.12, "min_scale_factor": 0.6})
    assert corr
    boxes = sorted(body_box(a, lib.rig("bob"), 1080, 1920) for a in acts)
    assert boxes[0][0] >= 15.9 and boxes[-1][2] <= 1080 - 15.9
    for b1, b2 in zip(boxes, boxes[1:]):
        assert b1[2] - b2[0] <= 0.12 * min(b1[2] - b1[0], b2[2] - b2[0]) + 0.5
    # disabled -> untouched
    acts2 = [{"instance_id": "a", "rig": "bob", "angle": "front", "x": 0.0, "ground_y": 0.85, "scale": 2.0}]
    assert solve_staging("B", acts2, lib, 1080, 1920, {"enabled": False}) == [] and acts2[0]["x"] == 0.0


def test_camera_warp_and_tilt_cover_the_frame():
    from storypipe.compose import tilt_matrix, to_screen, warp_quad
    from storypipe.rigmotion import apply
    W, H = 1080, 1920
    for ang in ("low", "high"):
        cam = {"zoom": 1.0, "tx": 0.0, "ty": 0.0, "vertical": {"angle": ang, "strength": 0.14, "parallax": 0}}
        q = warp_quad(cam, W, H)
        assert all(0 <= x <= W and 0 <= y <= H for x, y in q)  # never samples outside the frame
        for corner, src in zip([(0, 0), (W, 0), (W, H), (0, H)], q):
            x, y = to_screen(cam, W, H, *src)
            assert abs(x - corner[0]) < 0.01 and abs(y - corner[1]) < 0.01
    low = to_screen({"zoom": 1, "tx": 0, "ty": 0, "vertical": {"angle": "low", "strength": 0.14, "parallax": 0}}, W, H, 300, 1700)
    high = to_screen({"zoom": 1, "tx": 0, "ty": 0, "vertical": {"angle": "high", "strength": 0.14, "parallax": 0}}, W, H, 300, 1700)
    assert low != high
    m = tilt_matrix({"tilt_deg": 8}, W, H)
    for x, y in ((0, 0), (W, 0), (W, H), (0, H)):  # every screen corner is covered by the rotated world rectangle
        from storypipe.rigmotion import inv
        wx, wy = apply(inv(m), x, y)
        assert -0.5 <= wx <= W + 0.5 and -0.5 <= wy <= H + 0.5


def test_caption_busyness_prefers_calm_box():
    from storypipe.render import busyness
    stripes = "".join(f'<rect x="{x}" y="250" width="10" height="320" fill="#fff"/>' for x in range(0, 1080, 24))
    svg = SVG.format(vb="0 0 1080 1920", body=f'<rect width="1080" height="1920" fill="#202020"/>{stripes}').encode()
    sc = busyness(svg, None, [[110, 300, 970, 540], [110, 1200, 970, 1440]], 1080, 1920, [])
    assert sc[0]["busy"] > sc[1]["busy"] and sc[0]["score"] > sc[1]["score"]
    sc2 = busyness(svg, None, [[110, 1200, 970, 1440]], 1080, 1920, [[100, 1150, 900, 1500]])
    assert sc2[0]["face"] > 0.3


def test_delivery_fx_whisper_and_shout():
    from storypipe.audio import apply_delivery, DELIVERY_FX, whisperize
    sr = 24000
    t = np.arange(int(0.8 * sr)) / sr
    voiced = (0.5 * np.sign(np.sin(2 * np.pi * 120 * t)) * np.hanning(len(t))).astype(np.float32)
    a = whisperize(voiced, sr, 1.0, seed=7)
    b = whisperize(voiced, sr, 1.0, seed=7)
    assert np.array_equal(a, b)

    def flatness(x):
        S = np.abs(np.fft.rfft(x)) + 1e-9
        return float(np.exp(np.mean(np.log(S))) / np.mean(S))
    assert flatness(a) > 1.8 * flatness(voiced)
    w_ = apply_delivery(voiced, sr, DELIVERY_FX["whisper"], 0.7, 1)
    assert np.sqrt(np.mean(w_ ** 2)) < 0.6 * np.sqrt(np.mean(voiced ** 2))
    sine = (0.7 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
    s = apply_delivery(sine, sr, DELIVERY_FX["shout"], 0.7, 1)
    assert np.sqrt(np.mean(s ** 2)) > np.sqrt(np.mean(sine ** 2)) * 1.1
    assert abs(np.max(np.abs(s)) - 0.7) < 0.02


def test_kokoro_identity_unchanged_by_delivery_keys(project):
    from storypipe.voice import provider_class
    p, _ = _ctx(project)
    cls, _ = provider_class("kokoro", p)
    assert not cls({"model_path": "m.onnx", "voices_path": "v.bin"}, p).capabilities().get("expressive")


def test_contract_32_accepts_delivery_body_hand(project):
    from storypipe.contract import load_schema as schema
    import jsonschema
    ep = json.loads((project / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.2"
    ep["blocks"][0]["lines"][0]["delivery"] = {"style": "whisper", "intensity": 0.8}
    ev = ep["blocks"][0]["shots"][0]["events"]
    ev.append({"at": {"line_id": "L1", "edge": "start"}, "channel": "body", "target": "h", "value": "lean_in", "intensity": 1.5})
    ev.append({"at": {"line_id": "L1", "edge": "start"}, "channel": "hand", "target": "h", "value": "right:point"})
    jsonschema.validate(ep, schema("episode_plan"))
    ep["blocks"][0]["lines"][0]["delivery"] = {"style": "yodel"}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(ep, schema("episode_plan"))


def test_director_rejects_unknown_motion_and_resolves_hand(puppet):
    from storypipe.director import make_plan
    from storypipe.errors import StoryPipeError
    p, lib = _ctx(puppet)
    ep = json.loads((puppet / "episodes/T01.json").read_text())
    ep["cast"]["HOST"]["rig"] = "puppet"
    ev = ep["blocks"][0]["shots"][0]["events"]
    ev.append({"at": {"line_id": "L1", "edge": "start"}, "channel": "hand", "target": "h", "value": "right:point"})
    ev.append({"at": {"line_id": "L1", "edge": "start"}, "channel": "pose", "target": "h", "value": "point_up"})
    ev[0]["value"] = "neutral"
    plan = make_plan(ep, p, lib)
    evs = plan["shots"][0]["events"]
    assert any(e["channel"] == "hand" and e["value"] == "right:point" for e in evs)
    assert any(e["channel"] == "pose" and e["value"] == "point_up" for e in evs)
    ev.append({"at": {"line_id": "L1", "edge": "start"}, "channel": "body", "target": "h", "value": "moonwalk"})
    with pytest.raises(StoryPipeError):
        make_plan(ep, p, lib)


def test_manifest_patch_validates_and_logs(puppet):
    from storypipe.library import Library
    from storypipe.errors import StoryPipeError
    lib = Library(puppet / "library")
    with pytest.raises(StoryPipeError):
        lib.patch_manifest(["rigs", "puppet", "poses"], {"bad": {"limbs": {"tail": {"shoulder": 10}}}})
    with pytest.raises(StoryPipeError):
        lib.patch_manifest(["rigs", "puppet", "angles"], {})
    rec = lib.patch_manifest(["rigs", "puppet", "poses"], {"neutral": {}, "shrug": {"limbs": {"left_arm": {"shoulder": 40}}}}, "test")
    assert rec["note"] == "test"
    assert (puppet / "library/manifest_patches.jsonl").read_text().count("\n") == 1
    assert "shrug" in Library(puppet / "library").rig("puppet")["poses"]


def test_pose_tween_in_frame_state():
    from storypipe.timeline import _body_state
    tl = {"events": [{"shot_id": "S", "channel": "pose", "target": "p", "value": "point_up", "start_frame": 10, "end_frame": 20}],
          "lines": [], "samples_per_frame": 2000}
    plan = {"director": {"pose_tween_frames": 3}}
    sh = {"shot_id": "S"}
    a = {"instance_id": "p", "pose": "neutral"}
    ws = [_body_state(tl, plan, sh, a, f, f * 2000, [])["pose"]["w"] for f in range(10, 15)]
    assert ws == sorted(ws) and ws[0] < 1 and ws[-1] == 1.0
    after = _body_state(tl, plan, sh, a, 21, 0, [])["pose"]
    assert after["to"] == "neutral" and after["from"] == "point_up" and after["w"] < 1



def test_path_points_handles_relative_commands():
    from storypipe.rigmotion import path_points
    assert path_points("M10,10c5,0 10,5 10,10l-5,5h3v2z")[-1] == (18.0, 27.0)
    assert path_points("m5 5 l1 1 1 1")[-1] == (7.0, 7.0)


def _coverage_episode(puppet, with_events=True, pose_action_value="point_up"):
    ep = json.loads((puppet / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.2"
    ep["cast"]["GUEST"]["rig"] = "puppet"
    ep["cast"]["GUEST"].pop("character", None)
    b = ep["blocks"][0]
    b["direction"] = "Guest points up on BOOM and leans in; host stays still."
    b["actions"] = [{"id": "A1", "text": "guest points up", "kind": "gesture"},
                    {"id": "A2", "text": "host stays still", "kind": "static", "status": "static", "reason": "listener hold"},
                    {"id": "A3", "text": "guest leans in", "kind": "movement"}]
    b["lines"][0].pop("pose", None)
    ev = b["shots"][1]["events"]
    if with_events:
        ev.append({"at": {"line_id": "L2", "edge": "start"}, "channel": "pose", "target": "g", "value": pose_action_value, "action": "A1"})
        ev.append({"at": {"line_id": "L2", "edge": "start"}, "channel": "body", "target": "g", "value": "lean_in", "action": "A3", "duration_frames": 8})
    (puppet / "episodes/T02.json").write_text(json.dumps(ep))
    return puppet / "episodes/T02.json"


def test_action_coverage_end_to_end_visible(puppet, no_ml):
    from storypipe.produce import Production
    res = Production(puppet, _coverage_episode(puppet), preview=True).run()
    run = Path(res["run"])
    ac = json.loads((run / "review/action_coverage.json").read_text())
    st = {i["id"]: i["state"] for i in ac["items"]}
    assert st == {"A1": "realized_visible", "A2": "static", "A3": "realized_visible"}, ac
    vis = {(v["shot_id"], v["channel"]): v["visible"] for v in ac["event_visibility"]}
    assert vis[("S2", "pose")] and vis[("S2", "body")]
    assert vis[("S1", "expression")] is False  # fixture's no-op expression event (already neutral) is caught as not visible
    rep = (run / "production_report.md").read_text()
    assert "Action coverage" in rep and "Quality gates" in rep


def test_action_coverage_flags_missing_and_substituted(puppet, no_ml):
    from storypipe.coverage import planned_coverage
    from storypipe.director import make_plan
    p, lib = _ctx(puppet)
    path = _coverage_episode(puppet, with_events=False)
    ep = json.loads(path.read_text())
    plan = make_plan(ep, p, lib)
    ac = planned_coverage(ep, plan)
    assert ac["status"] == "fail" and {i["id"]: i["state"] for i in ac["items"]}["A1"] == "missing"
    # substituted pose ("wave" -> neutral via the fixture substitutions file) is not an implementation
    path = _coverage_episode(puppet, with_events=True, pose_action_value="wave")
    ep = json.loads(path.read_text())
    ac = planned_coverage(ep, make_plan(ep, p, lib))
    assert {i["id"]: i["state"] for i in ac["items"]}["A1"] == "substituted" and ac["status"] == "fail"
    # direction text without actions is reported
    ep["blocks"][0].pop("actions")
    ac = planned_coverage(ep, make_plan(ep, p, lib))
    assert ac["uncovered_direction_text"] and ac["status"] == "fail"


def test_event_without_visible_effect_is_caught(puppet, no_ml):
    """expression event to the expression the actor already has -> no pixels change -> realized_not_visible."""
    from storypipe.produce import Production
    path = _coverage_episode(puppet)
    ep = json.loads(path.read_text())
    b = ep["blocks"][0]
    b["actions"].append({"id": "A4", "text": "guest keeps a neutral face (no-op event)", "kind": "expression"})
    b["shots"][1]["events"].append({"at": {"line_id": "L2", "edge": "start"}, "channel": "expression", "target": "g", "value": "neutral", "action": "A4"})
    path.write_text(json.dumps(ep))
    res = Production(puppet, path, preview=True).run()
    ac = json.loads((Path(res["run"]) / "review/action_coverage.json").read_text())
    assert {i["id"]: i["state"] for i in ac["items"]}["A4"] == "realized_not_visible"
    assert ac["status"] == "fail"



def test_body_motion_on_rig_without_skeleton_is_visible(puppet, no_ml):
    """0.3.1: a recoil on a plain (non-skeleton) rig must move pixels; action coverage reports it visible."""
    from storypipe.produce import Production
    ep = json.loads((puppet / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.2"
    b = ep["blocks"][0]
    b["direction"] = "Host recoils."
    b["actions"] = [{"id": "R1", "text": "host recoils", "kind": "movement"}]
    b["shots"][0]["events"].append({"at": {"line_id": "L1", "edge": "start"}, "channel": "body", "target": "h", "value": "recoil",
                                    "action": "R1", "duration_frames": 8})
    (puppet / "episodes/T03.json").write_text(json.dumps(ep))
    res = Production(puppet, puppet / "episodes/T03.json", preview=True).run()
    ac = json.loads((Path(res["run"]) / "review/action_coverage.json").read_text())
    assert {i["id"]: i["state"] for i in ac["items"]}["R1"] == "realized_visible"


def test_import_staged_without_manifest_entry(project):
    from storypipe.library import Library
    from storypipe.project import Project
    p = Project.load(project) if hasattr(Project, "load") else Project(project)
    lib = Library(project / "library", p)
    svg = project / "x.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4"/></svg>')
    st = lib.stage(project / "staging", svg, "attachment", "series/x/att.svg", {})
    rec = lib.import_staged(Path(st["staged"]))
    assert rec["status"] == "imported" and (project / "library/series/x/att.svg").is_file()
