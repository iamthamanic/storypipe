"""Provider-neutral voice stage. VoiceProvider.synthesize(text, voice, performance) -> WAV + metadata.

Policy: unknown or remote/paid providers are rejected before any adapter is constructed when local_only.
No silent substitution: a missing voice/model is an error, never a fallback to another engine.
"""
from __future__ import annotations

import shutil
import tempfile
import unicodedata
from importlib import metadata
from pathlib import Path

from .audio import peak_normalize, read_mono, to_canonical, trim_silence, write_pcm16
from .errors import StoryPipeError
from .util import load_json, require_major, save_json, sha_bytes, sha_file, sha_json

PROVIDERS = {"kokoro": {"remote": False, "paid": False}, "import": {"remote": False, "paid": False},
             "openai": {"remote": True, "paid": True}}
PIPELINE = "pcm16-mono/v1"
KOKORO_LICENSE = ("Kokoro-82M v1.0 weights+voicepacks: Apache-2.0 (hexgrad/Kokoro-82M); kokoro-onnx: MIT; "
                  "runtime G2P phonemizer/espeak-ng: GPL-3.0 (separate tools)")


def norm_text(t: str) -> str:
    return " ".join(unicodedata.normalize("NFC", t).split())


def check_policy(provider: str, local_only: bool) -> list[str]:
    info = PROVIDERS.get(provider)
    if info is None:
        return [f"unknown voice provider '{provider}'"]
    if local_only and (info["remote"] or info["paid"]):
        return [f"provider '{provider}' is remote/paid and blocked by --local-only (needs explicit opt-in)"]
    if provider == "openai":
        return ["provider 'openai' adapter is not implemented"]
    return []


class KokoroProvider:
    name = "kokoro"

    def __init__(self, cfg: dict, root: Path):
        self.model = (root / cfg["model_path"]).resolve()
        self.voices = (root / cfg["voices_path"]).resolve()
        self.expected = cfg.get("sha256", {})
        self._k = None
        self._ver = None

    def engine(self):
        if self._k is None:
            try:
                from kokoro_onnx import Kokoro
            except ImportError as e:
                raise StoryPipeError("VOICE_ENGINE_MISSING", f"kokoro-onnx not installed (pip install 'storypipe[voice]'): {e}", stage="voice")
            for p in (self.model, self.voices):
                if not p.is_file():
                    raise StoryPipeError("VOICE_MODEL_MISSING", f"missing model file {p}", stage="voice")
            self._k = Kokoro(str(self.model), str(self.voices))
        return self._k

    def model_version(self) -> str:
        if self._ver is None:
            hm, hv = sha_file(self.model), sha_file(self.voices)
            for name, h in (("model", hm), ("voices", hv)):
                if self.expected.get(name) and self.expected[name] != h:
                    raise StoryPipeError("VOICE_MODEL_HASH", f"kokoro {name} sha256 {h[:12]} != pinned {self.expected[name][:12]}", stage="voice")
            self._ver = f"onnx:{hm[:16]}+voices:{hv[:16]}"
        return self._ver

    def package(self) -> str:
        try:
            return "kokoro-onnx " + metadata.version("kokoro-onnx")
        except metadata.PackageNotFoundError:
            return "kokoro-onnx (missing)"

    def probe(self) -> dict:
        try:
            k = self.engine()
            return {"provider": "kokoro", "available": True, "package": self.package(), "model_version": self.model_version(),
                    "voices": sorted(k.get_voices()), "license": KOKORO_LICENSE}
        except StoryPipeError as e:
            return {"provider": "kokoro", "available": False, "error": e.message, "license": KOKORO_LICENSE}

    def identity(self, prof: dict, speed: float) -> dict:
        return {"provider": "kokoro", "package": self.package(), "model_version": self.model_version(),
                "voice": prof["voice"], "lang": prof.get("lang", "en-us"), "speed": round(speed, 4)}

    def synthesize(self, text: str, prof: dict, speed: float, out: Path) -> dict:
        import soundfile as sf
        k = self.engine()
        if prof["voice"] not in k.get_voices():
            raise StoryPipeError("UNKNOWN_VOICE", f"kokoro voice {prof['voice']} not in voicepack", stage="voice")
        samples, sr = k.create(text, voice=prof["voice"], speed=float(speed), lang=prof.get("lang", "en-us"))
        if samples is None or len(samples) == 0:
            raise StoryPipeError("EMPTY_AUDIO", "kokoro returned no audio", stage="voice", retryable=True)
        sf.write(str(out), samples, sr, subtype="PCM_16")
        return {"model": "Kokoro-82M-v1.0-onnx", "license": KOKORO_LICENSE,
                "provenance": "hexgrad/Kokoro-82M v1.0 via thewh1teagle/kokoro-onnx model-files-v1.0 (local CPU)"}


class ImportProvider:
    name = "import"

    def __init__(self, root: Path):
        self.root = root

    def identity(self, prof, speed):
        return {"provider": "import"}

    def synthesize(self, text, prof, speed, out: Path, src: Path | None = None):
        if not src or not src.is_file():
            raise StoryPipeError("IMPORT_MISSING", f"recorded take missing: {src}", stage="voice")
        shutil.copyfile(src, out)
        return {"model": "imported-take", "license": prof.get("license", "per take (see profile)"), "provenance": f"imported {src.name}"}


class VoiceStage:
    def __init__(self, project, local_only: bool, tracer=None):
        self.project = project
        vf = project.file(project.data["paths"]["voices"], "voices file")
        self.cfg = load_json(vf)
        require_major(self.cfg, {1}, "voices file")
        self.voices_sha = sha_file(vf)
        self.local_only = local_only or self.cfg.get("local_only", True)
        self.cache = project.path("cache") / "voice"
        self.sr = project.fmt["sample_rate"]
        self._prov = {}
        self.tracer = tracer

    def profile(self, role: str) -> dict:
        prof = self.cfg["profiles"].get(role) or self.cfg["profiles"].get(self.cfg.get("role_aliases", {}).get(role, ""))
        if prof is None:
            raise StoryPipeError("NO_VOICE_PROFILE", f"no voice profile for role {role}", stage="voice")
        errs = check_policy(prof["provider"], self.local_only)
        if errs:
            raise StoryPipeError("PROVIDER_BLOCKED", "; ".join(errs), stage="voice")
        return prof

    def provider(self, name):
        if name not in self._prov:
            if name == "kokoro":
                self._prov[name] = KokoroProvider(self.cfg["providers"]["kokoro"], self.project.root)
            elif name == "import":
                self._prov[name] = ImportProvider(self.project.root)
            else:
                raise StoryPipeError("PROVIDER_UNAVAILABLE", name, stage="voice")
        return self._prov[name]

    def line(self, line: dict, out_dir: Path) -> tuple[dict, str]:
        """Synthesize/reuse one line. Returns (utterance record, reason)."""
        prof = self.profile(line["speaker"])
        perf = line.get("performance", "neutral")
        speed = float(prof.get("speed", 1.0)) * float(prof.get("performance_speed", {}).get(perf, 1.0))
        prov = self.provider(prof["provider"])
        text = norm_text(line.get("tts_text") or line["text"])
        ident = {**prov.identity(prof, speed), "text": text, "pipeline": PIPELINE, "sr": self.sr}
        if prof["provider"] == "import":
            src = self.project.file(prof["takes"][line["id"]])
            ident["take_sha256"] = sha_file(src)
        key = sha_json(ident)
        wav, meta_p = self.cache / f"{key}.wav", self.cache / f"{key}.json"
        reason = "cache_hit"
        if not (wav.is_file() and meta_p.is_file() and load_json(meta_p).get("wav_sha256") == sha_file(wav)):
            reason = "cache_miss"
            self.cache.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=self.cache) as td:
                raw = Path(td) / "raw.wav"
                info = prov.synthesize(text, prof, speed, raw, src) if prof["provider"] == "import" else prov.synthesize(text, prof, speed, raw)
                canon = Path(td) / "canon.wav"
                to_canonical(raw, canon, self.sr)
                canon.replace(wav)
            meta = {"cache_key": key, "identity": ident, **info, "wav_sha256": sha_file(wav)}
            save_json(meta_p, meta)
        meta = load_json(meta_p)
        a, _ = read_mono(wav)
        t, s0, s1 = trim_silence(a, self.sr)
        if len(t) == 0:
            raise StoryPipeError("SILENT_AUDIO", f"{line['id']}: silent take", stage="voice")
        t = peak_normalize(t)
        out = out_dir / f"{line['id']}.wav"
        write_pcm16(out, t, self.sr)
        rec = {"line_id": line["id"], "role": line["speaker"], "text": line["text"], "spoken_text": text,
               "text_sha256": sha_bytes(text.encode()), "performance": perf, "provider": prof["provider"],
               "voice": prof.get("voice"), "lang": prof.get("lang"), "speed": round(speed, 4),
               "model": meta.get("model"), "model_version": ident.get("model_version"), "package": ident.get("package"),
               "license": meta.get("license"), "provenance": meta.get("provenance"), "approval": prof.get("approval", "candidate"),
               "cache_key": key, "cache_wav": str(wav), "trim": [s0, s1], "samples": int(len(t)), "sample_rate": self.sr,
               "duration_ms": round(len(t) * 1000 / self.sr, 1), "wav": str(out), "wav_sha256": sha_file(out),
               "cost": {"status": "no_api_fee_local", "amount": None, "currency": None}}
        return rec, reason
