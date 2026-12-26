"""Run inspection, root-cause diagnosis, run comparison, and agent annotations."""
from __future__ import annotations

import json
from pathlib import Path

from ..redact import redact
from ..util import sha_file, utc_now
from .report import _j, load_run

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
    from ..align import norm, tokens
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
