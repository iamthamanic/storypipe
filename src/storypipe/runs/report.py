"""Run loading, markdown production report, run finalization, and Production ZIP bundling."""
from __future__ import annotations

import json
import os
import stat
import zipfile
from pathlib import Path

from ..errors import StoryPipeError
from ..redact import redact
from ..trace import read_trace, summarize
from ..util import load_json, save_json, sha_file, utc_now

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
    from ..contract import SCHEMAS, schema_path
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
