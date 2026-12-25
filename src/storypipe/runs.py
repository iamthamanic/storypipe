"""Run artifacts and run-level commands: production report, run manifest, Production ZIP, inspect, diagnose, compare,
replay, rerender, agent annotations. Works on 0.2 runs and (read-only, best effort) on 0.1 runs."""
from __future__ import annotations

import json
import os
import shutil
import stat
import zipfile
from pathlib import Path

from .errors import StoryPipeError
from .redact import redact
from .trace import read_trace, summarize
from .util import load_json, save_json, sha_file, sha_json, utc_now

BUNDLE_JSON = ["trace.jsonl", "production_report.md", "production_log.md", "provenance.json", "environment.json", "plan.json",
               "preflight.json", "timeline.json", "alignment.json", "utterances.json", "review.json", "verify.json", "frames.json"]
MEDIA_EXT = {".wav", ".mp4", ".png", ".srt"}


def _j(p: Path):
    try:
        return load_json(p) if p.is_file() else None
    except StoryPipeError:
        return None


def _vis(v) -> str:
    """Evidence text for one counterfactual check: pixel change ratio, or (sfx) peak level and in-band SNR vs. dialogue."""
    if not v:
        return ""
    if v.get("check") == "audibility":
        return f" peak {v.get('peak_dbfs')} dBFS, SNR {v.get('snr_vs_dialogue_db')} dB"
    act = f" actor Δ{v['actor_changed_ratio']}" if v.get("actor_changed_ratio") is not None else ""
    return f" Δ{v.get('changed_ratio')}{act}"


def load_run(run: Path) -> dict:
    run = Path(run)
    if not (run / "trace.jsonl").is_file():
        raise StoryPipeError("UNKNOWN_RUN", f"{run} has no trace.jsonl")
    ev = read_trace(run / "trace.jsonl")
    starts = [i for i, e in enumerate(ev) if e.get("kind") == "run_start"]
    last = ev[starts[-1]:] if starts else ev
    prov = _j(run / "provenance.json") or {}
    start = last[0] if last else {}
    fmt = "0.2" if "event_id" in start else "0.1"
    return {"dir": run, "format": fmt, "events": last, "all_events": ev, "invocations": len(starts),
            "run_id": start.get("run_id") if fmt == "0.2" else run.name, "production_id": start.get("production_id"),
            "provenance": prov, "summary": summarize(last), "start": start,
            "end": next((e for e in reversed(last) if e.get("kind") == "run_end"), {})}


# ------------------------------------------------------------------------- report
def render_report(run: Path, project=None) -> str:
    R = load_run(run)
    ev, s, st, end, prov = R["events"], R["summary"], R["start"], R["end"], R["provenance"]
    env = _j(Path(run) / "environment.json") or {}
    pf = _j(Path(run) / "preflight.json") or {}
    tl = _j(Path(run) / "timeline.json") or {}
    rev = _j(Path(run) / "review.json") or {}
    q = lambda x: "`" + str(x) + "`"
    L = [f"# StoryPipe production report — {R['run_id']}", "",
         f"- **Status:** {end.get('status')}" + (f" — failed in stage {q(end.get('failed_stage'))}: {(end.get('error') or {}).get('code')}: "
                                                   f"{(end.get('error') or {}).get('message')}" if end.get("status") != "ok" else ""),
         f"- Production: {q(R['production_id'])} · language {q(st.get('language'))} (base {st.get('base_language')})",
         f"- Lineage: {json.dumps(st.get('lineage')) if st.get('lineage') else 'original run'}",
         f"- Command: {q(' '.join(st.get('command') or []))}",
         f"- Started (UTC): {st.get('utc')} · ended {end.get('utc')}",
         f"- Engine: storypipe {st.get('engine', {}).get('version')} @ {st.get('engine', {}).get('git_commit')}"
         f" (code integrity: {(env.get('code_integrity') or {}).get('mode')}, modified files: {len((env.get('code_integrity') or {}).get('modified') or [])})",
         f"- Python {env.get('python')} · deps sha256 {str(env.get('dependencies_sha256'))[:16]} · ffmpeg: {(env.get('tools') or {}).get('ffmpeg')}",
         f"- Series project git: {((env.get('project') or {}).get('commit') or '')[:12]} dirty={(env.get('project') or {}).get('dirty')}",
         f"- Input fingerprint: {q(st.get('fingerprint'))} · forced shots {st.get('force_shots')} · forced stages {st.get('force_stages')}", ""]
    u = end.get("usage") or {}
    L += ["## Resources and cost", "",
          f"- Wall time {u.get('wall_s')} s · CPU self {round(u.get('cpu_self_s') or 0, 1)} s · CPU children {round(u.get('cpu_children_s') or 0, 1)} s · peak RSS {u.get('peak_rss_mb')} MB",
          f"- Subprocess calls: {s['subprocess_calls']} · API cost: {(end.get('cost') or {}).get('amount')} {(end.get('cost') or {}).get('currency')} (local providers)", ""]
    if prov.get("characters") or prov.get("voice_registry"):
        L += ["## Cast: characters, voices, models", "", "| Role | Character (version, approval) | Voice id (version) | Provider / voice | Language | Approval |", "|---|---|---|---|---|---|"]
        for role, v in (prov.get("voice_registry") or {}).items():
            c = (prov.get("characters") or {}).get(role, {})
            L.append(f"| {role} | {c.get('character_id', '-')} (v{c.get('version', '-')}, {c.get('approval', '-')}) | {v['voice_id']} (v{v['version']}) | "
                     f"{v['provider']} / {v.get('provider_voice')} | {v['language']} | {v['approval']} |")
        mv = {x.get("model_version") for x in prov.get("voices", []) if x.get("model_version")}
        L += ["", f"- Voice model versions: {', '.join(sorted(mv)) or '-'}",
              f"- Aligner: {json.dumps({k: (prov.get('aligner') or {}).get(k) for k in ('word_timing', 'whisper_model_revision', 'whisper_cpu_threads', 'whisper_compute_type', 'whisper_decoding', 'word_mapper', 'visemes')})}",
              f"- Renderer: {json.dumps(prov.get('renderer'))}", ""]
    if pf:
        L += ["## Preflight", "", f"- counts {pf.get('counts')} · render_ready {pf.get('render_ready')} · final_ready {pf.get('final_ready')}"]
        L += [f"- BLOCKED {b}" for b in pf.get("blocked_voices", [])] + [""]
    if prov.get("assets_used"):
        by = {}
        for a in prov["assets_used"]:
            by[a["status"]] = by.get(a["status"], 0) + 1
        L += ["## Assets", "", f"- {len(prov['assets_used'])} assets used, by status {by}; ids, versions and sha256 in provenance.json", ""]
    if tl.get("shots"):
        fps = tl["fps"]
        L += ["## Timeline", "", f"- {tl['total_frames']} frames @ {fps} fps = {tl['total_samples'] / tl['sample_rate']:.3f} s; "
              f"{len(tl.get('captions', []))} captions; {len(tl.get('events', []))} animation events", "",
              "| Shot | Line | Frames | Time (s) |", "|---|---|---|---|"]
        for sh in tl["shots"]:
            L.append(f"| {sh['shot_id']} | {sh['line_id']} | {sh['start_frame']}-{sh['end_frame'] - 1} | {sh['start_frame'] / fps:.2f}-{sh['end_frame'] / fps:.2f} |")
        L.append("")
    if tl.get("events") is not None:
        ch = {}
        for e in tl.get("events", []):
            ch[e["channel"]] = ch.get(e["channel"], 0) + 1
        L += [f"- animation events by channel: {json.dumps(ch, sort_keys=True)}", ""]
    acp = Path(run) / "review/action_coverage.json"
    if not acp.is_file():
        acp = Path(run) / "action_coverage_planned.json"
    if acp.is_file():
        ac = json.loads(acp.read_text())
        L += ["## Action coverage (direction -> events -> visible effect)", "",
              f"- source: {acp.name} · status **{ac['status']}** · counts {json.dumps(ac['counts'], sort_keys=True)}",
              f"- direction text without action list: {[u['block'] for u in ac['uncovered_direction_text']] or 'none'}", "",
              "| Block | Action | Kind | Required | State | Evidence |", "|---|---|---|---|---|---|"]
        for it in ac["items"]:
            evd = "; ".join(f"{e['shot_id']}#{e['index']} {e['channel']}={e.get('value')}"
                            + (f" (requested {e['requested']})" if e.get("substituted") else "")
                            + _vis(e.get("visibility")) for e in it["events"]) or (it.get("reason") or "-")
            L.append(f"| {it['block']} | {it['id']}: {it['text'][:60]} | {it['kind']} | {it['required']} | {it['state']} | {evd[:160]} |")
        L.append("")
    gates = {"technically_validated": "pass" if st else "unknown",
             "assets_resolved": "pass" if not (pf or {}).get("blocked_voices") and prov.get("assets_used") else "check",
             "preview_renderable": "pass" if (end.get("status") in ("ok", "completed", "success")) else str(end.get("status")),
             "visually_checked": "needs human review", "audio_checked": "automated WER only; needs listening review",
             "final_approved": "no"}
    L += ["## Quality gates", "", "| Gate | State |", "|---|---|"] + [f"| {k} | {v} |" for k, v in gates.items()] + [
        "", "A completed render or an event in the timeline is not proof of acting quality; see action coverage and the review checklist.", ""]
    qa = [e for e in ev if e.get("kind") == "qa_check"]
    if qa:
        L += ["## QA checks", ""] + [f"- {e['check_id']}: **{e['status']}**" + (f" ({e.get('reason')})" if e.get("reason") else "")
                                      + (f" WER {e.get('wer')}" if e.get("wer") is not None else "") for e in qa] + [""]
    if rev.get("checklist"):
        L += ["Human/vision review still required for: " + ", ".join(c["id"] for c in rev["checklist"] if c["status"] == "needs_visual_review"), ""]
    kinds = {}
    for e in ev:
        kinds[e.get("kind")] = kinds.get(e.get("kind"), 0) + 1
    L += ["## Warnings, errors, retries, fallbacks, corrections", "", f"- event counts: {json.dumps(kinds, sort_keys=True)}"]
    for e in ev:
        if e.get("kind") in ("warning", "error", "retry", "fallback", "correction"):
            msg = e.get("message") or e.get("error") or e.get("what") or ""
            L.append(f"- [{e['kind']}] {e.get('stage', '') or ''}/{e.get('step', '') or ''} {e.get('code', '') or ''} {json.dumps(msg, ensure_ascii=False) if not isinstance(msg, str) else msg}"
                     + (f" -> {e.get('used')}" if e.get("used") else ""))
    agent = [e for e in ev if e.get("source") == "agent"]
    if agent:
        L += ["", "## Agent-supplied annotations (not engine-observed)", ""] + [f"- {e['annotation'].get('utc')} {e['annotation'].get('actor')}: "
                                                                              f"[{e['annotation'].get('kind')}] {e['annotation'].get('message')}" for e in agent]
    L += ["", "## Stages", "", "| Stage | Steps | Time (s) | Cache hits | Misses | Forced | Warnings | Failed |", "|---|---|---|---|---|---|---|---|"]
    for k, v in s["stages"].items():
        L.append(f"| {k} | {v['steps']} | {v['duration_ms'] / 1000:.2f} | {v['cache_hits']} | {v['cache_misses']} | {v.get('forced', 0)} | {v['warnings']} | {v['failed']} |")
    if prov.get("outputs"):
        L += ["", "## Outputs", ""] + [f"- {o['path']} — {o.get('bytes')} B, sha256 {o.get('sha256')}" for o in prov["outputs"]]
    L += ["", "Full step list: production_log.md · machine-readable: trace.jsonl, provenance.json, run_manifest.json.", ""]
    return redact("\n".join(L))


# ------------------------------------------------------------------------- finalize
def finalize_run(run: Path, project) -> dict:
    run = Path(run)
    rep = run / "production_report.md"
    rep.write_text(render_report(run, project), encoding="utf-8")
    files = {}
    for p in sorted(run.rglob("*")):
        if p.is_file() and "_forced_align_cache" not in p.parts:
            files[str(p.relative_to(run))] = {"sha256": sha_file(p), "bytes": p.stat().st_size}
    R = load_run(run)
    man = {"schema_version": "1.0", "kind": "storypipe.run_manifest", "run_id": R["run_id"], "production_id": R["production_id"],
           "status": R["end"].get("status"), "created_utc": utc_now(), "files": files,
           "disk_bytes": sum(f["bytes"] for f in files.values())}
    save_json(run / "run_manifest.json", man)
    bundle = make_bundle(run, project, R)
    for p in run.rglob("*"):
        if p.is_file():
            os.chmod(p, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    return {"report": str(rep), "manifest": str(run / "run_manifest.json"), "bundle": str(bundle)}


def make_bundle(run: Path, project, R=None) -> Path:
    from .contract import SCHEMAS, schema_path
    R = R or load_run(run)
    prov = R["provenance"]
    ep = prov.get("episode_id") or run.parent.name
    lang = R["start"].get("language") or "en"
    out = run / "deliver" / f"{ep}_{lang}_{R['run_id']}_production_bundle.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    refs = []
    root = project.root
    for p in sorted(run.rglob("*")):
        if p.is_file() and p.suffix in MEDIA_EXT:
            refs.append({"path": str(p.relative_to(root)) if p.is_relative_to(root) else str(p), "sha256": sha_file(p), "bytes": p.stat().st_size})
    fl = _j(run / "frames.json")
    cache_refs = {"frames_cache_root": str(project.path("cache") / "frames"), "frame_keys": len((fl or {}).get("frames", []))}
    refsdoc = {"schema_version": "1.0", "kind": "storypipe.bundle_refs", "run_id": R["run_id"], "media": refs,
               "assets_used": [{k: a.get(k) for k in ("id", "version", "sha256", "status")} for a in prov.get("assets_used", [])],
               "voice_cache_keys": [v.get("cache_key") for v in prov.get("voices", [])], "frames": cache_refs,
               "note": "Media is referenced by content hash (sha256), not embedded. Frames are content-addressed PNGs in the project cache."}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in BUNDLE_JSON + ["run_manifest.json"]:
            if (run / name).is_file():
                z.write(run / name, name)
        for p in sorted((run / "inputs").rglob("*")) if (run / "inputs").is_dir() else []:
            if p.is_file():
                z.write(p, str(p.relative_to(run)))
        for p in sorted((run / "deliver").glob("*.srt")):
            z.write(p, "deliver/" + p.name)
        for k, v in SCHEMAS.items():
            z.write(schema_path(k), f"schemas/{v[0]}")
        z.writestr("refs.json", json.dumps(refsdoc, indent=2))
        z.writestr("schema_versions.json", json.dumps({k: v[1] for k, v in SCHEMAS.items()}, indent=2))
        z.writestr("README.txt", f"StoryPipe production bundle for run {R['run_id']} ({R['production_id']}).\n"
                                 "trace.jsonl = engine-observed event log; production_report.md = human summary; provenance.json = versions/hashes;\n"
                                 "inputs/ = exact structured inputs (replay with 'storypipe replay'); refs.json = media by content hash.\n")
    return out


# ------------------------------------------------------------------------- inspect / diagnose
def inspect_run(run: Path, project=None) -> dict:
    R = load_run(run)
    prov, s, st, end = R["provenance"], R["summary"], R["start"], R["end"]
    env = _j(Path(run) / "environment.json") or {}
    ann = annotations_for(run, project) if project else []
    outs = {o["path"]: {"sha256": o.get("sha256"), "bytes": o.get("bytes")} for o in prov.get("outputs", [])}
    bundles = sorted(str(p) for p in (Path(run) / "deliver").glob("*_production_bundle.zip")) if (Path(run) / "deliver").is_dir() else []
    return {"run": str(run), "format": R["format"], "run_id": R["run_id"], "production_id": R["production_id"], "run_status": end.get("status"),
            "language": st.get("language") or prov.get("language") or "en", "lineage": st.get("lineage"),
            "engine": st.get("engine") or prov.get("engine"), "started_utc": st.get("utc"), "ended_utc": end.get("utc"),
            "invocations_in_trace": R["invocations"], "events": len(R["events"]),
            "code_integrity": env.get("code_integrity"), "project_git": {k: (env.get("project") or {}).get(k) for k in ("commit", "dirty")},
            "stages": s["stages"], "usage": end.get("usage"), "cost": end.get("cost"),
            "characters": prov.get("characters"), "voices": prov.get("voice_registry") or sorted({(v.get("role"), v.get("voice")) for v in prov.get("voices", [])}),
            "assets_used": len(prov.get("assets_used", [])), "outputs": outs, "bundle": bundles,
            "warnings": len(s["warnings"]), "failures": s["failures"], "agent_annotations": len(ann) + s["agent_events"],
            "error": end.get("error")}


CAUSES = {
    "MISSING_COVERAGE": (["a requested asset/expression/pose/costume does not exist and no explicit substitution maps it"],
                         ["storypipe preflight <plan> --json", "storypipe character gaps <id> --json", "add the asset (assets stage/import) or an explicit substitution"]),
    "PREFLIGHT_BLOCKED": (["a required asset is missing, or a voice cannot speak the requested language / its provider is blocked"],
                          ["storypipe preflight <plan> --lang <lang> --json", "storypipe voice list --json", "register a voice in a supported language and bind it (character define --voice)"]),
    "VOICE_UNRESOLVED": (["no registry voice for a role in this language, or a swap of an approved voice was requested"],
                         ["storypipe character show <id> --json", "storypipe voice list --json"]),
    "PROVIDER_BLOCKED": (["remote/paid voice provider without explicit opt-in"], ["set voice_policy.allow_remote and pass --allow-remote, or use a local provider"]),
    "VOICE_MODEL_MISSING": (["model files not found at voice_providers.<p>.model_path/voices_path"], ["storypipe voice list --json (probe)", "storypipe doctor --json"]),
    "VOICE_MODEL_HASH": (["installed model differs from the pinned sha256"], ["restore the pinned model or re-pin deliberately (new voice version, re-approval)"]),
    "LANGUAGE_UNSUPPORTED": (["provider has no model for the language"], ["pick a provider/voice that supports it"]),
    "ALIGNMENT_FAILED": (["the recogniser did not hear some script words in the generated audio (mispronunciation, very short words, numerals)"],
                         ["storypipe inspect <run> --json (see align step result 'heard')", "add tts_text with a phonetic spelling, adjust voice speed, or set tools.whisper_prompt=vocabulary"]),
    "IMPORT_MISSING": (["a recorded take referenced by an 'import' voice is missing on disk"], ["storypipe voice show <voice_id> --json", "restore the take or re-register the voice"]),
    "RHUBARB_MISSING": (["rhubarb binary not configured"], ["set tools.rhubarb in storypipe.project.json"]),
    "ASSET_HASH_MISMATCH": (["an asset file changed on disk after indexing (immutability violation)"], ["storypipe assets validate --json", "stage the change as a new revision and reindex"]),
    "LIBRARY_INVALID": (["library index out of date or canon/fang rule broken"], ["storypipe assets validate --json"]),
    "EPISODE_INVALID": (["plan violates the contract or canon"], ["storypipe validate <plan> --json", "storypipe contract validate <plan> --json"]),
    "LOCALIZATION_INVALID": (["localized lines missing or a word anchor has no anchor_map entry"], ["storypipe validate <plan> --json"]),
    "LOCALIZATION_MISSING": (["plan has no localization for the requested language"], ["add localizations.<lang> to the plan"]),
    "ENCODE_FAILED": (["ffmpeg failed while encoding"], ["see the subprocess event stderr_tail in trace.jsonl"]),
    "INTERNAL": (["engine bug"], ["file a versioned engine fix (changelog + test); do not patch during production"]),
}


def _alignment_causes(err: dict, failed_steps: list[dict]) -> tuple[list[str], list[str]]:
    """Tell 'recogniser did not hear the words' apart from 'heard, but tokenised differently' (0.2.0 misdiagnosis)."""
    from .align import norm, tokens
    det = err.get("details") or {}
    for st in failed_steps:
        det = det or ((st.get("error") or {}).get("details") or {})
    heard = det.get("recognised") or ""
    missing = det.get("interpolated") or det.get("unmatched") or []
    flat = "".join(norm(t) for t in tokens(heard))
    if missing and heard and all(norm(w) and norm(w) in flat for w in missing):
        return ([f"tokenisation mismatch: the recogniser heard {missing} but split or joined them differently "
                 f"(heard: '{heard}'); the audio is fine, the script-to-recognition word mapping failed"],
                ["storypipe inspect <run> --json (align step result 'recognised')",
                 "engine defect if the words are plainly present: file a versioned aligner fix (changelog + test); do not rewrite the script"])
    base = CAUSES["ALIGNMENT_FAILED"]
    if heard:
        return ([base[0][0] + f" (heard: '{heard}')"], base[1])
    return base


def diagnose_run(run: Path, project=None) -> dict:
    R = load_run(run)
    ev, end = R["events"], R["end"]
    err = end.get("error") or {}
    code = err.get("code")
    causes, cmds = CAUSES.get(code, ([], []))
    if code == "ALIGNMENT_FAILED":
        causes, cmds = _alignment_causes(err, [e for e in R["events"] if e.get("kind") == "step" and e.get("status") == "failed"])
    failed_steps = [e for e in ev if e.get("kind") == "step" and e.get("status") == "failed"]
    subp_fail = [{"tool": e.get("tool"), "returncode": e.get("returncode"), "stderr_tail": e.get("stderr_tail")}
                 for e in ev if e.get("kind") == "subprocess" and e.get("returncode") not in (0, None)]
    qa_bad = [{"check": e["check_id"], "status": e["status"]} for e in ev if e.get("kind") == "qa_check" and e["status"] not in ("pass", "ok", "approved", "present")]
    warns = [e.get("message") or e.get("warning") for e in ev if e.get("kind") == "warning"]
    slow = sorted(((k, v["duration_ms"]) for k, v in R["summary"]["stages"].items()), key=lambda x: -x[1])[:3]
    if end.get("status") == "ok":
        verdict = "run succeeded" + (f" with {len(warns)} warning(s) and {len(qa_bad)} non-passing QA check(s)" if warns or qa_bad else "")
    elif not end:
        verdict = "run has no run_end event (crashed/killed before completion)"
    else:
        verdict = f"run failed in stage '{end.get('failed_stage')}' with {code}: {err.get('message')}"
    return {"run": str(run), "run_id": R["run_id"], "run_status": end.get("status") or "incomplete", "verdict": verdict,
            "failed_stage": end.get("failed_stage"), "error": err or None,
            "failed_steps": [{"stage": e["stage"], "step": e["step"], "error": e.get("error"), "traceback_tail": (e.get("traceback") or "")[-800:]} for e in failed_steps],
            "failed_subprocesses": subp_fail, "likely_causes": causes, "suggested_commands": cmds, "qa_not_passing": qa_bad,
            "warnings": warns[:50], "slowest_stages_ms": slow,
            "note": "Diagnosis is rule-based over the engine-observed trace (no LLM)."}


# ------------------------------------------------------------------------- compare
def run_facts(run: Path) -> dict:
    R = load_run(run)
    prov = R["provenance"]
    tl = _j(Path(run) / "timeline.json") or {}
    utt = (_j(Path(run) / "utterances.json") or {}).get("utterances", {})
    fr = _j(Path(run) / "frames.json") or {}
    outs = {Path(o["path"]).suffix or Path(o["path"]).name: o.get("sha256") for o in prov.get("outputs", [])}
    mix = Path(run) / "audio" / "mix.wav"
    return {"run_id": R["run_id"], "format": R["format"], "run_status": R["end"].get("status"),
            "engine": {k: (prov.get("engine") or {}).get(k) for k in ("version", "git_commit")},
            "inputs": prov.get("inputs", {}), "language": prov.get("language") or "en",
            "assets": {a["id"]: a["version"] for a in prov.get("assets_used", [])},
            "voices": {v["line_id"]: {"voice": v.get("voice"), "voice_id": v.get("voice_id"), "speed": v.get("speed"),
                                      "model_version": v.get("model_version"), "wav_sha256": v.get("wav_sha256")} for v in prov.get("voices", [])},
            "utterance_ms": {k: u.get("duration_ms") for k, u in utt.items()},
            "aligner": {k: (prov.get("aligner") or {}).get(k) for k in ("word_timing", "whisper_model_revision", "visemes", "rhubarb_sha256")},
            "renderer": prov.get("renderer"), "plan_sha256": prov.get("plan_sha256"), "timeline_sha256": prov.get("timeline_sha256"),
            "shots": {s["shot_id"]: [s["start_frame"], s["end_frame"]] for s in tl.get("shots", [])},
            "captions": [" ".join(c["words"]) for c in tl.get("captions", [])], "total_frames": tl.get("total_frames"),
            "frame_keys": fr.get("frames", []), "mix_sha256": sha_file(mix) if mix.is_file() else None,
            "outputs": outs, "duration_s": (prov.get("verify") or {}).get("duration_s"),
            "loudness": prov.get("loudness"), "stages_ms": {k: v["duration_ms"] for k, v in R["summary"]["stages"].items()},
            "warnings": len(R["summary"]["warnings"])}


def _diff_map(a: dict, b: dict) -> dict:
    ka, kb = set(a), set(b)
    return {"added": sorted(kb - ka), "removed": sorted(ka - kb), "changed": {k: [a[k], b[k]] for k in sorted(ka & kb) if a[k] != b[k]}}


def _common_fields(a: dict, b: dict):
    """Per-line voice facts compared only on fields both runs recorded (0.1 runs lack voice_id)."""
    a2, b2 = {}, {}
    for k in set(a) | set(b):
        x, y = a.get(k), b.get(k)
        if x is None or y is None:
            if x is not None:
                a2[k] = x
            if y is not None:
                b2[k] = y
            continue
        keys = [f for f in set(x) & set(y) if x[f] is not None and y[f] is not None]
        a2[k] = {f: x[f] for f in sorted(keys)}
        b2[k] = {f: y[f] for f in sorted(keys)}
    return a2, b2


def compare_runs(a: Path, b: Path) -> dict:
    A, B = run_facts(a), run_facts(b)
    fa, fb = A["frame_keys"], B["frame_keys"]
    shots_frames = {}
    for sid, (s0, s1) in B["shots"].items():
        if sid in A["shots"]:
            a0, a1 = A["shots"][sid]
            shots_frames[sid] = "identical" if fa[a0:a1] == fb[s0:s1] and fa else "changed"
    diff = {
        "engine": _diff_map(A["engine"], B["engine"]), "inputs": _diff_map(A["inputs"], B["inputs"]),
        "language": [A["language"], B["language"]] if A["language"] != B["language"] else None,
        "assets": _diff_map(A["assets"], B["assets"]), "voices": _diff_map(*_common_fields(A["voices"], B["voices"])),
        "aligner": _diff_map(A["aligner"], B["aligner"]), "renderer": A["renderer"] != B["renderer"],
        "plan_identical": A["plan_sha256"] == B["plan_sha256"], "timeline_identical": A["timeline_sha256"] == B["timeline_sha256"],
        "shot_timing": _diff_map(A["shots"], B["shots"]), "captions_identical": A["captions"] == B["captions"],
        "frames": {"a": len(fa), "b": len(fb), "identical_sequence": fa == fb, "per_shot": shots_frames},
        "mix_identical": A["mix_sha256"] == B["mix_sha256"] if A["mix_sha256"] else None,
        "outputs": _diff_map(A["outputs"], B["outputs"]),
        "duration_s": [A["duration_s"], B["duration_s"]], "stage_time_ms": {k: [A["stages_ms"].get(k), B["stages_ms"].get(k)] for k in sorted(set(A["stages_ms"]) | set(B["stages_ms"]))},
        "warnings": [A["warnings"], B["warnings"]],
    }
    same_media = diff["timeline_identical"] and diff["frames"]["identical_sequence"] and diff["mix_identical"]
    return {"a": {"run": str(a), "run_id": A["run_id"], "format": A["format"], "engine": A["engine"]},
            "b": {"run": str(b), "run_id": B["run_id"], "format": B["format"], "engine": B["engine"]},
            "verdict": ("same audio, timeline and frames" if same_media else "media differs (see diff)"), "diff": diff}


# ------------------------------------------------------------------------- annotations
def annotations_dir(run: Path) -> Path:
    return Path(run).parent / "annotations"


def annotations_for(run: Path, project=None) -> list[dict]:
    p = annotations_dir(run) / f"{Path(run).name}.jsonl"
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.is_file() else []


def annotate(target: Path, kind: str, message: str, actor: str, rationale: str | None = None, data=None) -> dict:
    import secrets
    a = redact({"annotation_id": "A" + secrets.token_hex(5), "utc": utc_now(), "source": "agent", "actor": actor or "agent",
                "kind": kind, "message": message, "rationale": rationale, "data": data})
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "a", encoding="utf-8") as f:
        f.write(json.dumps(a, ensure_ascii=False, sort_keys=True) + "\n")
    return {**a, "file": str(target)}


# ------------------------------------------------------------------------- replay / rerender
def _parent_inputs(run: Path) -> tuple[Path, dict]:
    inp = Path(run) / "inputs" / "inputs.json"
    if not inp.is_file():
        raise StoryPipeError("NO_INPUT_SNAPSHOT", f"{run} has no inputs snapshot (runs made by storypipe < 0.2 cannot be replayed exactly)")
    return Path(run) / "inputs", load_json(inp)


def _output_hashes(run: Path, cache: Path) -> dict:
    utt = (_j(Path(run) / "utterances.json") or {}).get("utterances", {})
    al = (_j(Path(run) / "alignment.json") or {}).get("lines", {})
    tl = _j(Path(run) / "timeline.json") or {}
    fr = (_j(Path(run) / "frames.json") or {}).get("frames", [])
    mp4 = sorted((Path(run) / "deliver").glob("*.mp4"))
    return {"utterances": {k: u["wav_sha256"] for k, u in utt.items()},
            "alignment": {k: sha_json({"w": a["words"], "m": a["mouth_cues"]}) for k, a in al.items()},
            "timeline_sha256": tl.get("timeline_sha256"), "frame_keys_sha256": sha_json(fr),
            "frame_pixels_sha256": sha_json([sha_file(cache / f) for f in sorted(set(fr))]) if fr else None,
            "mix_sha256": sha_file(Path(run) / "audio" / "mix.wav") if (Path(run) / "audio" / "mix.wav").is_file() else None,
            "mp4_sha256": sha_file(mp4[0]) if mp4 else None}


def replay(run: Path, project_root, argv=None, keep_cache=False) -> dict:
    from .produce import Production
    from .project import Project
    run = Path(run).resolve()
    snap, inp = _parent_inputs(run)
    parent = load_run(run)
    proj = Project.load(project_root)
    import secrets
    cache = proj.path("cache") / "_replay" / secrets.token_hex(4)
    holder = {}

    def verify(p):
        with p.tr.step("replay_verify", "output_hashes", "storypipe.runs.replay") as r:
            want = _output_hashes(run, proj.path("cache"))
            got = _output_hashes(p.run_dir, p.cache)
            checks = {k: want[k] == got[k] for k in want}
            r["result"] = {"checks": checks, "all_equal": all(checks.values()), "parent_run_id": parent["run_id"]}
            r["params"] = {"isolated_cold_cache": str(cache)}
            if not all(checks.values()):
                r["warnings"] = [f"output hash differs: {k}" for k, ok in checks.items() if not ok]
            holder.update(checks=checks, want=want, got=got)
    P = Production(proj.root, snap / "files" / inp["episode"], preview=parent["start"].get("preview", False),
                   argv=argv, lang=inp.get("language"), snapshot=snap, cache_override=cache,
                   lineage={"kind": "replay", "of_run": str(run), "of_run_id": parent["run_id"], "isolated_cache": True})
    P.extra_stages = [("replay_verify", verify)]
    res = P.run()
    if not keep_cache and cache.is_dir():
        shutil.rmtree(cache)
    return {**res, "replay_of": parent["run_id"], "hash_checks": holder.get("checks"),
            "identical": bool(holder.get("checks")) and all(holder["checks"].values()), "cache_removed": not keep_cache}


def _speech_inputs_match(parent_run: Path, proj, ep_path: Path, lang: str | None) -> tuple[bool, str]:
    """True only when current episode dialogue lines and speaking voices match the parent run's seeded utterances."""
    from .episode import load_episode
    from .library import Library
    from .registry import Registry, resolve_role_voice
    from .voice import norm_text

    raw = _j(parent_run / "utterances.json")
    if isinstance(raw, dict):
        utts = raw.get("utterances")
    else:
        utts = raw
    if isinstance(utts, dict):
        utts_by_id = utts
    elif isinstance(utts, list):
        utts_by_id = {(u.get("line_id") or u.get("id")): u for u in utts}
    else:
        return False, "parent utterances.json missing"
    try:
        if proj is not None:
            ep, _ = load_episode(ep_path, proj, Library(proj.path("library"), proj), lang=lang)
        else:
            ep = _j(ep_path)
    except Exception as exc:
        return False, f"episode load failed: {exc}"
    if not isinstance(ep, dict):
        return False, "episode json missing"
    ep_lines = [ln for b in ep.get("blocks", []) for ln in b.get("lines", [])]
    if len(ep_lines) != len(utts_by_id):
        return False, f"line count changed ({len(utts_by_id)} -> {len(ep_lines)})"

    def _delivery_sig(val):
        if isinstance(val, dict) and val:
            return (val.get("style", "normal"), float(val.get("intensity", 0.7)))
        return None

    for ln in ep_lines:
        lid = ln.get("id") or ln.get("line_id")
        ut = utts_by_id.get(lid)
        if ut is None:
            return False, f"line id changed ({lid} missing in parent utterances)"
        ut_speaker = ut.get("role") if "role" in ut else ut.get("speaker")
        if ln.get("speaker") != ut_speaker:
            return False, f"speaker changed on {lid}"
        if (ln.get("text") or "") != (ut.get("text") or ""):
            return False, f"text changed on {lid}"
        if "spoken_text" in ut:
            cur_spoken = norm_text(ln.get("tts_text") or ln.get("text") or "")
            if cur_spoken != (ut.get("spoken_text") or ""):
                return False, f"spoken_text changed on {lid}"
        if "performance" in ut:
            if ln.get("performance", "neutral") != ut.get("performance", "neutral"):
                return False, f"performance changed on {lid}"
        if "take" in ut:
            if int(ln.get("take") or 0) != int(ut.get("take") or 0):
                return False, f"take changed on {lid}"
        if "delivery" in ut or ln.get("delivery"):
            if _delivery_sig(ln.get("delivery")) != _delivery_sig(ut.get("delivery")):
                return False, f"delivery changed on {lid}"
    if proj is not None and isinstance(raw, dict) and isinstance(raw.get("voices"), dict):
        reg = Registry(proj)
        speaking_roles = {ln.get("speaker") for ln in ep_lines if ln.get("speaker")}
        parent_voices = raw["voices"]
        for role in speaking_roles:
            rv = resolve_role_voice(ep, role, reg)
            pv = parent_voices.get(role) or {}
            if rv.get("errors") or rv.get("voice_id") != pv.get("voice_id"):
                return False, f"voice changed for {role}"
    return True, "speech inputs match"


def rerender(run: Path, project_root, shots=(), stages=(), argv=None, current_inputs=False) -> dict:
    from .library import Library
    from .produce import Production, run_fingerprint
    from .project import Project
    run = Path(run).resolve()
    snap, inp = _parent_inputs(run)
    parent = load_run(run)
    proj = Project.load(project_root)
    tl = _j(run / "timeline.json") or {}
    known = {s["shot_id"] for s in tl.get("shots", [])}
    bad = [s for s in shots if s not in known]
    if bad:
        raise StoryPipeError("UNKNOWN_SHOT", f"shots not in parent run: {bad} (have {sorted(known)})")
    holder = {}

    def lineage_diff(p):
        with p.tr.step("lineage", "diff_vs_parent", "storypipe.runs.compare_runs") as r:
            c = compare_runs(run, p.run_dir)
            r["result"] = {"frames_per_shot": c["diff"]["frames"]["per_shot"], "timeline_identical": c["diff"]["timeline_identical"],
                           "mix_identical": c["diff"]["mix_identical"]}
            holder["compare"] = c
    ep = (snap / "files" / inp["episode"]) if not current_inputs else (proj.root / inp["episode"])
    stage_set = set(stages or ())
    # Model-free path: when only post-compile stages are forced and parent has voice/align/timeline,
    # seed those artifacts instead of re-running ML. Explicit --stage voice|align still forces ML.
    ml_stages = {"voice", "align"}
    post = {"render", "mix", "encode", "storyboard"}
    seed_parent = None
    skip = ()
    timeline_reuse = "n/a"
    if stage_set and not (stage_set & ml_stages) and (stage_set & post or shots):
        need = ["utterances.json", "alignment.json", "timeline.json"]
        if all((run / f).is_file() for f in need):
            seed_parent = run
            skip = ("voice", "align", "compile")
            # --current-inputs must not adopt a stale parent timeline when plan/library/registry drifted.
            if current_inputs:
                parent_hashes = parent["start"].get("inputs") or {}
                lib = Library(proj.path("library"), proj)
                _, cur_hashes = run_fingerprint(proj, Path(ep).resolve(), lib, inp.get("language"))
                compat_keys = ("episode", "library_manifest", "library_index", "substitutions", "registry", "project")
                mismatched = [k for k in compat_keys if parent_hashes.get(k) != cur_hashes.get(k)]
                if mismatched:
                    speech_dirty = bool(set(mismatched) & {"registry", "substitutions"})
                    speech_reason = f"inputs changed: {mismatched}"
                    if not speech_dirty and "episode" in mismatched:
                        ok_speech, sreason = _speech_inputs_match(run, proj, Path(ep).resolve(), inp.get("language"))
                        if not ok_speech:
                            speech_dirty = True
                            speech_reason = sreason
                    if speech_dirty:
                        seed_parent = None
                        skip = ()
                        timeline_reuse = f"rerun_speech ({speech_reason})"
                    else:
                        skip = ("voice", "align")  # recompile timeline from current plan + seeded voice/align
                        timeline_reuse = f"recompile (inputs changed: {mismatched})"
                else:
                    timeline_reuse = "reuse_parent (inputs compatible)"
            else:
                timeline_reuse = "reuse_parent (snapshot inputs)"
    lineage = {"kind": "rerender", "parent_run": str(run), "parent_run_id": parent["run_id"], "shots": list(shots),
               "stages": list(stages), "inputs": "current project files" if current_inputs else "parent snapshot",
               "seeded_stages": list(skip) if skip else [], "timeline_reuse": timeline_reuse}
    P = Production(proj.root, ep, preview=parent["start"].get("preview", False), argv=argv, lang=inp.get("language"),
                   snapshot=None if current_inputs else snap, force_shots=shots, force_stages=stages,
                   seed_parent=seed_parent, skip_stages=skip, lineage=lineage)
    P.extra_stages = [("lineage", lineage_diff)]
    res = P.run()
    steps = [e for e in P.tr.events if e.get("kind") == "step"]
    reasons = {}
    for e in steps:
        reasons.setdefault(e["stage"], {}).setdefault(e["reason"], []).append(e["step"])
    return {**res, "parent_run_id": parent["run_id"], "step_reasons": reasons,
            "seeded_stages": list(skip), "skipped_checks": getattr(P, "skipped_checks", []),
            "timeline_reuse": timeline_reuse,
            "frames_per_shot_vs_parent": (holder.get("compare") or {}).get("diff", {}).get("frames", {}).get("per_shot")}
