"""Regression tests for the 4 PR #29 Codex P1/P2 fixes consolidated into 0.9.0."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from storypipe import director, library as lib_mod, review, runs
from storypipe.errors import StoryPipeError


# 1. P1: runs._speech_inputs_match invalidates seeded speech when dialogue changes
def test_speech_inputs_match_detects_text_and_line_changes(tmp_path: Path):
    parent = tmp_path / "parent"
    parent.mkdir()
    (parent / "utterances.json").write_text(
        json.dumps({
            "schema_version": "1.1",
            "voices": {"A": {"voice_id": "vA", "version": "1"}, "B": {"voice_id": "vB", "version": "1"}},
            "utterances": {
                "L1": {
                    "line_id": "L1",
                    "role": "A",
                    "text": "Hello world",
                    "spoken_text": "Hello world",
                    "performance": "neutral",
                    "take": 0,
                },
                "L2": {
                    "line_id": "L2",
                    "role": "B",
                    "text": "Bye",
                    "spoken_text": "Bye",
                    "performance": "neutral",
                    "take": 0,
                },
            },
        }),
        encoding="utf-8",
    )
    ep = tmp_path / "ep.json"
    base_ep = {
        "schema_version": "3.7",
        "kind": "storypipe.episode_plan",
        "episode_id": "EP1",
        "title": "Test",
        "cast": {"A": {"rig": "r", "species": "human", "voice_profile": "v1"}},
        "blocks": [{"id": "B1", "lines": [
            {"id": "L1", "speaker": "A", "text": "Hello world"},
            {"id": "L2", "speaker": "B", "text": "Bye"},
        ]}],
    }
    ep.write_text(json.dumps(base_ep), encoding="utf-8")
    ok, _ = runs._speech_inputs_match(parent, None, ep, None)
    assert ok is True

    # Edit text keeping line_id -> MUST invalidate speech
    edited = json.loads(json.dumps(base_ep))
    edited["blocks"][0]["lines"][0]["text"] = "Completely different line"
    ep.write_text(json.dumps(edited), encoding="utf-8")
    ok, reason = runs._speech_inputs_match(parent, None, ep, None)
    assert ok is False and "text changed" in reason

    # Edit tts_text -> MUST invalidate speech (spoken_text)
    tts = json.loads(json.dumps(base_ep))
    tts["blocks"][0]["lines"][0]["tts_text"] = "Halo world"
    ep.write_text(json.dumps(tts), encoding="utf-8")
    ok, reason = runs._speech_inputs_match(parent, None, ep, None)
    assert ok is False and "spoken_text changed" in reason

    # Edit performance -> MUST invalidate speech
    perf = json.loads(json.dumps(base_ep))
    perf["blocks"][0]["lines"][0]["performance"] = "excited"
    ep.write_text(json.dumps(perf), encoding="utf-8")
    ok, reason = runs._speech_inputs_match(parent, None, ep, None)
    assert ok is False and "performance changed" in reason

    # Edit take -> MUST invalidate speech
    take = json.loads(json.dumps(base_ep))
    take["blocks"][0]["lines"][0]["take"] = 2
    ep.write_text(json.dumps(take), encoding="utf-8")
    ok, reason = runs._speech_inputs_match(parent, None, ep, None)
    assert ok is False and "take changed" in reason

    # Edit delivery -> MUST invalidate speech
    deliv = json.loads(json.dumps(base_ep))
    deliv["blocks"][0]["lines"][0]["delivery"] = {"style": "whisper", "intensity": 0.5}
    ep.write_text(json.dumps(deliv), encoding="utf-8")
    ok, reason = runs._speech_inputs_match(parent, None, ep, None)
    assert ok is False and "delivery changed" in reason

    # Add a line -> MUST invalidate speech
    added = json.loads(json.dumps(base_ep))
    added["blocks"][0]["lines"].append({"id": "L3", "speaker": "A", "text": "Extra"})
    ep.write_text(json.dumps(added), encoding="utf-8")
    ok, reason = runs._speech_inputs_match(parent, None, ep, None)
    assert ok is False and "line count" in reason

    # Change speaker -> MUST invalidate speech
    spk = json.loads(json.dumps(base_ep))
    spk["blocks"][0]["lines"][1]["speaker"] = "A"
    ep.write_text(json.dumps(spk), encoding="utf-8")
    ok, reason = runs._speech_inputs_match(parent, None, ep, None)
    assert ok is False and "speaker changed" in reason


# 2. P1: director._check_combined_views catches overlapping invalid head:/body: pairs
def test_check_combined_views_rejects_invalid_overlapping_pair():
    fake_rig = {"view_combinations": {"front": ["three_quarter_right"], "profile_right": ["front"]}}
    fake_lib = SimpleNamespace(rig=lambda _rid: fake_rig)
    by_id = {"a": {"instance_id": "a_1", "rig": "hero", "angle": "front"}}
    events = [
        {"channel": "view", "target": "a_1", "value": "head:three_quarter_right", "at": {"edge": "start"}},
        {"channel": "view", "target": "a_1", "value": "body:profile_right", "at": {"edge": "start"}},
    ]
    with pytest.raises(StoryPipeError) as exc:
        director._check_combined_views(events, by_id, fake_lib, "S1")
    assert exc.value.code == "VIEW_COMBINATION"

    # Valid combination passes
    valid_events = [
        {"channel": "view", "target": "a_1", "value": "head:three_quarter_right", "at": {"edge": "start"}},
        {"channel": "view", "target": "a_1", "value": "body:front", "at": {"edge": "start"}},
    ]
    director._check_combined_views(valid_events, by_id, fake_lib, "S1")

    # Non-overlapping windows pass
    seq_events = [
        {"channel": "view", "target": "a_1", "value": "head:three_quarter_right",
         "at": {"edge": "word_start", "word_index": 0}, "until": {"edge": "word_start", "word_index": 2}},
        {"channel": "view", "target": "a_1", "value": "body:profile_right",
         "at": {"edge": "word_start", "word_index": 3}},
    ]
    director._check_combined_views(seq_events, by_id, fake_lib, "S1")


def test_view_event_span_orders_negative_and_positive_offsets_numerically():
    s_neg100, e_neg50 = director._view_event_span({
        "at": {"edge": "word_start", "word_index": 1, "offset_ms": -100},
        "until": {"edge": "word_start", "word_index": 1, "offset_ms": -50},
    })
    s_neg10, _ = director._view_event_span({
        "at": {"edge": "word_start", "word_index": 1, "offset_ms": -10},
    })
    s_pos10, _ = director._view_event_span({
        "at": {"edge": "word_start", "word_index": 1, "offset_ms": 10},
    })
    assert s_neg100 < e_neg50 < s_neg10 < s_pos10
    assert all(isinstance(x, int) for x in s_neg100 + e_neg50)

    fake_rig = {"view_combinations": {"front": ["three_quarter_right"], "profile_right": ["front"]}}
    fake_lib = SimpleNamespace(rig=lambda _rid: fake_rig)
    by_id = {"a": {"instance_id": "a_1", "rig": "hero", "angle": "front"}}

    # -100ms..-50ms ends strictly before -10ms starts -> NO overlap
    non_overlap = [
        {"channel": "view", "target": "a_1", "value": "head:three_quarter_right",
         "at": {"edge": "word_start", "word_index": 1, "offset_ms": -100},
         "until": {"edge": "word_start", "word_index": 1, "offset_ms": -50}},
        {"channel": "view", "target": "a_1", "value": "body:profile_right",
         "at": {"edge": "word_start", "word_index": 1, "offset_ms": -10}},
    ]
    director._check_combined_views(non_overlap, by_id, fake_lib, "S1")

    # -100ms..+20ms overlaps -10ms.. -> MUST raise VIEW_COMBINATION
    overlap = [
        {"channel": "view", "target": "a_1", "value": "head:three_quarter_right",
         "at": {"edge": "word_start", "word_index": 1, "offset_ms": -100},
         "until": {"edge": "word_start", "word_index": 1, "offset_ms": 20}},
        {"channel": "view", "target": "a_1", "value": "body:profile_right",
         "at": {"edge": "word_start", "word_index": 1, "offset_ms": -10}},
    ]
    with pytest.raises(StoryPipeError) as exc:
        director._check_combined_views(overlap, by_id, fake_lib, "S1")
    assert exc.value.code == "VIEW_COMBINATION"


# 3. P2: review.geometric_checks uses design_w/design_h for half-resolution previews
def test_geometric_checks_uses_design_space_on_half_res_preview():
    tl = {"samples_per_frame": 2000, "sample_rate": 48000, "total_frames": 24, "black_from_frame": 20, "captions": [], "lines": []}
    safe = {"caption_box": [100, 1400, 980, 1700], "critical_box": [60, 100, 1020, 1800]}
    frame_meta = {
        0: {
            "shot_id": "S1",
            "frame_w": 540,
            "frame_h": 960,
            "design_w": 1080,
            "design_h": 1920,
            "heads": {"h1": [450, 200, 630, 380]},
            "bodies": {"h1": [420, 200, 660, 1200]},
            "focus_ids": ["h1"],
            "camera": {"preset": "wide", "mode": "world"},
        }
    }
    checks = {c["id"]: c for c in review.geometric_checks(tl, {}, frame_meta, safe, cameras={"wide": {}}, frame_w=540, frame_h=960)}
    assert checks["focus_heads_fully_in_frame"]["status"] == "pass"
    assert checks["bodies_inside_frame"]["status"] == "pass"


# 4. P2: Library.resolve verifies raster sequence hash once per instance (no O(N^2) re-reads)
def test_library_resolve_caches_raster_sequence_verification(tmp_path: Path, monkeypatch):
    f1 = tmp_path / "f1.png"
    f2 = tmp_path / "f2.png"
    f1.write_bytes(b"frame1")
    f2.write_bytes(b"frame2")
    manifest = {"schema_version": "1.0", "library_id": "t", "rigs": {}, "props": {}, "backgrounds": {}, "effects": {}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    seq_hash = lib_mod.sha_json([lib_mod.sha_file(f1), lib_mod.sha_file(f2)])
    index = {
        "schema_version": "1.0",
        "entries": {
            "background/bg1/front/back": {
                "id": "background/bg1/front/back",
                "kind": "background",
                "path": "f1.png",
                "sha256": seq_hash,
                "raster": {"frames": [{"path": "f1.png"}, {"path": "f2.png"}]},
            }
        },
    }
    (tmp_path / "library_index.json").write_text(json.dumps(index), encoding="utf-8")
    lib = lib_mod.Library(tmp_path)
    calls = 0
    orig_sha_file = lib_mod.sha_file

    def counting_sha(p):
        nonlocal calls
        calls += 1
        return orig_sha_file(p)

    monkeypatch.setattr(lib_mod, "sha_file", counting_sha)
    lib.resolve("background/bg1/front/back")
    lib.resolve("background/bg1/front/back")
    lib.resolve("background/bg1/front/back")
    assert calls == 2  # hashed both frames ONCE, not 3x2 = 6 times

    # Fresh Library instance detects tampering fail-closed
    f2.write_bytes(b"TAMPERED")
    lib2 = lib_mod.Library(tmp_path)
    with pytest.raises(StoryPipeError) as exc:
        lib2.resolve("background/bg1/front/back")
    assert exc.value.code == "ASSET_HASH_MISMATCH"


def test_rigmotion_validate_accepts_parts_hand_shapes():
    from storypipe import rigmotion

    rig = {
        "skeleton": {
            "hip": [0, 0],
            "neck": [0, -100],
            "limbs": {"arm_r": {"upper": "u", "fore": "f", "hand": "hand_r"}},
        },
        "hands": {"open": "h_open.svg"},
        "parts": {"hand_r": {"grip_bottle": {"front": "r_grip.svg"}}},
        "poses": {
            "hold_ok": {"hands": {"hand_r": "grip_bottle"}},
            "hold_missing": {"hands": {"hand_r": "nonexistent_grip"}},
        },
    }
    errs = rigmotion.validate_rig(rig)
    assert not any("grip_bottle" in e for e in errs), errs
    assert any("nonexistent_grip" in e for e in errs), errs


def test_s_mix_cache_hit_restores_dialogue_dry(tmp_path: Path, monkeypatch):
    import numpy as np
    from storypipe import audio as audio_mod
    from storypipe.produce import stages_deliver
    from storypipe.trace import Tracer

    cache_dir = tmp_path / "cache"
    out_dir = tmp_path / "out"
    wav_in = tmp_path / "line.wav"
    audio_mod.write_pcm16(wav_in, np.zeros(4800, dtype=np.float32), 48000)

    class _FakeLib:
        def resolve(self, aid):
            raise AssertionError(aid)

    class _FakeProj:
        fmt = {"sample_rate": 48000, "audio_channels": 1}
        data = {"loudness": {"target_lufs": -16.0, "true_peak_db": -1.5, "lra": 11.0}}

    class _FakeProd:
        def __init__(self, run_dir: Path):
            self.run_dir = run_dir
            self.cache = cache_dir
            self.force_stages = set()
            self.splitscreen = False
            self.project = _FakeProj()
            self.library = _FakeLib()
            self.tr = Tracer(run_dir / "trace.jsonl", "t", run_dir, "t")
            self.state = {
                "tl": {
                    "timeline_sha256": "tlsha",
                    "total_samples": 4800,
                    "samples_per_frame": 2000,
                    "lines": [{"line_id": "L1", "start_sample": 0}],
                    "events": [],
                },
                "utts": {"L1": {"wav": str(wav_in), "wav_sha256": "abc"}},
            }

        def out(self, rel: str) -> Path:
            p = self.run_dir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            return p

    monkeypatch.setattr(
        stages_deliver,
        "loudnorm",
        lambda src, dst, *a, **kw: dst.write_bytes(src.read_bytes()),
    )
    monkeypatch.setattr(
        stages_deliver,
        "measure_loudness",
        lambda p: {"integrated_lufs": -16.0, "true_peak_db": -1.5},
    )

    p1 = _FakeProd(out_dir / "r1")
    stages_deliver.s_mix(p1)
    assert (out_dir / "r1/audio/mix.wav").is_file()
    assert (out_dir / "r1/audio/dialogue_dry.wav").is_file()

    p2 = _FakeProd(out_dir / "r2")
    stages_deliver.s_mix(p2)
    assert (out_dir / "r2/audio/mix.wav").is_file()
    assert (out_dir / "r2/audio/dialogue_dry.wav").is_file()
    assert (out_dir / "r2/audio/dialogue_dry.wav").read_bytes() == (out_dir / "r1/audio/dialogue_dry.wav").read_bytes()
