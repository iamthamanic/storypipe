"""Extract run data for review UI: timeline, actors, voices, frames, and rig metadata.

Reads the run's trace.jsonl, timeline.json, plan.json, alignment.json, and frames.json
to build a structure suitable for the interactive HTML frontend.
"""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from ..errors import StoryPipeError
from ..util import load_json


def _load_or_none(path: Path) -> dict | None:
    """Load JSON file or return None if missing."""
    try:
        return load_json(path) if path.is_file() else None
    except StoryPipeError:
        return None


def _encode_svg_data_uri(svg_path: Path) -> str | None:
    """Encode SVG as data URI for embedding in HTML. Returns None if file missing or too large."""
    if not svg_path.is_file():
        return None
    content = svg_path.read_text(encoding="utf-8")
    if len(content) > 500_000:  # Skip SVGs > 500KB
        return None
    encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def _encode_audio_data_uri(wav_path: Path) -> str | None:
    """Encode WAV as data URI for embedding. Returns None if missing or too large."""
    if not wav_path.is_file():
        return None
    stat = wav_path.stat()
    if stat.st_size > 2_000_000:  # Skip audio > 2MB
        return None
    content = wav_path.read_bytes()
    encoded = base64.b64encode(content).decode("ascii")
    return f"data:audio/wav;base64,{encoded}"


def _extract_voice_tracks(tl: dict, utt: dict, run_dir: Path) -> list[dict]:
    """Extract voice tracks grouped by speaker role."""
    tracks: dict[str, list[dict]] = {}
    for ln in tl.get("lines", []):
        role = ln.get("speaker", "unknown")
        clip = {
            "line_id": ln["line_id"],
            "shot_id": ln["shot_id"],
            "start_frame": ln["start_frame"],
            "end_frame": ln["end_frame"],
            "start_sample": ln.get("start_sample", 0),
            "end_sample": ln.get("end_sample", 0),
            "text": utt.get(ln["line_id"], {}).get("text", ""),
        }
        # Include audio data URI if available and small enough
        voice_path = run_dir / "voice" / f"{ln['line_id']}.wav"
        clip["audio_uri"] = _encode_audio_data_uri(voice_path)
        # Include mouth cues for lip-sync visualization
        clip["mouth_cues"] = ln.get("mouth_cues", [])
        if role not in tracks:
            tracks[role] = []
        tracks[role].append(clip)
    return [{"role": role, "clips": clips} for role, clips in sorted(tracks.items())]


def _extract_character_tracks(plan: dict, tl: dict) -> list[dict]:
    """Extract character tracks with shot/beat clips."""
    actors_seen: dict[str, dict] = {}
    for shot in plan.get("shots", []):
        for actor in shot.get("actors", []):
            iid = actor["instance_id"]
            if iid not in actors_seen:
                actors_seen[iid] = {
                    "instance_id": iid,
                    "role": actor.get("role", ""),
                    "rig": actor.get("rig", ""),
                    "clips": [],
                }
            # Find timeline shot data
            tl_shot = next((s for s in tl.get("shots", []) if s["shot_id"] == shot["shot_id"]), {})
            clip = {
                "shot_id": shot["shot_id"],
                "start_frame": tl_shot.get("start_frame", 0),
                "end_frame": tl_shot.get("end_frame", 0),
                "expression": actor.get("expression", "neutral"),
                "pose": actor.get("pose", ""),
                "view": actor.get("view", "front"),
                "z": actor.get("z", 0),
            }
            actors_seen[iid]["clips"].append(clip)
    return [v for v in actors_seen.values()]


def _extract_prop_tracks(plan: dict, tl: dict) -> list[dict]:
    """Extract prop tracks with position/state clips."""
    props: dict[str, dict] = {}
    for block in plan.get("blocks", []):
        for prop in block.get("props", []):
            pid = prop.get("id", "")
            if pid not in props:
                props[pid] = {"id": pid, "clips": []}
            # Find associated shots
            for shot in block.get("shots", []):
                tl_shot = next((s for s in tl.get("shots", []) if s["shot_id"] == shot["id"]), {})
                clip = {
                    "shot_id": shot["id"],
                    "start_frame": tl_shot.get("start_frame", 0),
                    "end_frame": tl_shot.get("end_frame", 0),
                    "view": prop.get("view", "front"),
                    "attach": prop.get("attach", ""),
                    "held_by": prop.get("held_by"),
                }
                props[pid]["clips"].append(clip)
    return list(props.values())


def _extract_background_track(plan: dict, tl: dict) -> list[dict]:
    """Extract background/set track with angle metadata."""
    clips = []
    for block in plan.get("blocks", []):
        bg = block.get("background", {})
        for shot in block.get("shots", []):
            tl_shot = next((s for s in tl.get("shots", []) if s["shot_id"] == shot["id"]), {})
            clip = {
                "shot_id": shot["id"],
                "start_frame": tl_shot.get("start_frame", 0),
                "end_frame": tl_shot.get("end_frame", 0),
                "background_id": bg.get("id", ""),
                "view": bg.get("view", ""),
                "camera": shot.get("camera", ""),
            }
            clips.append(clip)
    return clips


def _extract_events(tl: dict) -> list[dict]:
    """Extract animation events for timeline display."""
    events = []
    for ev in tl.get("events", []):
        events.append({
            "shot_id": ev.get("shot_id", ""),
            "channel": ev.get("channel", ""),
            "target": ev.get("target"),
            "value": ev.get("value"),
            "start_frame": ev.get("start_frame", 0),
            "end_frame": ev.get("end_frame", 0),
            "index": ev.get("index", 0),
        })
    return events


def _extract_rig_metadata(plan: dict, lib_manifest: dict | None) -> dict[str, Any]:
    """Extract rig metadata for drill-down: parts, layers, animations."""
    rigs = {}
    lib_rigs = (lib_manifest or {}).get("rigs", {})
    for block in plan.get("blocks", []):
        for actor in block.get("actors", []):
            rig_id = actor.get("rig", "")
            if rig_id and rig_id not in rigs:
                rig_data = lib_rigs.get(rig_id, {})
                rigs[rig_id] = {
                    "rig_id": rig_id,
                    "species": rig_data.get("species", ""),
                    "canvas": rig_data.get("canvas", [0, 0, 300, 460]),
                    "angles": list(rig_data.get("angles", {}).keys()),
                    "poses": list(rig_data.get("poses", {}).keys()),
                    "expressions": list(rig_data.get("angles", {}).get("front", {}).get("eyes", {}).keys()),
                    "clips": list(rig_data.get("clips", {}).keys()),
                    "skeleton": rig_data.get("skeleton"),
                    "painted_parts": rig_data.get("painted_parts", {}),
                    "attachments": rig_data.get("attachments", {}),
                }
    return rigs


def _extract_captions(tl: dict) -> list[dict]:
    """Extract caption data for timeline display."""
    return [
        {
            "line_id": c.get("line_id", ""),
            "words": c.get("words", []),
            "start_frame": c.get("start_frame", 0),
            "end_frame": c.get("end_frame", 0),
        }
        for c in tl.get("captions", [])
    ]


def _extract_shots(tl: dict, plan: dict) -> list[dict]:
    """Extract shot data with camera and actor information."""
    shots = []
    plan_shots = {s["id"]: s for block in plan.get("blocks", []) for s in block.get("shots", [])}
    for s in tl.get("shots", []):
        ps = plan_shots.get(s["shot_id"], {})
        shots.append({
            "shot_id": s["shot_id"],
            "line_id": s.get("line_id", ""),
            "start_frame": s["start_frame"],
            "end_frame": s["end_frame"],
            "camera": ps.get("camera", ""),
            "focus": ps.get("focus"),
            "transition": ps.get("transition"),
        })
    return shots


def extract_run_data(run_dir: Path, project_root: Path | None = None) -> dict[str, Any]:
    """Extract all run data needed for the review UI.

    Args:
        run_dir: Path to the run directory (e.g., runs/T01/R001)
        project_root: Optional path to project root for library access

    Returns:
        Dictionary with all extracted data for the HTML frontend.
    """
    run_dir = Path(run_dir)
    if not (run_dir / "trace.jsonl").is_file():
        raise StoryPipeError("NO_RUN", f"Run directory not found or incomplete: {run_dir}")

    # Load core run files
    tl = _load_or_none(run_dir / "timeline.json") or {}
    plan = _load_or_none(run_dir / "plan.json") or {}
    utt_data = _load_or_none(run_dir / "utterances.json") or {}
    utt = utt_data.get("utterances", {})
    prov = _load_or_none(run_dir / "provenance.json") or {}
    env = _load_or_none(run_dir / "environment.json") or {}

    # Try to load library manifest for rig metadata
    lib_manifest = None
    if project_root:
        lib_path = project_root / "library" / "manifest.json"
        lib_manifest = _load_or_none(lib_path)

    # Build the extracted data structure
    return {
        "schema_version": "1.0",
        "run_id": prov.get("run_id") or run_dir.name,
        "run_dir": str(run_dir),
        "episode_id": plan.get("episode_id", ""),
        "language": prov.get("language", "en"),
        "engine": env.get("storypipe_version", ""),
        "timeline": {
            "fps": tl.get("fps", 12),
            "sample_rate": tl.get("sample_rate", 48000),
            "total_frames": tl.get("total_frames", 0),
            "total_samples": tl.get("total_samples", 0),
            "black_from_frame": tl.get("black_from_frame", tl.get("total_frames", 0)),
        },
        "shots": _extract_shots(tl, plan),
        "voice_tracks": _extract_voice_tracks(tl, utt, run_dir),
        "character_tracks": _extract_character_tracks(plan, tl),
        "prop_tracks": _extract_prop_tracks(plan, tl),
        "background_track": _extract_background_track(plan, tl),
        "events": _extract_events(tl),
        "captions": _extract_captions(tl),
        "rigs": _extract_rig_metadata(plan, lib_manifest),
        "cast": plan.get("cast", {}),
    }
