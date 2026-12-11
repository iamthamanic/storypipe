"""Traced subprocess calls. Every engine tool call (ffmpeg, ffprobe, rhubarb, git) goes through run()/record(),
so the active Tracer records argv (redacted), return code, duration, child CPU time and stderr tail."""
from __future__ import annotations

import contextvars
import resource
import subprocess
import time

CURRENT = contextvars.ContextVar("storypipe_tracer", default=None)


def _child_cpu():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


def record(argv, returncode, duration_s, cpu_s=None, stderr=None, note=None):
    tr = CURRENT.get()
    if tr is None:
        return
    err = stderr.decode(errors="replace") if isinstance(stderr, (bytes, bytearray)) else (stderr or "")
    tr.emit(kind="subprocess", tool=str(argv[0]).split("/")[-1], argv=[str(a) for a in argv], returncode=returncode,
            duration_ms=round(duration_s * 1000, 2), child_cpu_s=None if cpu_s is None else round(cpu_s, 3),
            stderr_tail=err[-600:] if returncode else err[-200:], note=note)


def run(argv, **kw):
    t0, c0 = time.perf_counter(), _child_cpu()
    try:
        p = subprocess.run(argv, **kw)
    except Exception as e:
        record(argv, None, time.perf_counter() - t0, _child_cpu() - c0, str(e), note="spawn failed")
        raise
    record(argv, p.returncode, time.perf_counter() - t0, _child_cpu() - c0, p.stderr if kw.get("capture_output") or kw.get("stderr") else None)
    return p
