"""Cold / warm / delta benchmark of a model-free rerender (FR-028). Usage:

    python scripts/bench_pipeline.py --project <series> --parent <run dir> --reps 3 --out bench.csv [--delta-plan <plan>]
        [--profile final|draft]

cold  = empty frame + QA caches (voice / align / timeline seeded from the parent, never re-synthesised)
warm  = same inputs again (caches hot)
delta = --current-inputs with --delta-plan swapped in for the parent's plan (one direction change), caches hot
Each run is a new immutable run; the cache directories moved aside for a cold run are restored afterwards. One CSV row per run:
wall / CPU seconds (this process + children), peak RSS, seconds per stage and for the render and visibility steps, frames
rendered vs reused, QA cache hits / misses. Numbers are raw; no extrapolation to other machines or episodes."""
from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import resource
import shutil
import sys
import time
from pathlib import Path


def stage_seconds(run: Path) -> dict:
    from storypipe.trace import read_trace
    ev = read_trace(run / "trace.jsonl")
    out, rendered, reused, qa = {}, 0, 0, {}
    for e in ev:
        if e.get("kind") in ("stage_end", "step") and e.get("duration_ms") is not None:
            key = e["stage"] if e["kind"] == "stage_end" else f"{e['stage']}.{e.get('step')}"
            if e["kind"] == "stage_end" or e.get("step") in ("action_coverage_visible", "transcript_whisper"):
                out[key] = round(out.get(key, 0.0) + float(e["duration_ms"]) / 1000, 3)
        if e.get("kind") == "step" and e.get("stage") == "render":
            res = e.get("result") or {}
            rendered += int(res.get("rendered") or 0)
            reused += int(res.get("reused") or 0)
        if e.get("code") == "QA_VISIBILITY_CACHE":
            qa = {k: e.get(k) for k in ("hits", "misses", "corrupt")}
    return {"stages": out, "frames_rendered": rendered, "frames_reused": reused, "qa_cache": qa}


def one(kind: str, project: Path, parent: Path, plan_swap: Path | None, profile: str) -> dict:
    from storypipe.runs import rerender
    import storypipe.produce as P
    moved = []
    if kind == "cold":
        for sub in ("frames", "qa"):
            d = project / "cache" / sub
            if d.exists():
                bak = d.with_name(f"{sub}.bench_{os.getpid()}_{time.time_ns()}")
                d.rename(bak)
                moved.append((d, bak))
    ep_rel = json.loads((parent / "inputs" / "inputs.json").read_text())["episode"]
    ep_path, orig = project / ep_rel, None
    if plan_swap:
        orig = ep_path.read_bytes()
        shutil.copyfile(plan_swap, ep_path)
    orig_init = P.Production.__init__

    import inspect
    takes_profile = "review_profile" in inspect.signature(orig_init).parameters  # engines before 0.8 have no profiles

    def init(self, *a, **k):  # the profile is a Production option; rerender() keeps its own defaults otherwise
        if takes_profile:
            k.setdefault("review_profile", profile)
        elif profile != "final":
            raise SystemExit("this engine has no review profiles")
        orig_init(self, *a, **k)
    P.Production.__init__ = init
    r0, c0 = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    t0 = time.perf_counter()
    try:
        res = rerender(parent, project, stages=["render"], current_inputs=bool(plan_swap) or kind == "delta")
    finally:
        P.Production.__init__ = orig_init
        if orig is not None:
            ep_path.write_bytes(orig)
        for d, bak in moved:
            if d.exists():
                shutil.rmtree(d)
            bak.rename(d)
    wall = time.perf_counter() - t0
    r1, c1 = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu = (r1.ru_utime + r1.ru_stime - r0.ru_utime - r0.ru_stime) + (c1.ru_utime + c1.ru_stime - c0.ru_utime - c0.ru_stime)
    unit = (1024 * 1024) if sys.platform == "darwin" else 1024  # macOS reports bytes, Linux KiB
    rss_mb = max(r1.ru_maxrss, c1.ru_maxrss) / unit
    self_mb, child_mb = r1.ru_maxrss / unit, c1.ru_maxrss / unit  # lifetime maxima (this process / largest child)
    if res.get("status") != "ok":
        raise SystemExit(f"{kind}: {res.get('error')}")
    info = stage_seconds(Path(res["run"]))
    return {"kind": kind, "run": res["run"], "wall_s": round(wall, 3), "cpu_s": round(cpu, 3), "peak_rss_mb": round(rss_mb, 1),
            "self_rss_mb": round(self_mb, 1), "child_rss_mb": round(child_mb, 1), **info}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--parent", required=True)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--out", required=True)
    ap.add_argument("--delta-plan")
    ap.add_argument("--profile", default="final", choices=["final", "draft"])
    a = ap.parse_args(argv)
    project, parent = Path(a.project).resolve(), Path(a.parent).resolve()
    rows = []
    kinds = ["cold", "warm"] + (["delta"] if a.delta_plan else [])
    for i in range(a.reps):
        for kind in kinds:
            r = one(kind, project, parent, Path(a.delta_plan).resolve() if kind == "delta" else None, a.profile)
            r["rep"] = i + 1
            rows.append(r)
            print(json.dumps({k: r[k] for k in ("kind", "rep", "wall_s", "cpu_s", "peak_rss_mb", "self_rss_mb", "child_rss_mb", "frames_rendered", "qa_cache")}), flush=True)
    from importlib import metadata
    env = {"python": platform.python_version(), "machine": platform.machine(), "system": platform.platform(),
           "cpu_count": os.cpu_count(), "cairosvg": metadata.version("cairosvg"), "pillow": metadata.version("pillow"),
           "storypipe": metadata.version("storypipe"), "profile": a.profile}
    stage_keys = sorted({k for r in rows for k in r["stages"]})
    with open(a.out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["kind", "rep", "wall_s", "cpu_s", "peak_rss_mb", "frames_rendered", "frames_reused", "qa_hits", "qa_misses"] + stage_keys + ["run"])
        for r in rows:
            w.writerow([r["kind"], r["rep"], r["wall_s"], r["cpu_s"], r["peak_rss_mb"], r["frames_rendered"], r["frames_reused"],
                        r["qa_cache"].get("hits"), r["qa_cache"].get("misses")] + [r["stages"].get(k) for k in stage_keys] + [r["run"]])
    Path(a.out).with_suffix(".env.json").write_text(json.dumps(env, indent=1))
    med = {}
    for kind in kinds:
        vals = sorted(r["wall_s"] for r in rows if r["kind"] == kind)
        med[kind] = vals[len(vals) // 2]
    print(json.dumps({"median_wall_s": med, "env": env}))


if __name__ == "__main__":
    main()
