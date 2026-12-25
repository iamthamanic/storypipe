"""Path-only SVG outfit art: bbox pivot, rotation about the worn centre, freeze after detach."""
from __future__ import annotations

import io
import json
from pathlib import Path

import cairosvg
from PIL import Image

from storypipe.compose import compose_svg
from storypipe.library import Library
from storypipe.painted import geometry_bbox, path_samples
from storypipe.produce import Production
from storypipe.project import Project
from storypipe.splitscreen.pipeline import region_project
from test_v090_splitscreen import fake_align_block, make_split_project


def _svg(path: Path, body: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 460" width="300" height="460">' + body + "</svg>")


def path_project(root: Path) -> Path:
    make_split_project(root)
    lib = root / "library"
    _svg(lib / "rigs/pathrig/front/base.svg",
         '<g id="torso"><rect x="110" y="170" width="80" height="140" fill="#334"/></g>'
         '<g id="legs"><rect x="118" y="310" width="64" height="124" fill="#223"/></g>'
         '<g id="head"><circle cx="150" cy="120" r="36" fill="#dbb"/></g>')
    for e in ("neutral", "blink"):
        _svg(lib / f"rigs/pathrig/front/eyes_{e}.svg", '<circle cx="150" cy="114" r="3" fill="#fff"/>')
    for v in "XABCDEFGH":
        _svg(lib / f"rigs/pathrig/front/mouth_{v}.svg", '<ellipse cx="150" cy="136" rx="8" ry="3" fill="#422"/>')
    # Path-only garments. Boots sit near the bottom of the 300x460 canvas, far from the origin.
    _svg(lib / "rigs/pathrig/outfit/kit/front/boots.svg",
         '<path d="M124 400 C124 392 176 392 176 400 L176 434 L124 434 Z" fill="#c45c26"/>'
         '<path d="M128 408 h44" fill="none" stroke="#c45c26"/>')
    _svg(lib / "rigs/pathrig/outfit/kit/front/trousers.svg",
         '<path d="M120 300 L180 300 L176 398 L124 398 Z" fill="#2f6f4e"/>')
    man = json.loads((lib / "manifest.json").read_text())
    man["rigs"]["pathrig"] = {
        "species": "human", "fang_count": 0, "canvas": [0, 0, 300, 460], "ground": [150, 434], "status": "approved",
        "angles": {"front": {"base": "rigs/pathrig/front/base.svg",
                             "eyes": {"neutral": "rigs/pathrig/front/eyes_neutral.svg",
                                      "blink": "rigs/pathrig/front/eyes_blink.svg"},
                             "mouths": {v: f"rigs/pathrig/front/mouth_{v}.svg" for v in "XABCDEFGH"}}},
        "skeleton": {"hip": [150, 300], "neck": [150, 168], "head": "head", "upper_body": ["torso"], "limbs": {}},
        "poses": {"neutral": {}, "lean": {"torso": 18}},
        "outfits": {"kit": {"status": "approved", "views": {"front": {"add": [
            {"name": "trousers", "art": "rigs/pathrig/outfit/kit/front/trousers.svg", "parent": "legs", "z": "front"},
            {"name": "boots", "art": "rigs/pathrig/outfit/kit/front/boots.svg", "parent": "legs", "z": "front"},
        ]}}}},
        "clips": {"kick_off": {"end": "hold", "keys": [
            {"pose": "neutral", "frames": 2, "tween": 0,
             "detach": {"boots": {"detach": True, "dx": 0, "dy": 0, "rot": 0, "opacity": 1}}},
            {"pose": "neutral", "frames": 8, "tween": 8, "ease": "linear",
             "detach": {"boots": {"detach": True, "dx": 36, "dy": -18, "rot": 40, "opacity": 1},
                        "trousers": {"detach": True, "dx": 0, "dy": 0, "rot": 0, "opacity": 1}}},
            {"pose": "lean", "frames": 8, "tween": 8, "ease": "linear",
             "detach": {"boots": {"detach": True, "dx": 48, "dy": -24, "rot": 55, "opacity": 1},
                        "trousers": {"detach": True, "dx": -40, "dy": 16, "rot": -30, "opacity": 1}}},
        ]}},
    }
    (lib / "manifest.json").write_text(json.dumps(man))
    Library(lib).write_index()
    return root


def test_path_bbox_center_is_not_the_canvas_origin():
    import xml.etree.ElementTree as ET
    el = ET.fromstring('<g><path d="M124 400 C124 392 176 392 176 400 L176 434 L124 434 Z"/></g>')
    box = geometry_bbox(el)
    assert box is not None
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    assert abs(cx - 150) < 1.5
    assert 400 < cy < 434
    # relative curve and an arc contribute interior samples, not only endpoints
    samples = path_samples("M10 10 c 0 20 30 20 30 0 a 8 8 0 0 1 16 0")
    assert max(y for _, y in samples) > 20
    assert max(x for x, _ in samples) > 40


def _render(root, flight=None, pose="neutral"):
    p = Project.load(root)
    lib = Library(p.path("library"), p)
    shot = {"shot_id": "S", "camera": "wide", "focus": "f", "speaker": "f", "background": None, "props": [], "effects": [],
            "actors": [{"instance_id": "f", "role": "HOST", "rig": "pathrig", "angle": "front", "outfit": "kit",
                        "x": 0.5, "ground_y": 0.92, "scale": 1.5, "expression": "neutral", "pose": pose,
                        "base": "character/pathrig/front/base"}]}
    st = {"frame": 0, "actors": [{"instance_id": "f", "viseme": "X", "eyes": "neutral", "mood": "neutral",
                                  "pose": {"from": pose, "to": pose, "w": 1.0},
                                  **({"part_flight": flight} if flight else {})}]}
    svg = compose_svg(shot, st, {"zoom": 1, "tx": 0, "ty": 0}, region_project(p), lib, set())
    png = cairosvg.svg2png(bytestring=svg, output_width=1080, output_height=960)
    return Image.open(io.BytesIO(png)).convert("RGB")


def _hits(im, pred):
    return [(x, y) for y in range(min(940, im.height)) for x in range(im.width) if pred(im.getpixel((x, y)))]


def test_path_boot_rotation_keeps_worn_center(tmp_path):
    root = path_project(tmp_path / "path")
    assert Library(root / "library").validate({})["status"] == "pass"
    rest = _render(root)
    spun = _render(root, {"boots": {"dx": 0, "dy": 0, "rot": 35, "sx": 1, "sy": 1, "opacity": 1, "detach": 1}})
    boot = lambda p: p[0] > 150 and 60 < p[1] < 120 and p[2] < 70
    a, b = _hits(rest, boot), _hits(spun, boot)
    assert a and b
    cx = lambda h: sum(x for x, _ in h) / len(h)
    cy = lambda h: sum(y for _, y in h) / len(h)
    # rotation about the path centre keeps the centre near the worn position
    assert abs(cx(a) - cx(b)) <= 4 and abs(cy(a) - cy(b)) <= 4
    # and the boots are not swung around the canvas corner
    assert cy(b) > 500


def test_detached_boot_ignores_later_parent_pose(tmp_path, monkeypatch):
    import storypipe.produce as P
    monkeypatch.setattr(P, "align_line", fake_align_block)
    monkeypatch.setattr(P, "aligner_identity", lambda cfg: {"fake": True})
    root = path_project(tmp_path / "freeze")
    bg = root / "library/bg/stage_back.svg"
    bg.write_text(bg.read_text().replace("0 0 1080 960", "0 0 1240 1100").replace('width="1080" height="960"', 'width="1240" height="1100"'))
    proj = json.loads((root / "storypipe.project.json").read_text())
    proj["layout"]["regions"]["top"]["canvas"] = [1240, 1100]
    (root / "storypipe.project.json").write_text(json.dumps(proj))
    Library(root / "library").write_index()
    ep = {
        "schema_version": "3.9", "kind": "storypipe.episode_plan", "episode_id": "PATH", "title": "Path detach",
        "language": "en", "purpose": "benchmark",
        "cast": {"HOST": {"rig": "pathrig", "species": "human", "voice_profile": "host.en", "outfit": "kit"},
                 "GM": {"rig": "pathrig", "species": "human", "voice_profile": "gm.en", "offscreen": True}},
        "source_edit": {"media": "episode", "crossfade_ms": 180, "hold_ms": 200, "blocks": [
            {"id": "B1", "source_in_s": 0.4, "source_out_s": 2.2,
             "crops": [{"at_s": 0.0, "x": 420, "y": 40, "w": 1080, "h": 960}]},
            {"id": "B2", "source_in_s": 3.0, "source_out_s": 4.4,
             "crops": [{"at_s": 0.0, "x": 200, "y": 40, "w": 1080, "h": 960}]}]},
        "blocks": [
            {"id": "B1", "background": {"id": "stage"},
             "actors": [{"id": "h", "role": "HOST", "view": "front", "position": [0.5, 0.92], "scale": 1.5, "z": 10}],
             "lines": [{"id": "L1", "speaker": "GM", "text": "Boots off."},
                       {"id": "L2", "speaker": "HOST", "text": "They fly."}],
             "shots": [
                 {"id": "S1", "line_id": "L1", "camera": "wide"},
                 {"id": "S2", "line_id": "L2", "camera": "wide",
                  "events": [{"at": {"line_id": "L2", "edge": "start"}, "channel": "clip", "target": "h", "value": "kick_off"}]}]},
            {"id": "B2", "background": {"id": "stage"},
             "actors": [{"id": "h", "role": "HOST", "view": "front", "position": [0.5, 0.92], "scale": 1.5, "z": 10}],
             "lines": [{"id": "L3", "speaker": "HOST", "text": "Still off."}],
             "shots": [{"id": "S3", "line_id": "L3", "camera": "wide",
                        "events": [{"at": {"line_id": "L3", "edge": "start"}, "channel": "pose", "target": "h", "value": "lean"}]}]},
        ],
    }
    (root / "episodes").mkdir(exist_ok=True)
    (root / "episodes/PATH.json").write_text(json.dumps(ep))
    res = Production(root, root / "episodes/PATH.json", review_profile="draft").run()
    assert res["status"] == "ok", res.get("error")
    run = Path(res["run"])
    tl = json.loads((run / "timeline.json").read_text())
    shots = {s["shot_id"]: s for s in tl["shots"]}
    frames = json.loads((run / "frames.json").read_text())["frames"]
    cache = root / "cache"

    def save(name, idx):
        dst = tmp_path / f"{name}.png"
        dst.write_bytes((cache / frames[idx]).read_bytes())
        return Image.open(dst).convert("RGB"), dst

    before, before_p = save("before", max(0, shots["S2"]["start_frame"] - 1))
    flight, flight_p = save("flight", min(len(frames) - 1, shots["S2"]["start_frame"] + 5))
    after, after_p = save("after", min(len(frames) - 1, shots["S3"]["start_frame"] + 2))
    held, _ = save("held", min(len(frames) - 1, shots["S3"]["start_frame"] + 6))
    boot = lambda p: p[0] > 150 and 60 < p[1] < 130 and p[2] < 80
    b0, bf, ba, bh = _hits(before, boot), _hits(flight, boot), _hits(after, boot), _hits(held, boot)
    assert b0 and bf and ba and bh
    cy = lambda h: sum(y for _, y in h) / len(h)
    cx = lambda h: sum(x for x, _ in h) / len(h)
    assert cy(b0) > 500
    assert abs(cx(bf) - cx(b0)) > 6 or abs(cy(bf) - cy(b0)) > 6
    # S3 applies a lean pose. The detached boots stay where the held flight left them.
    assert abs(cx(ba) - cx(bh)) <= 3 and abs(cy(ba) - cy(bh)) <= 3
    torso = lambda p: p[0] < 70 and p[1] < 70 and p[2] < 80
    t_before, t_after = _hits(before, torso), _hits(after, torso)
    assert t_before and t_after
    assert abs(cx(t_after) - cx(t_before)) > 4 or abs(cy(t_after) - cy(t_before)) > 4
    from test_v090_pixels import _publish
    _publish(before_p, "path_demo_before.png")
    _publish(flight_p, "path_demo_flight.png")
    _publish(after_p, "path_demo_after.png")
    mp4 = tmp_path / "path_demo.mp4"
    mp4.write_bytes(Path(res["video"]).read_bytes())
    _publish(mp4, "path_demo.mp4")
