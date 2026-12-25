"""StoryPipe 0.9 optional split-screen feature. Synthetic media only; legacy plans stay on the old path."""
from __future__ import annotations

import json
import math
import struct
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from storypipe.errors import StoryPipeError
from storypipe.library import Library
from storypipe.produce import Production
from storypipe.project import Project
from storypipe.splitscreen.edit import contiguous, mix_blocks, schedule
from storypipe.splitscreen.formatcheck import validate_format
from storypipe.splitscreen.layout import load_layout
from storypipe.splitscreen.source import load_media


def _stereo_wav(path: Path, seconds: float, sr=48000):
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(seconds * sr)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(sr)
        frames = []
        for i in range(n):
            l = int(9000 * math.sin(2 * math.pi * 220 * i / sr))
            r = int(7000 * math.sin(2 * math.pi * 330 * i / sr))
            frames.append(struct.pack("<hh", l, r))
        f.writeframes(b"".join(frames))


def _source_mp4(path: Path, seconds=6.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    wav = path.with_suffix(".wav")
    _stereo_wav(wav, seconds)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-f", "lavfi", "-i", f"testsrc=size=1920x1080:rate=25:duration={seconds}",
           "-i", str(wav), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    wav.unlink()


def make_split_project(root: Path) -> Path:
    from conftest import SVG, w
    lib = root / "library"
    rig = "hero"
    angles = {}
    for angle in ("front",):
        base = f"rigs/{rig}/{angle}/base.svg"
        w(lib / base, SVG.format(vb="0 0 300 460", body='<rect x="80" y="200" width="140" height="234" fill="#556"/>'
                                 '<circle cx="150" cy="110" r="90" fill="#d8ad92"/>'))
        a = {"base": base, "eyes": {}, "mouths": {}, "head_box": [60, 20, 240, 200]}
        for e in ("neutral", "blink"):
            rel = f"rigs/{rig}/{angle}/eyes_{e}.svg"
            w(lib / rel, SVG.format(vb="0 0 300 460", body='<ellipse cx="120" cy="100" rx="12" ry="10" fill="#fff"/>'))
            a["eyes"][e] = rel
        for v in "XABCDEFGH":
            rel = f"rigs/{rig}/{angle}/mouth_{v}.svg"
            ry = 4 if v == "X" else 10
            w(lib / rel, SVG.format(vb="0 0 300 460", body=f'<ellipse cx="150" cy="150" rx="20" ry="{ry}" fill="#422"/>'))
            a["mouths"][v] = rel
        angles[angle] = a
    w(lib / "bg/stage_back.svg", SVG.format(vb="0 0 1080 960", body='<rect width="1080" height="960" fill="#3a5a40"/>'))
    _source_mp4(lib / "media/episode.mp4", 6.0)
    manifest = {"schema_version": "1.0", "library_id": "split-fixture",
                "rigs": {rig: {"species": "human", "fang_count": 0, "canvas": [0, 0, 300, 460], "ground": [150, 434],
                               "angles": angles, "status": "approved"}},
                "backgrounds": {"stage": {"views": {"establishing": {"back": "bg/stage_back.svg"}}, "status": "approved"}},
                "source_media": {"episode": {"path": "media/episode.mp4", "status": "approved"}}}
    (lib / "manifest.json").write_text(json.dumps(manifest))
    reg = root / "registry"
    for vid, lang in (("host.en", "en-GB"), ("gm.en", "en-GB")):
        w(reg / "voices" / f"{vid}.json", json.dumps({
            "schema_version": "1.0", "kind": "storypipe.voice", "voice_id": vid, "version": 1, "provider": "import",
            "language": lang, "acting_profile": {"speed": 1.0}, "capabilities": {"performances": ["neutral"]},
            "license": "fixture", "approval": {"status": "candidate"}, "provider_config": {"takes": {}}}))
    w(reg / "characters" / "hero.json", json.dumps({
        "schema_version": "1.0", "kind": "storypipe.character", "character_id": "hero", "version": 1, "rig": rig,
        "species": "human", "views": ["front"], "voices": {"en": "host.en"}, "approval": {"status": "candidate"}}))
    proj = {"schema_version": "1.0", "name": "split-fixture",
            "paths": {"library": "library", "runs": "runs", "cache": "cache"},
            "format": {"width": 1080, "height": 1920, "animation_fps": 25, "delivery_fps": 25, "sample_rate": 48000,
                       "preview_width": 540, "audio_channels": 2},
            "features": {"splitscreen": {"enabled": True}},
            "layout": {"id": "split_vertical",
                       "regions": {"top": {"x": 0, "y": 0, "w": 1080, "h": 960, "kind": "cartoon"},
                                   "bottom": {"x": 0, "y": 960, "w": 1080, "h": 960, "kind": "source_video"}},
                       "seam": {"y": 958, "height": 4, "color": "#E6B84C"}},
            "source_edit": {"crossfade_ms": 180, "crossfade_curve": "triangle", "hold_ms": 200},
            "timing": {"lead_in_ms": 0, "default_pause_ms": 0, "tail_black_ms": 0, "outro_hold_ms": 0},
            "captions": {"style": "speaker_badge", "size": 42, "max_chars_per_line": 28, "max_lines": 2,
                         "chunk_words": [1, 5], "speakers": {"HOST": {"label": "HOST", "color": "#e67e22"},
                                                            "GM": {"label": "GM", "color": "#3b82f6"}}},
            "director": {"actor_scale": 1.4, "default_camera": "wide",
                         "cameras": {"wide": {"mode": "world"}},
                         "blink": {"interval_frames": 40, "duration_frames": 1}},
            "canon": {}}
    (root / "storypipe.project.json").write_text(json.dumps(proj))
    ep = {"schema_version": "3.8", "kind": "storypipe.episode_plan", "episode_id": "SP01", "title": "Split fixture",
          "language": "en", "purpose": "benchmark",
          "cast": {"HOST": {"rig": "hero", "species": "human", "voice_profile": "host.en", "character": "hero"},
                   "GM": {"rig": "hero", "species": "human", "voice_profile": "gm.en", "offscreen": True}},
          "source_edit": {"media": "episode", "crossfade_ms": 180, "hold_ms": 200,
                          "blocks": [
                              {"id": "B1", "source_in_s": 0.4, "source_out_s": 2.0,
                               "crops": [{"at_s": 0.0, "x": 420, "y": 40, "w": 1080, "h": 960}]},
                              {"id": "B2", "source_in_s": 3.0, "source_out_s": 4.8,
                               "crops": [{"at_s": 0.0, "x": 200, "y": 40, "w": 1080, "h": 960},
                                         {"at_s": 0.8, "x": 40, "y": 40, "w": 1080, "h": 960}]}]},
          "blocks": [
              {"id": "B1", "background": {"id": "stage"},
               "actors": [{"id": "h", "role": "HOST", "view": "front", "position": [0.5, 0.92], "scale": 1, "z": 10}],
               "lines": [{"id": "L1", "speaker": "GM", "text": "Look at this."},
                         {"id": "L2", "speaker": "HOST", "text": "I see it."}],
               "shots": [{"id": "S1", "line_id": "L1", "camera": "wide"},
                         {"id": "S2", "line_id": "L2", "camera": "wide"}]},
              {"id": "B2", "background": {"id": "stage"},
               "actors": [{"id": "h", "role": "HOST", "view": "front", "position": [0.5, 0.92], "scale": 1, "z": 10}],
               "lines": [{"id": "L3", "speaker": "HOST", "text": "Done now."}],
               "shots": [{"id": "S3", "line_id": "L3", "camera": "wide"}]}]}
    (root / "episodes").mkdir()
    (root / "episodes/SP01.json").write_text(json.dumps(ep))
    Library(lib).write_index()
    return root


def fake_align_block(utt, cfg, cache, min_ratio):
    from storypipe.align import tokens
    toks = tokens(utt["text"])
    n = utt["samples"]
    span = max(1, n // max(1, len(toks)))
    words = [{"text": t, "start": i * span / 48000, "end": (i + 1) * span / 48000, "measured": True,
              "start_sample": i * span, "end_sample": min(n, (i + 1) * span)} for i, t in enumerate(toks)]
    if words:
        words[-1]["end_sample"] = n
    cues = [{"start_sample": 0, "end_sample": n, "viseme": "D"}]
    return {"line_id": utt["line_id"], "words": words, "mouth_cues": cues,
            "report": {"measured": len(toks), "script_words": len(toks), "recognised": utt["text"], "interpolated": []},
            "aligner": {"fake": True}}, "cache_miss"


@pytest.fixture
def split_project(tmp_path):
    return make_split_project(tmp_path / "split")


def test_format_rejects_impossible_fps():
    validate_format({"width": 1080, "height": 1920, "animation_fps": 25, "delivery_fps": 25, "sample_rate": 48000, "preview_width": 540})
    with pytest.raises(StoryPipeError) as e:
        validate_format({"width": 1080, "height": 1920, "animation_fps": 12, "delivery_fps": 25, "sample_rate": 48000, "preview_width": 540})
    assert e.value.code == "BAD_FPS"


def test_legacy_project_feature_off(project):
    p = Project.load(project)
    from storypipe.splitscreen.detect import active
    assert active(p) is False


def test_schedule_crossfade_and_contiguous():
    blocks = [{"id": "A", "source_in_s": 0.0, "source_out_s": 1.0, "duration_s": 1.0},
              {"id": "B", "source_in_s": 2.0, "source_out_s": 3.0, "duration_s": 1.0},
              {"id": "C", "source_in_s": 3.0, "source_out_s": 4.0, "duration_s": 1.0}]
    placed = schedule(blocks, 48000, 180)
    assert placed[0]["crossfade_out"] == int(round(0.180 * 48000))
    assert placed[1]["crossfade_out"] == 0  # B and C touch in source time
    assert contiguous(blocks[1], blocks[2])
    # 1.0 + 1.0 - 0.18 + 1.0
    assert placed[2]["start_sample"] + placed[2]["samples"] == 48000 + 48000 - placed[0]["crossfade_out"] + 48000


def test_mix_keeps_stereo_and_crossfades():
    sr = 48000
    a = np.zeros((sr, 2), dtype=np.float32)
    a[:, 0] = 0.5
    a[:, 1] = -0.25
    b = np.zeros((sr, 2), dtype=np.float32)
    b[:, 0] = -0.4
    b[:, 1] = 0.3
    placed = schedule([{"id": "A", "duration_s": 1.0, "source_in_s": 0, "source_out_s": 1},
                       {"id": "B", "duration_s": 1.0, "source_in_s": 2, "source_out_s": 3}], sr, 180)
    total = placed[1]["start_sample"] + placed[1]["samples"]
    bus = mix_blocks([a, b], placed, total, "triangle")
    assert bus.shape[1] == 2
    assert abs(float(bus[100, 0]) - 0.5) < 1e-5 and abs(float(bus[100, 1]) + 0.25) < 1e-5
    mid = placed[1]["start_sample"] + placed[0]["crossfade_out"] // 2
    # during the join the channels stay independent and neither is a hard cut of one source
    assert abs(float(bus[mid, 0]) - 0.5) > 0.05
    assert abs(float(bus[mid, 1]) + 0.25) > 0.05
    assert abs(float(bus[-100, 0]) + 0.4) < 1e-5 and abs(float(bus[-100, 1]) - 0.3) < 1e-5


def test_source_hash_fail_closed(split_project):
    p = Project.load(split_project)
    lib = Library(p.path("library"), p)
    load_media(lib, "episode")
    media = split_project / "library/media/episode.mp4"
    media.write_bytes(media.read_bytes() + b"x")
    with pytest.raises(StoryPipeError) as e:
        load_media(lib, "episode")
    assert e.value.code == "SOURCE_HASH_MISMATCH"


def test_layout_seam_and_regions(split_project):
    lay = load_layout(Project.load(split_project))
    assert lay["regions"]["top"]["h"] == 960 and lay["regions"]["bottom"]["y"] == 960
    assert lay["seam"]["y"] == 958 and lay["seam"]["height"] == 4


def test_splitscreen_produce_1080x1920_25fps(split_project, monkeypatch):
    import storypipe.produce as P
    monkeypatch.setattr(P, "align_line", fake_align_block)
    monkeypatch.setattr(P, "aligner_identity", lambda cfg: {"fake": True})
    res = Production(split_project, split_project / "episodes/SP01.json", review_profile="draft").run()
    assert res["status"] == "ok", res.get("error")
    run = Path(res["run"])
    v = json.loads((run / "verify.json").read_text())
    assert v["status"] == "pass", v["checks"]
    assert (v["width"], v["height"]) == (1080, 1920)
    assert v["fps"] == 25
    assert v["faststart"] is True
    assert v["channels"] == 2
    tl = json.loads((run / "timeline.json").read_text())
    xf = int(round(0.180 * 48000))
    expect = int(round(1.6 * 48000)) + int(round(1.8 * 48000)) - xf + int(round(0.200 * 48000))
    step = 48000 // 25
    expect_frames = -(-expect // step)
    assert tl["total_frames"] == expect_frames
    assert tl["source_edit"]["blocks"][0]["crossfade_out"] == xf
    # seam colour on a mid frame
    frames = json.loads((run / "frames.json").read_text())["frames"]
    cache = split_project / "cache"
    mid = Image.open(cache / frames[len(frames) // 3]).convert("RGB")
    seam = [mid.getpixel((x, 959)) for x in (10, 540, 1070)]
    assert all(p[0] > 180 and p[1] > 140 and p[2] < 120 for p in seam), seam
    top = mid.getpixel((540, 200))
    bot = mid.getpixel((540, 1400))
    assert top != bot
    # speaker badge captions recorded
    assert any(c.get("role") == "GM" for c in tl["captions"])
    plan = json.loads((run / "plan.json").read_text())
    assert plan["shots"][0]["speaker"].startswith("off_")
    prov = json.loads((run / "provenance.json").read_text())
    assert prov["source_media"]["sha256"]
    mix = run / "audio/mix.wav"
    import soundfile as sf
    audio, sr = sf.read(str(mix), always_2d=True)
    assert sr == 48000 and audio.shape[1] == 2
