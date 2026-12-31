"""JavaScript for the review UI."""
from __future__ import annotations

import json
from typing import Any

from ..edits import ReviewEdits


def generate_script(run_data: dict[str, Any], edits: ReviewEdits, server_mode: bool) -> str:
    """Generate the JavaScript for the review UI."""
    run_data_json = json.dumps(run_data, ensure_ascii=False)
    edits_json = json.dumps(edits.to_dict(), ensure_ascii=False)

    return f'''
const RUN_DATA = {run_data_json};
const SERVER_MODE = {str(server_mode).lower()};
let edits = {edits_json};
let selectedElement = null;
let currentFrame = 0;

function init() {{
  renderTracks();
  renderComments();
  setupScrubber();
}}

function renderTracks() {{
  const container = document.getElementById('timeline-tracks');
  const totalFrames = RUN_DATA.timeline.total_frames || 100;
  let html = '';
  for (const track of RUN_DATA.voice_tracks || []) {{
    html += renderTrack('voice', track.role, track.clips, totalFrames);
  }}
  for (const track of RUN_DATA.character_tracks || []) {{
    html += renderTrack('character', track.role || track.instance_id, track.clips, totalFrames);
  }}
  for (const track of RUN_DATA.prop_tracks || []) {{
    html += renderTrack('prop', track.id, track.clips, totalFrames);
  }}
  if (RUN_DATA.background_track && RUN_DATA.background_track.length) {{
    html += renderTrack('background', 'Background', RUN_DATA.background_track, totalFrames);
  }}
  if (RUN_DATA.events && RUN_DATA.events.length) {{
    html += renderEventTrack(RUN_DATA.events, totalFrames);
  }}
  container.innerHTML = html;
}}

function renderTrack(type, label, clips, totalFrames) {{
  const clipsHtml = clips.map((c, idx) => {{
    const left = ((c.start_frame || 0) / totalFrames * 100).toFixed(2);
    const width = (((c.end_frame || 0) - (c.start_frame || 0)) / totalFrames * 100).toFixed(2);
    const title = c.shot_id || c.line_id || c.id || '';
    const dataAttr = `data-type="${{type}}" data-idx="${{idx}}" data-shot="${{c.shot_id || ''}}" data-label="${{label}}"`;
    return `<div class="clip ${{type}}" style="left:${{left}}%;width:${{width}}%;" ${{dataAttr}} onclick="selectClip(this, '${{type}}', ${{idx}})">${{title}}</div>`;
  }}).join('');
  return `
    <div class="track" data-track-type="${{type}}" data-track-label="${{label}}">
      <div class="track-header" onclick="toggleTrack(this)">
        <span class="track-label"><span class="track-type ${{type}}">${{type}}</span>${{label}}</span>
        <span style="color:var(--text-secondary);font-size:0.8rem;">${{clips.length}} clips</span>
      </div>
      <div class="track-content">
        <div class="clips-row">${{clipsHtml}}</div>
        <div class="drilldown" id="drilldown-${{type}}-${{label.replace(/\\s+/g, '_')}}" style="display:none;"></div>
      </div>
    </div>`;
}}

function renderEventTrack(events, totalFrames) {{
  const channels = {{}};
  events.forEach(e => {{ if (!channels[e.channel]) channels[e.channel] = []; channels[e.channel].push(e); }});
  let html = '<div class="track" data-track-type="event"><div class="track-header" onclick="toggleTrack(this)">' +
    '<span class="track-label"><span class="track-type event">Events</span>Animation Events</span>' +
    '<span style="color:var(--text-secondary);font-size:0.8rem;">' + events.length + ' events</span></div><div class="track-content">';
  for (const [channel, evs] of Object.entries(channels)) {{
    const clipsHtml = evs.map((e, idx) => {{
      const left = ((e.start_frame || 0) / totalFrames * 100).toFixed(2);
      const width = Math.max(1, ((e.end_frame || e.start_frame + 1) - (e.start_frame || 0)) / totalFrames * 100).toFixed(2);
      return `<div class="clip event" style="left:${{left}}%;width:${{width}}%;" data-type="event" data-channel="${{channel}}" data-idx="${{idx}}" onclick="selectEvent(this, '${{channel}}', ${{idx}})">${{e.value || channel}}</div>`;
    }}).join('');
    html += `<div style="font-size:0.75rem;color:var(--text-secondary);margin:4px 0;">${{channel}}</div><div class="clips-row">${{clipsHtml}}</div>`;
  }}
  return html + '</div></div>';
}}

function toggleTrack(header) {{ const c = header.nextElementSibling; c.style.display = c.style.display === 'none' ? 'block' : 'none'; }}

function selectClip(el, type, idx) {{
  document.querySelectorAll('.clip.selected').forEach(c => c.classList.remove('selected'));
  el.classList.add('selected');
  const tracks = type === 'voice' ? RUN_DATA.voice_tracks : type === 'character' ? RUN_DATA.character_tracks :
    type === 'prop' ? RUN_DATA.prop_tracks : type === 'background' ? [{{clips: RUN_DATA.background_track}}] : [];
  const trackLabel = el.dataset.label;
  const track = tracks.find(t => (t.role || t.id || t.instance_id) === trackLabel) || tracks[0];
  const clip = track?.clips?.[idx];
  if (clip) {{
    currentFrame = clip.start_frame || 0;
    updateFrameDisplay();
    showDrilldown(type, trackLabel, clip, idx);
    selectedElement = {{ type, label: trackLabel, clip, idx, shot_id: clip.shot_id }};
    updateCommentTarget();
  }}
}}

function selectEvent(el, channel, idx) {{
  document.querySelectorAll('.clip.selected').forEach(c => c.classList.remove('selected'));
  el.classList.add('selected');
  const events = RUN_DATA.events.filter(e => e.channel === channel);
  const ev = events[idx];
  if (ev) {{
    currentFrame = ev.start_frame || 0;
    updateFrameDisplay();
    selectedElement = {{ type: 'event', channel, event: ev, idx, shot_id: ev.shot_id }};
    updateCommentTarget();
  }}
}}

function showDrilldown(type, label, clip, idx) {{
  const drilldownId = `drilldown-${{type}}-${{label.replace(/\\s+/g, '_')}}`;
  const drilldown = document.getElementById(drilldownId);
  if (!drilldown) return;
  let html = '<h4>Details</h4>';
  if (type === 'character') {{
    const rigId = clip.rig || (RUN_DATA.character_tracks.find(t => t.instance_id === label) || {{}}).rig;
    const rig = RUN_DATA.rigs?.[rigId];
    html += `<div class="drilldown-row"><span class="drilldown-label">Shot:</span><span>${{clip.shot_id}}</span></div>`;
    html += `<div class="drilldown-row"><span class="drilldown-label">View:</span><span>${{clip.view}}</span></div>`;
    html += `<div class="drilldown-row"><span class="drilldown-label">Expression:</span><span>${{clip.expression}}</span></div>`;
    if (clip.pose) html += `<div class="drilldown-row"><span class="drilldown-label">Pose:</span><span>${{clip.pose}}</span></div>`;
    if (rig) {{
      html += `<div class="drilldown-row"><span class="drilldown-label">Rig:</span><span>${{rigId}}</span></div>`;
      if (rig.poses?.length) html += `<div class="drilldown-row"><span class="drilldown-label">Available Poses:</span><span>${{rig.poses.join(', ')}}</span></div>`;
      if (rig.expressions?.length) html += `<div class="drilldown-row"><span class="drilldown-label">Expressions:</span><span>${{rig.expressions.join(', ')}}</span></div>`;
    }}
  }} else if (type === 'voice') {{
    html += `<div class="drilldown-row"><span class="drilldown-label">Line ID:</span><span>${{clip.line_id}}</span></div>`;
    html += `<div class="drilldown-row"><span class="drilldown-label">Text:</span><span>${{clip.text || '-'}}</span></div>`;
    if (clip.audio_uri) html += `<div class="drilldown-row"><audio controls src="${{clip.audio_uri}}" style="height:28px;"></audio></div>`;
  }} else {{
    Object.entries(clip).forEach(([k, v]) => {{
      if (v !== null && v !== undefined && v !== '') html += `<div class="drilldown-row"><span class="drilldown-label">${{k}}:</span><span>${{JSON.stringify(v)}}</span></div>`;
    }});
  }}
  drilldown.innerHTML = html;
  drilldown.style.display = 'block';
}}

function updateFrameDisplay() {{
  const fps = RUN_DATA.timeline.fps || 12;
  const totalFrames = RUN_DATA.timeline.total_frames || 0;
  const timeS = currentFrame / fps;
  document.getElementById('frame-info').textContent = `Frame: ${{currentFrame}} / ${{totalFrames}}`;
  document.getElementById('playhead-time').textContent = timeS.toFixed(2) + 's';
  document.getElementById('timeline-scrub').value = currentFrame;
}}

function setupScrubber() {{
  document.getElementById('timeline-scrub').addEventListener('input', (e) => {{ currentFrame = parseInt(e.target.value); updateFrameDisplay(); }});
}}

function updateCommentTarget() {{
  const target = document.getElementById('comment-target');
  target.textContent = selectedElement ? 'Target: ' + buildAddress(selectedElement) : '';
}}

function buildAddress(sel) {{
  let parts = [];
  if (sel.shot_id) parts.push('shot:' + sel.shot_id);
  if (sel.type === 'character' && sel.label) parts.push('actor:' + sel.label);
  if (sel.type === 'event' && sel.channel) parts.push('anim:' + sel.channel);
  if (sel.type === 'voice' && sel.label) parts.push('voice:' + sel.label);
  if (sel.type === 'prop' && sel.label) parts.push('prop:' + sel.label);
  const fps = RUN_DATA.timeline.fps || 12;
  return (parts.length ? parts.join(' / ') : 'global') + ' @ ' + (currentFrame / fps).toFixed(2) + 's';
}}

function buildAddressData(sel) {{
  const fps = RUN_DATA.timeline.fps || 12;
  return {{ shot_id: sel.shot_id || null, actor_id: sel.type === 'character' ? sel.label : null,
    animation_channel: sel.type === 'event' ? sel.channel : null, track_type: sel.type,
    frame: currentFrame, time_s: parseFloat((currentFrame / fps).toFixed(3)) }};
}}

function renderComments() {{
  const list = document.getElementById('comment-list');
  const count = document.getElementById('comment-count');
  const comments = edits.comments || [];
  count.textContent = comments.length;
  if (!comments.length) {{ list.innerHTML = '<p style="color:var(--text-secondary);padding:12px;">No comments yet.</p>'; return; }}
  list.innerHTML = comments.map(c => `
    <div class="comment" data-id="${{c.id}}">
      <div class="comment-address">${{c.address ? addressToString(c.address) : 'global'}}</div>
      <div class="comment-text">${{escapeHtml(c.text)}}</div>
      <div class="comment-meta"><span>Status: ${{c.status}}</span><span>${{c.author}}</span></div>
      <div class="comment-actions"><button onclick="resolveComment('${{c.id}}')">Resolve</button><button onclick="deleteComment('${{c.id}}')">Delete</button></div>
    </div>`).join('');
}}

function addressToString(addr) {{
  let parts = [];
  if (addr.shot_id) parts.push('shot:' + addr.shot_id);
  if (addr.actor_id) parts.push('actor:' + addr.actor_id);
  if (addr.part_id) parts.push('part:' + addr.part_id);
  if (addr.animation_channel) parts.push('anim:' + addr.animation_channel);
  let str = parts.length ? parts.join(' / ') : 'global';
  if (addr.time_s !== null && addr.time_s !== undefined) str += ' @ ' + addr.time_s.toFixed(2) + 's';
  else if (addr.frame !== null && addr.frame !== undefined) str += ' @ frame:' + addr.frame;
  return str;
}}

function escapeHtml(str) {{ return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }}

function addComment() {{
  const text = document.getElementById('new-comment-text').value.trim();
  if (!text) {{ showToast('Please enter a comment'); return; }}
  const comment = {{ id: 'C' + Math.random().toString(36).substr(2, 8), address: selectedElement ? buildAddressData(selectedElement) : {{}},
    text, status: 'open', created_utc: new Date().toISOString(), author: 'reviewer' }};
  edits.comments = edits.comments || [];
  edits.comments.push(comment);
  edits.updated_utc = new Date().toISOString();
  if (SERVER_MODE) saveEditsToServer();
  document.getElementById('new-comment-text').value = '';
  renderComments();
  showToast('Comment added');
}}

function resolveComment(id) {{
  const c = (edits.comments || []).find(c => c.id === id);
  if (c) {{ c.status = c.status === 'resolved' ? 'open' : 'resolved'; edits.updated_utc = new Date().toISOString();
    if (SERVER_MODE) saveEditsToServer(); renderComments(); }}
}}

function deleteComment(id) {{
  edits.comments = (edits.comments || []).filter(c => c.id !== id);
  edits.updated_utc = new Date().toISOString();
  if (SERVER_MODE) saveEditsToServer();
  renderComments();
  showToast('Comment deleted');
}}

async function saveEditsToServer() {{
  try {{ await fetch('/api/edits', {{ method: 'POST', headers: {{ 'Content-Type': 'application/json' }}, body: JSON.stringify(edits) }}); }}
  catch (e) {{ console.error('Failed to save edits:', e); }}
}}

function toggleComments() {{
  const list = document.getElementById('comment-list');
  const addBox = document.querySelector('.add-comment');
  const hidden = list.style.display === 'none';
  list.style.display = hidden ? 'block' : 'none';
  addBox.style.display = hidden ? 'block' : 'none';
}}

function toggleLayerVisibility() {{ showToast('Layer visibility toggle (coming in Slice 2)'); }}

function showExportModal() {{
  document.getElementById('export-content').textContent = generateExport();
  document.getElementById('export-modal').classList.add('show');
}}

function hideExportModal(e) {{
  if (!e || e.target.id === 'export-modal') document.getElementById('export-modal').classList.remove('show');
}}

function generateExport() {{
  const openComments = (edits.comments || []).filter(c => c.status === 'open');
  return JSON.stringify({{ review_feedback: {{ run_id: RUN_DATA.run_id, exported_utc: new Date().toISOString(),
    total_comments: (edits.comments || []).length, open_comments: openComments.length,
    items: openComments.map(c => ({{ address: addressToString(c.address || {{}}), comment: c.text, address_data: c.address }})) }} }}, null, 2);
}}

function copyExport() {{
  navigator.clipboard.writeText(document.getElementById('export-content').textContent)
    .then(() => showToast('Copied to clipboard!')).catch(() => showToast('Copy failed - please select and copy manually'));
}}

function showToast(msg) {{
  const toast = document.getElementById('toast');
  toast.textContent = msg;
  toast.classList.add('show');
  setTimeout(() => toast.classList.remove('show'), 2500);
}}

document.addEventListener('DOMContentLoaded', init);
'''
