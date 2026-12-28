"""CLI handlers for review export and serve commands.

Integrates with the main storypipe CLI to provide:
- `storypipe review export <run>` - Single-file HTML export
- `storypipe review serve <run>` - Local server with live edit persistence
"""
from __future__ import annotations

from pathlib import Path

from ..errors import StoryPipeError
from .edits import load_edits
from .extract import extract_run_data
from .server import serve_run
from .template import render_html


def _resolve_run_and_project(args, run_path: str) -> tuple[Path, Path | None]:
    """Resolve run directory and project root from CLI args."""
    run = Path(run_path)
    project_root = None

    if run.is_dir() and (run / "trace.jsonl").is_file():
        run = run.resolve()
    else:
        # Try to resolve via project
        from ..project import Project
        try:
            proj = Project.load(getattr(args, "project", "."))
            project_root = proj.root
            runs_dir = proj.path("runs")
            cand = runs_dir / run_path
            if cand.is_dir() and (cand / "trace.jsonl").is_file():
                run = cand
            else:
                # Try episode/run format
                ep, _, which = run_path.partition("/")
                ep_dir = runs_dir / ep
                if which in ("", "latest") and ep_dir.is_dir():
                    runs = sorted(
                        (d for d in ep_dir.iterdir()
                         if d.is_dir() and d.name.startswith("R") and (d / "trace.jsonl").is_file()),
                        key=lambda d: d.name
                    )
                    if runs:
                        run = runs[-1]
        except StoryPipeError:
            pass

    if not run.is_dir() or not (run / "trace.jsonl").is_file():
        raise StoryPipeError("UNKNOWN_RUN", f"Run not found: {run_path}")

    return run, project_root


def cmd_review_export(args) -> int:
    """Handle `storypipe review export <run>` command.

    Generates a single self-contained HTML file for review.
    """
    from ..cli.common import emit

    run, project_root = _resolve_run_and_project(args, args.run)

    # Extract run data
    run_data = extract_run_data(run, project_root)

    # Load existing edits if any
    edits = load_edits(run)

    # Generate HTML
    html = render_html(run_data, edits, server_mode=False)

    # Determine output path
    if args.out:
        out_path = Path(args.out)
    else:
        out_path = run / "review_ui.html"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")

    result = {
        "status": "ok",
        "run": str(run),
        "output": str(out_path),
        "size_bytes": out_path.stat().st_size,
        "comments": len(edits.comments),
    }

    def _human(p):
        return f"Review HTML exported to: {p['output']} ({p['size_bytes']} bytes, {p['comments']} existing comments)"

    return emit(args, result, _human)


def cmd_review_serve(args) -> int:
    """Handle `storypipe review serve <run>` command.

    Starts a local HTTP server with live edit persistence.
    """
    from ..cli.common import emit

    run, project_root = _resolve_run_and_project(args, args.run)
    port = getattr(args, "port", 8787)
    no_browser = getattr(args, "no_browser", False)

    # For JSON output mode, just return info without blocking
    if getattr(args, "json", False):
        result = {
            "status": "ok",
            "run": str(run),
            "port": port,
            "url": f"http://127.0.0.1:{port}/",
            "edits_file": str(run / "review_edits.json"),
            "note": "Server would start in non-JSON mode",
        }
        return emit(args, result)

    # Start server (blocks until Ctrl+C)
    try:
        serve_run(
            run,
            project_root=project_root,
            port=port,
            open_browser=not no_browser,
        )
    except KeyboardInterrupt:
        pass

    return 0
