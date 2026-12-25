"""Validation, planning, voice synthesis, alignment, and timeline compilation stages."""
from __future__ import annotations

from pathlib import Path

from ..director import make_plan, required_asset_ids
from ..episode import load_episode
from ..errors import StoryPipeError
from ..library import Library
from ..registry import resolve_role_voice
from ..timeline import compile_timeline
from ..util import file_record, save_json, sha_json
from ..voice import VoiceEngine


def _prod_pkg():
    from storypipe import produce as _p
    return _p


def s_validate(prod):
    from ..splitscreen.formatcheck import validate_format
    validate_format(prod.project.fmt)
    with prod.tr.step("validate", "library", Library.validate, inputs={"manifest": prod.input_hashes["library_manifest"]}) as r:
        v = prod.library.validate(prod.project.data["canon"])
        r["result"] = {k: v[k] for k in ("status", "asset_count")}
        r["warnings"] = v.get("warnings", [])[:20]
        if v["status"] != "pass":
            raise StoryPipeError("LIBRARY_INVALID", "library validation failed", stage="validate", details=v["errors"][:50])
    with prod.tr.step("validate", "episode", load_episode, inputs={"episode": file_record(prod.ep_path, prod.project.root)}) as r:
        ep, warns = load_episode(prod.ep_path, prod.project, prod.library, lang=prod.lang)
        r["warnings"] = warns
        r["params"] = {"language": prod.lang, "base_language": prod.base_lang}
        r["result"] = {"episode_id": ep["episode_id"], "language": ep.get("language") or "en", "localized": bool(ep.get("localized_from")),
                       "blocks": len(ep["blocks"]), "lines": sum(len(b["lines"]) for b in ep["blocks"])}
    prod.state["episode"] = ep
    from ..modes import resolve_mode
    prod.mode_info = resolve_mode(prod.project, episode=ep, cli_mode=prod.cli_mode, strict_requirements=True)
    prod.mode = prod.mode_info["mode"]
    prod.splitscreen = prod.mode == "splitscreen"
    if prod.splitscreen:
        from ..splitscreen.pipeline import validate_feature
        prod.state["splitscreen"] = validate_feature(prod.project, ep, prod.library)


def s_plan(prod):
    ep = prod.state["episode"]
    with prod.tr.step("plan", "director", make_plan, inputs={"episode": prod.input_hashes["episode"],
                      "substitutions": prod.input_hashes["substitutions"]}) as r:
        plan = make_plan(ep, prod.project, prod.library)
        if prod.splitscreen:
            from ..splitscreen.pipeline import plan_passthrough
            plan = plan_passthrough(plan, ep, prod.project)
        p = prod.out("plan.json")
        save_json(p, plan)
        r["outputs"] = [p]
        cov = plan["coverage"]
        r["result"] = {"shots": len(plan["shots"]), "status": plan["status"], "missing": len(cov["missing"]),
                       "substitutions_used": len(cov["substitutions_used"])}
        r["warnings"] = cov["warnings"] + [f"substitution {s['type']}:{s['requested']} -> {s.get('use')} ({s.get('reason', '')})"
                                           for s in cov["substitutions_used"]]
        if cov["missing"]:
            r["status"] = "failed"
            raise StoryPipeError("MISSING_COVERAGE", f"{len(cov['missing'])} missing item(s); add assets or explicit substitutions",
                                 stage="plan", details=cov["missing"])
        if any(s["type"] == "substitution" for s in cov["substitutions_used"]):
            r["reason"] = "fallback"
        for s_ in cov["substitutions_used"]:
            prod.tr.emit(kind="fallback", what=f"{s_['type']}:{s_['requested']}", used=s_.get("use"), reason=s_.get("reason"),
                         explicit=True, source_of_rule="series substitutions file")
    with prod.tr.step("plan", "action_coverage_planned", "storypipe.coverage.planned_coverage") as r:
        from ..coverage import planned_coverage
        ac = planned_coverage(ep, plan)
        p_ = prod.out("action_coverage_planned.json")
        save_json(p_, ac)
        r["outputs"] = [p_]
        r["result"] = {"counts": ac["counts"], "status": ac["status"], "uncovered_direction_blocks": len(ac["uncovered_direction_text"])}
        r["warnings"] = ac["blocking"] + [f"direction text without actions: block {u['block']}" for u in ac["uncovered_direction_text"]]
        prod.state["action_coverage"] = ac
        n_ev = sum(len(s.get("events", [])) for s in plan["shots"])
        prod.tr.emit(kind="action_coverage", stage="plan", status=ac["status"], counts=ac["counts"], events=n_ev,
                     uncovered_direction_blocks=[u["block"] for u in ac["uncovered_direction_text"]])
    with prod.tr.step("plan", "preflight", "storypipe.preflight.preflight") as r:
        from ..preflight import preflight
        pf = preflight(ep, prod.project, prod.library, prod.local_only, prod.allow_remote, mode=prod.cli_mode)
        p = prod.out("preflight.json")
        save_json(p, pf)
        r["outputs"] = [p]
        r["result"] = {"counts": pf["counts"], "render_ready": pf["render_ready"], "final_ready": pf["final_ready"]}
        for row in pf["items"]:
            if row["kind"] == "voice":
                prod.tr.qa(f"preflight.{row['requirement']}", row["status"], reason=row.get("reason"), voice_id=row.get("voice_id"))
        if not pf["render_ready"]:
            r["status"] = "failed"
            raise StoryPipeError("PREFLIGHT_BLOCKED", f"preflight blocked: {len(pf['blocking'])} item(s)", stage="plan",
                                 details=pf["blocking"] + pf.get("blocked_voices", []))
        if not pf["final_ready"]:
            r["warnings"] = ["not final-ready: draft/substituted assets in use (preview/candidate output only)"]
    with prod.tr.step("plan", "resolve_assets", required_asset_ids) as r:
        ids = required_asset_ids(plan, prod.library)
        for aid in ids:
            prod.library.resolve(aid)
        r["result"] = {"assets": len(ids)}
    prod.state["plan"] = plan
    prod.state["asset_ids"] = ids


def s_voice(prod):
    if prod.splitscreen:
        from ..splitscreen.pipeline import voice_blocks
        with prod.tr.step("voice", "source_edit", voice_blocks) as r:
            voice_blocks(prod)
            r["result"] = {"blocks": len(prod.state["placed_blocks"]), "lines": len([k for k in prod.state["utts"] if not str(k).startswith("block:")]),
                           "source_sha256": prod.state["source_entry"]["sha256"]}
        return
    ve = VoiceEngine(prod.project, prod.local_only, prod.allow_remote, prod.tr, prod.registry, force="voice" in prod.force_stages,
                     cache_root=prod.cache)
    ep = prod.state["episode"]
    lang = ep.get("language") or "en"
    voices, chars = {}, {}
    for role in ep["cast"]:
        rv = resolve_role_voice(ep, role, prod.registry)
        if not any(l["speaker"] == role for b in ep["blocks"] for l in b["lines"]):
            continue
        if rv["errors"]:
            raise StoryPipeError("VOICE_UNRESOLVED", "; ".join(rv["errors"]), stage="voice")
        v = prod.registry.voice(rv["voice_id"])
        voices[role] = v
        prod.tr.emit(kind="voice_use", role=role, language=lang, voice_id=v["voice_id"], voice_version=v["version"],
                     provider=v["provider"], provider_voice=v.get("provider_voice"), approval=v["approval"]["status"],
                     source=rv["source"], voice_sha256=sha_json(v))
        if rv.get("character"):
            ch = prod.registry.character(rv["character"]["id"])
            chars[role] = {"character_id": ch["character_id"], "version": ch["version"], "approval": ch["approval"]["status"],
                           "rig": ch["rig"], "species": ch["species"], "sha256": sha_json(ch)}
            prod.tr.emit(kind="character_use", role=role, **chars[role])
    utts = {}
    lines = {l["id"]: l for b in ep["blocks"] for l in b["lines"]}
    for sh in prod.state["plan"]["shots"]:
        line = lines[sh["line_id"]]
        v = voices[line["speaker"]]
        with prod.tr.step("voice", line["id"], VoiceEngine.line, inputs={"text": line["text"], "role": line["speaker"],
                          "performance": line.get("performance"), "voice_id": v["voice_id"], "language": lang}) as r:
            for attempt in range(2):
                try:
                    rec, reason = ve.line(line, v, lang, prod.out("voice"))
                    break
                except StoryPipeError as e:
                    if not e.retryable or attempt:
                        raise
                    prod.tr.emit(kind="retry", stage="voice", step=line["id"], attempt=attempt + 1, error=e.as_dict())
            r["reason"] = reason
            r["status"] = "cached" if reason == "cache_hit" else "ok"
            r["outputs"] = [Path(rec["wav"])]
            r["params"] = {"provider": rec["provider"], "voice": rec["voice"], "speed": rec["speed"], "lang": rec["lang"],
                           "model_version": rec["model_version"], "seed": None, "voice_id": rec["voice_id"]}
            r["result"] = {k: rec[k] for k in ("provider", "voice_id", "voice", "lang", "speed", "duration_ms", "cache_key", "approval", "cost")}
        utts[line["id"]] = rec
    save_json(prod.out("utterances.json"), {"schema_version": "1.1", "language": lang,
                                             "voices": {r_: {"voice_id": v["voice_id"], "version": v["version"]} for r_, v in voices.items()},
                                             "utterances": utts})
    prod.state["utts"] = utts
    prod.state["voices"] = voices
    prod.state["characters"] = chars


def s_align(prod):
    cfg = {"whisper_model": prod.project.data["tools"].get("whisper_model", "small"), "rhubarb": prod.project.tool("rhubarb"),
           "rhubarb_version": prod.project.data["tools"].get("rhubarb_version"),
           "unmatched_words": prod.project.data["timing"].get("unmatched_words", "fail"),
           "whisper_prompt": prod.project.data["tools"].get("whisper_prompt", "none")}
    min_ratio = prod.project.data["timing"].get("min_measured_word_ratio", 0.6)
    al = {}
    acache = prod.run_dir / "_forced_align_cache" if "align" in prod.force_stages else prod.cache / "align"
    prod.tr.emit(kind="model_use", purpose="word timing + visemes", **_prod_pkg().aligner_identity(cfg))
    if prod.splitscreen:
        from ..splitscreen.pipeline import align_blocks
        align_blocks(prod, _prod_pkg().align_line, cfg, acache, min_ratio)
        return
    for lid, u in prod.state["utts"].items():
        with prod.tr.step("align", lid, _prod_pkg().align_line, inputs={"wav_sha256": u["wav_sha256"], "text": u["text"]},
                          params={"whisper_model": cfg["whisper_model"], "min_ratio": min_ratio}) as r:
            res, reason = _prod_pkg().align_line(u, cfg, acache, min_ratio)
            if "align" in prod.force_stages:
                reason = "forced"
            r["reason"] = reason
            r["status"] = "cached" if reason == "cache_hit" else "ok"
            rep = res["report"]
            r["result"] = {"measured": f"{rep['measured']}/{rep['script_words']}", "heard": rep["recognised"],
                           "mouth_cues": len(res["mouth_cues"])}
            if rep["interpolated"]:
                r["warnings"] = [f"interpolated word timing (not measured): {rep['interpolated']}"]
            for w in rep.get("numeral_split") or []:
                prod.tr.emit(kind="correction", stage="align", step=lid, what="numeral normalised", word=w,
                             detail="recognised numeral spelled out; its measured span split evenly across the words")
        al[lid] = res
    save_json(prod.out("alignment.json"), {"schema_version": "1.0", "aligner": _prod_pkg().aligner_identity(cfg), "lines": al})
    prod.state["aligns"] = al


def s_compile(prod):
    with prod.tr.step("compile", "timeline", compile_timeline, inputs={"plan_sha256": prod.state["plan"]["plan_sha256"]}) as r:
        if prod.splitscreen:
            from ..splitscreen.pipeline import compile_feature
            tl = compile_feature(prod)
        else:
            tl = compile_timeline(prod.state["plan"], prod.state["utts"], prod.state["aligns"], prod.project)
        p = prod.out("timeline.json")
        save_json(p, tl)
        r["outputs"] = [p]
        r["result"] = {"frames": tl["total_frames"], "seconds": round(tl["total_samples"] / tl["sample_rate"], 3),
                       "captions": len(tl["captions"]), "shots": len(tl["shots"])}
        r["result"]["shot_frames"] = {s_["shot_id"]: [s_["start_frame"], s_["end_frame"]] for s_ in tl["shots"]}
        for ev in tl.get("events", []):
            prod.tr.emit(kind="animation_event", shot_id=ev.get("shot_id"), channel=ev.get("channel"), value=ev.get("value"),
                         start_frame=ev.get("start_frame"), end_frame=ev.get("end_frame"))
        secs = tl["total_samples"] / tl["sample_rate"]
        lo, hi = prod.project.data["timing"].get("target_seconds", [0, 1e9])
        if not lo <= secs <= hi:
            r["warnings"] = [f"duration {secs:.2f}s outside target {lo}-{hi}s"]
    prod.state["tl"] = tl
