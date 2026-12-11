"""Audio utilities: canonical PCM16 mono 48 kHz, trim, mix, EBU R128 loudnorm, measurement (FFmpeg via arg arrays)."""
from __future__ import annotations

import json
import re
import subprocess  # noqa: F401
from pathlib import Path

import numpy as np
import soundfile as sf

from . import proc
from .errors import StoryPipeError


def to_canonical(src: Path, dst: Path, sr: int):
    p = proc.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-ac", "1", "-ar", str(sr),
                        "-c:a", "pcm_s16le", str(dst)], capture_output=True, text=True, timeout=300)
    if p.returncode != 0:
        raise StoryPipeError("AUDIO_CONVERT_FAILED", p.stderr.strip()[-400:], stage="voice")


def read_mono(path: Path):
    a, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return a.mean(axis=1), sr


def write_pcm16(path: Path, a: np.ndarray, sr: int, channels: int = 1):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    a = np.clip(a, -1, 1)
    if channels == 2:
        a = np.stack([a, a], axis=1)
    sf.write(str(path), a, sr, subtype="PCM_16")


def trim_silence(a: np.ndarray, sr: int, lead_ms=20, tail_ms=60, rel=0.02, floor=0.004):
    """Trim only leading/trailing silence; interior pauses are acting and are kept."""
    if len(a) == 0:
        return a, 0, 0
    thr = max(floor, rel * float(np.max(np.abs(a))))
    idx = np.where(np.abs(a) > thr)[0]
    if len(idx) == 0:
        return a[:0], 0, 0
    s = max(0, idx[0] - int(sr * lead_ms / 1000))
    e = min(len(a), idx[-1] + int(sr * tail_ms / 1000))
    return a[s:e], int(s), int(e)


def peak_normalize(a: np.ndarray, peak=0.7):
    m = float(np.max(np.abs(a))) if len(a) else 0.0
    return a * (peak / m) if m > 1e-8 else a


def loudnorm(src: Path, dst: Path, target_lufs, tp, lra, sr, channels) -> dict:
    flt = f"loudnorm=I={target_lufs}:TP={tp}:LRA={lra}:print_format=json"
    p = proc.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(src), "-af", flt, "-f", "null", "-"],
                       capture_output=True, text=True, timeout=600)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", p.stderr, re.S)
    if p.returncode != 0 or not m:
        raise StoryPipeError("LOUDNORM_FAILED", p.stderr[-400:], stage="mix")
    st = json.loads(m.group(0))
    flt2 = (f"loudnorm=I={target_lufs}:TP={tp}:LRA={lra}:measured_I={st['input_i']}:measured_TP={st['input_tp']}:"
            f"measured_LRA={st['input_lra']}:measured_thresh={st['input_thresh']}:offset={st['target_offset']}:linear=true")
    p2 = proc.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-af", flt2, "-ar", str(sr),
                         "-ac", str(channels), "-c:a", "pcm_s16le", str(dst)], capture_output=True, text=True, timeout=600)
    if p2.returncode != 0:
        raise StoryPipeError("LOUDNORM_FAILED", p2.stderr[-400:], stage="mix")
    return st


def measure_loudness(path: Path) -> dict:
    p = proc.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=600)
    txt = p.stderr[p.stderr.rfind("Summary:"):]
    i = re.search(r"I:\s+(-?[\d.]+) LUFS", txt)
    tp = re.search(r"Peak:\s+(-?[\d.]+) dBFS", txt)
    return {"integrated_lufs": float(i.group(1)) if i else None, "true_peak_dbfs": float(tp.group(1)) if tp else None}
