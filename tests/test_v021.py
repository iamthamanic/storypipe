"""0.2.1: aligner group matching (compounds, contractions), deterministic Whisper decoding, diagnose wording,
read-only validate, replay byte identity through the real word mapper."""
import hashlib
import json
from pathlib import Path

import pytest

from storypipe.align import WHISPER_DECODING, aligner_identity, group_match, map_words, token_variants
from storypipe.cli import main
from storypipe.errors import StoryPipeError


def rec(words, t0=0.1, step=0.3):
    return [{"word": w, "start": t0 + i * step, "end": t0 + i * step + 0.25} for i, w in enumerate(words)]


def test_hyphenated_compounds_match_split_recognition():
    text = "I needed was Wi-Fi and a fucking terms-of-service agreement."
    r = rec("I needed was Wi -Fi and a fucking terms of service agreement.".split())
    words, rep = map_words(text, r, 48000 * 4, 48000, 0.8)
    assert rep["interpolated"] == [] and rep["unmatched"] == []
    assert rep["group_matched"] == {"Wi-Fi": "Wi -Fi", "terms-of-service": "terms of service"}
    wifi = next(w for w in words if w["text"] == "Wi-Fi")
    assert wifi["measured"] and abs(wifi["start"] - r[3]["start"]) < 1e-9 and abs(wifi["end"] - r[4]["end"]) < 1e-9


def test_contraction_matches_expanded_recognition_and_back():
    words, rep = map_words("But they're sitting together!", rec("but they are sitting together.".split()), 48000 * 2, 48000, 0.8)
    assert rep["unmatched"] == [] and rep["group_matched"] == {"they're": "they are"}
    t = next(w for w in words if w["text"] == "they're")
    assert t["measured"] and t["note"].startswith("group match")
    # script expanded, recogniser contracted: both script words measured, span split evenly
    words, rep = map_words("They are here", rec(["They're", "here"]), 48000 * 2, 48000, 0.8)
    assert rep["unmatched"] == [] and [w["measured"] for w in words] == [True, True, True]
    assert words[0]["end"] <= words[1]["start"] + 1e-9
    words, rep = map_words("You can't win", rec(["You", "cannot", "win"]), 48000 * 2, 48000, 0.8)
    assert rep["unmatched"] == []


def test_group_matching_does_not_invent_words():
    assert "can" not in token_variants("can't")
    with pytest.raises(StoryPipeError) as e:
        map_words("Wi-Fi rules everything", rec(["rules", "everything"]), 48000 * 2, 48000, 0.6)
    assert e.value.details["interpolated"] == ["Wi-Fi"]
    assert group_match(["sitting"], ["setting"]) == []
    # contractions are English-only
    assert token_variants("they're", "es") == {"theyre"}


def test_whisper_decoding_is_deterministic_and_recorded(monkeypatch, tmp_path):
    import numpy as np
    import storypipe.align as A
    seen = {}

    class FakeModel:
        def transcribe(self, audio, **kw):
            seen.update(kw)
            return iter([]), None
    monkeypatch.setattr(A, "whisper_model", lambda name: FakeModel())
    monkeypatch.setattr(A, "pcm16k", lambda p: np.zeros(16000, dtype=np.float32))
    A.transcribe(tmp_path / "x.wav", "small")
    assert seen["temperature"] == 0.0 and seen["beam_size"] == 5 and seen["condition_on_previous_text"] is False
    ident = aligner_identity({"whisper_model": "small"})
    assert ident["whisper_decoding"] == WHISPER_DECODING and ident["whisper_decoding"]["temperature"] == 0.0
    assert ident["whisper_cpu_threads"] == 1 and ident["whisper_compute_type"] == "float32" and ident["word_mapper"]


def test_diagnose_names_tokenisation_mismatch():
    from storypipe.runs import _alignment_causes
    err = {"code": "ALIGNMENT_FAILED", "details": {"interpolated": ["Wi-Fi"], "recognised": "was Wi -Fi and"}}
    causes, cmds = _alignment_causes(err, [])
    assert causes[0].startswith("tokenisation mismatch") and "do not rewrite the script" in cmds[-1]
    err = {"code": "ALIGNMENT_FAILED", "details": {"unmatched": ["percent"], "recognised": "five thousand"}}
    causes, _ = _alignment_causes(err, [])
    assert causes[0].startswith("the recogniser did not hear")


def test_validate_creates_no_run(project, no_ml, capsys):
    assert main(["validate", str(project / "episodes/T01.json"), "--project", str(project), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok" and out["run"] is None and out["lines"] > 0
    assert not (project / "runs").exists() or not any((project / "runs").rglob("run_manifest.json"))


@pytest.fixture
def real_mapper(monkeypatch):
    """Real align_line/map_words path; only the two external tools (Whisper, Rhubarb) are replaced by fixed outputs."""
    import storypipe.align as A
    import storypipe.produce as P
    heard = "hello there boom bye now".split()

    def fake_transcribe(path, model, prompt=None, language="en"):
        return rec(heard, 0.02, 0.05)
    monkeypatch.setattr(A, "transcribe", fake_transcribe)
    monkeypatch.setattr(P, "transcribe", fake_transcribe)
    monkeypatch.setattr(A, "rhubarb", lambda wav, text, exe, workdir, n, sr, recognizer="pocketSphinx":
                        [{"start_sample": 0, "end_sample": n // 2, "viseme": "B"}, {"start_sample": n // 2, "end_sample": n, "viseme": "X"}])


def test_replay_byte_identity_with_real_word_mapper(project, real_mapper):
    from storypipe.produce import Production
    from storypipe.runs import replay
    res = Production(project, project / "episodes/T01.json", preview=True).run()
    assert res["status"] == "ok", res["error"]
    rp = replay(Path(res["run"]), project)
    assert rp["status"] == "ok" and rp["identical"], rp["hash_checks"]
    assert all(rp["hash_checks"].values()) and "mp4_sha256" in rp["hash_checks"]
    sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
    assert sha(res["video"]) == sha(rp["video"])
    a = json.loads((Path(res["run"]) / "alignment.json").read_text())
    assert a["aligner"]["whisper_decoding"]["temperature"] == 0.0
