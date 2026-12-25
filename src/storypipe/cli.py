"""storypipe command line. Every command supports --json (machine-readable envelope on stdout)."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import traceback
from importlib import metadata
from pathlib import Path

from . import __version__
from .buildinfo import engine_identity
from .errors import StoryPipeError

EXIT = {"ok": 0, "fail": 1, "failed": 1, "usage": 2}


def emit(args, payload: dict, human=None):
    ok = payload.get("status", "ok") not in ("failed", "fail", "error")
    env = {"ok": ok, "command": args.cmd, "engine_version": __version__, **payload}
    if getattr(args, "json", False):
        print(json.dumps(env, indent=2, ensure_ascii=False, default=str))
    else:
        print(human(payload) if human else json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    return 0 if ok else 1


def _project(args):
    from .project import Project
    return Project.load(getattr(args, "project", "."))


def _library(args):
    from .library import Library
    p = _project(args)
    return p, Library(p.path("library"), p)


def _resolve_run(args, run: str) -> Path:
    p = Path(run)
    if p.is_dir():
        return p.resolve()
    proj = _project(args)
    cand = proj.path("runs") / run
    if cand.is_dir() and (cand / "trace.jsonl").is_file():
        return cand
    ep, _, which = run.partition("/")
    ep_dir = proj.path("runs") / ep
    if which in ("", "latest") and ep_dir.is_dir():
        runs = sorted((d for d in ep_dir.iterdir() if d.is_dir() and d.name.startswith("R") and (d / "trace.jsonl").is_file()), key=lambda d: d.name)
        if runs:
            return runs[-1]
    raise StoryPipeError("UNKNOWN_RUN", f"run not found: {run} (pass a run directory, <episode>/<run_id> or <episode>/latest)")


# ---------------------------------------------------------------- commands
def cmd_version(args):
    return emit(args, {"status": "ok", "engine": engine_identity()},
                lambda p: f"storypipe {p['engine']['version']} ({p['engine']['git_commit'] or 'unknown commit'})")


def cmd_doctor(args):
    import os
    import sys

    if sys.platform == "darwin" and not os.environ.get("DYLD_FALLBACK_LIBRARY_PATH"):
        brew_lib = Path("/opt/homebrew/lib")
        if (brew_lib / "libcairo.2.dylib").is_file():
            os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = str(brew_lib)
    checks = {}
    for tool in ("ffmpeg", "ffprobe"):
        checks[tool] = bool(shutil.which(tool))
    cairo_hint = None
    for mod in ("cairosvg", "PIL", "numpy", "soundfile"):
        try:
            if mod == "cairosvg":
                import cairosvg

                cairosvg.svg2png(bytestring=b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>')
            else:
                __import__(mod)
            checks[mod] = True
        except Exception as exc:
            checks[mod] = False
            if mod == "cairosvg" and sys.platform == "darwin":
                cairo_hint = (
                    "cairosvg needs Homebrew cairo: brew install cairo; "
                    "export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib (see docs/TEST_ENVIRONMENT.md)"
                )
                if "cairo" in str(exc).lower():
                    cairo_hint += f" ({exc.__class__.__name__})"
    opt = {}
    for pkg in ("kokoro-onnx", "faster-whisper"):
        try:
            opt[pkg] = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            opt[pkg] = None
    from .clip_bridge import find_podclip
    pc = find_podclip()
    opt["podclip"] = pc["version"] or pc["location"] if pc["available"] else None
    proj = None
    try:
        p = _project(args)
        rh = p.tool("rhubarb")
        proj = {"root": str(p.root), "name": p.data["name"], "rhubarb": rh, "rhubarb_ok": bool(rh and Path(rh).is_file()),
                "font_ok": bool(p.data["captions"].get("font") and Path(p.data["captions"]["font"]).is_file())}
    except StoryPipeError as e:
        proj = {"error": e.message}
    status = "ok" if all(checks.values()) else "fail"
    out = {"status": status, "engine": engine_identity(), "required": checks, "optional": opt, "project": proj}
    if cairo_hint:
        out["hints"] = {"cairosvg": cairo_hint}
    return emit(args, out)


def cmd_assets(args):
    p, lib = _library(args)
    a = args.assets_cmd
    if a == "index":
        d = lib.write_index()
        return emit(args, {"status": "ok", "index": str(lib.index_path), "asset_count": len(d["entries"])})
    if a == "search":
        r = lib.search(args.kind, " ".join(args.query or []), args.rig, args.angle, args.status, args.limit)
        return emit(args, {"status": "ok", **r})
    if a == "show":
        return emit(args, {"status": "ok", "asset": lib.get(args.asset_id)})
    if a == "preview":
        out = Path(args.out) if args.out else p.path("cache") / "previews"
        return emit(args, {"status": "ok", **lib.preview(args.asset_id, out, args.width)})
    if a == "contact-sheet":
        ids = args.ids or [e["id"] for e in lib.search(args.kind, " ".join(args.query or []), args.rig, args.angle, None, args.limit)["items"]]
        out = Path(args.out) if args.out else p.path("cache") / "previews" / "contact_sheet.png"
        return emit(args, {"status": "ok", "contact_sheet": str(lib.contact_sheet(ids, out, title=args.title or "")), "ids": ids})
    if a == "validate":
        v = lib.validate(p.data["canon"])
        return emit(args, v)
    if a == "stage":
        entry = json.loads(args.entry) if args.entry else {}
        return emit(args, {"status": "ok", **lib.stage(p.path("staging"), Path(args.svg), args.kind, args.target, entry)})
    if a == "manifest-patch":
        value = json.loads(Path(args.value_file).read_text(encoding="utf-8")) if args.value_file else json.loads(args.value)
        return emit(args, {"status": "ok", **lib.patch_manifest(args.at.split("."), value, args.note or "")})
    if a == "import":
        r = lib.import_staged(Path(args.staged))
        lib.write_index()
        return emit(args, {"status": "ok", **r})
    raise StoryPipeError("USAGE", f"unknown assets subcommand {a}")


def _production(args, until=None, preview=False):
    from .produce import Production
    allow = getattr(args, "allow_remote", False)
    pr = Production(getattr(args, "project", "."), Path(args.episode), local_only=not allow, preview=preview,
                    argv=["storypipe"] + sys.argv[1:], lang=getattr(args, "lang", None), allow_remote=allow,
                    review_profile="draft" if getattr(args, "draft", False) else "final",
                    mode=getattr(args, "mode", None))
    res = pr.run(until=until)
    return emit(args, res, lambda r: "\n".join(f"{k}: {v}" for k, v in r.items() if v is not None))


def cmd_validate(args):
    """Read-only check of library + plan (+ localization). Creates no run directory (0.2.1); 'produce' still validates first."""
    from .episode import load_episode
    p, lib = _library(args)
    v = lib.validate(p.data["canon"])
    if v["status"] != "pass":
        raise StoryPipeError("LIBRARY_INVALID", "library validation failed", stage="validate", details=v["errors"][:50])
    ep, warns = load_episode(Path(args.episode), p, lib, lang=getattr(args, "lang", None))
    return emit(args, {"status": "ok", "episode": args.episode, "episode_id": ep["episode_id"], "language": ep.get("language") or "en",
                       "localized": bool(ep.get("localized_from")), "blocks": len(ep["blocks"]),
                       "lines": sum(len(b["lines"]) for b in ep["blocks"]), "library": {k: v[k] for k in ("status", "asset_count")},
                       "warnings": warns + v.get("warnings", [])[:20], "run": None,
                       "note": "read-only; no run directory is created (use produce/preview for traced runs)"})


def cmd_stage(until):
    return lambda args: _production(args, until=until, preview=getattr(args, "preview", False))


def cmd_contract(args):
    from .contract import SCHEMAS, capabilities, load_schema, schema_path
    c = args.contract_cmd
    if c == "schema":
        if args.name:
            return emit(args, {"status": "ok", "name": args.name, "path": schema_path(args.name), "schema": load_schema(args.name)})
        return emit(args, {"status": "ok", "schemas": {k: {"file": schema_path(k), "schema_version": v[1], "purpose": v[2]} for k, v in SCHEMAS.items()}})
    if c == "capabilities":
        proj = lib = None
        try:
            proj, lib = _library(args)
        except StoryPipeError:
            pass
        return emit(args, {"status": "ok", **capabilities(proj, lib)})
    if c == "validate":
        from .episode import validate_plan_doc
        from .util import load_json
        proj = lib = None
        try:
            proj, lib = _library(args)
        except StoryPipeError:
            pass
        errs, warns = validate_plan_doc(load_json(Path(args.plan)), proj, lib)
        return emit(args, {"status": "fail" if errs else "pass", "plan": args.plan, "errors": errs, "warnings": warns,
                           "checked_against": "schema+semantics" + ("+project+library" if lib else " (no project found: schema+semantics only)")})
    raise StoryPipeError("USAGE", f"unknown contract subcommand {c}")


def cmd_import(args):
    from .util import load_json, save_json
    out = Path(args.out)
    if args.format == "katulu-rig2-library":
        from .rig2import import from_katulu_rig2_library
        report, notes = from_katulu_rig2_library(Path(args.source), out, rig_id=getattr(args, "rig_id", None))
        return emit(args, {"status": "ok", "out": str(out), "import_report": report, "notes": notes})
    from .episode import validate_plan_doc
    from .importers import from_episode_v2, from_katulu_authoring_v1
    src = load_json(Path(args.source))
    if args.format == "episode-v2":
        plan, report = from_episode_v2(src)
    else:
        if not args.episode:
            raise StoryPipeError("USAGE", "katulu-authoring-v1 needs --episode <episode.json> for the dialogue")
        plan, report = from_katulu_authoring_v1(src, load_json(Path(args.episode)))
    errs, _ = validate_plan_doc(plan)
    if not errs:
        save_json(out, plan)
    return emit(args, {"status": "fail" if errs else "ok", "out": str(out) if not errs else None, "errors": errs, "import_report": report})


def cmd_modes(args):
    from .modes import list_modes
    info = list_modes()
    def _human(d):
        lines = [f"Default mode: {d['default']}"]
        for mid, spec in d["modes"].items():
            lines.append(f"  {mid}: {spec['label']} — {spec['description']}")
        return "\n".join(lines)
    return emit(args, {"status": "ok", **info}, _human)


def cmd_preflight(args):
    from .episode import load_episode
    from .preflight import preflight
    from .util import save_json
    p, lib = _library(args)
    ep, warns = load_episode(Path(args.plan), p, lib, lang=args.lang)
    res = preflight(ep, p, lib, local_only=not args.allow_remote, allow_remote=args.allow_remote,
                    mode=getattr(args, "mode", None))
    res["plan_warnings"] = warns
    if args.out:
        save_json(Path(args.out), res)
    return emit(args, {"status": "ok" if res["render_ready"] else "fail", **res})


def cmd_review(args):
    from .util import load_json
    run = _resolve_run(args, args.run)
    rp = run / "review.json"
    if not rp.is_file():
        raise StoryPipeError("NO_REVIEW", f"{rp} missing; run 'storypipe produce' first")
    return emit(args, {"status": "ok", **load_json(rp)})


def cmd_compare_video(args):
    from .splitscreen.deliver import side_by_side
    a = Path(args.a)
    b = Path(args.b)
    if not a.exists():
        a = _resolve_run(args, args.a)
    if not b.exists():
        b = _resolve_run(args, args.b)
    info = side_by_side(a, b, Path(args.out))
    return emit(args, {"status": "ok", **info})


def cmd_animqa(args):
    """(0.5.1) Animation Quality Suite — evidence only, never artistic approval."""
    from .animqa import analyze_run, regression_compare
    from .util import load_json
    if args.compare:
        other = _resolve_run(args, args.compare)
        out = regression_compare(_resolve_run(args, args.run), other)
        return emit(args, {"status": "ok", **out})
    landmarks = load_json(args.landmarks) if args.landmarks else None
    contacts = load_json(args.contacts) if args.contacts else None
    fr = tuple(int(x) for x in args.frames.split(":")) if args.frames else None
    rep = analyze_run(_resolve_run(args, args.run), landmarks=landmarks, contacts=contacts,
                      out_dir=Path(args.out) if args.out else None, contact_sheet=args.contact_sheet,
                      shot=args.shot, frames=fr, event=args.event, onion_before=args.onion_before, onion_after=args.onion_after,
                      onion_limit=args.limit, flip=args.flip, register=args.register, register2=args.register2,
                      compare_with=_resolve_run(args, args.sbs) if args.sbs else None)
    return emit(args, {"status": "ok", "animqa": {k: rep[k] for k in ("schema_version", "run", "disclaimer", "outputs",
                                                                        "frames", "onion", "motion", "contact", "staging", "selection",
                                                                        "grips", "contacts", "foot_slide", "laterality")
                                                   if k in rep}},
                lambda p: f"animqa written: {rep['outputs'].get('json')} (+ {rep['outputs'].get('md')})")


def cmd_log(args):
    from .produce import invocation_events
    from .trace import read_trace, render_markdown, summarize
    run = _resolve_run(args, args.run)
    ev = read_trace(run / "trace.jsonl")
    sel = ev if args.all else invocation_events(ev)
    if args.write_md:
        (run / "production_log.md").write_text(render_markdown(sel), encoding="utf-8")
    payload = {"status": "ok", "run": str(run), "trace": str(run / "trace.jsonl"), "production_log": str(run / "production_log.md"),
               "summary": summarize(sel)}
    if args.steps:
        payload["steps"] = [e for e in sel if e.get("kind") == "step" and (not args.stage or e["stage"] == args.stage)]
    return emit(args, payload, lambda p: render_markdown(sel))


def cmd_inspect(args):
    from .runs import inspect_run
    return emit(args, {"status": "ok", **inspect_run(_resolve_run(args, args.run), _try_project(args))})


def cmd_diagnose(args):
    from .runs import diagnose_run
    return emit(args, {"status": "ok", **diagnose_run(_resolve_run(args, args.run), _try_project(args))})


def cmd_compare(args):
    from .runs import compare_runs
    return emit(args, {"status": "ok", **compare_runs(_resolve_run(args, args.run_a), _resolve_run(args, args.run_b))})


def cmd_replay(args):
    from .runs import replay
    res = replay(_resolve_run(args, args.run), args.project, argv=["storypipe"] + sys.argv[1:], keep_cache=args.keep_cache)
    if res["status"] == "ok" and not res["identical"]:
        res["status"] = "fail"
    return emit(args, res)


def cmd_rerender(args):
    from .runs import rerender
    if not args.shot and not args.stage:
        raise StoryPipeError("USAGE", "rerender needs --shot and/or --stage")
    return emit(args, rerender(_resolve_run(args, args.run), args.project, shots=args.shot or [], stages=args.stage or [],
                               argv=["storypipe"] + sys.argv[1:], current_inputs=args.current_inputs))


def cmd_trace(args):
    from .runs import annotate, annotations_dir
    data = json.loads(args.data) if args.data else None
    if args.run:
        run = _resolve_run(args, args.run)
        target = annotations_dir(run) / f"{run.name}.jsonl"
    elif args.plan:
        from .localize import base_language
        from .produce import production_id
        from .util import load_json
        p = _project(args)
        ep = load_json(Path(args.plan))
        pid = production_id(p, ep["episode_id"], args.lang or base_language(ep), args.preview)
        target = p.opt_path("decisions", "decisions") / f"{pid}.jsonl"
    else:
        raise StoryPipeError("USAGE", "trace annotate needs --run or --plan")
    return emit(args, {"status": "ok", "annotation": annotate(target, args.kind, args.message, args.actor, args.rationale, data),
                       "note": "agent-supplied; recorded separately from engine-observed events"})


def _try_project(args):
    try:
        return _project(args)
    except StoryPipeError:
        return None


def _kv(items):
    out = {}
    for it in items or []:
        k, _, v = it.partition("=")
        if not v:
            raise StoryPipeError("USAGE", f"expected key=value, got {it!r}")
        out[k] = v
    return out


def cmd_registry(args):
    from .registry import Registry, migrate_voices_v1
    p = _project(args)
    reg = Registry(p)
    res = migrate_voices_v1(p, reg, _kv(args.map))
    return emit(args, {"status": "ok", **res, "next": "move voice_providers into storypipe.project.json, drop paths.voices, "
                                                      "and set cast.voice_profile to the new voice ids"})


def cmd_voice(args):
    from .registry import Registry
    from .voice import VoiceEngine, available_providers, provider_class, voice_checks
    from .util import save_json, utc_now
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
            from .util import load_json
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
                    from .align import transcribe
                    from .review import transcript_check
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
    from .registry import Registry, character_check, character_gaps, character_samples, workorder
    from .util import save_json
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
    from .procedural.poc import require_experimental, run_poc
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
    from .procedural import gate_check as gc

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
            from .errors import StoryPipeError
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
        from .errors import StoryPipeError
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


def build_parser():
    ap = argparse.ArgumentParser(prog="storypipe", description="Deterministic 2D episode production engine (data-driven).")
    ap.add_argument("--version", action="version", version=f"storypipe {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="machine-readable JSON envelope on stdout")
    common.add_argument("--project", default=".", help="series project root (contains storypipe.project.json)")
    nested = argparse.ArgumentParser(add_help=False)
    nested.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    nested.add_argument("--project", default=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("version", parents=[common], help="engine version + git commit").set_defaults(fn=cmd_version)
    sub.add_parser("doctor", parents=[common], help="check toolchain and project").set_defaults(fn=cmd_doctor)
    a = sub.add_parser("assets", parents=[common], help="asset library operations")
    asub = a.add_subparsers(dest="assets_cmd", required=True)
    asub.add_parser("index", parents=[nested])
    s = asub.add_parser("search", parents=[nested])
    for x in (s,):
        x.add_argument("query", nargs="*")
        x.add_argument("--kind"); x.add_argument("--rig"); x.add_argument("--angle"); x.add_argument("--status")
        x.add_argument("--limit", type=int, default=50)
    s = asub.add_parser("show", parents=[nested]); s.add_argument("asset_id")
    s = asub.add_parser("preview", parents=[nested]); s.add_argument("asset_id"); s.add_argument("--out"); s.add_argument("--width", type=int)
    s = asub.add_parser("contact-sheet", parents=[nested]); s.add_argument("query", nargs="*"); s.add_argument("--ids", nargs="*")
    s.add_argument("--kind"); s.add_argument("--rig"); s.add_argument("--angle"); s.add_argument("--limit", type=int, default=48)
    s.add_argument("--out"); s.add_argument("--title")
    asub.add_parser("validate", parents=[nested])
    s = asub.add_parser("stage", parents=[nested]); s.add_argument("svg"); s.add_argument("--kind", required=True)
    s.add_argument("--target", required=True, help="library-relative destination path"); s.add_argument("--entry", help="JSON manifest patch {at:[...], value:{...}}")
    s = asub.add_parser("import", parents=[nested]); s.add_argument("staged")
    s = asub.add_parser("manifest-patch", parents=[nested], help="(0.3) data-only rig patch: skeleton / poses / body_box")
    s.add_argument("--at", required=True, help="dotted path, e.g. rigs.<rig>.poses"); s.add_argument("--value"); s.add_argument("--value-file")
    s.add_argument("--note")
    a.set_defaults(fn=cmd_assets)
    for name, until, hlp in (("validate", "validate", "validate episode + library"), ("plan", "plan", "director plan + coverage"),
                             ("align", "align", "word timing + mouth cues"),
                             ("compile", "compile", "compile timeline"), ("preview", "storyboard", "storyboard preview (mid frame per shot)"),
                             ("render", "verify", "render + mix + encode + verify (no review)"), ("produce", None, "full production")):
        s = sub.add_parser(name, parents=[common], help=hlp)
        s.add_argument("episode")
        s.add_argument("--local-only", action="store_true", default=True, help="block remote/paid providers (default and enforced)")
        s.add_argument("--preview", action="store_true", help="half-resolution render")
        s.add_argument("--draft", action="store_true", help="(0.8) draft review profile: skip the visibility counterfactual and Whisper (not_evaluated, never final)")
        s.add_argument("--lang", help="produce this language from the plan's localization layer (default: base language)")
        s.add_argument("--allow-remote", action="store_true", help="explicitly allow remote/paid providers (also needs project voice_policy.allow_remote)")
        s.add_argument("--mode", choices=["cartoon", "splitscreen"], help="override production mode (cartoon | splitscreen)")
        s.set_defaults(fn=cmd_validate if name == "validate" else cmd_stage(until))
    c = sub.add_parser("modes", parents=[common], help="list available production modes (cartoon | splitscreen)")
    c.set_defaults(fn=cmd_modes)
    sub.add_parser(
        "clip",
        help="podcast/video clip pipeline (delegates to podclip; run 'storypipe clip --status' to check)",
    )
    c = sub.add_parser("contract", parents=[common], help="production data contract: schemas, capabilities, validation")
    csub = c.add_subparsers(dest="contract_cmd", required=True)
    x = csub.add_parser("schema", parents=[nested]); x.add_argument("name", nargs="?")
    csub.add_parser("capabilities", parents=[nested])
    x = csub.add_parser("validate", parents=[nested]); x.add_argument("plan")
    c.set_defaults(fn=cmd_contract)
    x = sub.add_parser("import", parents=[common], help="convert an older/authoring format into an episode_plan v3 (or rig2 → native library)")
    x.add_argument("source")
    x.add_argument("--format", required=True, choices=["episode-v2", "katulu-authoring-v1", "katulu-rig2-library"])
    x.add_argument("--episode", help="episode.json (v2) holding dialogue, for katulu-authoring-v1")
    x.add_argument("--rig-id", help="native rig id for katulu-rig2-library (default katulu_rig2)")
    x.add_argument("--out", "-o", required=True, help="episode plan path, or library/ directory for katulu-rig2-library")
    x.set_defaults(fn=cmd_import)
    x = sub.add_parser("preflight", parents=[common], help="per-asset readiness: approved|present|compatible|missing")
    x.add_argument("plan"); x.add_argument("--out"); x.add_argument("--lang"); x.add_argument("--allow-remote", action="store_true")
    x.add_argument("--mode", choices=["cartoon", "splitscreen"], help="override production mode (cartoon | splitscreen)")
    x.set_defaults(fn=cmd_preflight)
    for nm, fn, hlp in (("inspect", cmd_inspect, "summary of a run (ids, lineage, stages, versions, outputs)"),
                        ("diagnose", cmd_diagnose, "rule-based diagnosis of a (failed) run")):
        s = sub.add_parser(nm, parents=[common], help=hlp); s.add_argument("run"); s.set_defaults(fn=fn)
    s = sub.add_parser("compare", parents=[common], help="diff two runs (versions, voices, assets, timing, frames, outputs)")
    s.add_argument("run_a"); s.add_argument("run_b"); s.set_defaults(fn=cmd_compare)
    s = sub.add_parser("compare-video", parents=[common], help="(0.9) side-by-side video of two runs or a run and a reference file")
    s.add_argument("a"); s.add_argument("b"); s.add_argument("--out", required=True); s.set_defaults(fn=cmd_compare_video)
    s = sub.add_parser("replay", parents=[common], help="re-execute a run from its input snapshot with a cold cache and verify output hashes")
    s.add_argument("run"); s.add_argument("--keep-cache", action="store_true"); s.set_defaults(fn=cmd_replay)
    s = sub.add_parser("rerender", parents=[common], help="new run (lineage) re-rendering selected shots/stages; everything else from cache")
    s.add_argument("run"); s.add_argument("--shot", action="append"); s.add_argument("--stage", action="append", choices=["voice", "align", "render", "mix", "encode"])
    s.add_argument("--current-inputs", action="store_true", help="use current project files instead of the parent's input snapshot")
    s.set_defaults(fn=cmd_rerender)
    t = sub.add_parser("trace", parents=[common], help="agent annotations (recorded as agent-supplied)")
    tsub = t.add_subparsers(dest="trace_cmd", required=True)
    x = tsub.add_parser("annotate", parents=[nested]); g = x.add_mutually_exclusive_group(required=True)
    g.add_argument("--run"); g.add_argument("--plan"); x.add_argument("--lang"); x.add_argument("--preview", action="store_true")
    x.add_argument("--kind", default="note", choices=["decision", "note", "change", "review", "issue"]); x.add_argument("--message", "-m", required=True)
    x.add_argument("--actor", default="agent"); x.add_argument("--rationale"); x.add_argument("--data", help="JSON")
    t.set_defaults(fn=cmd_trace)
    g = sub.add_parser("registry", parents=[common], help="registry maintenance")
    gsub = g.add_subparsers(dest="registry_cmd", required=True)
    x = gsub.add_parser("migrate-voices", parents=[nested]); x.add_argument("--map", action="append", help="ROLE=voice_id")
    g.set_defaults(fn=cmd_registry)
    v = sub.add_parser("voice", parents=[common], help="voice registry: list|show|audition|register|approve")
    vsub = v.add_subparsers(dest="voice_cmd", required=True)
    vsub.add_parser("list", parents=[nested])
    x = vsub.add_parser("show", parents=[nested]); x.add_argument("voice_id"); x.add_argument("--lang")
    x = vsub.add_parser("register", parents=[nested]); x.add_argument("--file"); x.add_argument("--id"); x.add_argument("--name")
    x.add_argument("--provider"); x.add_argument("--provider-voice"); x.add_argument("--language"); x.add_argument("--accent")
    x.add_argument("--description"); x.add_argument("--speed", type=float, default=1.0); x.add_argument("--performance-speed", help="JSON map")
    x.add_argument("--performances", nargs="*"); x.add_argument("--license"); x.add_argument("--sample-text", action="append", help="lang=text")
    x.add_argument("--provider-config", help="JSON (e.g. import takes)"); x.add_argument("--allow-remote", action="store_true")
    x = vsub.add_parser("audition", parents=[nested]); x.add_argument("voice_id"); x.add_argument("--text", action="append"); x.add_argument("--lang")
    x.add_argument("--no-transcribe", action="store_true"); x.add_argument("--allow-remote", action="store_true")
    x = vsub.add_parser("approve", parents=[nested]); x.add_argument("voice_id"); x.add_argument("--by", required=True); x.add_argument("--note")
    x = vsub.add_parser("synth", parents=[nested], help="production stages up to voice for an episode (0.1 'storypipe voice <episode>')")
    x.add_argument("episode"); x.add_argument("--lang"); x.add_argument("--preview", action="store_true"); x.add_argument("--allow-remote", action="store_true")
    v.set_defaults(fn=cmd_voice)
    ch = sub.add_parser("character", parents=[common], help="character registry + onboarding")
    chs = ch.add_subparsers(dest="character_cmd", required=True)
    x = chs.add_parser("search", parents=[nested]); x.add_argument("query", nargs="*")
    for nm in ("gaps", "workorder"):
        x = chs.add_parser(nm, parents=[nested]); x.add_argument("character_id"); x.add_argument("--rig", help="for an unregistered rig")
    x = chs.add_parser("define", parents=[nested]); x.add_argument("character_id"); x.add_argument("--name"); x.add_argument("--description")
    x.add_argument("--rig"); x.add_argument("--species"); x.add_argument("--voice", action="append", help="lang=voice_id")
    x.add_argument("--views", nargs="*"); x.add_argument("--expressions", nargs="*"); x.add_argument("--poses", nargs="*"); x.add_argument("--costumes", nargs="*")
    x.add_argument("--notes"); x.add_argument("--allow-voice-change", action="store_true"); x.add_argument("--reason")
    x = chs.add_parser("samples", parents=[nested]); x.add_argument("character_id"); x.add_argument("--allow-remote", action="store_true")
    for nm in ("check", "show"):
        x = chs.add_parser(nm, parents=[nested]); x.add_argument("character_id")
    x = chs.add_parser("register", parents=[nested]); x.add_argument("character_id"); x.add_argument("--approve", action="store_true")
    x.add_argument("--by"); x.add_argument("--note")
    chs.add_parser("list", parents=[nested])
    ch.set_defaults(fn=cmd_character)
    s = sub.add_parser("review", parents=[common], help="review packet of a run"); s.add_argument("run"); s.set_defaults(fn=cmd_review)
    s = sub.add_parser("animqa", parents=[common], help="(0.5.1/0.7) animation quality diagnostics (JSON+MD; never artistic approval)")
    s.add_argument("run"); s.add_argument("--out", help="output directory (default: runs/<episode>/annotations/<run_id>/animqa)")
    s.add_argument("--landmarks", help="optional landmarks JSON {frame:{name:[x,y]}}")
    s.add_argument("--contacts", help="optional contact phases JSON")
    s.add_argument("--compare", help="second run for regression comparison")
    s.add_argument("--contact-sheet", action="store_true", help="also write a keyframe contact sheet when PNGs exist")
    s.add_argument("--shot", help="(0.7) select one shot")
    s.add_argument("--frames", help="(0.7) select a frame range a:b (inclusive)")
    s.add_argument("--event", help="(0.7) select an event window <shot>#<index>")
    s.add_argument("--onion-before", type=int, default=1); s.add_argument("--onion-after", type=int, default=1)
    s.add_argument("--limit", type=int, default=24, help="max onion / off-peg images")
    s.add_argument("--flip", action="store_true", help="(0.7) ordered PNG sequence + looping GIF per set-up")
    s.add_argument("--register", help="(0.7) off-peg: register frames on this landmark (e.g. h:hip)")
    s.add_argument("--register2", help="second landmark (adds rotation + scale to the registration)")
    s.add_argument("--sbs", help="(0.7) second run: side-by-side sheets aligned on word anchors")
    s.set_defaults(fn=cmd_animqa)
    s = sub.add_parser("log", parents=[common], help="execution log of a run"); s.add_argument("run")
    s.add_argument("--steps", action="store_true", help="include every step event"); s.add_argument("--stage")
    s.add_argument("--all", action="store_true", help="all invocations in the trace, not just the last")
    s.add_argument("--write-md", action="store_true", help="regenerate production_log.md")
    s.set_defaults(fn=cmd_log)
    # Gated PoC — not on produce path; requires --experimental
    s = sub.add_parser(
        "procedural-hand",
        parents=[common],
        help="(experimental PoC) procedural grasp+motion SVG evidence; OFF produce path",
    )
    s.add_argument("--experimental", action="store_true",
                   help="required gate; without it the command fails closed")
    s.add_argument("--out", help="evidence directory (default: ~/storypipe-private/evidence-procedural-hand)")
    s.add_argument("--frames", type=int, default=48)
    s.add_argument("--fps", type=int, default=24)
    s.add_argument("--side", choices=["right", "left"], default="right")
    s.add_argument("--no-mp4", action="store_true")
    s.set_defaults(fn=cmd_procedural_hand)
    # PH-G00…G07 fail-closed acceptance (issue #4); does not merge/release.
    s = sub.add_parser(
        "hand-gates",
        parents=[common],
        help="(hand integration) fail-closed G00–G07 gate checker; READY only with full evidence",
    )
    s.add_argument("--gate", choices=list("g00 g01 g02 g03 g04 g05 g06 g07".split()),
                   help="run a single gate (writes .qa/evidence/hand-integration/<gate>/result.json)")
    s.add_argument("--mode", choices=["ready", "production", "matrix"], default="ready",
                   help="aggregate mode (default: ready = READY_FOR_REVIEW technical gates)")
    s.add_argument("--allow-dirty", action="store_true", help="permit dirty tree (dev only)")
    s.add_argument("--private", action="store_true", help="write single-gate result under private evidence")
    s.add_argument("--out", help="write aggregate JSON to this path")
    s.set_defaults(fn=cmd_hand_gates)
    return ap


VOICE_SUBCOMMANDS = {"list", "show", "register", "audition", "approve", "synth", "-h", "--help"}
CLIP_STATUS_TOKENS = {"--status", "status"}


def _handle_clip(rest: list[str]) -> int:
    from .clip_bridge import find_podclip, run_podclip
    want_json = "--json" in rest
    if rest and set(rest).issubset(CLIP_STATUS_TOKENS | {"--json"}) and (set(rest) & CLIP_STATUS_TOKENS):
        info = find_podclip()
        ns = argparse.Namespace(cmd="clip", json=want_json)
        def _human(p):
            b = p["bridge"]
            if b["available"]:
                ver = f" {b['version']}" if b["version"] else ""
                return f"podclip available ({b['mode']}{ver}): {b['location']}"
            return f"podclip unavailable — {b['install_hint']}"
        return emit(ns, {"status": "ok", "bridge": info}, _human)
    try:
        return run_podclip(rest)
    except StoryPipeError as e:
        if want_json:
            print(json.dumps({"ok": False, "command": "clip", "engine_version": __version__,
                              "status": "failed", "error": e.as_dict()}, indent=2, default=str))
        else:
            print(f"error [{e.code}]: {e.message}", file=sys.stderr)
            if e.details:
                print(json.dumps(e.details, indent=2, default=str)[:4000], file=sys.stderr)
        return 1


def main(argv=None):
    ap = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "clip":
        return _handle_clip(argv[1:])
    if len(argv) >= 2 and argv[0] == "voice" and argv[1] not in VOICE_SUBCOMMANDS and not argv[1].startswith("-"):
        argv.insert(1, "synth")  # 0.1 compatibility: 'storypipe voice <episode>'
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except StoryPipeError as e:
        payload = {"status": "failed", "error": e.as_dict()}
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "command": args.cmd, "engine_version": __version__, **payload}, indent=2, default=str))
        else:
            print(f"error [{e.code}]: {e.message}", file=sys.stderr)
            if e.details:
                print(json.dumps(e.details, indent=2, default=str)[:4000], file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
