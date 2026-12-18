#!/usr/bin/env python3
"""Build downloadable envlib review pack under ~/Downloads/storypipe/envlib_<stamp>/"""
from __future__ import annotations

import argparse
import html
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from storypipe.environments.service import EnvironmentService
from storypipe.project import Project


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=".")
    args = ap.parse_args()
    project = Project.load(args.project)
    svc = EnvironmentService(project)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = Path.home() / "Downloads" / "storypipe" / f"envlib_{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    reg = svc.store.registry
    stats = {
        "sources": len(reg.get("sources", {})),
        "assets": len(reg.get("assets", {})),
        "templates": len(reg.get("templates", {})),
        "locations": len(reg.get("locations", {})),
    }
    render_dir = project.path("cache") / "env" / "reference_renders"
    if render_dir.is_dir():
        shutil.copytree(render_dir, out / "renders", dirs_exist_ok=True)
    else:
        (out / "renders").mkdir(exist_ok=True)
    (out / "registry.json").write_text(json.dumps(reg, indent=2), encoding="utf-8")
    (out / "stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    rows = "".join(f"<tr><td>{html.escape(k)}</td><td>{v}</td></tr>" for k, v in stats.items())
    imgs = ""
    for png in sorted((out / "renders").glob("*.png"))[:48]:
        rel = png.relative_to(out)
        imgs += f'<figure><img src="{rel.as_posix()}" width="270"/><figcaption>{html.escape(png.name)}</figcaption></figure>'
    (out / "index.html").write_text(
        f"""<!DOCTYPE html><html><head><meta charset="utf-8"/><title>StoryPipe EnvLib {stamp}</title>
        <style>body{{font-family:system-ui;margin:1rem}}figure{{display:inline-block;margin:4px}}</style></head>
        <body><h1>Environment Library Review — {stamp}</h1><table>{rows}</table><h2>Renders</h2>{imgs}</body></html>""",
        encoding="utf-8",
    )
    print(out)


if __name__ == "__main__":
    main()