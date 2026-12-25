"""Phone encode (E14) and side-by-side comparison video."""
from __future__ import annotations

from pathlib import Path

from .. import proc
from ..errors import StoryPipeError
from ..render import faststart, verify_mp4
from ..util import sha_file


def encode_phone(src: Path, dst: Path, project) -> dict:
    phone = (project.data.get("encode") or {}).get("phone") or {}
    crf = int(phone.get("crf", 23))
    preset = phone.get("preset", "medium")
    abit = phone.get("audio_bitrate", "128k")
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".tmp.mp4")
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
           "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
           "-profile:v", "high", "-level", "4.0", "-c:a", "aac", "-b:a", abit,
           "-movflags", "+faststart", str(tmp)]
    p = proc.run(cmd, capture_output=True, text=True, timeout=600)
    if p.returncode != 0:
        raise StoryPipeError("ENCODE_FAILED", p.stderr[-400:], stage="encode")
    tmp.replace(dst)
    return {"path": str(dst), "crf": crf, "faststart": faststart(dst), "sha256": sha_file(dst), "bytes": dst.stat().st_size}


def _video_path(run_or_file: Path) -> Path:
    p = Path(run_or_file)
    if p.is_file():
        return p
    deliver = p / "deliver"
    if deliver.is_dir():
        mp4s = sorted(deliver.glob("*.mp4"))
        mp4s = [m for m in mp4s if "_phone" not in m.name and "_sbs" not in m.name]
        if mp4s:
            return mp4s[0]
    raise StoryPipeError("COMPARE_VIDEO", f"no video found at {p}")


def side_by_side(a: Path, b: Path, out: Path) -> dict:
    va, vb = _video_path(a), _video_path(b)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.mp4")
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(va), "-i", str(vb),
           "-filter_complex", "[0:v][1:v]hstack=inputs=2[v]", "-map", "[v]", "-map", "0:a?",
           "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac",
           "-movflags", "+faststart", "-shortest", str(tmp)]
    p = proc.run(cmd, capture_output=True, text=True, timeout=600)
    if p.returncode != 0:
        raise StoryPipeError("COMPARE_VIDEO", p.stderr[-400:])
    tmp.replace(out)
    return {"path": str(out), "a": str(va), "b": str(vb), "faststart": faststart(out),
            "sha256": sha_file(out), "verify": verify_mp4(out, {"width": None, "height": None, "fps": None,
                                                                "sample_rate": None, "duration_s": 0}) if False else None}
