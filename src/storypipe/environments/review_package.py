"""Downloadable HTML review package for environment renders + status matrix."""
from __future__ import annotations

import html
import json
from pathlib import Path

from ..util import save_json, utc_now
from .status import STATUS_VOCABULARY


def build_html_review_package(
    out_dir: Path,
    *,
    title: str,
    matrix: list[dict],
    render_paths: list[str],
    metrics: dict,
    sample_episode: dict | None = None,
) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    assets = out_dir / "renders"
    assets.mkdir(exist_ok=True)

    # Copy/symlink is caller's responsibility; we just reference relative paths copied in.
    cards = []
    for i, p in enumerate(render_paths):
        src = Path(p)
        if src.is_file():
            dest = assets / f"{i:02d}_{src.name}"
            dest.write_bytes(src.read_bytes())
            rel = f"renders/{dest.name}"
        else:
            rel = ""
        cards.append({"index": i, "src": rel, "orig": str(p), "exists": bool(rel)})

    matrix_path = out_dir / "status_matrix.json"
    save_json(matrix_path, {"schema": "storypipe.env_status_matrix/1", "utc": utc_now(),
                            "vocabulary": STATUS_VOCABULARY, "rows": matrix})
    save_json(out_dir / "metrics.json", metrics)
    if sample_episode:
        save_json(out_dir / "sample_episode.json", sample_episode)

    rows_html = "".join(
        f"<tr><td>{html.escape(str(r.get('id','')))}</td>"
        f"<td>{html.escape(str(r.get('layer','')))}</td>"
        f"<td><strong>{html.escape(str(r.get('status','')))}</strong></td>"
        f"<td>{html.escape(str(r.get('notes','')))}</td></tr>"
        for r in matrix
    )
    imgs = "".join(
        (f'<figure><img src="{html.escape(c["src"])}" alt="render {c["index"]}" loading="lazy"/>'
         f"<figcaption>#{c['index']}</figcaption></figure>")
        if c["exists"] else f"<figure><figcaption>missing #{c['index']}</figcaption></figure>"
        for c in cards
    )
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/>
<title>{html.escape(title)}</title>
<style>
body{{font-family:ui-sans-serif,system-ui,sans-serif;margin:24px;background:#1a1d1e;color:#e8eeef}}
h1,h2{{font-weight:600}} a{{color:#9ad}}
table{{border-collapse:collapse;width:100%;margin:16px 0}}
td,th{{border:1px solid #445;padding:8px;text-align:left}}
th{{background:#2a3032}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:12px}}
figure{{margin:0;background:#252a2b;padding:8px;border-radius:8px}}
img{{width:100%;height:auto;display:block;background:#111}}
code,pre{{background:#111;padding:2px 6px;border-radius:4px}}
.meta{{opacity:.85;font-size:14px}}
</style></head><body>
<h1>{html.escape(title)}</h1>
<p class="meta">Generated {html.escape(utc_now())}. Visual/creative approval is human-only.</p>
<h2>Metrics</h2>
<pre>{html.escape(json.dumps(metrics, indent=2))}</pre>
<h2>Status matrix</h2>
<table><thead><tr><th>ID</th><th>Layer</th><th>Status</th><th>Notes</th></tr></thead>
<tbody>{rows_html}</tbody></table>
<h2>Renders ({len(cards)})</h2>
<div class="grid">{imgs}</div>
</body></html>
"""
    index = out_dir / "index.html"
    index.write_text(page, encoding="utf-8")
    return {"index_html": str(index), "matrix": str(matrix_path), "render_count": len(cards), "out_dir": str(out_dir)}
