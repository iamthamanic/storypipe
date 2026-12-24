"""0.9 remaining split-screen items E1, E6-E12, E14. Synthetic media only."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from storypipe.buildinfo import engine_identity
from storypipe.compose import compose_svg, effective_shot
from storypipe.library import Library
from storypipe.produce import Production
from storypipe.project import Project
from storypipe.splitscreen.camera import apply_region_camera, lerp_camera
from storypipe.splitscreen.deliver import encode_phone, side_by_side
from storypipe.splitscreen.fx import apply_shimmer, rhythm_phase
from storypipe.timeline import frame_state
from test_v090_splitscreen import fake_align_block, make_split_project


def _png(path: Path, size, color, alpha=255):
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGBA", size, color + ((alpha,) if len(color) == 3 else ()))
    if len(color) == 3:
        im = Image.new("RGBA", size, (*color, alpha))
    im.save(path)


def test_e1_version_reports_commit():
    info = engine_identity()
    assert info["version"] == "0.9.0"
    assert info["git_commit"] and len(info["git_commit"]) >= 7


def test_e6_region_camera_push_in_and_dutch():
    canvas = Image.new("RGB", (124, 110), (20, 80, 40))
    canvas.paste((200, 40, 40), (40, 30, 80, 70))
    a = lerp_camera({"from": {"zoom": 1.04, "cx": 62, "cy": 55, "rot": -2.4},
                     "to": {"zoom": 1.10, "cx": 62, "cy": 55, "rot": -0.8}, "curve": "linear"}, 0.0, (124, 110))
    b = lerp_camera({"from": {"zoom": 1.04, "cx": 62, "cy": 55, "rot": -2.4},
                     "to": {"zoom": 1.10, "cx": 62, "cy": 55, "rot": -0.8}, "curve": "linear"}, 1.0, (124, 110))
    assert a["zoom"] == pytest.approx(1.04) and b["zoom"] == pytest.approx(1.10)
    out = apply_region_camera(canvas, b, 108, 96)
    assert out.size == (108, 96)
    # Dutch crop must still fill the region (no empty black corners from the rotation)
    px = [out.getpixel((x, y)) for x, y in ((0, 0), (107, 0), (0, 95), (107, 95))]
    assert all(p != (0, 0, 0) for p in px), px


def test_e7_composition_cut_changes_visible_actors():
    sh = {"camera": "wide", "focus": "h", "actors": [{"instance_id": "h"}, {"instance_id": "g"}],
          "props": [{"requested": "cup"}], "cuts": [{"camera": "cu", "actors": ["h"], "background": {"id": "close"}}]}
    es = effective_shot(sh, {"cut": 0})
    assert [a["instance_id"] for a in es["actors"]] == ["h"]
    assert es["background"]["id"] == "close"
    assert effective_shot(sh, {})["actors"] == sh["actors"]


def test_e9_speaker_turns_mute_other_mouths():
    plan = {"shots": [{"shot_id": "S1", "actors": [
        {"instance_id": "h", "role": "HOST", "expression": "neutral", "angle": "front"},
        {"instance_id": "g", "role": "GUEST", "expression": "neutral", "angle": "front"}]}]}
    tl = {"black_from_frame": 10, "shots": [{"shot_id": "S1", "start_frame": 0, "end_frame": 10}],
          "samples_per_frame": 1920, "fps": 25, "events": [], "blinks": {},
          "lines": [{"shot_id": "S1", "speaker": "h", "role": "HOST", "start_sample": 0, "end_sample": 19200,
                     "mouth_cues": [{"start_sample": 0, "end_sample": 19200, "viseme": "D"}],
                     "speaker_turns": [{"role": "GUEST", "start_sample": 0, "end_sample": 9600},
                                       {"role": "HOST", "start_sample": 9600, "end_sample": 19200}]}],
          "captions": []}
    st0 = frame_state(tl, plan, 1)
    mouths = {a["instance_id"]: a["viseme"] for a in st0["actors"]}
    assert mouths["g"] == "D" and mouths["h"] == "X"
    st1 = frame_state(tl, plan, 7)
    mouths = {a["instance_id"]: a["viseme"] for a in st1["actors"]}
    assert mouths["h"] == "D" and mouths["g"] == "X"


def test_e10_png_rig_indexes_and_composes(tmp_path):
    root = make_split_project(tmp_path / "pngrig")
    libdir = root / "library"
    rig = "painted"
    base = libdir / "rigs/painted/front"
    _png(base / "base.png", (300, 460), (80, 90, 120))
    for e in ("neutral", "blink"):
        _png(base / f"eyes_{e}.png", (300, 460), (255, 255, 255), 0)
    for v in "XABCDEFGH":
        _png(base / f"mouth_{v}.png", (300, 460), (60, 20, 20), 180 if v != "X" else 40)
    man = json.loads((libdir / "manifest.json").read_text())
    man["rigs"][rig] = {"species": "human", "fang_count": 0, "canvas": [0, 0, 300, 460], "ground": [150, 434],
                        "status": "approved",
                        "angles": {"front": {"base": "rigs/painted/front/base.png",
                                             "eyes": {"neutral": "rigs/painted/front/eyes_neutral.png",
                                                      "blink": "rigs/painted/front/eyes_blink.png"},
                                             "mouths": {v: f"rigs/painted/front/mouth_{v}.png" for v in "XABCDEFGH"}}}}
    (libdir / "manifest.json").write_text(json.dumps(man))
    lib = Library(libdir)
    lib.write_index()
    assert lib.get("character/painted/front/base").get("raster")
    v = lib.validate({})
    assert v["status"] == "pass", v["errors"]
    p = Project.load(root)
    shot = {"shot_id": "S", "camera": "wide", "focus": "p", "speaker": "p", "background": {"id": "stage", "view": "establishing"},
            "actors": [{"instance_id": "p", "role": "HOST", "rig": rig, "angle": "front", "x": 0.5, "ground_y": 0.92,
                        "scale": 1.2, "expression": "neutral", "pose": "neutral",
                        "base": "character/painted/front/base"}],
            "props": [], "effects": []}
    st = {"frame": 0, "actors": [{"instance_id": "p", "viseme": "D", "eyes": "neutral", "mood": "neutral"}]}
    from storypipe.splitscreen.pipeline import region_project
    svg = compose_svg(shot, st, {"zoom": 1, "tx": 0, "ty": 0}, region_project(p), lib, set())
    assert svg.count(b"<image") >= 3  # background + PNG base + viseme/eyes


def test_e11_shimmer_stays_on_figure():
    img = Image.new("RGB", (80, 60), (30, 90, 40))
    img.paste((180, 140, 110), (25, 10, 55, 50))
    out = apply_shimmer(img, 0.5)
    # background corner stays close to the original; the figure brightens
    assert abs(out.getpixel((2, 2))[0] - 30) < 8
    assert out.getpixel((40, 30))[0] >= img.getpixel((40, 30))[0]


def test_e12_rhythm_peaks_and_sequence_start():
    phase, peak = rhythm_phase(0, 0, 25, 1.75)
    assert peak
    peaks = [f for f in range(0, 50) if rhythm_phase(f, 0, 25, 1.75)[1]]
    assert len(peaks) >= 3
    from storypipe.raster import frame_for
    entry = {"raster": {"frames": [{"id": 0}, {"id": 1}, {"id": 2}], "exposure": 1, "loop": False}}
    assert frame_for(entry, 2, start=5)["id"] == 0
    assert frame_for(entry, 6, start=5)["id"] == 1


def test_e8_e14_produce_phone_and_sbs(tmp_path, monkeypatch):
    import storypipe.produce as P
    monkeypatch.setattr(P, "align_line", fake_align_block)
    monkeypatch.setattr(P, "aligner_identity", lambda cfg: {"fake": True})
    root = make_split_project(tmp_path / "full")
    proj = json.loads((root / "storypipe.project.json").read_text())
    proj["encode"] = {"crf": 18, "preset": "veryfast", "audio_bitrate": "128k",
                      "phone": {"crf": 28, "preset": "veryfast", "audio_bitrate": "96k"}}
    proj["layout"]["regions"]["top"]["canvas"] = [1240, 1100]
    bg = root / "library/bg/stage_back.svg"
    bg.write_text(bg.read_text().replace('viewBox="0 0 1080 960"', 'viewBox="0 0 1240 1100"').replace('width="1080" height="960"', 'width="1240" height="1100"'))
    Library(root / "library").write_index()
    proj["source_edit"]["cartoon_crossfade_ms"] = 160
    (root / "storypipe.project.json").write_text(json.dumps(proj))
    ep = json.loads((root / "episodes/SP01.json").read_text())
    ep["blocks"][0]["shots"][1]["transition"] = "crossfade"
    ep["blocks"][0]["shots"][1]["transition_ms"] = 160
    ep["blocks"][0]["shots"][1]["region_camera"] = {
        "from": {"zoom": 1.04, "cx": 620, "cy": 550, "rot": -2.4},
        "to": {"zoom": 1.10, "cx": 620, "cy": 540, "rot": -0.8}, "curve": "ease_in_out"}
    ep["blocks"][0]["lines"][1]["speaker_turns"] = [
        {"speaker": "GM", "word_start": 0, "word_end": 1},
        {"speaker": "HOST", "word_start": 1, "word_end": 3}]
    (root / "episodes/SP01.json").write_text(json.dumps(ep))
    res = Production(root, root / "episodes/SP01.json", review_profile="draft").run()
    assert res["status"] == "ok", res.get("error")
    run = Path(res["run"])
    phone = next((run / "deliver").glob("*_phone.mp4"))
    assert phone.is_file() and phone.stat().st_size > 1000
    from storypipe.render import faststart
    assert faststart(phone)
    tl = json.loads((run / "timeline.json").read_text())
    # crossfade must not change duration versus the core edit list
    xf = int(round(0.180 * 48000))
    expect = int(round(1.6 * 48000)) + int(round(1.8 * 48000)) - xf + int(round(0.200 * 48000))
    step = 48000 // 25
    assert tl["total_frames"] == -(-expect // step)
    sbs = tmp_path / "sbs.mp4"
    info = side_by_side(run, run, sbs)
    assert sbs.is_file() and info["faststart"]
    # keep a review frame
    frames = json.loads((run / "frames.json").read_text())["frames"]
    art = Path("/opt/cursor/artifacts")
    art.mkdir(parents=True, exist_ok=True)
    Image.open(root / "cache" / frames[len(frames) // 2]).save(art / "splitscreen_e6_frame.png")
