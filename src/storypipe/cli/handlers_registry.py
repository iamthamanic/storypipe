"""Registry, voice, character, procedural-hand, and hand-gates CLI handlers."""
from __future__ import annotations

import json
from pathlib import Path

from ..errors import StoryPipeError
from .common import _library, _production, _kv, _project, emit

def cmd_registry(args):
    from ..registry import Registry, migrate_voices_v1
    p = _project(args)
    reg = Registry(p)
    res = migrate_voices_v1(p, reg, _kv(args.map))
    return emit(args, {"status": "ok", **res, "next": "move voice_providers into storypipe.project.json, drop paths.voices, "
                                                      "and set cast.voice_profile to the new voice ids"})


def cmd_voice(args):
    from ..registry import Registry
    from ..voice import VoiceEngine, available_providers, provider_class, voice_checks
    from ..util import save_json, utc_now
    c = args.voice_cmd
    if c == "synth":
        return _production(args, until="voice", preview=args.preview)
    p = _project(args)
    reg = Registry(p)
    if c == "list":
        rows = [{k: v.get(k) for k in ("voice_id", "version", "provider", "provider_voice", "language", "accent")} | {"approval": v["approval"]["status"]}
                for v in reg.voices()]
        return emit(args, {"status": "ok", "voices": rows, "providers": available_providers(p)})
    if c == "show":
        v = reg.voice(args.voice_id)
        users = [ch["character_id"] for ch in reg.characters() if args.voice_id in (ch.get("voices") or {}).values()]
        probe = None
        try:
            cls, origin = provider_class(v["provider"], p)
            prov = cls(p.data.get("voice_providers", {}).get(v["provider"], {}), p)
            probe = {**{k: x for k, x in prov.probe().items() if k != "voices"}, "origin": origin, "remote": cls.remote, "paid": cls.paid}
        except StoryPipeError as e:
            probe = {"error": e.message}
        return emit(args, {"status": "ok", "voice": v, "used_by": users, "provider": probe,
                           "checks": voice_checks(v, args.lang or v["language"], p)})
    if c == "register":
        if args.file:
            from ..util import load_json
            doc = load_json(Path(args.file))
        else:
            doc = {"schema_version": "1.0", "kind": "storypipe.voice", "voice_id": args.id, "display_name": args.name or args.id,
                   "provider": args.provider, "provider_voice": args.provider_voice, "language": args.language, "accent": args.accent,
                   "acting_profile": {"description": args.description or "", "speed": args.speed,
                                      "performance_speed": json.loads(args.performance_speed) if args.performance_speed else {}},
                   "capabilities": {"performances": sorted(set(args.performances or []) | {"neutral"}), "speed_control": args.provider == "kokoro",
                                    "emotion_control": False},
                   "license": args.license or "unspecified", "approval": {"status": "candidate"},
                   "sample_texts": _kv(args.sample_text), "provider_config": json.loads(args.provider_config) if args.provider_config else {}}
        doc["approval"] = {"status": "candidate", "note": "registered; approval is a separate explicit step"}
        try:
            cls, _ = provider_class(doc["provider"], p)
            prov = cls(p.data.get("voice_providers", {}).get(doc["provider"], {}), p)
            if hasattr(prov, "model_version"):
                doc["model_version"] = prov.model_version()
                doc["model"] = "Kokoro-82M-v1.0-onnx" if doc["provider"] == "kokoro" else doc.get("model")
        except StoryPipeError:
            pass
        checks = voice_checks(doc, doc["language"], p, local_only=not args.allow_remote, allow_remote=args.allow_remote)
        saved = reg.save("voices", doc, "registered" if not reg.exists("voices", doc["voice_id"]) else "re-registered")
        return emit(args, {"status": "ok", "voice": saved, "checks": checks})
    if c == "audition":
        v = reg.voice(args.voice_id)
        texts = args.text or [(v.get("sample_texts") or {}).get(v["language"]) or next(iter((v.get("sample_texts") or {}).values()), None)
                              or "Hello. This is a short audition line for this voice."]
        out = reg.root / "voices" / v["voice_id"] / "auditions" / f"v{v['version']}"
        ve = VoiceEngine(p, local_only=not args.allow_remote, allow_remote=args.allow_remote, registry=reg)
        recs = []
        for i, t in enumerate(texts, 1):
            wav = out / f"{i:02d}.wav"
            rec = ve.render_sample(v, t, wav, lang=args.lang or v["language"])
            heard = None
            if not args.no_transcribe:
                try:
                    from ..align import transcribe
                    from ..review import transcript_check
                    heard = " ".join(w["word"] for w in transcribe(wav, p.data["tools"].get("whisper_model", "small"), language=args.lang or v["language"]))
                    tc = transcript_check(t, heard)
                    rec["transcript"] = {"heard": heard, "wer": tc["wer"], "status": tc["status"]}
                except StoryPipeError as e:
                    rec["transcript"] = {"error": e.message}
            recs.append({"text": t, **rec, "wav": str(wav.relative_to(p.root))})
        doc = {"schema_version": "1.0", "voice_id": v["voice_id"], "voice_version": v["version"], "utc": utc_now(), "takes": recs,
               "note": "Audition = technical check (synthesis + intelligibility). Approval is a separate human decision."}
        save_json(out / "audition.json", doc)
        return emit(args, {"status": "ok", **doc, "audition": str(out / "audition.json")})
    if c == "approve":
        return emit(args, {"status": "ok", "voice": reg.approve_voice(args.voice_id, args.by, args.note or "")})
    raise StoryPipeError("USAGE", c)


def cmd_character(args):
    from ..registry import Registry, character_check, character_gaps, character_samples, workorder
    from ..util import save_json
    p, lib = _library(args)
    reg = Registry(p)
    c = args.character_cmd
    if c == "list":
        return emit(args, {"status": "ok", "characters": [{k: ch.get(k) for k in ("character_id", "version", "display_name", "rig", "species", "voices")}
                                                          | {"approval": ch["approval"]["status"]} for ch in reg.characters()]})
    if c == "show":
        ch = reg.character(args.character_id)
        return emit(args, {"status": "ok", "character": ch, "history": sorted(str(x.name) for x in (reg.root / "characters" / ch["character_id"] / "history").glob("*.json"))})
    if c == "search":
        q = " ".join(args.query or []).lower()
        chars = [ch for ch in reg.characters() if q in json.dumps(ch).lower()]
        rigs = []
        for rid, rg in lib.manifest.get("rigs", {}).items():
            hay = f"{rid} {rg.get('species')} {rg.get('description', '')}".lower()
            if all(t in hay for t in q.split()):
                rigs.append({"rig": rid, "species": rg.get("species"), "views": sorted(rg["angles"]),
                             "expressions": sorted({e for ang in rg["angles"].values() for e in ang.get("eyes", {})}), "status": rg.get("status", "draft"),
                             "registered_as": [ch["character_id"] for ch in reg.characters() if ch["rig"] == rid]})
        return emit(args, {"status": "ok", "characters": [{"character_id": ch["character_id"], "rig": ch["rig"], "version": ch["version"]} for ch in chars],
                           "rigs": rigs})
    if c in ("gaps", "workorder"):
        ch = reg.character(args.character_id) if reg.exists("characters", args.character_id) else             {"character_id": args.character_id, "rig": args.rig or args.character_id, "version": 0}
        g = character_gaps(ch, p, lib)
        if c == "gaps":
            return emit(args, {"status": "ok", **g})
        wo = workorder(ch, g, p, lib)
        out = reg.root / "workorders" / f"{ch['character_id']}_v{ch.get('version', 0)}.json"
        save_json(out, wo)
        return emit(args, {"status": "ok", "workorder": str(out), **wo})
    if c == "define":
        rig = lib.rig(args.rig) if args.rig else None
        doc = {"character_id": args.character_id, "display_name": args.name, "description": args.description, "rig": args.rig,
               "species": args.species or (rig or {}).get("species"), "views": args.views, "expressions": args.expressions,
               "poses": args.poses, "costumes": args.costumes, "notes": args.notes}
        if args.voice:
            prev = reg.character(args.character_id).get("voices", {}) if reg.exists("characters", args.character_id) else {}
            doc["voices"] = {**prev, **_kv(args.voice)}
        if not reg.exists("characters", args.character_id):
            for k in ("rig", "species"):
                if not doc.get(k):
                    raise StoryPipeError("USAGE", f"new character needs --{k}")
            doc.setdefault("voices", doc.get("voices") or {})
        saved = reg.define_character(doc, args.allow_voice_change, args.reason or "")
        return emit(args, {"status": "ok", "character": saved})
    if c == "samples":
        ch = reg.character(args.character_id)
        res = character_samples(ch, reg, p, lib, local_only=not args.allow_remote, allow_remote=args.allow_remote)
        ch["samples"] = {**res["sheets"], "voice": res["voices"], "dir": res["dir"], "for_version": ch["version"]}
        ch["mouth_set"] = {v: [m for m in p.data["character_requirements"]["visemes"] if lib.has(f"character/{ch['rig']}/{v}/mouth/{m}")]
                           for v in (ch.get("views") or p.data["character_requirements"]["views"]) if v != "back"}
        saved = reg.save("characters", ch, f"samples generated for v{ch['version']}")
        return emit(args, {"status": "ok", **res, "character_version": saved["version"]})
    if c == "check":
        return emit(args, character_check(reg.character(args.character_id), reg, p, lib))
    if c == "register":
        ch = reg.character(args.character_id)
        chk = character_check(ch, reg, p, lib)
        if chk["status"] != "pass":
            raise StoryPipeError("CHARACTER_CHECK_FAILED", f"{args.character_id} fails check", details=chk["errors"])
        ch["qa"] = {"status": "pass", "checked_version": ch["version"], "warnings": chk["warnings"]}
        if args.approve:
            saved = reg.save("characters", ch, "registered (check passed)")
            saved = reg.approve_character(args.character_id, args.by, args.note or "")
        else:
            ch["approval"] = {"status": "candidate", "note": "registered; check passed; not approved"}
            saved = reg.save("characters", ch, "registered as candidate (check passed)")
        return emit(args, {"status": "ok", "character": saved, "check": chk})
    raise StoryPipeError("USAGE", c)


def cmd_procedural_hand(args):
    """Isolated procedural hand PoC. Gated by --experimental; never called from produce."""
    from ..procedural.poc import require_experimental, run_poc
    require_experimental(bool(getattr(args, "experimental", False)))
    out = Path(args.out).expanduser() if getattr(args, "out", None) else None
    man = run_poc(
        out_dir=out,
        n_frames=int(args.frames),
        fps=int(args.fps),
        side=args.side,
        make_mp4=not bool(getattr(args, "no_mp4", False)),
    )
    return emit(args, {"status": "ok", "poc": man},
                human=lambda p: f"procedural-hand PoC ok\n  run={p['poc'].get('frames_dir')}\n"
                                f"  grasp_holds={p['poc']['acceptance'].get('grasp_holds')}\n"
                                f"  mp4={p['poc'].get('mp4')}")


def cmd_hand_gates(args):
    """Fail-closed hand-integration gate checker (PH-G00…G07). Exit != 0 when not ok."""
    from ..procedural import gate_check as gc

    gate = getattr(args, "gate", None)
    mode = str(getattr(args, "mode", "ready") or "ready")
    allow_dirty = bool(getattr(args, "allow_dirty", False))
    if gate:
        result = gc.run_gate(str(gate))
        path = gc.write_gate_result(result, private=bool(getattr(args, "private", False)))
        payload = {"status": "ok" if result.status == "PASS" else "failed", "gate": result.to_dict(),
                   "result_path": str(path)}
        # Propagate non-zero via StoryPipeError so CLI exit code is 1.
        if result.status != "PASS":
            from ..errors import StoryPipeError
            raise StoryPipeError(
                "HAND_GATE_FAIL",
                f"{result.gate}={result.status}: {'; '.join(result.reasons) or 'see evidence'}",
                stage=result.gate,
                details=result.reasons,
            )
        return emit(args, payload, human=lambda p: f"hand-gates {p['gate']['gate']} PASS\n")

    agg = gc.aggregate(mode=mode, allow_dirty=allow_dirty)
    out = getattr(args, "out", None)
    if out:
        outp = Path(out).expanduser()
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(json.dumps(agg, indent=2), encoding="utf-8")
        agg["written"] = str(outp)
    if not agg["ok"]:
        from ..errors import StoryPipeError
        raise StoryPipeError(
            "HAND_GATES_NOT_READY",
            f"{agg['status']}: {'; '.join(agg['blocking_reasons']) or 'see matrix'}",
            stage="hand-gates",
            details=agg["blocking_reasons"],
        )
    return emit(
        args,
        {"status": "ok", "aggregate": agg},
        human=lambda p: f"hand-gates {p['aggregate']['status']} sha={p['aggregate']['engine_sha'][:12]}\n",
    )
