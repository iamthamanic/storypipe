"""CSS styles for the review UI."""
from __future__ import annotations


CSS = '''
:root {
  --bg-dark: #1a1a1e;
  --bg-panel: #252529;
  --bg-track: #2a2a2f;
  --text-primary: #e8e8e8;
  --text-secondary: #a0a0a0;
  --accent: #4a9eff;
  --accent-hover: #6ab0ff;
  --voice-track: #3d6b4f;
  --char-track: #5a4a6b;
  --prop-track: #6b5a3d;
  --bg-track-color: #3d5a6b;
  --event-color: #6b3d5a;
  --border: #3a3a40;
  --comment-bg: #2d2d35;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  background: var(--bg-dark);
  color: var(--text-primary);
  line-height: 1.4;
  min-height: 100vh;
}
.app { display: flex; flex-direction: column; height: 100vh; }
header {
  background: var(--bg-panel);
  padding: 12px 16px;
  border-bottom: 1px solid var(--border);
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
header h1 { font-size: 1.1rem; font-weight: 600; }
header .meta { font-size: 0.85rem; color: var(--text-secondary); }
.btn {
  background: var(--accent);
  color: white;
  border: none;
  padding: 8px 16px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 0.9rem;
  font-weight: 500;
  transition: background 0.15s;
}
.btn:hover { background: var(--accent-hover); }
.btn:active { transform: scale(0.98); }
.btn-secondary {
  background: var(--bg-track);
  border: 1px solid var(--border);
}
.btn-secondary:hover { background: #3a3a40; }
main { display: flex; flex: 1; overflow: hidden; }
@media (max-width: 768px) {
  main { flex-direction: column; }
}
.stage-panel {
  flex: 0 0 40%;
  min-width: 300px;
  background: var(--bg-panel);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
}
@media (max-width: 768px) {
  .stage-panel { flex: 0 0 50vh; min-width: 100%; border-right: none; border-bottom: 1px solid var(--border); }
}
.stage-preview {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  background: #121215;
  overflow: hidden;
}
.stage-preview svg, .stage-preview img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
}
.stage-controls {
  padding: 12px;
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  border-top: 1px solid var(--border);
}
.frame-info {
  font-size: 0.85rem;
  color: var(--text-secondary);
  padding: 8px 12px;
  background: var(--bg-track);
  border-radius: 4px;
}
.timeline-panel {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.timeline-header {
  padding: 12px 16px;
  background: var(--bg-panel);
  border-bottom: 1px solid var(--border);
  display: flex;
  gap: 12px;
  align-items: center;
}
.playhead-time {
  font-family: monospace;
  font-size: 1rem;
  color: var(--accent);
  min-width: 80px;
}
.timeline-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 8px 0;
}
.track {
  margin: 4px 12px;
  background: var(--bg-track);
  border-radius: 6px;
  overflow: hidden;
}
.track-header {
  padding: 8px 12px;
  background: var(--bg-panel);
  display: flex;
  justify-content: space-between;
  align-items: center;
  cursor: pointer;
  user-select: none;
}
.track-header:hover { background: #2d2d32; }
.track-label { font-size: 0.85rem; font-weight: 500; display: flex; align-items: center; gap: 8px; }
.track-type {
  font-size: 0.7rem;
  padding: 2px 6px;
  border-radius: 3px;
  text-transform: uppercase;
}
.track-type.voice { background: var(--voice-track); }
.track-type.character { background: var(--char-track); }
.track-type.prop { background: var(--prop-track); }
.track-type.background { background: var(--bg-track-color); }
.track-type.event { background: var(--event-color); }
.track-content { padding: 8px 12px; }
.clips-row {
  height: 32px;
  background: rgba(0,0,0,0.2);
  border-radius: 4px;
  position: relative;
  margin: 4px 0;
  overflow: hidden;
}
.clip {
  position: absolute;
  height: 100%;
  border-radius: 3px;
  display: flex;
  align-items: center;
  padding: 0 8px;
  font-size: 0.75rem;
  cursor: pointer;
  transition: filter 0.15s;
  overflow: hidden;
  white-space: nowrap;
}
.clip:hover { filter: brightness(1.2); }
.clip.voice { background: var(--voice-track); }
.clip.character { background: var(--char-track); }
.clip.prop { background: var(--prop-track); }
.clip.background { background: var(--bg-track-color); }
.clip.event { background: var(--event-color); }
.clip.selected { outline: 2px solid var(--accent); outline-offset: 1px; }
.drilldown {
  background: var(--comment-bg);
  padding: 12px;
  margin-top: 8px;
  border-radius: 6px;
  font-size: 0.85rem;
}
.drilldown h4 { margin-bottom: 8px; color: var(--accent); }
.drilldown-row { display: flex; gap: 8px; padding: 4px 0; border-bottom: 1px solid var(--border); }
.drilldown-row:last-child { border: none; }
.drilldown-label { color: var(--text-secondary); min-width: 100px; }
.comment-panel {
  background: var(--bg-panel);
  border-top: 1px solid var(--border);
  max-height: 40vh;
  overflow-y: auto;
}
.comment-header {
  padding: 12px 16px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  border-bottom: 1px solid var(--border);
  position: sticky;
  top: 0;
  background: var(--bg-panel);
}
.comment-list { padding: 8px 16px; }
.comment {
  background: var(--comment-bg);
  padding: 10px 12px;
  border-radius: 6px;
  margin: 8px 0;
}
.comment-address {
  font-size: 0.75rem;
  color: var(--accent);
  font-family: monospace;
  margin-bottom: 4px;
}
.comment-text { font-size: 0.9rem; margin-bottom: 6px; }
.comment-meta { font-size: 0.75rem; color: var(--text-secondary); display: flex; gap: 12px; }
.comment-actions { display: flex; gap: 8px; margin-top: 8px; }
.comment-actions button {
  font-size: 0.75rem;
  padding: 4px 8px;
  background: var(--bg-track);
  border: 1px solid var(--border);
  color: var(--text-primary);
  border-radius: 4px;
  cursor: pointer;
}
.comment-actions button:hover { background: #3a3a40; }
.add-comment {
  padding: 12px 16px;
  border-top: 1px solid var(--border);
}
.add-comment textarea {
  width: 100%;
  background: var(--bg-track);
  border: 1px solid var(--border);
  color: var(--text-primary);
  padding: 10px;
  border-radius: 6px;
  font-family: inherit;
  font-size: 0.9rem;
  resize: vertical;
  min-height: 60px;
}
.add-comment textarea::placeholder { color: var(--text-secondary); }
.add-comment-actions { display: flex; gap: 8px; margin-top: 8px; justify-content: flex-end; }
.toast {
  position: fixed;
  bottom: 20px;
  left: 50%;
  transform: translateX(-50%);
  background: var(--accent);
  color: white;
  padding: 12px 24px;
  border-radius: 8px;
  font-size: 0.9rem;
  z-index: 1000;
  opacity: 0;
  transition: opacity 0.3s;
}
.toast.show { opacity: 1; }
.modal-overlay {
  position: fixed;
  top: 0; left: 0; right: 0; bottom: 0;
  background: rgba(0,0,0,0.7);
  display: none;
  align-items: center;
  justify-content: center;
  z-index: 999;
}
.modal-overlay.show { display: flex; }
.modal {
  background: var(--bg-panel);
  border-radius: 12px;
  max-width: 90vw;
  max-height: 80vh;
  overflow: auto;
  padding: 20px;
}
.modal h3 { margin-bottom: 16px; }
.modal pre {
  background: var(--bg-dark);
  padding: 16px;
  border-radius: 8px;
  overflow-x: auto;
  font-size: 0.85rem;
  max-height: 50vh;
}
'''
