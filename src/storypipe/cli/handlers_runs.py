"""Run-level CLI handlers: inspect, diagnose, compare, replay, rerender, trace."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from ..errors import StoryPipeError
from .common import _project, _resolve_run, _try_project, emit


def cmd_inspect(args):
    from ..runs import inspect_run
    return emit(args, {"status": "ok", **inspect_run(_resolve_run(args, args.run), _try_project(args))})


def cmd_diagnose(args):
    from ..runs import diagnose_run
    return emit(args, {"status": "ok", **diagnose_run(_resolve_run(args, args.run), _try_project(args))})


def cmd_compare(args):
    from ..runs import compare_runs
    return emit(args, {"status": "ok", **compare_runs(_resolve_run(args, args.run_a), _resolve_run(args, args.run_b))})


def cmd_replay(args):
    from ..runs import replay
    res = replay(_resolve_run(args, args.run), args.project, argv=["storypipe"] + sys.argv[1:], keep_cache=args.keep_cache)
    if res["status"] == "ok" and not res["identical"]:
        res["status"] = "fail"
    return emit(args, res)


def cmd_rerender(args):
    from ..runs import rerender
    if not args.shot and not args.stage:
        raise StoryPipeError("USAGE", "rerender needs --shot and/or --stage")
    return emit(args, rerender(_resolve_run(args, args.run), args.project, shots=args.shot or [], stages=args.stage or [],
                               argv=["storypipe"] + sys.argv[1:], current_inputs=args.current_inputs))


def cmd_trace(args):
    from ..runs import annotate, annotations_dir
    data = json.loads(args.data) if args.data else None
    if args.run:
        run = _resolve_run(args, args.run)
        target = annotations_dir(run) / f"{run.name}.jsonl"
    elif args.plan:
        from ..localize import base_language
        from ..produce import production_id
        from ..util import load_json
        p = _project(args)
        ep = load_json(Path(args.plan))
        pid = production_id(p, ep["episode_id"], args.lang or base_language(ep), args.preview)
        target = p.opt_path("decisions", "decisions") / f"{pid}.jsonl"
    else:
        raise StoryPipeError("USAGE", "trace annotate needs --run or --plan")
    return emit(args, {"status": "ok", "annotation": annotate(target, args.kind, args.message, args.actor, args.rationale, data),
                       "note": "agent-supplied; recorded separately from engine-observed events"})
