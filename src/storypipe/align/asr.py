"""Audio PCM, Whisper model loading, identity, and transcription."""
from __future__ import annotations

import numpy as np
import re
import unicodedata
from .. import proc
from ..errors import StoryPipeError
from ..util import sha_file
from importlib import metadata
from pathlib import Path


_MODELS = {}
WORD_RE = re.compile(r"[^\W_](?:[^\W_]|['’\-])*")  # unicode letters/digits (ASCII behaviour unchanged from 0.1)


def tokens(text: str) -> list[str]:
    return WORD_RE.findall(text)


def norm(w: str) -> str:
    w = "".join(c for c in unicodedata.normalize("NFKD", w.lower()) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", w.replace("ß", "ss"))


def is_english(lang: str | None) -> bool:
    return (lang or "en").lower().split("-")[0] == "en"


def pcm16k(path: Path) -> np.ndarray:
    p = proc.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                       capture_output=True, timeout=300)
    if p.returncode != 0:
        raise StoryPipeError("AUDIO_DECODE_FAILED", p.stderr.decode()[-300:], stage="align")
    return np.frombuffer(p.stdout, dtype=np.float32).copy()


WHISPER_THREADS = 1
WHISPER_COMPUTE_TYPE = "float32"
# Deterministic decoding: temperature 0 only. faster-whisper's default temperature fallback (0.2 ... 1.0) samples when
# compression/logprob thresholds trip, which changed word times between identical runs (0.2.0 EP001 full-res replay).
WHISPER_DECODING = {"beam_size": 5, "temperature": 0.0, "condition_on_previous_text": False, "vad_filter": False}
MAPPER_VERSION = "group-match-1"


def whisper_model(name: str):
    if name not in _MODELS:
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise StoryPipeError("ALIGNER_MISSING", f"faster-whisper not installed (pip install 'storypipe[align]'): {e}", stage="align")
        # cpu_threads=1: with automatic threading, ctranslate2 int8 decoding was measured to change word times and even
        # drop words between identical runs on the same machine (0.2 replay finding); one thread is reproducible.
        # float32 (0.2.1): int8 kernels gave different words/probabilities for the same audio depending on the input buffer's
        # memory layout (measured: up to 4 distinct outputs in 8 calls); float32 was identical in every trial (about 2x slower).
        _MODELS[name] = WhisperModel(name, device="cpu", compute_type=WHISPER_COMPUTE_TYPE, cpu_threads=WHISPER_THREADS)
    return _MODELS[name]


def aligner_identity(cfg: dict) -> dict:
    def v(p):
        try:
            return metadata.version(p)
        except metadata.PackageNotFoundError:
            return None
    name = cfg.get("whisper_model", "small")
    snaps = sorted((Path.home() / ".cache/huggingface/hub" / f"models--Systran--faster-whisper-{name}" / "snapshots").glob("*"))
    return {"word_timing": f"faster-whisper {v('faster-whisper')} model={name}", "whisper_cpu_threads": WHISPER_THREADS,
            "whisper_decoding": dict(WHISPER_DECODING), "whisper_compute_type": WHISPER_COMPUTE_TYPE, "word_mapper": MAPPER_VERSION,
            "whisper_model_revision": snaps[-1].name if snaps else None, "ctranslate2": v("ctranslate2"),
            "visemes": f"rhubarb {cfg.get('rhubarb_version', '?')}", "rhubarb_path": cfg.get("rhubarb"),
            "rhubarb_sha256": sha_file(Path(cfg["rhubarb"])) if cfg.get("rhubarb") and Path(cfg["rhubarb"]).is_file() else None}


def transcribe(path: Path, model_name: str, prompt: str | None = None, language: str = "en") -> list[dict]:
    from storypipe import align as _align

    m = _align.whisper_model(model_name)
    segs, _ = m.transcribe(_align.pcm16k(path), language=(language or "en").lower().split("-")[0], word_timestamps=True,
                           initial_prompt=prompt, **WHISPER_DECODING)
    out = []
    for s in segs:
        for w in s.words or []:
            out.append({"word": w.word.strip(), "start": float(w.start), "end": float(w.end), "p": float(w.probability)})
    return out
