"""Structured execution trace: one JSON event per step in <run>/trace.jsonl, rendered to production_log.md.

Every step records: stage, step, module.function, engine version + git commit, inputs/params (hashes, not
secrets), reason (required | cache_hit | cache_miss | invalidated | fallback | skipped), duration, outputs
(path, sha256, bytes), status (ok | cached | warning | failed) and warnings.
"""
from __future__ import annotations

import json
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

from .buildinfo import engine_identity
from .util import file_record, utc_now


class Tracer:
    def __init__(self, path: Path | None, run_id: str = "", root: Path | None = None):
        self.path = Path(path) if path else None
        self.run_id = run_id
        self.root = root
        self.engine = engine_identity()
        self.events: list[dict] = []
        self._seq = 0
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, **ev):
        self._seq += 1
        ev = {"seq": self._seq, "utc": utc_now(), "run_id": self.run_id,
              "engine": {"version": self.engine["version"], "git_commit": self.engine["git_commit"]}, **ev}
        self.events.append(ev)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False, sort_keys=True, default=str) + "\n")
        return ev

    @contextmanager
    def step(self, stage: str, step: str, func, *, inputs=None, reason="required", params=None):
        """Context manager; the body may set rec['outputs'], rec['reason'], rec['status'], rec['warnings'], rec['result']."""
        fn = func if isinstance(func, str) else f"{func.__module__}.{func.__qualname__}"
        rec = {"outputs": [], "warnings": [], "reason": reason, "status": "ok", "result": None}
        t0 = time.perf_counter()
        try:
            yield rec
        except Exception as e:
            dur = round((time.perf_counter() - t0) * 1000, 2)
            err = e.as_dict() if hasattr(e, "as_dict") else {"code": type(e).__name__, "message": str(e)}
            self.emit(kind="step", stage=stage, step=step, function=fn, inputs=inputs or {}, params=params or {},
                      reason=rec["reason"], duration_ms=dur, outputs=self._outs(rec["outputs"]), status="failed",
                      warnings=rec["warnings"], error=err, traceback=traceback.format_exc(limit=6))
            raise
        dur = round((time.perf_counter() - t0) * 1000, 2)
        self.emit(kind="step", stage=stage, step=step, function=fn, inputs=inputs or {}, params=params or {},
                  reason=rec["reason"], duration_ms=dur, outputs=self._outs(rec["outputs"]),
                  status=rec["status"] if not rec["warnings"] or rec["status"] != "ok" else "warning",
                  warnings=rec["warnings"], result=rec["result"])

    def _outs(self, outs):
        res = []
        for o in outs:
            if isinstance(o, dict):
                res.append(o)
            else:
                res.append(file_record(Path(o), self.root))
        return res


def read_trace(path: Path) -> list[dict]:
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def summarize(events: list[dict]) -> dict:
    steps = [e for e in events if e.get("kind") == "step"]
    by_stage: dict = {}
    for e in steps:
        s = by_stage.setdefault(e["stage"], {"steps": 0, "duration_ms": 0.0, "cache_hits": 0, "cache_misses": 0,
                                              "failed": 0, "warnings": 0})
        s["steps"] += 1
        s["duration_ms"] = round(s["duration_ms"] + e["duration_ms"], 2)
        s["cache_hits"] += e["reason"] == "cache_hit"
        s["cache_misses"] += e["reason"] in ("cache_miss", "invalidated")
        s["failed"] += e["status"] == "failed"
        s["warnings"] += len(e.get("warnings") or [])
    run = next((e for e in events if e.get("kind") == "run_start"), {})
    end = next((e for e in reversed(events) if e.get("kind") == "run_end"), {})
    return {"run_id": run.get("run_id"), "command": run.get("command"), "engine": run.get("engine"),
            "status": end.get("status"), "total_steps": len(steps),
            "total_duration_ms": round(sum(e["duration_ms"] for e in steps), 2), "stages": by_stage,
            "failures": [{"stage": e["stage"], "step": e["step"], "error": e.get("error")} for e in steps if e["status"] == "failed"],
            "warnings": [{"stage": e["stage"], "step": e["step"], "warning": w} for e in steps for w in (e.get("warnings") or [])]}


def render_markdown(events: list[dict]) -> str:
    s = summarize(events)
    run = next((e for e in events if e.get("kind") == "run_start"), {})
    L = [f"# StoryPipe production log — run {s['run_id']}", "",
         f"- Command: `{' '.join(run.get('command') or [])}`",
         f"- Engine: storypipe {run.get('engine', {}).get('version')} @ {run.get('engine', {}).get('git_commit')}",
         f"- Started (UTC): {run.get('utc')}  ·  Final status: **{s['status']}**",
         f"- Steps: {s['total_steps']}  ·  Summed step time: {s['total_duration_ms'] / 1000:.2f} s", "",
         "## Stage summary", "", "| Stage | Steps | Time (s) | Cache hits | Misses/invalidated | Warnings | Failed |",
         "|---|---|---|---|---|---|---|"]
    for k, v in s["stages"].items():
        L.append(f"| {k} | {v['steps']} | {v['duration_ms'] / 1000:.2f} | {v['cache_hits']} | {v['cache_misses']} | {v['warnings']} | {v['failed']} |")
    L += ["", "## Steps", "", "| # | Stage | Step | Function | Reason | Status | ms | Outputs | Notes |", "|---|---|---|---|---|---|---|---|---|"]
    for e in events:
        if e.get("kind") != "step":
            continue
        outs = "; ".join(f"{o.get('path')} ({o.get('bytes', '?')} B, {str(o.get('sha256', ''))[:10]})" for o in e["outputs"][:3])
        if len(e["outputs"]) > 3:
            outs += f"; +{len(e['outputs']) - 3} more"
        notes = "; ".join(e.get("warnings") or [])
        if e.get("error"):
            notes = (notes + " ERROR: " + str(e["error"].get("message")))[:300]
        L.append(f"| {e['seq']} | {e['stage']} | {e['step']} | `{e['function']}` | {e['reason']} | {e['status']} | {e['duration_ms']:.0f} | {outs} | {notes} |")
    if s["warnings"]:
        L += ["", "## Warnings", ""] + [f"- [{w['stage']}/{w['step']}] {w['warning']}" for w in s["warnings"]]
    if s["failures"]:
        L += ["", "## Failures", ""] + [f"- [{x['stage']}/{x['step']}] {x['error']}" for x in s["failures"]]
    return "\n".join(L) + "\n"
