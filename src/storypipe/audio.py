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


# ---------------------------------------------------------------- (0.3) generic delivery post-fx (provider independent)
DELIVERY_FX = {  # defaults; a voice's acting_profile.delivery_fx overrides per style (or disables with false)
    "normal": {},
    "soft": {"gain_db": -5.0},
    "whisper": {"gain_db": -9.0, "whisper": 1.0},
    "loud": {"gain_db": 0.0, "drive": 0.25},
    "shout": {"gain_db": 0.0, "drive": 0.55},
}


def _stft(x, n=1024, hop=256):
    w = np.hanning(n).astype(np.float64)
    pad = np.pad(x.astype(np.float64), (n, n + hop))
    frames = np.lib.stride_tricks.sliding_window_view(pad, n)[::hop] * w
    return np.fft.rfft(frames, axis=1), w


def _istft(X, w, length, n=1024, hop=256):
    frames = np.fft.irfft(X, n=n, axis=1) * w
    out = np.zeros(hop * (len(frames) - 1) + n)
    norm = np.zeros_like(out)
    for i, fr in enumerate(frames):
        out[i * hop:i * hop + n] += fr
        norm[i * hop:i * hop + n] += w * w
    out /= np.maximum(norm, 1e-8)
    return out[n:n + length]


def whisperize(a: np.ndarray, sr: int, amount: float = 1.0, seed: int = 0) -> np.ndarray:
    """Replace voiced excitation by noise with the same spectral envelope (cepstral smoothing). Deterministic per seed."""
    if amount <= 0 or len(a) < 2048:
        return a
    X, w = _stft(a)
    mag = np.abs(X) + 1e-9
    ceps = np.fft.irfft(np.log(mag), axis=1)
    lift = max(8, int(sr / 1000 * 1.2))  # keep ~1.2 ms quefrency: formant envelope, not pitch harmonics
    ceps[:, lift:-lift] = 0.0
    env = np.exp(np.fft.rfft(ceps, axis=1).real)
    rng = np.random.default_rng(seed)
    ph = np.exp(1j * rng.uniform(0, 2 * np.pi, size=X.shape))
    tilt = np.linspace(0.6, 1.4, X.shape[1])  # whispers are breathier: lift highs, drop lows
    Y = env * ph * tilt
    y = _istft(Y, w, len(a))
    e_in = np.sqrt(np.convolve(a.astype(np.float64) ** 2, np.ones(512) / 512, mode="same")) + 1e-9
    e_out = np.sqrt(np.convolve(y ** 2, np.ones(512) / 512, mode="same")) + 1e-9
    y = y * (e_in / e_out)
    out = (1 - amount) * a + amount * y
    return out.astype(np.float32)


def drive(a: np.ndarray, amount: float) -> np.ndarray:
    """Soft saturation + makeup: denser, more 'shouted' waveform at the same peak."""
    if amount <= 0:
        return a
    k = 1.0 + 6.0 * amount
    peak = float(np.max(np.abs(a))) or 1.0
    y = np.tanh(k * a / peak) / np.tanh(k)
    return (y * peak).astype(np.float32)


def apply_delivery(a: np.ndarray, sr: int, fx: dict, intensity: float = 0.7, seed: int = 0) -> np.ndarray:
    """Apply a resolved delivery fx dict {gain_db, whisper, drive}; intensity scales whisper/drive (0..1, 0.7 = as specified)."""
    k = max(0.0, min(1.0, intensity)) / 0.7
    if fx.get("whisper"):
        a = whisperize(a, sr, min(1.0, float(fx["whisper"]) * k), seed)
    if fx.get("drive"):
        a = drive(a, min(1.0, float(fx["drive"]) * k))
    g = float(fx.get("gain_db", 0.0))
    if g:
        a = (a * 10 ** (g / 20)).astype(np.float32)
    return np.clip(a, -1.0, 1.0)
