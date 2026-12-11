"""0.2: span-tree trace, immutable runs, failure logging, replay, selective rerender, redaction, registries,
localization, voice adapters, annotations."""
import json
import os
import zipfile
from pathlib import Path

import pytest

from storypipe.cli import main
from storypipe.errors import StoryPipeError
from storypipe.library import Library
from storypipe.project import Project
from storypipe.trace import read_trace


def produce(project, **kw):
    from storypipe.produce import Production
    return Production(project, project / "episodes/T01.json", preview=True, **kw).run()


def test_trace_completeness_and_span_tree(project, no_ml):
    res = produce(project)
    assert res["status"] == "ok", res["error"]
    ev = read_trace(Path(res["run"]) / "trace.jsonl")
    ids = [e["event_id"] for e in ev]
    assert len(ids) == len(set(ids)) and all(e["run_id"] == res["run_id"] for e in ev)
    spans = {e["span_id"] for e in ev if e.get("span_id")}
    for e in ev:
        assert e["parent_id"] is None or e["parent_id"] in spans, e
    starts = [e["stage"] for e in ev if e["kind"] == "stage_start"]
    ends = [e["stage"] for e in ev if e["kind"] == "stage_end"]
    for st in ("setup", "validate", "plan", "voice", "align", "compile", "storyboard", "render", "mix", "encode", "verify",
               "deliver", "review", "provenance"):
        assert starts.count(st) == 1 and ends.count(st) == 1, st
    ss = {e["span_id"]: e for e in ev if e["kind"] == "step_start"}
    se = [e for e in ev if e["kind"] == "step"]
    assert len(ss) == len(se) and all(e["span_id"] in ss for e in se)
    stage_span = {e["stage"]: e["span_id"] for e in ev if e["kind"] == "stage_start"}
    assert all(ss[e["span_id"]]["parent_id"] == stage_span[e["stage"]] for e in se)
    kinds = {e["kind"] for e in ev}
    assert {"run_start", "run_end", "environment", "voice_use", "character_use", "asset_use", "qa_check", "fallback",
            "subprocess", "model_use", "inputs_snapshot"} <= kinds
    assert ev[-1]["kind"] == "run_end" and ev[-1]["usage"]["peak_rss_mb"] > 0 and ev[-1]["cost"]["amount"] == 0
    assert all(e["step_id"] == f"{e['stage']}.{e['step']}" for e in se)
    sub = [e for e in ev if e["kind"] == "subprocess"]
    assert any(e["tool"] == "ffmpeg" for e in sub) and all(e["parent_id"] for e in sub)


def test_runs_are_immutable_and_files_readonly(project, no_ml):
    a, b = produce(project), produce(project)
    assert a["run"] != b["run"] and Path(a["run"]).is_dir() and Path(b["run"]).is_dir()
    mp4 = next(Path(a["run"]).glob("deliver/*.mp4"))
    assert not os.access(mp4, os.W_OK) or os.geteuid() == 0
    man = json.loads((Path(a["run"]) / "run_manifest.json").read_text())
    assert "trace.jsonl" in man["files"] and man["status"] == "ok"
    with zipfile.ZipFile(a["bundle"]) as z:
        names = set(z.namelist())
    assert {"trace.jsonl", "production_report.md", "provenance.json", "run_manifest.json", "environment.json", "refs.json",
            "inputs/inputs.json", "schemas/episode_plan.v3.schema.json", "schemas/character.v1.schema.json"} <= names


def test_forced_failure_is_fully_documented(project, no_ml, capsys):
    (project / "takes/l3.wav").unlink()
    res = produce(project)
    assert res["status"] == "failed" and res["error"]["code"] == "IMPORT_MISSING"
    run = Path(res["run"])
    ev = read_trace(run / "trace.jsonl")
    assert ev[-1]["kind"] == "run_end" and ev[-1]["status"] == "failed" and ev[-1]["failed_stage"] == "voice"
    assert any(e["kind"] == "stage_end" and e["stage"] == "voice" and e["status"] == "failed" for e in ev)
    assert any(e["kind"] == "step" and e["step"] == "L3" and e["status"] == "failed" and e["traceback"] for e in ev)
    assert any(e["kind"] == "error" for e in ev)
    for f in ("production_report.md", "run_manifest.json", "environment.json", "inputs/inputs.json"):
        assert (run / f).is_file()
    assert Path(res["bundle"]).is_file()
    assert "failed in stage" in (run / "production_report.md").read_text()
    capsys.readouterr()
    assert main(["diagnose", str(run), "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["run_status"] == "failed" and d["likely_causes"] and "IMPORT_MISSING" in d["verdict"] and d["failed_steps"][0]["step"] == "L3"


def test_replay_reproduces_hashes(project, no_ml):
    from storypipe.runs import replay
    res = produce(project)
    rp = replay(Path(res["run"]), project)
    assert rp["status"] == "ok", rp["error"]
    assert rp["identical"], rp["hash_checks"]
    assert rp["lineage"]["kind"] == "replay" and rp["cache_removed"]
    ev = read_trace(Path(rp["run"]) / "trace.jsonl")
    reasons = {e["reason"] for e in ev if e["kind"] == "step" and e["stage"] in ("voice", "mix", "encode")}
    assert reasons == {"cache_miss"}  # cold isolated cache: everything recomputed


def test_selective_rerender_one_shot(project, no_ml):
    from storypipe.runs import rerender
    res = produce(project)
    rr = rerender(Path(res["run"]), project, shots=["S2"])
    assert rr["status"] == "ok", rr["error"]
    sr = rr["step_reasons"]
    assert sr["render"]["forced"] == ["S2"]
    assert sorted(sr["render"]["cache_hit"]) == ["S1", "S3", "tail_black"]
    assert set(sr["voice"]) == {"cache_hit"} and set(sr["mix"]) == {"cache_hit"}
    assert rr["lineage"]["parent_run_id"] == res["run_id"] and rr["frames_per_shot_vs_parent"]["S2"] == "identical"
    with pytest.raises(StoryPipeError):
        rerender(Path(res["run"]), project, shots=["NOPE"])


def test_secret_redaction(project, no_ml, monkeypatch):
    secret = "supersecretvalue-123456"
    monkeypatch.setenv("STORYPIPE_TEST_API_KEY", secret)
    gh = "ghp_" + "A" * 36
    res = produce(project, argv=["storypipe", "produce", f"--token={gh}", "Authorization: Bearer abcdefghijklmnop", secret])
    run = Path(res["run"])
    for p in run.rglob("*"):
        if p.is_file() and p.suffix in (".jsonl", ".json", ".md"):
            txt = p.read_text(errors="replace")
            assert secret not in txt and gh not in txt and "abcdefghijklmnop" not in txt, p
    with zipfile.ZipFile(res["bundle"]) as z:
        for n in z.namelist():
            assert secret.encode() not in z.read(n), n
    from storypipe.redact import redact_text
    assert "[REDACTED]" in redact_text("OPENAI_API_KEY=sk-abcdefghijklmnopqrstuv")


def test_compare_runs(project, no_ml, capsys):
    a, b = produce(project), produce(project)
    capsys.readouterr()
    assert main(["compare", a["run"], b["run"], "--json"]) == 0
    c = json.loads(capsys.readouterr().out)
    assert c["verdict"] == "same audio, timeline and frames" and c["diff"]["timeline_identical"]
    assert main(["inspect", a["run"], "--json"]) == 0
    i = json.loads(capsys.readouterr().out)
    assert i["run_id"] == a["run_id"] and i["characters"]["HOST"]["character_id"] == "host" and i["bundle"]


def test_localized_production_and_german_blocker(project, no_ml, capsys):
    res = produce(project, lang="es")
    assert res["status"] == "ok", res["error"]
    run = Path(res["run"])
    tl = json.loads((run / "timeline.json").read_text())
    assert any("¡BUM!" in c["words"] for c in tl["captions"])
    utt = json.loads((run / "utterances.json").read_text())
    assert utt["language"] == "es" and utt["utterances"]["L1"]["voice_id"] == "host.es"
    assert res["production_id"].startswith("T01.es")
    capsys.readouterr()
    assert main(["preflight", str(project / "episodes/T01.json"), "--lang", "de", "--project", str(project), "--json"]) == 1
    pf = json.loads(capsys.readouterr().out)
    assert not pf["render_ready"] and pf["language"] == "de"
    assert any("no model for 'de" in b for b in pf["blocked_voices"])
    de = produce(project, lang="de")
    assert de["status"] == "failed" and de["error"]["code"] == "PREFLIGHT_BLOCKED"


def test_localization_unmapped_anchor_is_error(project):
    from storypipe.episode import validate_plan_doc
    p = Project.load(project)
    ep = json.loads((project / "episodes/T01.json").read_text())
    del ep["localizations"]["es"]["lines"]["L1"]["anchor_map"]
    errs, _ = validate_plan_doc(ep, p, Library(p.path("library"), p))
    assert any("anchor_map" in e for e in errs)


def test_registry_voice_swap_protection_and_onboarding(project, capsys):
    from storypipe.registry import Registry
    p = Project.load(project)
    reg = Registry(p)
    reg.approve_voice("guest.en", by="tester")
    with pytest.raises(StoryPipeError) as e:
        reg.define_character({"character_id": "guest", "voices": {"en": "host.en", "es": "guest.es", "de": "guest.de"}})
    assert e.value.code == "VOICE_SWAP_BLOCKED"
    ch = reg.define_character({"character_id": "guest", "voices": {"en": "host.en", "es": "guest.es", "de": "guest.de"}},
                              allow_voice_change=True, reason="test")
    assert ch["version"] == 2 and (project / "registry/characters/guest/history/v1.json").is_file()
    # plan still says guest.en while the character binds host.en -> preflight warns (candidate), blocks when approved
    reg.approve_character("guest", by="tester")
    from storypipe.episode import load_episode
    from storypipe.preflight import preflight
    lib = Library(p.path("library"), p)
    ep, _ = load_episode(project / "episodes/T01.json", p, lib)
    pf = preflight(ep, p, lib)
    row = next(r for r in pf["items"] if r["requirement"] == "voice/GUEST/en")
    assert row["status"] == "blocked" and "VOICE_SWAP_BLOCKED" in row["reason"]
    # new character + voice: data only, via CLI
    capsys.readouterr()
    P = ["--project", str(project), "--json"]
    assert main(["voice", "register", "--id", "nurse.en", "--provider", "import", "--language", "en-US",
                 "--provider-config", json.dumps({"takes": {"_sample": "takes/l2.wav"}})] + P) == 0
    assert main(["character", "define", "nurse", "--rig", "bob", "--voice", "en=nurse.en", "--views", "front", "back"] + P) == 0
    assert main(["character", "gaps", "nurse"] + P) == 0
    g = json.loads(capsys.readouterr().out.strip().split("\n{\n")[-1].join(["{\n", ""])) if False else None
    capsys.readouterr()
    assert main(["character", "workorder", "nurse"] + P) == 0
    wo = json.loads(capsys.readouterr().out)
    assert wo["character_id"] == "nurse" and Path(wo["workorder"]).is_file()
    assert main(["character", "samples", "nurse"] + P) == 0
    s = json.loads(capsys.readouterr().out)
    assert all((project / v).is_file() for v in s["sheets"].values()) and (project / s["voices"]["en"]["wav"]).is_file()
    assert main(["character", "register", "nurse"] + P) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["character"]["approval"]["status"] == "candidate" and r["check"]["status"] == "pass"
    assert main(["voice", "approve", "nurse.en", "--by", "tester"] + P) == 0
    assert json.loads(capsys.readouterr().out)["voice"]["approval"]["by"] == "tester"


def test_project_voice_adapter_without_core_change(project, no_ml):
    (project / "adapters").mkdir()
    (project / "adapters/tone_voice.py").write_text(
        "import math, struct, wave\n"
        "from storypipe.voice import VoiceProvider\n"
        "class Tone(VoiceProvider):\n"
        "    name = 'tone'\n"
        "    def capabilities(self):\n"
        "        return {'languages': ['en'], 'speed_control': False, 'performances': ['neutral']}\n"
        "    def synthesize(self, text, voice, params, out):\n"
        "        sr = 48000; n = int(sr * (0.2 + 0.05 * len(text.split())))\n"
        "        with wave.open(str(out), 'wb') as f:\n"
        "            f.setnchannels(1); f.setsampwidth(2); f.setframerate(sr)\n"
        "            f.writeframes(b''.join(struct.pack('<h', int(6000 * math.sin(i / 7))) for i in range(n)))\n"
        "        return {'model': 'tone-1', 'license': 'test', 'provenance': 'adapter', 'cost': {'amount': 0.0, 'currency': 'USD', 'basis': 'local'}}\n")
    pj = json.loads((project / "storypipe.project.json").read_text())
    pj["voice_providers"]["tone"] = {"adapter": "tone_voice:Tone", "adapter_path": "adapters"}
    (project / "storypipe.project.json").write_text(json.dumps(pj))
    v = json.loads((project / "registry/voices/guest.en.json").read_text())
    v.update(provider="tone", provider_config={})
    (project / "registry/voices/guest.en.json").write_text(json.dumps(v))
    res = produce(project)
    assert res["status"] == "ok", res["error"]
    utt = json.loads((Path(res["run"]) / "utterances.json").read_text())["utterances"]
    assert utt["L2"]["provider"] == "tone" and utt["L2"]["provider_origin"] == "project:tone_voice:Tone"


def test_remote_provider_blocked_without_opt_in(project):
    from storypipe.voice import VoiceEngine, VoiceProvider
    import storypipe.voice as V

    class Paid(VoiceProvider):
        name, remote, paid = "paidtts", True, True
    V.BUILTIN["paidtts"] = Paid
    try:
        p = Project.load(project)
        with pytest.raises(StoryPipeError) as e:
            VoiceEngine(p, local_only=True).provider("paidtts")
        assert e.value.code == "PROVIDER_BLOCKED"
    finally:
        del V.BUILTIN["paidtts"]


def test_agent_annotations_are_marked(project, no_ml, capsys):
    P = ["--project", str(project), "--json"]
    assert main(["trace", "annotate", "--plan", str(project / "episodes/T01.json"), "--lang", "en", "--preview", "--kind", "decision",
                 "-m", "use cu for S2", "--rationale", "punchline", "--actor", "planner"] + P) == 0
    capsys.readouterr()
    res = produce(project)
    ev = read_trace(Path(res["run"]) / "trace.jsonl")
    ag = [e for e in ev if e["source"] == "agent"]
    assert len(ag) == 1 and ag[0]["annotation"]["message"] == "use cu for S2" and ag[0]["kind"] == "agent_annotation"
    assert main(["trace", "annotate", "--run", res["run"], "-m", "looked fine"] + P) == 0
    capsys.readouterr()
    assert main(["inspect", res["run"]] + P) == 0
    assert json.loads(capsys.readouterr().out)["agent_annotations"] == 2
