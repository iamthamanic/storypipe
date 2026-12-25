"""Source media registration (E2): hashed local picture+sound of an episode, library-root bound."""
from __future__ import annotations

import json
from pathlib import Path

from .. import proc
from ..errors import StoryPipeError
from ..util import inside, sha_file

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
AUDIO_EXT = {".wav", ".flac", ".aac", ".m4a", ".mp3"}


def media_table(library) -> dict:
    return dict(library.manifest.get("source_media") or {})


def resolve_path(library, rel: str) -> Path:
    return inside(library.root, rel, "source media path")


def probe(path: Path) -> dict:
    p = proc.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                 capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise StoryPipeError("SOURCE_PROBE", f"{path.name}: ffprobe failed: {p.stderr.strip()[-300:]}", stage="validate")
    info = json.loads(p.stdout)
    streams = info.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    dur = float((info.get("format") or {}).get("duration") or 0)
    fps = None
    if v and v.get("avg_frame_rate") and v["avg_frame_rate"] != "0/0":
        num, den = v["avg_frame_rate"].split("/")
        fps = (float(num) / float(den)) if float(den) else None
    return {
        "duration_s": round(dur, 6),
        "width": int(v["width"]) if v else None,
        "height": int(v["height"]) if v else None,
        "fps": round(fps, 6) if fps else None,
        "video_codec": v.get("codec_name") if v else None,
        "audio_codec": a.get("codec_name") if a else None,
        "sample_rate": int(a["sample_rate"]) if a and a.get("sample_rate") else None,
        "channels": int(a["channels"]) if a and a.get("channels") else None,
        "has_video": v is not None,
        "has_audio": a is not None,
    }


def index_entry(library, mid: str, spec: dict) -> dict:
    rel = spec.get("path")
    if not rel:
        raise StoryPipeError("SOURCE_MEDIA", f"source_media.{mid}: missing path")
    path = resolve_path(library, rel)
    if not path.is_file():
        raise StoryPipeError("SOURCE_MISSING", f"source_media.{mid}: file missing: {rel}", stage="validate")
    ext = path.suffix.lower()
    if ext not in VIDEO_EXT | AUDIO_EXT:
        raise StoryPipeError("SOURCE_MEDIA", f"source_media.{mid}: unsupported type {ext}", stage="validate")
    meta = probe(path)
    if not meta["has_audio"]:
        raise StoryPipeError("SOURCE_MEDIA", f"source_media.{mid}: no audio stream", stage="validate")
    h = sha_file(path)
    return {
        "id": f"source/{mid}",
        "kind": "source_media",
        "description": spec.get("description", mid),
        "path": rel,
        "sha256": h,
        "version": f"{spec.get('revision', 'r1')}+{h[:12]}",
        "status": spec.get("status", "draft"),
        "approval": spec.get("approval"),
        "source": spec.get("source", library.manifest.get("default_source", "unspecified")),
        "probe": meta,
        "media_id": mid,
    }


def load_media(library, media_id: str) -> tuple[dict, Path]:
    table = media_table(library)
    if media_id not in table:
        raise StoryPipeError("SOURCE_UNKNOWN", f"unknown source media '{media_id}'", stage="validate")
    spec = table[media_id]
    entry = library.index.get(f"source/{media_id}")
    path = resolve_path(library, spec["path"])
    if not path.is_file():
        raise StoryPipeError("SOURCE_MISSING", f"source media '{media_id}' missing: {spec['path']}", stage="validate")
    got = sha_file(path)
    expect = (entry or {}).get("sha256")
    if expect and got != expect:
        raise StoryPipeError("SOURCE_HASH_MISMATCH",
                             f"source media '{media_id}' changed on disk; reindex the library", stage="validate")
    if entry is None:
        entry = index_entry(library, media_id, spec)
    return entry, path


def validate_library_sources(library) -> list[str]:
    errors = []
    for mid, spec in media_table(library).items():
        try:
            fresh = index_entry(library, mid, spec)
        except StoryPipeError as e:
            errors.append(e.message)
            continue
        cur = library.index.get(f"source/{mid}")
        if cur and cur.get("sha256") != fresh["sha256"]:
            errors.append(f"hash mismatch source/{mid}: file changed after indexing")
        if library.index_path.is_file() and f"source/{mid}" not in library.index:
            errors.append(f"index out of date: source/{mid} missing (run 'assets index')")
    return errors
