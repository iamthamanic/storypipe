"""Structured execution trace: JSONL events in <run>/trace.jsonl with a span tree.

Every event: event_id (run_id:seq, stable within the run), seq, utc, run_id, production_id, kind, source
('engine' = observed by StoryPipe, 'agent' = supplied by an external agent via 'storypipe trace annotate'),
span_id/parent_id (span tree: run -> stage -> step -> subprocess/asset/qa events) and step_id (stable across runs,
e.g. 'render.B01_S02'). Step end events (kind 'step') keep the 0.1 fields: stage, step, function, inputs, params,
reason (required | cache_hit | cache_miss | invalidated | forced | fallback | skipped), duration_ms, outputs
(path, sha256, bytes), status (ok | cached | warning | failed), warnings, plus CPU time and peak RSS.
All strings are redacted (storypipe.redact) before they are written.
"""
from __future__ import annotations

import json
import resource
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

from . import proc
from .buildinfo import engine_identity
from .redact import _env_secrets, redact
from .util import file_record, utc_now


def _usage():
    s = resource.getrusage(resource.RUSAGE_SELF)
    c = resource.getrusage(resource.RUSAGE_CHILDREN)
    return {"cpu_self_s": s.ru_utime + s.ru_stime, "cpu_children_s": c.ru_utime + c.ru_stime,
            "peak_rss_mb": round(max(s.ru_maxrss, c.ru_maxrss) / 1024, 1)}


class Tracer:
    def __init__(self, path: Path | None, run_id: str = "", root: Path | None = None, production_id: str | None = None):
        self.path = Path(path) if path else None
        self.run_id = run_id
        self.production_id = production_id
        self.root = root
        self.engine = engine_identity()
        self.events: list[dict] = []
        self._seq = 0
        self._stack: list[str] = []
        self._env_secrets = _env_secrets()
        self._token = None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------- plumbing
    def activate(self):
        self._token = proc.CURRENT.set(self)
        return self

    def deactivate(self):
        if self._token is not None:
            proc.CURRENT.reset(self._token)
            self._token = None

    @property
    def current_span(self):
        return self._stack[-1] if self._stack else None

    def emit(self, **ev):
        self._seq += 1
        eid = f"{self.run_id}:{self._seq:06d}"
        base = {"event_id": eid, "seq": self._seq, "utc": utc_now(), "run_id": self.run_id, "production_id": self.production_id,
                "source": "engine", "parent_id": self.current_span,
                "engine": {"version": self.engine["version"], "git_commit": self.engine["git_commit"]}}
        base.update(ev)
        base.setdefault("span_id", None)
        if base["span_id"] == "__self__":  # span start events open a span named by their own event id
            base["span_id"] = eid
        ev = redact(base, self._env_secrets)
        self.events.append(ev)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False, sort_keys=True, default=str) + "\n")
        return ev

    # ------------------------------------------------------------- spans
    @contextmanager
    def span(self, stage: str, kind: str = "stage", **attrs):
        """Stage-level span: <kind>_start / <kind>_end events; children point at it via parent_id."""
        start = self.emit(kind=f"{kind}_start", stage=stage, step_id=stage, span_id="__self__", **attrs)
        sid = start["event_id"]
        self._stack.append(sid)
        t0, u0 = time.perf_counter(), _usage()
        rec = {"status": "ok", "result": None}
        try:
            yield rec
        except BaseException as e:
            self._stack.pop()
            self.emit(kind=f"{kind}_end", stage=stage, step_id=stage, span_id=sid, status="failed",
                      duration_ms=round((time.perf_counter() - t0) * 1000, 2), usage=self._delta(u0),
                      error=e.as_dict() if hasattr(e, "as_dict") else {"code": type(e).__name__, "message": str(e)})
            raise
        self._stack.pop()
        self.emit(kind=f"{kind}_end", stage=stage, step_id=stage, span_id=sid, status=rec["status"],
                  duration_ms=round((time.perf_counter() - t0) * 1000, 2), usage=self._delta(u0), result=rec["result"])

    def _delta(self, u0):
        u1 = _usage()
        return {"cpu_self_s": round(u1["cpu_self_s"] - u0["cpu_self_s"], 3),
                "cpu_children_s": round(u1["cpu_children_s"] - u0["cpu_children_s"], 3), "peak_rss_mb": u1["peak_rss_mb"]}

    @contextmanager
    def step(self, stage: str, step: str, func, *, inputs=None, reason="required", params=None):
        """Step span. The body may set rec['outputs'|'reason'|'status'|'warnings'|'result'|'retries'|'corrections']."""
        fn = func if isinstance(func, str) else f"{func.__module__}.{func.__qualname__}"
        start = self.emit(kind="step_start", stage=stage, step=step, step_id=f"{stage}.{step}", function=fn, span_id="__self__")
        sid = start["event_id"]
        self._stack.append(sid)
        rec = {"outputs": [], "warnings": [], "reason": reason, "status": "ok", "result": None, "params": None}
        t0, u0 = time.perf_counter(), _usage()
        try:
            yield rec
        except BaseException as e:
            self._stack.pop()
            dur = round((time.perf_counter() - t0) * 1000, 2)
            err = e.as_dict() if hasattr(e, "as_dict") else {"code": type(e).__name__, "message": str(e)}
            self.emit(kind="step", stage=stage, step=step, step_id=f"{stage}.{step}", span_id=sid, function=fn,
                      inputs=inputs or {}, params=rec["params"] or params or {}, reason=rec["reason"], duration_ms=dur,
                      outputs=self._outs(rec["outputs"]), status="failed", warnings=rec["warnings"], error=err,
                      traceback=traceback.format_exc(limit=8), usage=self._delta(u0))
            self.emit(kind="error", stage=stage, step=step, step_id=f"{stage}.{step}", error=err)
            raise
        self._stack.pop()
        dur = round((time.perf_counter() - t0) * 1000, 2)
        self.emit(kind="step", stage=stage, step=step, step_id=f"{stage}.{step}", span_id=sid, function=fn,
                  inputs=inputs or {}, params=rec["params"] or params or {}, reason=rec["reason"], duration_ms=dur,
                  outputs=self._outs(rec["outputs"]), usage=self._delta(u0),
                  status=rec["status"] if not rec["warnings"] or rec["status"] != "ok" else "warning",
                  warnings=rec["warnings"], result=rec["result"])
        for w in rec["warnings"]:
            self.emit(kind="warning", stage=stage, step=step, step_id=f"{stage}.{step}", message=w)

    def _outs(self, outs):
        res = []
        for o in outs:
            res.append(o if isinstance(o, dict) else file_record(Path(o), self.root))
        return res

    # ------------------------------------------------------------- typed events
    def asset_use(self, aid, entry):
        self.emit(kind="asset_use", asset_id=aid, version=entry.get("version"), sha256=entry.get("sha256"), status=entry.get("status"))

    def qa(self, check_id, status, **detail):
        self.emit(kind="qa_check", check_id=check_id, status=status, **detail)


def read_trace(path: Path) -> list[dict]:
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def summarize(events: list[dict]) -> dict:
    steps = [e for e in events if e.get("kind") == "step"]
    by_stage: dict = {}
    for e in steps:
        s = by_stage.setdefault(e["stage"], {"steps": 0, "duration_ms": 0.0, "cache_hits": 0, "cache_misses": 0,
                                              "forced": 0, "failed": 0, "warnings": 0})
        s["steps"] += 1
        s["duration_ms"] = round(s["duration_ms"] + e["duration_ms"], 2)
        s["cache_hits"] += e["reason"] == "cache_hit"
        s["cache_misses"] += e["reason"] in ("cache_miss", "invalidated")
        s["forced"] = s.get("forced", 0) + (e["reason"] == "forced")
        s["failed"] += e["status"] == "failed"
        s["warnings"] += len(e.get("warnings") or [])
    run = next((e for e in events if e.get("kind") == "run_start"), {})
    end = next((e for e in reversed(events) if e.get("kind") == "run_end"), {})
    return {"run_id": run.get("run_id"), "production_id": run.get("production_id"), "command": run.get("command"),
            "engine": run.get("engine"), "status": end.get("status"), "total_steps": len(steps),
            "total_duration_ms": round(sum(e["duration_ms"] for e in steps), 2), "stages": by_stage,
            "usage": end.get("usage"), "cost": end.get("cost"),
            "subprocess_calls": sum(1 for e in events if e.get("kind") == "subprocess"),
            "agent_events": sum(1 for e in events if e.get("source") == "agent"),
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
         "## Stage summary", "", "| Stage | Steps | Time (s) | Cache hits | Misses/invalidated | Forced | Warnings | Failed |",
         "|---|---|---|---|---|---|---|---|"]
    for k, v in s["stages"].items():
        L.append(f"| {k} | {v['steps']} | {v['duration_ms'] / 1000:.2f} | {v['cache_hits']} | {v['cache_misses']} | {v.get('forced', 0)} | {v['warnings']} | {v['failed']} |")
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
