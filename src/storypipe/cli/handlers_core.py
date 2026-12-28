"""Core CLI handlers: version, doctor, assets, validate, stage, contract, import, modes, preflight, review, trace."""
from __future__ import annotations

import json
import shutil
from importlib import metadata
from pathlib import Path

from ..buildinfo import engine_identity
from ..errors import StoryPipeError
from .common import _library, _production, _project, _resolve_run, emit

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
    from ..clip_bridge import find_podclip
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



def cmd_validate(args):
    """Read-only check of library + plan (+ localization). Creates no run directory (0.2.1); 'produce' still validates first."""
    from ..episode import load_episode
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
    from ..contract import SCHEMAS, capabilities, load_schema, schema_path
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
        from ..episode import validate_plan_doc
        from ..util import load_json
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
    from ..util import load_json, save_json
    out = Path(args.out)
    if args.format == "katulu-rig2-library":
        from ..rig2import import from_katulu_rig2_library
        report, notes = from_katulu_rig2_library(Path(args.source), out, rig_id=getattr(args, "rig_id", None))
        return emit(args, {"status": "ok", "out": str(out), "import_report": report, "notes": notes})
    from ..episode import validate_plan_doc
    from ..importers import from_episode_v2, from_katulu_authoring_v1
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
    from ..modes import list_modes
    info = list_modes()
    def _human(d):
        lines = [f"Default mode: {d['default']}"]
        for mid, spec in d["modes"].items():
            lines.append(f"  {mid}: {spec['label']} — {spec['description']}")
        return "\n".join(lines)
    return emit(args, {"status": "ok", **info}, _human)


def cmd_preflight(args):
    from ..episode import load_episode
    from ..preflight import preflight
    from ..util import save_json
    p, lib = _library(args)
    ep, warns = load_episode(Path(args.plan), p, lib, lang=args.lang)
    res = preflight(ep, p, lib, local_only=not args.allow_remote, allow_remote=args.allow_remote,
                    mode=getattr(args, "mode", None))
    res["plan_warnings"] = warns
    if args.out:
        save_json(Path(args.out), res)
    return emit(args, {"status": "ok" if res["render_ready"] else "fail", **res})


def cmd_review(args):
    """Review command dispatcher: show (default), export, or serve."""
    review_cmd = getattr(args, "review_cmd", None)
    # Handle subcommands
    if review_cmd == "export":
        from ..review_ui import cmd_review_export
        return cmd_review_export(args)
    if review_cmd == "serve":
        from ..review_ui import cmd_review_serve
        return cmd_review_serve(args)
    # Default: show review.json (original behavior or explicit 'show' subcommand)
    if review_cmd not in (None, "show"):
        raise StoryPipeError("USAGE", f"unknown review subcommand: {review_cmd}")
    # Need run arg for show
    if not hasattr(args, "run") or not args.run:
        raise StoryPipeError("USAGE", "review show requires a run argument")
    from ..util import load_json
    run = _resolve_run(args, args.run)
    rp = run / "review.json"
    if not rp.is_file():
        raise StoryPipeError("NO_REVIEW", f"{rp} missing; run 'storypipe produce' first")
    return emit(args, {"status": "ok", **load_json(rp)})


def cmd_compare_video(args):
    from ..splitscreen.deliver import side_by_side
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
    from ..animqa import analyze_run, regression_compare
    from ..util import load_json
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
    from ..produce import invocation_events
    from ..trace import read_trace, render_markdown, summarize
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
