"""Forced word timing + mouth cues.

Word timing: faster-whisper word timestamps on each isolated line WAV, mapped onto script tokens with difflib.
Script words the recogniser missed get boundaries interpolated strictly between neighbouring measured words and are
flagged. If too few script words are measured the line fails closed (no guessed timing).
Mouth cues: Rhubarb Lip Sync (phonetic recogniser + dialog text) -> A-H/X shapes. Never amplitude, never random.
"""
from __future__ import annotations

import difflib
import json
import re
import unicodedata
import subprocess  # noqa: F401
from importlib import metadata
from pathlib import Path

import numpy as np

from . import proc
from .errors import StoryPipeError
from .util import sha_file, sha_json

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


def whisper_model(name: str):
    if name not in _MODELS:
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise StoryPipeError("ALIGNER_MISSING", f"faster-whisper not installed (pip install 'storypipe[align]'): {e}", stage="align")
        # cpu_threads=1: with automatic threading, ctranslate2 int8 decoding was measured to change word times and even
        # drop words between identical runs on the same machine (0.2 replay finding); one thread is reproducible.
        _MODELS[name] = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=WHISPER_THREADS)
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
            "whisper_model_revision": snaps[-1].name if snaps else None, "ctranslate2": v("ctranslate2"),
            "visemes": f"rhubarb {cfg.get('rhubarb_version', '?')}", "rhubarb_path": cfg.get("rhubarb"),
            "rhubarb_sha256": sha_file(Path(cfg["rhubarb"])) if cfg.get("rhubarb") and Path(cfg["rhubarb"]).is_file() else None}


def transcribe(path: Path, model_name: str, prompt: str | None = None, language: str = "en") -> list[dict]:
    m = whisper_model(model_name)
    segs, _ = m.transcribe(pcm16k(path), language=(language or "en").lower().split("-")[0], word_timestamps=True, beam_size=5, vad_filter=False,
                           condition_on_previous_text=False, initial_prompt=prompt)
    out = []
    for s in segs:
        for w in s.words or []:
            out.append({"word": w.word.strip(), "start": float(w.start), "end": float(w.end), "p": float(w.probability)})
    return out


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def number_words(n: int) -> list[str]:
    if n < 20:
        return [_ONES[n]]
    if n < 100:
        return [_TENS[n // 10]] + ([_ONES[n % 10]] if n % 10 else [])
    if n < 1000:
        return [_ONES[n // 100], "hundred"] + (number_words(n % 100) if n % 100 else [])
    for div, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if n >= div:
            return number_words(n // div) + [name] + (number_words(n % div) if n % div else [])
    return [str(n)]


NUM_RE = re.compile(r"^([$£€]?)(\d[\d,]*)(%?)$")


def normalize_recognised(recog: list[dict], lang: str = "en") -> list[dict]:
    """Merge recogniser fragments like '5' + ',000%.' and spell numerals/currency/percent as words.
    Expanded words share the measured span of their numeral (evenly split) and are flagged 'from_numeral'."""
    merged = []
    for r in recog:
        w = r["word"].strip()
        if merged and re.match(r"^[,.]\d|^%", w) and re.search(r"\d$", merged[-1]["word"].strip().rstrip(".,!?")):
            merged[-1] = {**merged[-1], "word": merged[-1]["word"].strip() + w, "end": r["end"]}
        else:
            merged.append({**r, "word": w})
    out = []
    for r in merged:
        core = r["word"].strip().rstrip(".,!?;:")
        m = NUM_RE.match(core) if is_english(lang) else None
        if not m or not m.group(2).replace(",", "").isdigit():
            out.append(r)
            continue
        words = number_words(int(m.group(2).replace(",", "")))
        if m.group(3):
            words.append("percent")
        if m.group(1):
            words.append({"$": "dollars", "£": "pounds", "€": "euros"}[m.group(1)])
        span = (r["end"] - r["start"]) / len(words)
        for i, x in enumerate(words):
            out.append({**r, "word": x, "start": r["start"] + i * span, "end": r["start"] + (i + 1) * span, "from_numeral": core})
    return out


def map_words(script_text: str, recog: list[dict], n_samples: int, sr: int, min_ratio: float,
              unmatched: str = "fail", lang: str = "en") -> tuple[list[dict], dict]:
    """unmatched='fail' (default): any script word without a measured time fails the line (no invented times).
    unmatched='interpolate_flagged': explicit series opt-in; bounded by measured neighbours and flagged everywhere."""
    recog = normalize_recognised(recog, lang)
    st = tokens(script_text)
    a = [norm(t) for t in st]
    b = [norm(r["word"]) for r in recog]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    timed = [None] * len(st)
    split = set()
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            r = recog[blk.b + k]
            timed[blk.a + k] = (r["start"], r["end"])
            if r.get("from_numeral"):
                split.add(blk.a + k)
    # Fuzzy fill for replace-opcodes of equal size (e.g. 'fucking' vs 'f***ing')
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "replace" and (i2 - i1) == (j2 - j1):
            for k in range(i2 - i1):
                if difflib.SequenceMatcher(a=a[i1 + k], b=b[j1 + k]).ratio() >= 0.5:
                    r = recog[j1 + k]
                    timed[i1 + k] = (r["start"], r["end"])
    measured = sum(t is not None for t in timed)
    ratio = measured / max(1, len(st))
    report = {"script_words": len(st), "measured": measured, "ratio": round(ratio, 3),
              "recognised": " ".join(r["word"] for r in recog)}
    if ratio < min_ratio or measured == 0:
        raise StoryPipeError("ALIGNMENT_FAILED", f"only {measured}/{len(st)} script words measured (min ratio {min_ratio})",
                             stage="align", details=report)
    dur = n_samples / sr
    words = []
    i = 0
    while i < len(st):
        if timed[i] is not None:
            s, e = timed[i]
            words.append({"text": st[i], "start": s, "end": e, "measured": True,
                          **({"note": "span of recognised numeral split evenly"} if i in split else {})})
            i += 1
            continue
        j = i
        while j < len(st) and timed[j] is None:
            j += 1
        lo = words[-1]["end"] if words else 0.0
        hi = timed[j][0] if j < len(st) else dur
        if hi <= lo:
            hi = lo + 0.08 * (j - i)
        span = (hi - lo) / (j - i)
        for k in range(i, j):
            words.append({"text": st[k], "start": lo + span * (k - i), "end": lo + span * (k - i + 1), "measured": False,
                          "note": "interpolated between measured neighbours"})
        i = j
    prev = 0.0
    for w in words:  # monotonic, inside the clip
        w["start"] = min(max(w["start"], prev), dur)
        w["end"] = min(max(w["end"], w["start"] + 0.02), dur)
        prev = w["end"]
        w["start_sample"] = int(round(w["start"] * sr))
        w["end_sample"] = max(w["start_sample"] + 1, int(round(w["end"] * sr)))
    report["interpolated"] = [w["text"] for w in words if not w["measured"]]
    report["numeral_split"] = [st[i] for i in sorted(split)]
    if report["interpolated"] and unmatched != "interpolate_flagged":
        raise StoryPipeError("ALIGNMENT_FAILED", f"script words without measured timing: {report['interpolated']} "
                             "(policy timing.unmatched_words=fail)", stage="align", details=report)
    return words, report


def rhubarb(wav: Path, text: str, exe: str, workdir: Path, n_samples: int, sr: int, recognizer: str = "pocketSphinx") -> list[dict]:
    if not exe or not Path(exe).is_file():
        raise StoryPipeError("RHUBARB_MISSING", f"rhubarb binary not found at {exe}", stage="align")
    workdir.mkdir(parents=True, exist_ok=True)
    dlg = workdir / (wav.stem + ".dialog.txt")
    dlg.write_text(text + "\n", encoding="utf-8")
    p = proc.run([exe, "-q", "-f", "json", "--extendedShapes", "GHX", "-r", recognizer] + (["-d", str(dlg)] if recognizer == "pocketSphinx" else []) + [str(wav)],
                       capture_output=True, text=True, timeout=600)
    if p.returncode != 0:
        raise StoryPipeError("RHUBARB_FAILED", p.stderr.strip()[-400:], stage="align")
    cues = json.loads(p.stdout)["mouthCues"]
    out = []
    for c in cues:
        s, e = int(round(c["start"] * sr)), min(n_samples, int(round(c["end"] * sr)))
        if e > s:
            out.append({"start_sample": s, "end_sample": e, "viseme": c["value"]})
    if not out:
        raise StoryPipeError("RHUBARB_EMPTY", f"no mouth cues for {wav.name}", stage="align")
    return out


def align_line(utt: dict, cfg: dict, cache: Path, min_ratio: float) -> tuple[dict, str]:
    wav = Path(utt["wav"])
    ident = {"wav": utt["wav_sha256"], "text": utt["text"], **aligner_identity(cfg), "min_ratio": min_ratio,
             "unmatched": cfg.get("unmatched_words", "fail"), "prompt_mode": cfg.get("whisper_prompt", "none"), "v": 4}
    lang = utt.get("language") or "en"
    recognizer = "pocketSphinx" if is_english(lang) else "phonetic"
    if not is_english(lang):  # English identity unchanged from 0.1 -> existing caches stay valid
        ident.update(language=lang, rhubarb_recognizer=recognizer)
    key = sha_json(ident)
    cp = cache / f"{key}.json"
    if cp.is_file():
        return json.loads(cp.read_text()), "cache_hit"
    sr = utt["sample_rate"]
    # No script prompt by default: prompting with the exact line makes Whisper skip words it believes were already said.
    prompt = None
    if cfg.get("whisper_prompt") == "vocabulary":
        prompt = "Vocabulary: " + ", ".join(sorted({norm(t) for t in tokens(utt["text"])}))
    recog = transcribe(wav, cfg.get("whisper_model", "small"), prompt=prompt, language=lang)
    words, rep = map_words(utt["text"], recog, utt["samples"], sr, min_ratio, cfg.get("unmatched_words", "fail"), lang)
    cues = rhubarb(wav, utt["text"], cfg.get("rhubarb"), cache / "work", utt["samples"], sr, recognizer)
    res = {"line_id": utt["line_id"], "words": words, "mouth_cues": cues, "report": rep, "aligner": ident, "cache_key": key}
    cache.mkdir(parents=True, exist_ok=True)
    cp.write_text(json.dumps(res, indent=1))
    return res, "cache_miss"
