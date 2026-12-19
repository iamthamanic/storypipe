"""Model-free EP001 r4 + Benchmark F rerender regressions against the AQF tip."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("DYLD_FALLBACK_LIBRARY_PATH", "/opt/homebrew/lib")

SP = Path("/Users/halteverbotsocialmacpro/Desktop/arsvivai/2-DEV-PROJEKTE/storypipe-aqf")
EV = Path("/Users/halteverbotsocialmacpro/storypipe-private/evidence/series")
OUT = Path("/Users/halteverbotsocialmacpro/storypipe-private/evidence-0.8.1-rig2/docs")

sys.path.insert(0, str(SP / "src"))


def main() -> int:
    from storypipe.cli import main as cli_main

    results = {}
    parents = {
        "001": "001/R20261212T021019Z-fb855e",
        "BENCH_F": "BENCH_F/R20261212T005315Z-1bf149",
    }
    for ep, parent in parents.items():
        run = EV / "runs" / parent
        print(f"=== rerender {ep} from {run} ===", flush=True)
        argv = ["storypipe", "--project", str(EV), "rerender", str(run), "--stage", "render", "--json"]
        old = sys.argv
        try:
            sys.argv = argv
            # CLI writes JSON to stdout when --json; capture via subprocess instead for reliability.
        finally:
            sys.argv = old
        import subprocess
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SP / "src") + os.pathsep + env.get("PYTHONPATH", "")
        env["DYLD_FALLBACK_LIBRARY_PATH"] = "/opt/homebrew/lib"
        proc = subprocess.run(
            [sys.executable, "-m", "storypipe", "--project", str(EV), "rerender", str(run),
             "--stage", "render", "--json"],
            cwd=str(SP), env=env, capture_output=True, text=True,
        )
        out_path = OUT / f"{ep.lower()}_rerender_tip.json"
        err_path = OUT / f"{ep.lower()}_rerender_tip.err"
        err_path.write_text(proc.stderr or "")
        text = (proc.stdout or "").strip().splitlines()
        payload = None
        for line in reversed(text):
            line = line.strip()
            if line.startswith("{"):
                try:
                    payload = json.loads(line)
                    break
                except json.JSONDecodeError:
                    continue
        if payload is None:
            payload = {"ok": False, "stdout": proc.stdout[-2000:], "stderr": (proc.stderr or "")[-2000:],
                       "returncode": proc.returncode}
        out_path.write_text(json.dumps(payload, indent=2))
        results[ep] = {"ok": bool(payload.get("ok")), "run": payload.get("run"), "returncode": proc.returncode}
        print(json.dumps(results[ep], indent=2), flush=True)

    summary = {"ok": all(v["ok"] for v in results.values()), "results": results}
    (OUT / "aqf_tip_rerender_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2), flush=True)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
