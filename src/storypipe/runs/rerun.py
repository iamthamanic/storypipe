"""Immutable run replay and model-free rerender drivers."""
from __future__ import annotations

import shutil
from pathlib import Path

from ..errors import StoryPipeError
from ..util import load_json, sha_file, sha_json
from .inspect import compare_runs
from .report import _j, load_run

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
    from ..produce import Production
    from ..project import Project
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
    from ..episode import load_episode
    from ..library import Library
    from ..registry import Registry, resolve_role_voice
    from ..voice import norm_text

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
    from ..library import Library
    from ..produce import Production, run_fingerprint
    from ..project import Project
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
