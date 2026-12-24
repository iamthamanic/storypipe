"""Pixel checks for composition cuts (E7) and sequence start (E12), plus an SVG undress demo."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from PIL import Image

from storypipe.library import Library
from storypipe.produce import Production
from test_v090_detach_persist import _svg, _svg_project
from test_v090_splitscreen import fake_align_block, make_split_project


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


def _produce(root: Path, episode: str, monkeypatch):
    import storypipe.produce as P
    monkeypatch.setattr(P, "align_line", fake_align_block)
    monkeypatch.setattr(P, "aligner_identity", lambda cfg: {"fake": True})
    res = Production(root, root / f"episodes/{episode}.json", review_profile="draft").run()
    assert res["status"] == "ok", res.get("error")
    return res


def test_e7_composition_cut_changes_background_pixels(tmp_path, monkeypatch):
    root = make_split_project(tmp_path / "cut")
    lib = root / "library"
    (lib / "bg/close_back.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 960" width="1080" height="960">'
        '<rect width="1080" height="960" fill="#8b1e3f"/></svg>')
    man = json.loads((lib / "manifest.json").read_text())
    man["backgrounds"]["close"] = {"views": {"establishing": {"back": "bg/close_back.svg"}}, "status": "approved"}
    (lib / "manifest.json").write_text(json.dumps(man))
    Library(lib).write_index()
    ep = json.loads((root / "episodes/SP01.json").read_text())
    ep["blocks"][0]["shots"][0]["cuts"] = [{
        "at": {"line_id": "L1", "edge": "word_start", "word_index": 1},
        "camera": "wide", "background": {"id": "close"}, "actors": ["h"]}]
    (root / "episodes/SP01.json").write_text(json.dumps(ep))
    res = _produce(root, "SP01", monkeypatch)
    run = Path(res["run"])
    tl = json.loads((run / "timeline.json").read_text())
    cut = tl["cuts"][0]["start_frame"]
    frames = json.loads((run / "frames.json").read_text())["frames"]
    before = Image.open(root / "cache" / frames[max(0, cut - 1)]).convert("RGB")
    after = Image.open(root / "cache" / frames[min(len(frames) - 1, cut + 1)]).convert("RGB")
    # top-left of the cartoon region is background, away from the actor
    assert before.getpixel((20, 20))[1] > before.getpixel((20, 20))[0]
    assert after.getpixel((20, 20))[0] > after.getpixel((20, 20))[1]
    assert before.getpixel((20, 20)) != after.getpixel((20, 20))


def test_e12_sequence_start_changes_pixels(tmp_path, monkeypatch):
    root = make_split_project(tmp_path / "seq")
    lib = root / "library"
    (lib / "rasters").mkdir(exist_ok=True)
    for i, color in enumerate(((220, 20, 20, 255), (20, 40, 220, 255))):
        Image.new("RGBA", (80, 80), color).save(lib / f"rasters/seq_{i}.png")
    man = json.loads((lib / "manifest.json").read_text())
    man["props"] = {"blink": {"status": "approved", "views": {"front": {
        "raster": ["rasters/seq_0.png", "rasters/seq_1.png"], "exposure": 1, "loop": False, "anchor": [40, 40]}}}}
    for i, color in enumerate(((220, 20, 20, 255), (20, 40, 220, 255))):
        Image.new("RGBA", (80, 80), color).save(lib / f"rasters/seq_{i}.png")
    (lib / "manifest.json").write_text(json.dumps(man))
    Library(lib).write_index()
    ep = json.loads((root / "episodes/SP01.json").read_text())
    ep["blocks"][0]["props"] = [{"id": "blink", "attach": "screen", "at": [80, 80], "scale": 1.0}]
    ep["blocks"][0]["shots"][0]["events"] = [{
        "at": {"line_id": "L1", "edge": "word_start", "word_index": 2},
        "channel": "sequence", "target": "blink", "value": "blink"}]
    (root / "episodes/SP01.json").write_text(json.dumps(ep))
    res = _produce(root, "SP01", monkeypatch)
    run = Path(res["run"])
    tl = json.loads((run / "timeline.json").read_text())
    start = next(e["start_frame"] for e in tl["events"] if e["channel"] == "sequence")
    frames = json.loads((run / "frames.json").read_text())["frames"]
    before = Image.open(root / "cache" / frames[max(0, start - 1)]).convert("RGB")
    after = Image.open(root / "cache" / frames[min(len(frames) - 1, start + 1)]).convert("RGB")
    # prop is placed at screen [80, 80] in the cartoon region
    pb, pa = before.getpixel((80, 80)), after.getpixel((80, 80))
    assert pb[0] > pb[2] + 40, pb
    assert pa[2] > pa[0] + 40, pa


def test_svg_outfit_undress_produce_demo(tmp_path, monkeypatch):
    root = _svg_project(tmp_path / "svgdemo")
    lib = root / "library"
    bg = lib / "bg/stage_back.svg"
    bg.write_text(bg.read_text().replace("0 0 1080 960", "0 0 1240 1100").replace('width="1080" height="960"', 'width="1240" height="1100"'))
    proj = json.loads((root / "storypipe.project.json").read_text())
    proj["layout"]["regions"]["top"]["canvas"] = [1240, 1100]
    (root / "storypipe.project.json").write_text(json.dumps(proj))
    Library(lib).write_index()
    ep = {
        "schema_version": "3.9", "kind": "storypipe.episode_plan", "episode_id": "SVG", "title": "SVG undress",
        "language": "en", "purpose": "benchmark",
        "cast": {"HOST": {"rig": "skel", "species": "human", "voice_profile": "host.en", "outfit": "kit"},
                 "GM": {"rig": "skel", "species": "human", "voice_profile": "gm.en", "offscreen": True}},
        "source_edit": {"media": "episode", "crossfade_ms": 180, "hold_ms": 200, "blocks": [
            {"id": "B1", "source_in_s": 0.4, "source_out_s": 2.2,
             "crops": [{"at_s": 0.0, "x": 420, "y": 40, "w": 1080, "h": 960}]},
            {"id": "B2", "source_in_s": 3.0, "source_out_s": 4.4,
             "crops": [{"at_s": 0.0, "x": 200, "y": 40, "w": 1080, "h": 960}]}]},
        "blocks": [
            {"id": "B1", "background": {"id": "stage"},
             "actors": [{"id": "h", "role": "HOST", "view": "front", "position": [0.5, 0.92], "scale": 1.5, "z": 10}],
             "lines": [{"id": "L1", "speaker": "GM", "text": "Take it off."},
                       {"id": "L2", "speaker": "HOST", "text": "There it goes."}],
             "shots": [
                 {"id": "S1", "line_id": "L1", "camera": "wide"},
                 {"id": "S2", "line_id": "L2", "camera": "wide",
                  "events": [{"at": {"line_id": "L2", "edge": "start"}, "channel": "clip", "target": "h", "value": "undress"}]}]},
            {"id": "B2", "background": {"id": "stage"},
             "actors": [{"id": "h", "role": "HOST", "view": "front", "position": [0.5, 0.92], "scale": 1.5, "z": 10}],
             "lines": [{"id": "L3", "speaker": "HOST", "text": "Still off."}],
             "shots": [{"id": "S3", "line_id": "L3", "camera": "wide"}]},
        ],
    }
    (root / "episodes").mkdir(exist_ok=True)
    (root / "episodes/SVG.json").write_text(json.dumps(ep))
    res = _produce(root, "SVG", monkeypatch)
    run = Path(res["run"])
    tl = json.loads((run / "timeline.json").read_text())
    shots = {s["shot_id"]: s for s in tl["shots"]}
    frames = json.loads((run / "frames.json").read_text())["frames"]
    picks = {
        "before": max(0, shots["S2"]["start_frame"] - 1),
        "flight": min(len(frames) - 1, shots["S2"]["start_frame"] + 6),
        "after": min(len(frames) - 1, shots["S3"]["start_frame"] + 2),
    }
    saved = {}
    for name, idx in picks.items():
        dst = tmp_path / f"svg_{name}.png"
        shutil.copyfile(root / "cache" / frames[idx], dst)
        saved[name] = dst
        _publish(dst, f"svg_demo_{name}.png")
    mp4 = tmp_path / "svg_demo.mp4"
    shutil.copyfile(res["video"], mp4)
    _publish(mp4, "svg_demo.mp4")

    def centroid(path, pred):
        im = Image.open(path).convert("RGB")
        hits = [(x, y) for y in range(0, 900) for x in range(1080) if pred(im.getpixel((x, y)))]
        assert hits, path
        return sum(x for x, _ in hits) / len(hits), sum(y for _, y in hits) / len(hits)

    vest = lambda p: p[0] > 180 and 140 < p[1] < 220 and p[2] < 90
    before = centroid(saved["before"], vest)
    flight = centroid(saved["flight"], vest)
    after = centroid(saved["after"], vest)
    assert abs(flight[0] - before[0]) > 8 or abs(flight[1] - before[1]) > 8
    assert abs(after[0] - before[0]) > 8 or abs(after[1] - before[1]) > 8
