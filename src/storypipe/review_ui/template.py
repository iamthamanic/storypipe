"""HTML template generation for the review UI.

Generates a single self-contained HTML file with embedded CSS and JavaScript
that works both as a static export and with the local review server.
"""
from __future__ import annotations

from typing import Any

from .assets import CSS, generate_script
from .edits import ReviewEdits


def _html_header(run_id: str) -> str:
    """Generate HTML header with meta tags and styles."""
    return f'''<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=yes">
<title>StoryPipe Review: {run_id}</title>
<style>{CSS}</style>
</head>
<body>
'''


def _html_app_shell(run_data: dict) -> str:
    """Generate the main app shell HTML structure."""
    run_id = run_data.get("run_id", "unknown")
    episode_id = run_data.get("episode_id", "")
    tl = run_data.get("timeline", {})
    total_frames = tl.get("total_frames", 0)
    fps = tl.get("fps", 12)
    duration_s = total_frames / fps if fps else 0

    return f'''
<div class="app">
  <header>
    <div>
      <h1>StoryPipe Review</h1>
      <div class="meta">Run: {run_id} | Episode: {episode_id} | {total_frames} frames @ {fps} fps ({duration_s:.1f}s)</div>
    </div>
    <div style="display:flex;gap:8px;">
      <button class="btn btn-secondary" onclick="showExportModal()">Änderungen für Agent kopieren</button>
    </div>
  </header>
  <main>
    <div class="stage-panel">
      <div class="stage-preview" id="stage-preview">
        <div style="text-align:center;color:var(--text-secondary);">
          <div style="font-size:3rem;margin-bottom:8px;">🎬</div>
          <div>Select a clip to preview</div>
        </div>
      </div>
      <div class="stage-controls">
        <span class="frame-info" id="frame-info">Frame: - / {total_frames}</span>
        <button class="btn btn-secondary" onclick="toggleLayerVisibility()">Toggle Layers</button>
      </div>
    </div>
    <div class="timeline-panel">
      <div class="timeline-header">
        <span class="playhead-time" id="playhead-time">00:00.00</span>
        <input type="range" id="timeline-scrub" min="0" max="{total_frames}" value="0" style="flex:1;">
      </div>
      <div class="timeline-scroll" id="timeline-tracks"></div>
      <div class="comment-panel" id="comment-panel">
        <div class="comment-header">
          <span>Comments (<span id="comment-count">0</span>)</span>
          <button class="btn btn-secondary" onclick="toggleComments()">Toggle</button>
        </div>
        <div class="comment-list" id="comment-list"></div>
        <div class="add-comment">
          <textarea id="new-comment-text" placeholder="Add a comment... (select an element first)"></textarea>
          <div class="add-comment-actions">
            <span id="comment-target" style="font-size:0.8rem;color:var(--text-secondary);flex:1;"></span>
            <button class="btn" onclick="addComment()">Add Comment</button>
          </div>
        </div>
      </div>
    </div>
  </main>
</div>
<div class="toast" id="toast"></div>
<div class="modal-overlay" id="export-modal" onclick="hideExportModal(event)">
  <div class="modal" onclick="event.stopPropagation()">
    <h3>Änderungen für Agent kopieren</h3>
    <p style="margin-bottom:12px;color:var(--text-secondary);font-size:0.9rem;">
      Copy this structured feedback block to share with an agent:
    </p>
    <pre id="export-content"></pre>
    <div style="margin-top:16px;display:flex;gap:8px;justify-content:flex-end;">
      <button class="btn btn-secondary" onclick="hideExportModal()">Close</button>
      <button class="btn" onclick="copyExport()">Copy to Clipboard</button>
    </div>
  </div>
</div>
'''


def render_html(
    run_data: dict[str, Any],
    edits: ReviewEdits | None = None,
    server_mode: bool = False,
) -> str:
    """Render the complete HTML for the review UI.

    Args:
        run_data: Extracted run data from extract_run_data()
        edits: Optional existing review edits
        server_mode: If True, enables live save to server

    Returns:
        Complete HTML string for the review UI.
    """
    if edits is None:
        edits = ReviewEdits(run_id=run_data.get("run_id", ""))

    run_id = run_data.get("run_id", "unknown")

    html = _html_header(run_id)
    html += _html_app_shell(run_data)
    html += f"<script>{generate_script(run_data, edits, server_mode)}</script>"
    html += "</body>\n</html>"

    return html
