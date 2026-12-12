"""0.8 cache / pipeline contract (FR-029, FR-032): QA visibility cache, cache integrity, draft profile."""
from __future__ import annotations

import json
from pathlib import Path


def _run(project, **kw):
    from storypipe.produce import Production
    res = Production(project, project / "episodes/T01.json", preview=True, **kw).run()
    assert res["status"] == "ok", res.get("error")
    return Path(res["run"])


def _metric(run, code):
    from storypipe.trace import read_trace
    return next(e for e in read_trace(run / "trace.jsonl") if e.get("code") == code)


def test_visibility_qa_cache_hits_when_unchanged_and_recomputes_on_change(project, no_ml):
    cold = _run(project)
    warm = _run(project)
    c, w = _metric(cold, "QA_VISIBILITY_CACHE"), _metric(warm, "QA_VISIBILITY_CACHE")
    assert c["misses"] > 0 and c["hits"] == 0 and w["hits"] == c["misses"] and w["misses"] == 0
    ac = lambda r: json.loads((r / "review/action_coverage.json").read_text())["event_visibility"]
    assert ac(cold) == ac(warm)  # cached results equal the computed ones
    ep = json.loads((project / "episodes/T01.json").read_text())
    ep["blocks"][0]["shots"][1]["events"][0]["value"] = 1.5  # change one event's pixels: only its job is recomputed
    (project / "episodes/T01.json").write_text(json.dumps(ep))
    delta = _metric(_run(project), "QA_VISIBILITY_CACHE")
    assert (delta["hits"], delta["misses"]) == (1, 1)  # identical composed SVGs (unchanged S1) are a correct hit
    for f in (project / "cache/qa/visibility").rglob("*.json"):  # corrupt every entry: recomputed, never trusted
        f.write_text("{broken")
    again = _run(project)
    m = _metric(again, "QA_VISIBILITY_CACHE")
    assert m["corrupt"] > 0 and m["hits"] == 0
    assert ac(again) == ac(_run(project))


def test_corrupt_frame_cache_is_rerendered_and_forced_divergence_keeps_the_reference(project, no_ml):
    from storypipe.render import cached_ok, render_frames
    run = _run(project)
    frames = json.loads((run / "frames.json").read_text())["frames"]
    p = project / "cache" / frames[0]
    ref = p.read_bytes()
    p.write_bytes(ref[: len(ref) // 2])  # truncated entry
    assert not cached_ok(p)
    run2 = _run(project)
    assert cached_ok(p) and p.read_bytes() == ref
    # forced re-render that produces different bytes for the same key: reference kept, new bytes parked
    job = (str(p), b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10" fill="#f00"/></svg>', None, 54, 96)
    div = []
    render_frames([job], force=True, diverged=div)
    assert p.read_bytes() == ref and len(div) == 1 and Path(div[0]["diverged"]).is_file()
    assert Path(div[0]["diverged"]).parent.name == "frames_diverged"
    assert run2.exists()


def test_draft_profile_skips_slow_qa_explicitly_and_is_never_final(project, no_ml):
    import storypipe.produce as P

    def boom(*_a, **_k):
        raise AssertionError("draft must not run Whisper")
    P_transcribe = P.transcribe
    P.transcribe = boom
    try:
        run = _run(project, review_profile="draft")
    finally:
        P.transcribe = P_transcribe
    rv = json.loads((run / "review.json").read_text())
    st = {c["id"]: c["status"] for c in rv["checklist"]}
    assert st["action_coverage"] == st["events_have_visible_effect"] == st["review_profile"] == "not_evaluated"
    assert st["transcript_matches_script"] == "not_evaluated"
    assert "pass" != rv.get("status")
    ac = json.loads((run / "review/action_coverage.json").read_text())
    assert ac["event_visibility"] == []
    v = json.loads((run / "verify.json").read_text())
    assert v["status"] == "pass"  # same duration / fps / codecs as a final run
