"""Painted PNG part rigs: pivot rotation, parent follow, detach flight, overlay on a moving anchor."""
from __future__ import annotations

import json
from pathlib import Path

import cairosvg
from PIL import Image

from storypipe.compose import compose_svg
from storypipe.library import Library
from storypipe.painted import resolve
from storypipe.project import Project
from storypipe.splitscreen.fx import actor_anchor
from storypipe.splitscreen.pipeline import region_project
from test_v090_splitscreen import make_split_project


def _solid(path: Path, size, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", size, (*color, 255)).save(path)


def _rig_project(root: Path) -> Path:
    make_split_project(root)
    lib = root / "library"
    # 40x12 red arm, pivot at left centre (2, 6); tip marker is the right end
    _solid(lib / "rigs/fig/arm.png", (40, 12), (220, 30, 30))
    _solid(lib / "rigs/fig/hand.png", (10, 10), (30, 60, 220))
    _solid(lib / "rigs/fig/torso.png", (36, 50), (40, 40, 40))
    _solid(lib / "rigs/fig/vest.png", (28, 24), (230, 200, 40))
    _solid(lib / "rigs/fig/base.png", (8, 8), (0, 0, 0))
    for e in ("neutral", "blink"):
        _solid(lib / f"rigs/fig/eyes_{e}.png", (4, 4), (255, 255, 255))
    for v in "XABCDEFGH":
        _solid(lib / f"rigs/fig/mouth_{v}.png", (4, 4), (20, 20, 20))
    man = json.loads((lib / "manifest.json").read_text())
    man["rigs"]["fig"] = {
        "species": "human", "fang_count": 0, "canvas": [0, 0, 200, 240], "ground": [100, 220], "status": "approved",
        "angles": {"front": {"base": "rigs/fig/base.png",
                             "eyes": {"neutral": "rigs/fig/eyes_neutral.png", "blink": "rigs/fig/eyes_blink.png"},
                             "mouths": {v: f"rigs/fig/mouth_{v}.png" for v in "XABCDEFGH"}}},
        "painted_parts": {"front": {
            "torso": {"art": "rigs/fig/torso.png", "pivot": [18, 46], "at": [100, 180], "z": 10},
            "arm": {"art": "rigs/fig/arm.png", "pivot": [2, 6], "at": [16, -20], "parent": "torso", "z": 20},
            "hand": {"art": "rigs/fig/hand.png", "pivot": [5, 5], "at": [38, 0], "parent": "arm", "z": 21},
            "vest": {"art": "rigs/fig/vest.png", "pivot": [14, 12], "at": [0, -16], "parent": "torso", "z": 15, "detachable": True},
        }},
        "anchors": {"hip": {"part": "torso", "at": {"front": [18, 30]}}},
        "poses": {
            "neutral": {},
            "arm_up": {"painted": {"arm": {"rot": -90}}},
        },
        "painted_motion": {"torso": {"sway_deg": 0, "breathe_px": 0}},
        "clips": {"toss_vest": {"end": "hold", "keys": [
            {"pose": "neutral", "frames": 2, "tween": 0,
             "painted": {"vest": {"detach": True, "dx": 0, "dy": 0, "rot": 0, "opacity": 1}}},
            {"pose": "neutral", "frames": 6, "tween": 6, "ease": "linear",
             "painted": {"vest": {"detach": True, "dx": 70, "dy": -40, "rot": 50, "opacity": 0.2}}},
        ]}},
    }
    (lib / "manifest.json").write_text(json.dumps(man))
    Library(lib).write_index()
    return root


def _render(root: Path, pose: str, frame: int = 0, clip=None) -> tuple[Image.Image, dict]:
    p = Project.load(root)
    lib = Library(p.path("library"), p)
    shot = {"shot_id": "S", "camera": "wide", "focus": "f", "speaker": "f",
            "background": None, "props": [], "effects": [],
            "actors": [{"instance_id": "f", "role": "HOST", "rig": "fig", "angle": "front",
                        "x": 0.5, "ground_y": 0.85, "scale": 1.0, "expression": "neutral", "pose": pose,
                        "base": "character/fig/front/base"}]}
    st = {"frame": frame, "actors": [{"instance_id": "f", "viseme": "X", "eyes": "neutral", "mood": "neutral",
                                      "pose": {"from": pose, "to": pose, "w": 1.0},
                                      **({"painted_clip": clip} if clip else {})}]}
    posed = {}
    svg = compose_svg(shot, st, {"zoom": 1, "tx": 0, "ty": 0}, region_project(p), lib, set(), posed_out=posed)
    png = cairosvg.svg2png(bytestring=svg, output_width=1080, output_height=960)
    Path("/tmp/painted_frame.png").write_bytes(png)
    return Image.open(__import__("io").BytesIO(png)).convert("RGB"), posed["f"]


def _find(img: Image.Image, color, tol=40):
    px = img.load()
    hits = []
    for y in range(img.height):
        for x in range(img.width):
            r, g, b = px[x, y]
            if abs(r - color[0]) < tol and abs(g - color[1]) < tol and abs(b - color[2]) < tol:
                hits.append((x, y))
    return hits


def test_resolve_rotates_child_with_parent():
    rig = {"painted_parts": {"front": {
        "torso": {"pivot": [0, 0], "at": [100, 100], "z": 1},
        "arm": {"pivot": [0, 0], "at": [20, 0], "parent": "torso", "z": 2},
    }}, "poses": {"neutral": {}, "turn": {"painted": {"torso": {"rot": 90}}}}}
    rest = resolve(rig, "front", "neutral", "neutral", 1, None, 0, 0)
    turned = resolve(rig, "front", "turn", "turn", 1, None, 0, 0)
    # arm pivot sits 20 px to the right of the torso pivot at rest
    assert abs(rest["arm"]["pivot_world"][0] - 120) < 0.01
    assert abs(rest["arm"]["pivot_world"][1] - 100) < 0.01
    # +90 deg clockwise: local +x maps to +y (screen down)
    assert abs(turned["arm"]["pivot_world"][0] - 100) < 0.05
    assert abs(turned["arm"]["pivot_world"][1] - 120) < 0.05


def test_painted_arm_rotation_moves_pixels(tmp_path):
    root = _rig_project(tmp_path / "fig")
    rest, posed = _render(root, "neutral")
    up, _ = _render(root, "arm_up")
    red_rest = _find(rest, (220, 30, 30))
    red_up = _find(up, (220, 30, 30))
    assert red_rest and red_up
    cx0 = sum(x for x, _ in red_rest) / len(red_rest)
    cy0 = sum(y for _, y in red_rest) / len(red_rest)
    cx1 = sum(x for x, _ in red_up) / len(red_up)
    cy1 = sum(y for _, y in red_up) / len(red_up)
    # -90 deg swings the rightward arm upward: centre moves up and left
    assert cy1 < cy0 - 8
    assert abs(cx1 - cx0) > 4
    # child hand follows the arm
    blue_rest = _find(rest, (30, 60, 220))
    blue_up = _find(up, (30, 60, 220))
    assert blue_rest and blue_up
    assert sum(y for _, y in blue_up) / len(blue_up) < sum(y for _, y in blue_rest) / len(blue_rest) - 8


def test_detach_flies_vest_and_overlay_follows_hip(tmp_path):
    root = _rig_project(tmp_path / "fig2")
    rig = Library(root / "library").rig("fig")
    keys = rig["clips"]["toss_vest"]["keys"]
    worn, worn_pose = _render(root, "neutral")
    start, start_pose = _render(root, "neutral", frame=0, clip={"keys": keys, "t": 0})
    mid, _ = _render(root, "neutral", frame=4, clip={"keys": keys, "t": 4})
    end, posed = _render(root, "neutral", frame=7, clip={"keys": keys, "t": 7})
    gold_worn = _find(worn, (230, 200, 40), tol=50)
    gold0 = _find(start, (230, 200, 40), tol=50)
    gold1 = _find(mid, (230, 200, 40), tol=80)
    assert gold_worn and gold0
    cx = lambda hits: sum(x for x, _ in hits) / len(hits)
    cy = lambda hits: sum(y for _, y in hits) / len(hits)
    # detach with dx=dy=0 must keep the vest where it was worn
    assert abs(cx(gold0) - cx(gold_worn)) <= 3 and abs(cy(gold0) - cy(gold_worn)) <= 3
    assert abs(start_pose["painted"]["vest"]["pivot_world"][0] - worn_pose["painted"]["vest"]["pivot_world"][0]) < 0.05
    assert abs(start_pose["painted"]["vest"]["pivot_world"][1] - worn_pose["painted"]["vest"]["pivot_world"][1]) < 0.05
    assert gold1
    assert abs(cx(gold1) - cx(gold0)) > 10 or abs(cy(gold1) - cy(gold0)) > 10
    assert posed["painted"]["vest"]["pivot_world"][0] > start_pose["painted"]["vest"]["pivot_world"][0] + 20
    p = Project.load(root)
    shot = {"actors": [{"instance_id": "f", "rig": "fig", "angle": "front", "x": 0.5, "ground_y": 0.85, "scale": 1.0}]}
    xy = actor_anchor(shot, {"painted": {"f": posed["painted"]}}, "f", "hip", 1080, 960, Library(root / "library"))
    # actor matrix: x=0.5*1080-100, y=0.85*960-220; hip local on torso
    from storypipe.painted import anchor_rig
    rig_xy = anchor_rig(posed["painted"], Library(root / "library").rig("fig"), "front", "hip")
    expect = (0.5 * 1080 - 100 + rig_xy[0], 0.85 * 960 - 220 + rig_xy[1])
    assert xy is not None
    assert abs(xy[0] - expect[0]) < 0.05 and abs(xy[1] - expect[1]) < 0.05
    start.save(tmp_path / "painted_rest.png")
    end.save(tmp_path / "painted_detach.png")
