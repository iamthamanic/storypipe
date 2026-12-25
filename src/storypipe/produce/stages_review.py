"""Automated QA review and provenance manifest stages."""
from __future__ import annotations

import shutil
from pathlib import Path

from ..align import WHISPER_COMPUTE_TYPE, WHISPER_DECODING, WHISPER_THREADS
from ..audio import read_mono, write_pcm16
from ..buildinfo import engine_identity
from ..render import renderer_identity
from ..review import geometric_checks, key_frames, storyboard, transcript_check
from ..util import load_json, sha_json, file_record, save_json, utc_now


def _prod_pkg():
    from storypipe import produce as _p
    return _p


def s_review(prod):
    tl, plan, meta = prod.state["tl"], prod.state["plan"], prod.state["frame_meta"]
    kf = key_frames(tl)
    with prod.tr.step("review", "key_frames", key_frames) as r:
        out = []
        for k in kf:
            p = prod.out(f"review/frames/{k['shot_id']}_{k['role']}_f{k['frame']:04d}.png")
            shutil.copyfile(prod.state["frames"][k["frame"]], p)
            m = meta.get(k["frame"], {})
            out.append({**k, "path": str(p), "time_s": round(k["frame"] / tl["fps"], 3), "caption": m.get("caption"),
                        "camera": m.get("camera"), "head_boxes": m.get("heads"), "caption_bbox": m.get("caption_bbox")})
        r["outputs"] = [Path(o["path"]) for o in out]
    with prod.tr.step("review", "contact_sheet", storyboard) as r:
        cs = storyboard([(Path(o["path"]), f"{o['shot_id']} {o['role']} f{o['frame']} t={o['time_s']}s\n{o['caption'] or '(no caption)'}")
                         for o in out], prod.out("review/contact_sheet.png"), cols=6, width=220,
                        title=f"{prod.ep_id} key frames (first/mid/last per shot) - draft art")
        r["outputs"] = [cs]
    with prod.tr.step("review", "geometric_checks", geometric_checks) as r:
        checks = geometric_checks(tl, plan, meta, prod.safe(), prod.project.data["director"]["cameras"],
                                  frame_w=prod.W, frame_h=prod.H)
        r["result"] = {c["id"]: c["status"] for c in checks}
        r["warnings"] = [f"{c['id']}: {c['status']}" for c in checks if c["status"] != "pass"]
    with prod.tr.step("review", "construction_hand_prop", "storypipe.construction") as r:
        from ..construction import evaluate_held_event, validate_construction
        c_items = []
        for sh in plan.get("shots", []):
            for act in sh.get("actors", []):
                rig = prod.library.rig(act["rig"])
                c_items.append({"shot_id": sh["shot_id"], "actor": act["instance_id"], "rig": act["rig"],
                                **validate_construction(rig)})
            for p in sh.get("props", []):
                hb = p.get("held_by") or {}
                if not hb:
                    continue
                holder = next((a for a in sh["actors"] if a["instance_id"] == hb.get("actor")), None)
                if not holder:
                    continue
                prop_ent = prod.library.get(p["asset_id"])
                c_items.append({"shot_id": sh["shot_id"], "prop": p.get("prop_id") or p["requested"],
                                "anchor": hb.get("anchor"),
                                **evaluate_held_event(prod.library.rig(holder["rig"]), prop_ent,
                                                      anchor=hb.get("anchor") or "right_hand")})
        save_json(prod.out("review/construction.json"), {"schema_version": "1.0", "items": c_items})
        r["result"] = {"items": len(c_items),
                       "statuses": {s: sum(1 for i in c_items if i.get("status") == s)
                                    for s in ("pass", "fail", "not_evaluated")}}
        r["outputs"] = [prod.out("review/construction.json")]
        if prod.skipped_checks:
            r["warnings"] = [f"skipped:{s['stage']}:{s['reason']}" for s in prod.skipped_checks]
    with prod.tr.step("review", "action_coverage_visible", "counterfactual render per event (with vs without)") as r:
        from ..coverage import apply_visibility, planned_coverage
        ac = prod.state.get("action_coverage") or planned_coverage(prod.state["episode"], plan)
        if prod.review_profile == "draft":  # (0.8) draft: no counterfactual renders; every visibility stage not_evaluated
            vis = {}
            r["reason"] = "not_evaluated"
            prod.skipped_checks.append({"stage": "review", "reason": "draft_profile", "skipped": ["visibility_counterfactual"]})
        else:
            vis = prod._event_visibility()
        ac = apply_visibility(ac, vis, prod.state["episode"].get("visual_review"))
        ac["event_visibility"] = [{"shot_id": k[0], "index": k[1], **v} for k, v in sorted(vis.items())]
        ac["on_target_check"] = {"method": "figure_alpha", **(prod.state.get("coverage_mask_cost") or {})}
        p_ = prod.out("review/action_coverage.json")
        save_json(p_, ac)
        r["outputs"] = [p_]
        r["result"] = {"counts": ac["counts"], "status": ac["status"], "events_checked": len(vis),
                       "events_not_visible": sum(not v["visible"] for v in vis.values())}
        r["warnings"] = ac["blocking"]
        prod.state["action_coverage"] = ac
    draft = prod.review_profile == "draft"
    checks.append({"id": "action_coverage", "status": "not_evaluated" if draft else ac["status"], "blocking": ac["blocking"][:20],
                   "counts": ac["counts"], "uncovered_direction_blocks": [u["block"] for u in ac["uncovered_direction_text"]],
                   **({"reason": "draft profile: visibility not checked"} if draft else {})})
    checks.append({"id": "events_have_visible_effect", "status": "not_evaluated" if draft else ("pass" if all(v["visible"] for v in vis.values()) else "fail"),
                   "not_visible": [f"{k[0]}#{k[1]}" for k, v in vis.items() if not v["visible"]][:20], "checked": len(vis)})
    if draft:
        checks.append({"id": "review_profile", "status": "not_evaluated", "profile": "draft",
                       "note": "draft run: slow QA skipped, never a final candidate; produce again without --draft"})
    wmodel = prod.project.data["tools"].get("whisper_model", "small")
    lang = prod.state["episode"].get("language") or "en"
    speech_skipped = any("speech_model" in (s.get("skipped") or []) for s in prod.skipped_checks) or prod.review_profile == "draft"
    with prod.tr.step("review", "transcript_whisper", _prod_pkg().transcribe, params={"model": wmodel, "prompt": None, "language": lang, "decoding": dict(WHISPER_DECODING), "cpu_threads": WHISPER_THREADS, "compute_type": WHISPER_COMPUTE_TYPE,
                      "mode": "not_evaluated (model-free seed)" if speech_skipped else "per-line windows of the final mix (primary) + whole mix (info)"}) as r:
        if speech_skipped:
            # Model-free render regression: do not load Whisper; mark speech checks explicitly.
            tc = {"status": "not_evaluated", "wer": None, "heard": None, "diffs": [],
                  "reason": "speech_check_skipped_draft_profile" if prod.review_profile == "draft" else "speech_check_skipped_model_free_seed",
                  "note": "Whisper not run (draft profile)" if prod.review_profile == "draft" else "Whisper not run; parent voice/align artifacts were seeded"}
            r["reason"] = "not_evaluated"
            r["status"] = "cached"
            r["result"] = {"status": "not_evaluated", "wer": None, "reason": tc["reason"]}
            prod.skipped_checks.append({"stage": "review", "reason": "draft_profile" if prod.review_profile == "draft" else "model_free_seed",
                                        "skipped": ["whisper_transcript", "speech_model"]})
        else:
            import tempfile
            words = _prod_pkg().transcribe(prod.state["mix"], wmodel, prompt=None, language=lang)
            heard_whole = " ".join(w["word"] for w in words)
            script = " ".join(l["text"] for l in tl["lines"])
            mixa, msr = read_mono(prod.state["mix"])
            pad = int(0.15 * msr)
            parts = []
            with tempfile.TemporaryDirectory() as td:
                for ln in tl["lines"]:
                    seg = mixa[max(0, ln["start_sample"] - pad): ln["end_sample"] + pad]
                    wp = Path(td) / f"{ln['line_id']}.wav"
                    write_pcm16(wp, seg, msr)
                    parts.append(" ".join(w["word"] for w in _prod_pkg().transcribe(wp, wmodel, prompt=None, language=lang)))
            heard = " ".join(parts)
            tc = transcript_check(script, heard)
            tc["heard"] = heard
            tc["heard_per_line"] = {ln["line_id"]: p_ for ln, p_ in zip(tl["lines"], parts)}
            whole = transcript_check(script, heard_whole)
            tc["whole_mix"] = {"heard": heard_whole, "wer": whole["wer"], "status": whole["status"],
                               "note": "single long-form pass; Whisper can stop early on long non-English audio, so it is informational"}
            r["result"] = {"wer": tc["wer"], "status": tc["status"], "whole_mix_wer": whole["wer"]}
            if tc["status"] != "pass":
                r["warnings"] = [f"transcript WER {tc['wer']}: {tc['diffs'][:6]}"]
    for c in checks:
        prod.tr.qa(c["id"], c["status"], how="automated geometric")
    if speech_skipped:
        prod.tr.qa("transcript_matches_script", "not_evaluated", how="skipped (model-free seed; Whisper not run)")
    else:
        prod.tr.qa("transcript_matches_script", tc["status"], wer=tc["wer"], how="faster-whisper on final mix")
    checklist = [{"id": c["id"], "status": c["status"], "how": "automated"} for c in checks]
    checklist.append({"id": "transcript_matches_script", "status": tc["status"],
                      "how": "not_evaluated (model-free seed)" if speech_skipped else "automated (faster-whisper on final mix)"})
    checklist += [{"id": i, "status": "needs_visual_review", "how": "inspect frames/contact sheet"} for i in
                  prod.project.data.get("review_checklist", [])]
    timings = [{"shot_id": s["shot_id"], "line_id": s["line_id"], "start_frame": s["start_frame"], "end_frame": s["end_frame"],
                "start_s": round(s["start_frame"] / tl["fps"], 3), "end_s": round(s["end_frame"] / tl["fps"], 3)} for s in tl["shots"]]
    rev = {"schema_version": "1.0", "run": str(prod.run_dir), "episode_id": prod.ep_id, "language": prod.lang, "status_label": "preview_candidate_unapproved",
           "video": str(prod.state["mp4"]), "storyboard": str(prod.state["storyboard"]), "contact_sheet": str(cs),
           "thumbnail": str(prod.state["thumb"]), "srt": str(prod.state["srt"]), "frames": out, "timings": timings,
           "captions": [{"text": " ".join(c["words"]), "start_s": round(c["start_frame"] / tl["fps"], 3),
                         "end_s": round(c["end_frame"] / tl["fps"], 3)} for c in tl["captions"]],
           "checks": checks, "transcript": tc, "checklist": checklist, "verify": prod.state["verify"],
           "note": "Automated checks are geometric/structural only. Visual canon review must be done by a human or vision agent."}
    save_json(prod.out("review.json"), rev)
    prod.state["review"] = rev


def s_provenance(prod):
    eng = engine_identity()
    lib = prod.library
    assets = []
    for aid in sorted(prod.state.get("used_assets", set())):
        e = lib.get(aid)
        assets.append({"id": aid, "version": e["version"], "sha256": e["sha256"], "status": e["status"],
                       "source": e.get("source"), "approval": e.get("approval")})
        prod.tr.asset_use(aid, e)
    utts = {k: u for k, u in prod.state["utts"].items() if not str(k).startswith("block:")}
    cost = {"amount": round(sum(float((u.get("cost") or {}).get("amount") or 0) for u in utts.values()), 6), "currency": "USD",
            "items": len(utts), "basis": "sum of per-line provider costs (local providers: 0)"}
    man = {"schema_version": "1.1", "created_utc": utc_now(), "episode_id": prod.ep_id, "run": prod.run_dir.name,
           "run_id": prod.run_id, "production_id": prod.production_id, "language": prod.lang, "base_language": prod.base_lang,
           "lineage": prod.lineage, "fingerprint": prod.fp,
           "characters": prod.state.get("characters", {}),
           "voice_registry": {r_: {"voice_id": v["voice_id"], "version": v["version"], "provider": v["provider"],
                                   "provider_voice": v.get("provider_voice"), "language": v["language"], "approval": v["approval"]["status"],
                                   "sha256": sha_json(v)} for r_, v in prod.state.get("voices", {}).items()},
           "cost": cost, "environment": "environment.json",
           "label": "PREVIEW / CANDIDATE - draft art, candidate voices, not approved for publishing",
           "engine": eng, "command": prod.argv, "inputs": prod.input_hashes,
           "episode_file": file_record(prod.ep_path, prod.project.root),
           "plan_sha256": prod.state["plan"]["plan_sha256"], "timeline_sha256": prod.state["tl"]["timeline_sha256"],
           "coverage": prod.state["plan"]["coverage"], "assets_used": assets,
           "voices": [{k: u.get(k) for k in ("line_id", "role", "voice_id", "voice_version", "provider", "voice", "lang", "speed", "model",
                                             "model_version", "package", "license", "approval", "cache_key", "wav_sha256", "cost")}
                      for u in utts.values()],
           **({"source_media": {"id": prod.state["source_entry"]["id"], "sha256": prod.state["source_entry"]["sha256"],
                                "probe": prod.state["source_entry"].get("probe")}} if prod.splitscreen and prod.state.get("source_entry") else {}),
           "aligner": load_json(prod.run_dir / "alignment.json")["aligner"], "renderer": renderer_identity(prod.project),
           "loudness": prod.state["loudness"], "verify": {k: prod.state["verify"][k] for k in ("status", "checks", "duration_s")},
           "outputs": [file_record(p, prod.project.root) for p in (prod.state["mp4"], prod.state["srt"], prod.state["thumb"],
                       prod.state["storyboard"], Path(prod.state["review"]["contact_sheet"]), prod.run_dir / "timeline.json",
                       prod.run_dir / "plan.json")],
           "publishing": "not published; no paid APIs used" if prod.local_only else "not published"}
    with prod.tr.step("provenance", "manifest", "storypipe.produce.provenance") as r:
        from ..redact import redact
        p = prod.out("provenance.json")
        save_json(p, redact(man))
        r["outputs"] = [p]
    return man
