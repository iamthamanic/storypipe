"""Detach persists across shots, reattach is explicit, SVG outfit layers can fly off."""
from __future__ import annotations

import json
from pathlib import Path

import cairosvg
from PIL import Image

from storypipe.compose import compose_svg
from storypipe.library import Library
from storypipe.produce import Production
from storypipe.project import Project
from storypipe.splitscreen.pipeline import region_project
from storypipe.timeline import frame_state, part_flight_at
from test_v090_painted_parts import _find, _render, _rig_project
from test_v090_splitscreen import fake_align_block, make_split_project


def test_part_flight_holds_detach_into_the_next_shot():
    keys = [
        {"pose": "neutral", "frames": 2, "painted": {"vest": {"detach": True, "dx": 0, "dy": 0}}},
        {"pose": "neutral", "frames": 4, "tween": 4, "painted": {"vest": {"detach": True, "dx": 40, "dy": -10, "opacity": 0.8}}},
    ]
    tl = {"events": [{"channel": "clip", "target": "h", "shot_id": "S2", "start_frame": 10, "end_frame": 20,
                      "end": "hold", "keys": keys}]}
    held = part_flight_at(tl, "h", 24)
    assert held["vest"]["detach"] == 1
    assert held["vest"]["dx"] == 40
    tl["events"].append({"channel": "clip", "target": "h", "shot_id": "S3", "start_frame": 22, "end_frame": 30,
                         "keys": [{"pose": "neutral", "frames": 2, "painted": {"vest": {"detach": False}}}]})
    back = part_flight_at(tl, "h", 24)
    assert back["vest"]["detach"] == 0


def test_reattach_puts_the_vest_back(tmp_path):
    root = _rig_project(tmp_path / "fig")
    rig = Library(root / "library").rig("fig")
    keys = rig["clips"]["toss_vest"]["keys"]
    worn, _ = _render(root, "neutral")
    flown, _ = _render(root, "neutral", frame=5, clip={"keys": keys, "t": 5})
    back, _ = _render(root, "neutral", frame=8, clip={"flight": {"vest": {
        "dx": 0, "dy": 0, "rot": 0, "sx": 1, "sy": 1, "opacity": 1, "detach": 0}}})
    gold_worn = _find(worn, (230, 200, 40), tol=50)
    gold_back = _find(back, (230, 200, 40), tol=50)
    faded = [(x, y) for y in range(flown.height) for x in range(flown.width)
             if (lambda p: p[0] > 90 and p[1] > 70 and p[2] < 50 and p[0] > p[2] + 40)(flown.getpixel((x, y)))]
    assert gold_worn and gold_back and faded
    cx = lambda hits: sum(x for x, _ in hits) / len(hits)
    assert abs(cx(gold_back) - cx(gold_worn)) <= 3
    assert abs(cx(faded) - cx(gold_worn)) > 10


def _svg(path: Path, body: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 460" width="300" height="460">' + body + "</svg>")


def _svg_project(root: Path) -> Path:
    make_split_project(root)
    lib = root / "library"
    _svg(lib / "rigs/skel/front/base.svg",
         '<g id="torso"><rect x="110" y="180" width="80" height="120" fill="#334"/></g>'
         '<g id="head"><circle cx="150" cy="120" r="40" fill="#dbb"/></g>'
         '<g id="legs"><rect x="120" y="300" width="60" height="120" fill="#223"/></g>')
    for e in ("neutral", "blink"):
        _svg(lib / f"rigs/skel/front/eyes_{e}.svg", '<circle cx="150" cy="115" r="4" fill="#fff"/>')
    for v in "XABCDEFGH":
        _svg(lib / f"rigs/skel/front/mouth_{v}.svg", '<ellipse cx="150" cy="140" rx="10" ry="4" fill="#422"/>')
    _svg(lib / "rigs/skel/outfit/kit/front/vest.svg", '<rect x="112" y="190" width="76" height="50" fill="#e6c828"/>')
    _svg(lib / "rigs/skel/outfit/kit/front/trousers.svg", '<rect x="118" y="250" width="64" height="70" fill="#3a6ea5"/>')
    man = json.loads((lib / "manifest.json").read_text())
    man["rigs"]["skel"] = {
        "species": "human", "fang_count": 0, "canvas": [0, 0, 300, 460], "ground": [150, 434], "status": "approved",
        "angles": {"front": {"base": "rigs/skel/front/base.svg",
                             "eyes": {"neutral": "rigs/skel/front/eyes_neutral.svg", "blink": "rigs/skel/front/eyes_blink.svg"},
                             "mouths": {v: f"rigs/skel/front/mouth_{v}.svg" for v in "XABCDEFGH"}}},
        "skeleton": {"hip": [150, 290], "neck": [150, 170], "head": "head", "upper_body": ["torso"], "limbs": {}},
        "poses": {"neutral": {}},
        "outfits": {"kit": {"status": "approved", "views": {"front": {
            "add": [{"name": "vest", "art": "rigs/skel/outfit/kit/front/vest.svg", "parent": "torso", "z": "front"},
                    {"name": "trousers", "art": "rigs/skel/outfit/kit/front/trousers.svg", "parent": "legs", "z": "front"}]}}}},
        "clips": {"undress": {"end": "hold", "keys": [
            {"pose": "neutral", "frames": 2, "tween": 0,
             "detach": {"vest": {"detach": True, "dx": 0, "dy": 0, "rot": 0, "opacity": 1}}},
            {"pose": "neutral", "frames": 8, "tween": 8, "ease": "linear",
             "detach": {"vest": {"detach": True, "dx": 70, "dy": -30, "rot": 25, "opacity": 1},
                        "trousers": {"detach": True, "dx": 0, "dy": 0, "opacity": 1}}},
            {"pose": "neutral", "frames": 8, "tween": 8, "ease": "linear",
             "detach": {"vest": {"detach": True, "dx": 90, "dy": -40, "rot": 30, "opacity": 1},
                        "trousers": {"detach": True, "dx": -60, "dy": 40, "rot": -20, "opacity": 1}}},
        ]}},
    }
    (lib / "manifest.json").write_text(json.dumps(man))
    Library(lib).write_index()
    return root


def _svg_render(root: Path, flight=None, torso=0):
    p = Project.load(root)
    lib = Library(p.path("library"), p)
    shot = {"shot_id": "S", "camera": "wide", "focus": "f", "speaker": "f", "background": None, "props": [], "effects": [],
            "actors": [{"instance_id": "f", "role": "HOST", "rig": "skel", "angle": "front", "outfit": "kit",
                        "x": 0.5, "ground_y": 0.9, "scale": 1.4, "expression": "neutral", "pose": "neutral",
                        "base": "character/skel/front/base"}]}
    pose = {"from": "neutral", "to": "neutral", "w": 1.0}
    if torso:
        # pose torso is applied by the skeleton; keep the call simple and pass flight only
        pass
    st = {"frame": 0, "actors": [{"instance_id": "f", "viseme": "X", "eyes": "neutral", "mood": "neutral",
                                  "pose": pose, **({"part_flight": flight} if flight else {})}]}
    svg = compose_svg(shot, st, {"zoom": 1, "tx": 0, "ty": 0}, region_project(p), lib, set())
    png = cairosvg.svg2png(bytestring=svg, output_width=1080, output_height=960)
    import io
    return Image.open(io.BytesIO(png)).convert("RGB"), svg


def test_svg_outfit_detach_keeps_worn_position_then_flies(tmp_path):
    root = _svg_project(tmp_path / "svg")
    lib = Library(root / "library")
    assert lib.validate({})["status"] == "pass", lib.validate({})["errors"]
    rest, svg0 = _svg_render(root)
    assert b"_detached_" not in svg0
    start, _ = _svg_render(root, {"vest": {"dx": 0, "dy": 0, "rot": 0, "sx": 1, "sy": 1, "opacity": 1, "detach": 1}})
    flown, svg1 = _svg_render(root, {"vest": {"dx": 70, "dy": -30, "rot": 25, "sx": 1, "sy": 1, "opacity": 1, "detach": 1}})
    assert b"_detached_vest" in svg1
    gold0 = _find(rest, (230, 200, 40), tol=40)
    golds = _find(start, (230, 200, 40), tol=40)
    gold1 = _find(flown, (230, 200, 40), tol=50)
    assert gold0 and golds and gold1
    cx = lambda hits: sum(x for x, _ in hits) / len(hits)
    cy = lambda hits: sum(y for _, y in hits) / len(hits)
    assert abs(cx(golds) - cx(gold0)) <= 3 and abs(cy(golds) - cy(gold0)) <= 3
    assert abs(cx(gold1) - cx(gold0)) > 12 or abs(cy(gold1) - cy(gold0)) > 8
    # trousers have not detached yet
    blue = _find(flown, (58, 110, 165), tol=40)
    blue0 = _find(rest, (58, 110, 165), tol=40)
    assert blue and blue0
    assert abs(cx(blue) - cx(blue0)) <= 3


def test_svg_unused_detach_matches_plain_pose(tmp_path):
    root = _svg_project(tmp_path / "svg2")
    a, sa = _svg_render(root)
    b, sb = _svg_render(root, {})
    assert sa == sb
    assert a.tobytes() == b.tobytes()
