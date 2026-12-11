"""Forced word timing + mouth cues.

Word timing: faster-whisper word timestamps on each isolated line WAV (deterministic decoding: temperature 0, one thread),
mapped onto script tokens with difflib plus group matching for compounds and contractions (Wi-Fi ~ 'Wi' '-Fi', they're ~ 'they are').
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
    m = whisper_model(model_name)
    segs, _ = m.transcribe(pcm16k(path), language=(language or "en").lower().split("-")[0], word_timestamps=True,
                           initial_prompt=prompt, **WHISPER_DECODING)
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


_CONTRACTION_WHOLE = {"can't": "can not", "cannot": "can not", "won't": "will not", "shan't": "shall not", "ain't": "is not",
                      "let's": "let us", "y'all": "you all", "gonna": "going to", "wanna": "want to", "gotta": "got to"}
_CONTRACTION_SUFFIX = (("n't", [" not"]), ("'re", [" are"]), ("'ve", [" have"]), ("'ll", [" will"]), ("'m", [" am"]),
                       ("'d", [" would", " had"]), ("'s", [" is", " has", "s"]))


def token_variants(tok: str, lang: str = "en") -> set[str]:
    """Normalised spellings a single token may stand for: itself (hyphens/apostrophes dropped by norm) and, for English,
    its expanded contraction ("they're" -> "theyare", "can't" -> "cannot")."""
    out = {norm(tok)}
    if not is_english(lang):
        return out
    t = tok.lower().replace("’", "'")
    if t in _CONTRACTION_WHOLE:
        out.add(norm(_CONTRACTION_WHOLE[t]))
    for suf, exps in _CONTRACTION_SUFFIX:
        if t.endswith(suf) and len(t) > len(suf):
            for e in exps:
                out.add(norm(t[: -len(suf)] + e))
    out.discard("")
    return out


def _group_variants(toks: list[str], lang: str) -> set[str]:
    acc = {""}
    for t in toks:
        acc = {a + v for a in acc for v in token_variants(t, lang)}
        if len(acc) > 64:
            break
    return acc


def group_match(st: list[str], rw: list[str], lang: str = "en", max_group: int = 3) -> list[tuple[int, int, int, int]]:
    """Best set of non-crossing matches between script tokens st and recognised words rw, where a group of 1..3 script
    tokens matches a group of 1..3 recognised words when their concatenated normalised spellings agree
    (compounds: 'terms-of-service' ~ 'terms' 'of' 'service'; contractions: "they're" ~ 'they' 'are' and back).
    Returns [(i, a, j, b)] meaning st[i:i+a] ~ rw[j:j+b]; maximises matched script tokens, then prefers 1:1."""
    from functools import lru_cache
    n, m = len(st), len(rw)

    @lru_cache(maxsize=None)
    def best(i, j):
        if i >= n or j >= m:
            return (0, 0, ())
        cands = [best(i + 1, j), best(i, j + 1)]
        for a in range(1, max_group + 1):
            if i + a > n:
                break
            sv = _group_variants(st[i:i + a], lang)
            for b in range(1, max_group + 1):
                if j + b > m:
                    break
                if sv & _group_variants(rw[j:j + b], lang):
                    sc, ones, rest = best(i + a, j + b)
                    cands.append((sc + a, ones + (a == b == 1), ((i, a, j, b),) + rest))
        return max(cands, key=lambda c: (c[0], c[1]))

    return list(best(0, 0)[2])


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
    # Group matching inside non-equal regions: compounds and contractions (Wi-Fi ~ 'Wi' '-Fi', they're ~ 'they are')
    grouped = {}
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal" or i1 == i2 or j1 == j2:
            continue
        for gi, ga, gj, gb in group_match(st[i1:i2], [r["word"] for r in recog[j1:j2]], lang):
            i0, j0 = i1 + gi, j1 + gj
            s0, e0 = recog[j0]["start"], recog[j0 + gb - 1]["end"]
            for k in range(ga):
                if ga == gb:
                    timed[i0 + k] = (recog[j0 + k]["start"], recog[j0 + k]["end"])
                else:
                    span = (e0 - s0) / ga
                    timed[i0 + k] = (s0 + k * span, s0 + (k + 1) * span)
                grouped[i0 + k] = " ".join(r["word"] for r in recog[j0:j0 + gb])
    # Fuzzy fill for replace-opcodes of equal size (e.g. 'fucking' vs 'f***ing')
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "replace" and (i2 - i1) == (j2 - j1):
            for k in range(i2 - i1):
                if timed[i1 + k] is None and difflib.SequenceMatcher(a=a[i1 + k], b=b[j1 + k]).ratio() >= 0.5:
                    r = recog[j1 + k]
                    timed[i1 + k] = (r["start"], r["end"])
    measured = sum(t is not None for t in timed)
    ratio = measured / max(1, len(st))
    report = {"script_words": len(st), "measured": measured, "ratio": round(ratio, 3),
              "recognised": " ".join(r["word"] for r in recog), "unmatched": [st[i] for i, t in enumerate(timed) if t is None]}
    if ratio < min_ratio or measured == 0:
        raise StoryPipeError("ALIGNMENT_FAILED", f"only {measured}/{len(st)} script words measured (min ratio {min_ratio})",
                             stage="align", details=report)
    dur = n_samples / sr
    words = []
    i = 0
    while i < len(st):
        if timed[i] is not None:
            s, e = timed[i]
            note = ({"note": "span of recognised numeral split evenly"} if i in split else
                    {"note": f"group match with recognised '{grouped[i]}'"} if i in grouped else {})
            words.append({"text": st[i], "start": s, "end": e, "measured": True, **note})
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
    report["group_matched"] = {st[i]: grouped[i] for i in sorted(grouped)}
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
             "unmatched": cfg.get("unmatched_words", "fail"), "prompt_mode": cfg.get("whisper_prompt", "none"), "v": 5}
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
