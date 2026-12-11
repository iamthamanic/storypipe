"""Generic fixture series (no real series content): two rigs, one background, one prop, one effect."""
from __future__ import annotations

import json
import math
import struct
import wave
from pathlib import Path

import pytest

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}">{body}</svg>'


def w(p: Path, s: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s, encoding="utf-8")


def tone_wav(p: Path, seconds=0.8, sr=48000, freq=220.0):
    p.parent.mkdir(parents=True, exist_ok=True)
    n = int(seconds * sr)
    with wave.open(str(p), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(sr)
        f.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / sr))) for i in range(n)))


def make_project(root: Path, *, vampire_fangs_in_mouth=2) -> Path:
    lib = root / "library"
    rigs = {}
    for rig, species, fangs in (("bob", "human", 0), ("vlad", "vampire", 2)):
        angles = {}
        for angle in ("front", "back"):
            base = f"rigs/{rig}/{angle}/base.svg"
            w(lib / base, SVG.format(vb="0 0 300 460", body='<rect x="80" y="200" width="140" height="234" fill="#556"/>'
                                     '<circle cx="150" cy="110" r="90" fill="#d8ad92"/>'))
            a = {"base": base, "eyes": {}, "mouths": {}, "head_box": [60, 20, 240, 200]}
            if angle != "back":
                for e in ("neutral", "happy", "blink"):
                    rel = f"rigs/{rig}/{angle}/eyes_{e}.svg"
                    ry = 1 if e == "blink" else 10
                    w(lib / rel, SVG.format(vb="0 0 300 460", body=f'<ellipse id="eye" cx="120" cy="100" rx="12" ry="{ry}" fill="#fff"/>'))
                    a["eyes"][e] = rel
                for v in "XABCDEFGH":
                    rel = f"rigs/{rig}/{angle}/mouth_{v}.svg"
                    body = '<ellipse cx="150" cy="150" rx="20" ry="8" fill="#422"/>'
                    if fangs and v in "BCDEGH":
                        for s, x in (("left", 138), ("right", 156))[:vampire_fangs_in_mouth]:
                            body += f'<path id="fang_{s}" d="M{x} 145 l4 8 l4 -8z" fill="#fff"/>'
                    w(lib / rel, SVG.format(vb="0 0 300 460", body=body))
                    a["mouths"][v] = rel
            angles[angle] = a
        rigs[rig] = {"species": species, "fang_count": fangs, "canvas": [0, 0, 300, 460], "ground": [150, 434], "angles": angles}
    w(lib / "bg/room_back.svg", SVG.format(vb="0 0 1080 1920", body='<rect width="1080" height="1920" fill="#cdb"/>'))
    w(lib / "bg/room_fg.svg", SVG.format(vb="0 0 1080 1920", body='<rect y="1800" width="1080" height="120" fill="#987"/>'))
    w(lib / "props/cup.svg", SVG.format(vb="0 0 120 160", body='<rect x="30" y="40" width="60" height="100" fill="#fff"/>'))
    w(lib / "fx/lines.svg", SVG.format(vb="0 0 1080 1920", body='<path d="M0 0 L540 960" stroke="#000" stroke-width="4"/>'))
    manifest = {"schema_version": "1.0", "library_id": "fixture", "rigs": rigs,
                "props": {"cup": {"views": {"front": {"path": "props/cup.svg", "viewBox": [0, 0, 120, 160], "anchor": [60, 80]}}}},
                "backgrounds": {"room": {"views": {"establishing": {"back": "bg/room_back.svg", "foreground": "bg/room_fg.svg"}}}},
                "effects": {"lines": {"path": "fx/lines.svg"}}}
    (lib / "manifest.json").write_text(json.dumps(manifest))
    tone_wav(root / "takes/l1.wav"); tone_wav(root / "takes/l2.wav", 0.5); tone_wav(root / "takes/l3.wav", 1.0)
    reg = root / "registry"

    def voice(vid, provider, lang, takes=None, pv=None):
        d = {"schema_version": "1.0", "kind": "storypipe.voice", "voice_id": vid, "version": 1, "provider": provider, "provider_voice": pv,
             "language": lang, "acting_profile": {"speed": 1.0, "performance_speed": {"happy": 1.05}},
             "capabilities": {"performances": ["neutral", "happy"]}, "license": "fixture", "approval": {"status": "candidate"},
             "provider_config": {"takes": takes or {}}}
        w(reg / "voices" / f"{vid}.json", json.dumps(d))
    takes = {"L1": "takes/l1.wav", "L2": "takes/l2.wav", "L3": "takes/l3.wav", "_sample": "takes/l1.wav"}
    voice("host.en", "import", "en-GB", takes)
    voice("guest.en", "import", "en-GB", {"L2": "takes/l2.wav"})
    voice("host.es", "import", "es-ES", takes)
    voice("guest.es", "import", "es-ES", {"L2": "takes/l2.wav"})
    voice("host.de", "kokoro", "de-DE", pv="bm_george")
    voice("guest.de", "kokoro", "de-DE", pv="bm_lewis")
    for cid, rig, sp, pre in (("host", "vlad", "vampire", "host"), ("guest", "bob", "human", "guest")):
        w(reg / "characters" / f"{cid}.json", json.dumps({
            "schema_version": "1.0", "kind": "storypipe.character", "character_id": cid, "version": 1, "rig": rig, "species": sp,
            "views": ["front", "back"], "voices": {"en": f"{pre}.en", "es": f"{pre}.es", "de": f"{pre}.de"}, "approval": {"status": "candidate"}}))
    subs = {"schema_version": "1.0", "substitutions": [{"type": "pose", "requested": "wave", "use": "neutral", "reason": "no pose rigs"}]}
    (root / "subs.json").write_text(json.dumps(subs))
    proj = {"schema_version": "1.0", "name": "fixture-series",
            "paths": {"library": "library", "runs": "runs", "cache": "cache", "substitutions": "subs.json", "staging": "staging"},
            "voice_providers": {"kokoro": {"model_path": "models/none.onnx", "voices_path": "models/none.bin"}},
            "character_requirements": {"views": ["front", "back"], "expressions": ["neutral", "blink"], "visemes": "XABCDEFGH"},
            "captions": {"chunk_words": [2, 5], "standalone_words": ["BOOM"], "emphasis": {"BOOM": "#ffd400"}},
            "timing": {"lead_in_ms": 100, "default_pause_ms": 200, "tail_black_ms": 250},
            "director": {"actor_scale": 2.0, "default_camera": "wide",
                         "cameras": {"wide": {"mode": "world"}, "cu": {"mode": "head", "head_height": 500}, "two": {"mode": "group", "head_height": 300}},
                         "transition_effects": {"punch_in": ["lines"]}, "prop_layout": {"cup": {"attach": "speaker", "at": [230, 300], "scale": 0.5}},
                         "blink": {"interval_frames": 10, "duration_frames": 1}},
            "canon": {"required_first_lines": ["Hello there."], "required_last_line": "Bye now.", "species_fangs": {"human": 0, "vampire": 2},
                      "localized": {"es": {"required_first_lines": ["Hola a todos."], "required_last_line": "Adiós ya."}}}}
    (root / "storypipe.project.json").write_text(json.dumps(proj))
    ep = {"schema_version": "3.1", "kind": "storypipe.episode_plan", "episode_id": "T01", "title": "Fixture", "language": "en",
          "cast": {"HOST": {"rig": "vlad", "species": "vampire", "voice_profile": "host.en", "character": "host"},
                   "GUEST": {"rig": "bob", "species": "human", "voice_profile": "guest.en", "character": "guest"}},
          "localizations": {
              "es": {"status": "draft", "lines": {
                  "L1": {"text": "Hola a todos.", "anchor_map": {"1": 1}},
                  "L2": {"text": "¡BUM!", "captions": [{"word_start": 0, "word_end": 1, "emphasis": "punch"}]},
                  "L3": {"text": "Adiós ya."}}},
              "de": {"status": "draft", "lines": {
                  "L1": {"text": "Hallo zusammen.", "anchor_map": {"1": 1}},
                  "L2": {"text": "BUMM!"}, "L3": {"text": "Tschüss jetzt."}}}},
          "blocks": [{"id": "B1", "background": {"id": "room"}, "props": [{"id": "cup"}],
                      "actors": [{"id": "h", "role": "HOST", "view": "front", "position": [0.35, 0.85], "scale": 1, "z": 10},
                                 {"id": "g", "role": "GUEST", "view": "front", "position": [0.7, 0.85], "scale": 1, "z": 11}],
                      "lines": [{"id": "L1", "speaker": "HOST", "text": "Hello there.", "performance": "happy", "pose": "wave"},
                                {"id": "L2", "speaker": "GUEST", "text": "BOOM!", "performance": "neutral"},
                                {"id": "L3", "speaker": "HOST", "text": "Bye now.", "performance": "neutral"}],
                      "shots": [{"id": "S1", "line_id": "L1", "camera": "two",
                                 "events": [{"at": {"line_id": "L1", "edge": "word_start", "word_index": 1}, "channel": "expression", "target": "h", "value": "neutral"}]},
                                {"id": "S2", "line_id": "L2", "camera": "cu", "focus": "GUEST", "transition": "punch_in",
                                 "captions": [{"word_start": 0, "word_end": 1, "emphasis": "punch"}],
                                 "events": [{"at": {"line_id": "L2", "edge": "start"}, "channel": "camera_zoom", "value": 1.2, "duration_frames": 2}]},
                                {"id": "S3", "line_id": "L3", "camera": "wide",
                                 "events": [{"at": {"line_id": "L3", "edge": "end", "offset_frames": 1}, "channel": "cut_to_black", "value": "black"}]}]}]}
    (root / "episodes").mkdir()
    (root / "episodes/T01.json").write_text(json.dumps(ep))
    return root


@pytest.fixture
def project(tmp_path):
    root = make_project(tmp_path / "series")
    from storypipe.library import Library
    Library(root / "library").write_index()
    return root


def fake_align(utt, cfg, cache, min_ratio):
    """Deterministic stand-in for faster-whisper+rhubarb in unit tests (not used in production)."""
    from storypipe.align import tokens
    toks = tokens(utt["text"])
    n = utt["samples"]
    span = n // max(1, len(toks))
    words = [{"text": t, "start": i * span / 48000, "end": (i + 1) * span / 48000, "measured": True,
              "start_sample": i * span, "end_sample": (i + 1) * span} for i, t in enumerate(toks)]
    cues = [{"start_sample": 0, "end_sample": n // 3, "viseme": "B"}, {"start_sample": n // 3, "end_sample": n, "viseme": "D"}]
    return {"line_id": utt["line_id"], "words": words, "mouth_cues": cues,
            "report": {"measured": len(toks), "script_words": len(toks), "recognised": utt["text"], "interpolated": []},
            "aligner": {"fake": True}}, "cache_miss"


@pytest.fixture
def no_ml(monkeypatch):
    import storypipe.produce as P
    monkeypatch.setattr(P, "align_line", fake_align)
    monkeypatch.setattr(P, "transcribe", lambda path, model, prompt=None, language="en": [{"word": x} for x in "Hello there. BOOM! Bye now.".split()])
    monkeypatch.setattr(P, "aligner_identity", lambda cfg: {"fake": True})
