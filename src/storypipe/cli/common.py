"""Shared CLI output, project/library loading, and run resolution helpers."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .. import __version__
from ..errors import StoryPipeError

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
    from ..project import Project
    return Project.load(getattr(args, "project", "."))


def _library(args):
    from ..library import Library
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



def _production(args, until=None, preview=False):
    from ..produce import Production
    allow = getattr(args, "allow_remote", False)
    pr = Production(getattr(args, "project", "."), Path(args.episode), local_only=not allow, preview=preview,
                    argv=["storypipe"] + sys.argv[1:], lang=getattr(args, "lang", None), allow_remote=allow,
                    review_profile="draft" if getattr(args, "draft", False) else "final",
                    mode=getattr(args, "mode", None))
    res = pr.run(until=until)
    return emit(args, res, lambda r: "\n".join(f"{k}: {v}" for k, v in r.items() if v is not None))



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
