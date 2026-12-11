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
    if cand.is_dir():
        return cand
    # episode id -> latest run
    ep_dir = proj.path("runs") / run
    raise StoryPipeError("UNKNOWN_RUN", f"run not found: {run} (pass a run directory or <episode>/<fingerprint>)")


# ---------------------------------------------------------------- commands
def cmd_version(args):
    return emit(args, {"status": "ok", "engine": engine_identity()},
                lambda p: f"storypipe {p['engine']['version']} ({p['engine']['git_commit'] or 'unknown commit'})")


def cmd_doctor(args):
    checks = {}
    for tool in ("ffmpeg", "ffprobe"):
        checks[tool] = bool(shutil.which(tool))
    for mod in ("cairosvg", "PIL", "numpy", "soundfile"):
        try:
            __import__(mod)
            checks[mod] = True
        except Exception:
            checks[mod] = False
    opt = {}
    for pkg in ("kokoro-onnx", "faster-whisper"):
        try:
            opt[pkg] = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            opt[pkg] = None
    proj = None
    try:
        p = _project(args)
        rh = p.tool("rhubarb")
        proj = {"root": str(p.root), "name": p.data["name"], "rhubarb": rh, "rhubarb_ok": bool(rh and Path(rh).is_file()),
                "font_ok": bool(p.data["captions"].get("font") and Path(p.data["captions"]["font"]).is_file())}
    except StoryPipeError as e:
        proj = {"error": e.message}
    status = "ok" if all(checks.values()) else "fail"
    return emit(args, {"status": status, "engine": engine_identity(), "required": checks, "optional": opt, "project": proj})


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
    if a == "import":
        r = lib.import_staged(Path(args.staged))
        lib.write_index()
        return emit(args, {"status": "ok", **r})
    raise StoryPipeError("USAGE", f"unknown assets subcommand {a}")


def _production(args, until=None, preview=False):
    from .produce import Production
    pr = Production(getattr(args, "project", "."), Path(args.episode), local_only=getattr(args, "local_only", True) or True, preview=preview,
                    argv=["storypipe"] + sys.argv[1:])
    res = pr.run(until=until)
    return emit(args, res, lambda r: "\n".join(f"{k}: {v}" for k, v in r.items() if v is not None))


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
    from .episode import validate_plan_doc
    from .importers import from_episode_v2, from_katulu_authoring_v1
    from .util import load_json, save_json
    src = load_json(Path(args.source))
    if args.format == "episode-v2":
        plan, report = from_episode_v2(src)
    else:
        if not args.episode:
            raise StoryPipeError("USAGE", "katulu-authoring-v1 needs --episode <episode.json> for the dialogue")
        plan, report = from_katulu_authoring_v1(src, load_json(Path(args.episode)))
    errs, _ = validate_plan_doc(plan)
    out = Path(args.out)
    if not errs:
        save_json(out, plan)
    return emit(args, {"status": "fail" if errs else "ok", "out": str(out) if not errs else None, "errors": errs, "import_report": report})


def cmd_preflight(args):
    from .episode import load_episode
    from .preflight import preflight
    from .util import save_json
    p, lib = _library(args)
    ep, _ = load_episode(Path(args.plan), p, lib)
    res = preflight(ep, p, lib)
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
    a.set_defaults(fn=cmd_assets)
    for name, until, hlp in (("validate", "validate", "validate episode + library"), ("plan", "plan", "director plan + coverage"),
                             ("voice", "voice", "synthesize/reuse line audio"), ("align", "align", "word timing + mouth cues"),
                             ("compile", "compile", "compile timeline"), ("preview", "storyboard", "storyboard preview (mid frame per shot)"),
                             ("render", "verify", "render + mix + encode + verify (no review)"), ("produce", None, "full production")):
        s = sub.add_parser(name, parents=[common], help=hlp)
        s.add_argument("episode")
        s.add_argument("--local-only", action="store_true", default=True, help="block remote/paid providers (default and enforced)")
        s.add_argument("--preview", action="store_true", help="half-resolution render")
        s.set_defaults(fn=cmd_stage(until))
    c = sub.add_parser("contract", parents=[common], help="production data contract: schemas, capabilities, validation")
    csub = c.add_subparsers(dest="contract_cmd", required=True)
    x = csub.add_parser("schema", parents=[nested]); x.add_argument("name", nargs="?")
    csub.add_parser("capabilities", parents=[nested])
    x = csub.add_parser("validate", parents=[nested]); x.add_argument("plan")
    c.set_defaults(fn=cmd_contract)
    x = sub.add_parser("import", parents=[common], help="convert an older/authoring format into an episode_plan v3")
    x.add_argument("source"); x.add_argument("--format", required=True, choices=["episode-v2", "katulu-authoring-v1"])
    x.add_argument("--episode", help="episode.json (v2) holding dialogue, for katulu-authoring-v1"); x.add_argument("--out", "-o", required=True)
    x.set_defaults(fn=cmd_import)
    x = sub.add_parser("preflight", parents=[common], help="per-asset readiness: approved|present|compatible|missing")
    x.add_argument("plan"); x.add_argument("--out"); x.set_defaults(fn=cmd_preflight)
    s = sub.add_parser("review", parents=[common], help="review packet of a run"); s.add_argument("run"); s.set_defaults(fn=cmd_review)
    s = sub.add_parser("log", parents=[common], help="execution log of a run"); s.add_argument("run")
    s.add_argument("--steps", action="store_true", help="include every step event"); s.add_argument("--stage")
    s.add_argument("--all", action="store_true", help="all invocations in the trace, not just the last")
    s.add_argument("--write-md", action="store_true", help="regenerate production_log.md")
    s.set_defaults(fn=cmd_log)
    return ap


def main(argv=None):
    ap = build_parser()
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
