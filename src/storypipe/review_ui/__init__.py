"""Interactive HTML review UI: single-file export and local server for agent-first feedback.

This package provides two modes for reviewing StoryPipe runs:
1. `storypipe review export <run>` - Single-file HTML for mobile/chat
2. `storypipe review serve <run>` - Local server with live save to review_edits.json

The same frontend works in both modes, with commenting and patch export capabilities.
"""
from __future__ import annotations

from .extract import extract_run_data as extract_run_data
from .edits import (
    ReviewEdits as ReviewEdits,
    load_edits as load_edits,
    save_edits as save_edits,
)
from .template import render_html as render_html
from .server import serve_run as serve_run
from .cli import cmd_review_export as cmd_review_export, cmd_review_serve as cmd_review_serve
