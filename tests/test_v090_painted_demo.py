"""Split-screen produce demo with a synthetic multi-part painted rig. No series characters."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from PIL import Image, ImageDraw

from storypipe.library import Library
from storypipe.produce import Production
from test_v090_splitscreen import fake_align_block, make_split_project


def _part(path: Path, size, draw):
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    draw(ImageDraw.Draw(im))
    im.save(path)


def build_demo(root: Path) -> Path:
    make_split_project(root)
    lib = root / "library"
    d = lib / "rigs/demo"
    _part(d / "base.png", (8, 8), lambda dr: dr.rectangle((0, 0, 7, 7), fill=(0, 0, 0, 0)))
    _part(d / "torso.png", (70, 90), lambda dr: dr.ellipse((4, 4, 66, 86), fill=(70, 110, 80, 255)))
    _part(d / "head.png", (64, 64), lambda dr: dr.ellipse((2, 2, 62, 62), fill=(232, 196, 160, 255)))
    _part(d / "arm.png", (54, 16), lambda dr: dr.rounded_rectangle((0, 2, 53, 14), radius=6, fill=(196, 64, 54, 255)))
    _part(d / "hand.png", (18, 18), lambda dr: dr.ellipse((1, 1, 17, 17), fill=(232, 196, 160, 255)))
    _part(d / "vest.png", (52, 40), lambda dr: dr.polygon([(4, 8), (48, 8), (44, 36), (8, 36)], fill=(220, 180, 40, 255)))
    _part(d / "overlay.png", (16, 16), lambda dr: dr.rectangle((0, 0, 15, 15), fill=(20, 20, 20, 220)))
    for e in ("neutral", "blink"):
        _part(d / f"eyes_{e}.png", (4, 4), lambda dr: dr.point((1, 1), fill=(0, 0, 0, 0)))
    for v in "XABCDEFGH":
        _part(d / f"mouth_{v}.png", (4, 4), lambda dr: dr.point((1, 1), fill=(0, 0, 0, 0)))
    man = json.loads((lib / "manifest.json").read_text())
    man["rigs"]["demo"] = {
        "species": "human", "fang_count": 0, "canvas": [0, 0, 220, 280], "ground": [110, 260], "status": "approved",
        "angles": {"front": {"base": "rigs/demo/base.png",
                             "eyes": {"neutral": "rigs/demo/eyes_neutral.png", "blink": "rigs/demo/eyes_blink.png"},
                             "mouths": {v: f"rigs/demo/mouth_{v}.png" for v in "XABCDEFGH"}}},
        "painted_parts": {"front": {
            "torso": {"art": "rigs/demo/torso.png", "pivot": [35, 82], "at": [110, 210], "z": 10},
            "head": {"art": "rigs/demo/head.png", "pivot": [32, 58], "at": [0, -70], "parent": "torso", "z": 30},
            "arm": {"art": "rigs/demo/arm.png", "pivot": [4, 8], "at": [28, -50], "parent": "torso", "z": 20},
            "hand": {"art": "rigs/demo/hand.png", "pivot": [9, 9], "at": [50, 0], "parent": "arm", "z": 21},
            "vest": {"art": "rigs/demo/vest.png", "pivot": [26, 8], "at": [0, -48], "parent": "torso", "z": 15},
        }},
        "anchors": {"chest": {"part": "vest", "at": {"front": [26, 20]}}},
        "poses": {"neutral": {}, "arm_up": {"painted": {"arm": {"rot": -80}}}},
        "painted_motion": {
            "torso": {"breathe_px": 3, "breathe_period": 16, "sway_deg": 2.5, "sway_period": 28},
            "head": {"follow": "torso", "delay": 2, "gain": 0.55},
        },
        "clips": {
            "raise_arm": {"keys": [
                {"pose": "neutral", "frames": 6, "tween": 6, "painted": {"arm": {"rot": 0}}},
                {"pose": "arm_up", "frames": 10, "tween": 8, "painted": {"arm": {"rot": -80}}},
            ]},
            "toss_vest": {"end": "hold", "keys": [
                {"pose": "arm_up", "frames": 2, "tween": 0,
                 "painted": {"vest": {"detach": True, "dx": 0, "dy": 0, "rot": 0, "opacity": 1}}},
                {"pose": "arm_up", "frames": 12, "tween": 12, "ease": "linear",
                 "painted": {"vest": {"detach": True, "dx": 80, "dy": -55, "rot": 40, "opacity": 0.85}}},
            ]},
        },
    }
    man["overlays"] = {"mosaic": {"path": "rigs/demo/overlay.png", "viewBox": [0, 0, 16, 16]}}
    man["backgrounds"]["close"] = {"views": {"establishing": {"back": "bg/stage_back.svg"}}, "status": "approved"}
    (lib / "manifest.json").write_text(json.dumps(man))
    Library(lib).write_index()

    proj = json.loads((root / "storypipe.project.json").read_text())
    proj["layout"]["regions"]["top"]["canvas"] = [1240, 1100]
    proj["source_edit"]["hold_ms"] = 200
    (root / "storypipe.project.json").write_text(json.dumps(proj))
    bg = lib / "bg/stage_back.svg"
    bg.write_text(bg.read_text().replace("0 0 1080 960", "0 0 1240 1100").replace('width="1080" height="960"', 'width="1240" height="1100"'))
    Library(lib).write_index()

    ep = {
        "schema_version": "3.9", "kind": "storypipe.episode_plan", "episode_id": "DEMO", "title": "Painted demo",
        "language": "en", "purpose": "benchmark",
        "cast": {"HOST": {"rig": "demo", "species": "human", "voice_profile": "host.en"},
                 "GM": {"rig": "demo", "species": "human", "voice_profile": "gm.en", "offscreen": True}},
        "source_edit": {"media": "episode", "crossfade_ms": 180, "hold_ms": 200, "blocks": [
            {"id": "B1", "source_in_s": 0.4, "source_out_s": 2.4,
             "crops": [{"at_s": 0.0, "x": 420, "y": 40, "w": 1080, "h": 960}]},
            {"id": "B2", "source_in_s": 3.0, "source_out_s": 4.6,
             "crops": [{"at_s": 0.0, "x": 200, "y": 40, "w": 1080, "h": 960}]},
        ]},
        "blocks": [
            {"id": "B1", "background": {"id": "stage"},
             "actors": [{"id": "h", "role": "HOST", "view": "front", "position": [0.5, 0.92], "scale": 1.6, "z": 10}],
             "lines": [{"id": "L1", "speaker": "GM", "text": "Look here."},
                       {"id": "L2", "speaker": "HOST", "text": "I see it."}],
             "shots": [
                 {"id": "S1", "line_id": "L1", "camera": "wide",
                  "region_camera": {"from": {"zoom": 1.0, "cx": 620, "cy": 550, "rot": 0},
                                    "to": {"zoom": 1.08, "cx": 620, "cy": 540, "rot": -1.2}, "curve": "ease_in_out"},
                  "events": [
                      {"at": {"line_id": "L1", "edge": "start"}, "channel": "clip", "target": "h", "value": "raise_arm"},
                      {"at": {"line_id": "L1", "edge": "start"}, "channel": "overlay", "target": "h",
                       "value": "mosaic", "anchor": "chest"},
                  ],
                  "cuts": [{"at": {"line_id": "L1", "edge": "word_start", "word_index": 1},
                            "camera": "wide", "background": {"id": "close"}, "actors": ["h"]}]},
                 {"id": "S2", "line_id": "L2", "camera": "wide", "transition": "crossfade", "transition_ms": 160,
                  "events": [
                      {"at": {"line_id": "L2", "edge": "start"}, "channel": "clip", "target": "h", "value": "toss_vest"},
                      {"at": {"line_id": "L2", "edge": "start"}, "channel": "overlay", "target": "h",
                       "value": "mosaic", "anchor": "chest"},
                  ]},
             ]},
            {"id": "B2", "background": {"id": "stage"},
             "actors": [{"id": "h", "role": "HOST", "view": "front", "position": [0.5, 0.92], "scale": 1.6, "z": 10}],
             "lines": [{"id": "L3", "speaker": "HOST", "text": "Done now."}],
             "shots": [{"id": "S3", "line_id": "L3", "camera": "wide"}]},
        ],
    }
    (root / "episodes/DEMO.json").write_text(json.dumps(ep))
    return root


def _publish(src: Path, name: str):
    dest_root = os.environ.get("STORYPIPE_ARTIFACT_DIR")
    if not dest_root:
        opt = Path("/opt/cursor/artifacts")
        if opt.is_dir() and os.access(opt, os.W_OK):
            dest_root = str(opt)
    if dest_root:
        dest = Path(dest_root)
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest / name)


def test_painted_splitscreen_produce_demo(tmp_path, monkeypatch):
    import storypipe.produce as P
    monkeypatch.setattr(P, "align_line", fake_align_block)
    monkeypatch.setattr(P, "aligner_identity", lambda cfg: {"fake": True})
    root = build_demo(tmp_path / "demo")
    res = Production(root, root / "episodes/DEMO.json", review_profile="draft").run()
    assert res["status"] == "ok", res.get("error")
    run = Path(res["run"])
    verify = json.loads((run / "verify.json").read_text())
    assert verify["status"] == "pass", verify["checks"]
    assert (verify["width"], verify["height"], verify["fps"]) == (1080, 1920, 25)
    frames = json.loads((run / "frames.json").read_text())["frames"]
    tl = json.loads((run / "timeline.json").read_text())
    shots = {s["shot_id"]: s for s in tl["shots"]}
    cache = root / "cache"
    picks = {"start": 2, "arm_up": 12, "before_detach": max(0, shots["S2"]["start_frame"] - 1),
             "flight": min(len(frames) - 1, shots["S2"]["start_frame"] + 8),
             "after": min(len(frames) - 1, shots["S3"]["start_frame"] + 2)}
    saved = {}
    for name, idx in picks.items():
        idx = min(idx, len(frames) - 1)
        src = cache / frames[idx]
        dst = tmp_path / f"demo_{name}.png"
        shutil.copyfile(src, dst)
        saved[name] = dst
        _publish(dst, f"painted_demo_{name}.png")
    mp4 = Path(res["video"])
    local_mp4 = tmp_path / "painted_demo.mp4"
    shutil.copyfile(mp4, local_mp4)
    _publish(local_mp4, "painted_demo.mp4")
    # seam and split regions on the start frame
    im = Image.open(saved["start"]).convert("RGB")
    seam = im.getpixel((40, 959))
    assert seam[0] > 180 and seam[1] > 140 and seam[2] < 120
    assert im.getpixel((540, 200)) != im.getpixel((540, 1400))
    # overlay is a dark square; it must be present while the vest is worn
    dark = 0
    px = im.load()
    for y in range(700, 1100):
        for x in range(400, 700):
            r, g, b = px[x, y]
            if r < 40 and g < 40 and b < 40:
                dark += 1
    assert dark > 20
    # vest stays off the body in the shot after the toss
    after = Image.open(saved["after"]).convert("RGB")
    def vest_hits(im):
        hits = []
        px = im.load()
        for y in range(0, 900):  # stay above the gold seam and caption
            for x in range(1080):
                r, g, b = px[x, y]
                if r > 170 and 120 < g < 210 and b < 90:
                    hits.append((x, y))
        return hits
    before = vest_hits(Image.open(saved["before_detach"]).convert("RGB"))
    gold = vest_hits(after)
    assert before and gold, "detached vest should still be visible after the toss"
    cx = lambda hits: sum(x for x, _ in hits) / len(hits)
    cy = lambda hits: sum(y for _, y in hits) / len(hits)
    # the following shot must not put the vest back on the torso
    assert abs(cx(gold) - cx(before)) > 25 or abs(cy(gold) - cy(before)) > 25
