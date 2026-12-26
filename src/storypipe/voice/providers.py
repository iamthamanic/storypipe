"""Voice provider interface, KokoroProvider, ImportProvider, and lookup."""
from __future__ import annotations

import importlib
import shutil
import sys
import unicodedata
from ..errors import StoryPipeError
from ..registry import lang_match, lang_primary
from ..util import sha_file
from importlib import metadata
from pathlib import Path


PIPELINE = "pcm16-mono/v1"
ENTRY_POINT_GROUP = "storypipe.voice_providers"
KOKORO_LICENSE = ("Kokoro-82M v1.0 weights+voicepacks: Apache-2.0 (hexgrad/Kokoro-82M); kokoro-onnx: MIT; "
                  "runtime G2P phonemizer/espeak-ng: GPL-3.0 (separate tools)")


def norm_text(t: str) -> str:
    return " ".join(unicodedata.normalize("NFC", t).split())


class VoiceProvider:
    """Adapter interface. Subclass, set name/remote/paid, implement capabilities/probe/identity/synthesize."""
    name = "base"
    remote = False
    paid = False
    license = "unspecified"

    def __init__(self, cfg: dict, project):
        self.cfg = cfg or {}
        self.project = project

    def capabilities(self) -> dict:
        return {"languages": ["*"], "speed_control": False, "performances": ["neutral"], "max_chars": None}

    def supports_language(self, lang: str) -> bool:
        langs = self.capabilities().get("languages", ["*"])
        return "*" in langs or any(lang_match(l, lang) for l in langs)

    def probe(self) -> dict:
        return {"provider": self.name, "available": True}

    def identity(self, voice: dict, params: dict) -> dict:
        return {"provider": self.name, "voice": voice.get("provider_voice"), **params}

    def estimate_cost(self, text: str, voice: dict) -> dict:
        return {"amount": 0.0, "currency": "USD", "basis": "local" if not (self.remote or self.paid) else "unknown"}

    def synthesize(self, text: str, voice: dict, params: dict, out: Path) -> dict:
        raise NotImplementedError


KOKORO_LANGS = {"en-us": "en-us", "en-gb": "en-gb", "es": "es", "fr": "fr-fr", "hi": "hi", "it": "it", "ja": "ja", "pt": "pt-br", "zh": "cmn"}
KOKORO_VOICE_LANG = {"a": "en-us", "b": "en-gb", "e": "es", "f": "fr", "h": "hi", "i": "it", "j": "ja", "p": "pt", "z": "zh"}


class KokoroProvider(VoiceProvider):
    name = "kokoro"
    license = KOKORO_LICENSE

    def __init__(self, cfg, project):
        super().__init__(cfg, project)
        for k in ("model_path", "voices_path"):
            if k not in self.cfg:
                raise StoryPipeError("VOICE_PROVIDER_CONFIG", f"voice_providers.kokoro.{k} not configured in project", stage="voice")
        self.model = (project.root / self.cfg["model_path"]).resolve()
        self.voicepack = (project.root / self.cfg["voices_path"]).resolve()
        self.expected = self.cfg.get("sha256", {})
        self._k = None
        self._ver = None

    def capabilities(self):
        return {"languages": sorted(KOKORO_LANGS), "speed_control": True, "performances": ["*speed-mapped"],
                "emotion_control": False, "max_chars": 510, "note": "Kokoro-82M v1.0 voicepacks; no German model"}

    @staticmethod
    def espeak_lang(lang: str) -> str | None:
        l = (lang or "").lower().replace("_", "-")
        return KOKORO_LANGS.get(l) or KOKORO_LANGS.get(lang_primary(l)) or ("en-us" if lang_primary(l) == "en" else None)

    def engine(self):
        if self._k is None:
            try:
                from kokoro_onnx import Kokoro
            except ImportError as e:
                raise StoryPipeError("VOICE_ENGINE_MISSING", f"kokoro-onnx not installed (pip install 'storypipe[voice]'): {e}", stage="voice")
            for p in (self.model, self.voicepack):
                if not p.is_file():
                    raise StoryPipeError("VOICE_MODEL_MISSING", f"missing model file {p}", stage="voice")
            self._k = Kokoro(str(self.model), str(self.voicepack))
        return self._k

    def model_version(self) -> str:
        if self._ver is None:
            if not self.model.is_file() or not self.voicepack.is_file():
                raise StoryPipeError("VOICE_MODEL_MISSING", f"kokoro model files missing ({self.model.name}, {self.voicepack.name})", stage="voice")
            hm, hv = sha_file(self.model), sha_file(self.voicepack)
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
                    "voices": sorted(k.get_voices()), "license": KOKORO_LICENSE, "capabilities": self.capabilities()}
        except StoryPipeError as e:
            return {"provider": "kokoro", "available": False, "error": e.message, "license": KOKORO_LICENSE, "capabilities": self.capabilities()}

    def identity(self, voice, params):
        return {"provider": "kokoro", "package": self.package(), "model_version": self.model_version(),
                "voice": voice["provider_voice"], "lang": self.espeak_lang(params["lang"]), "speed": round(params["speed"], 4)}

    def synthesize(self, text, voice, params, out):
        import soundfile as sf
        k = self.engine()
        if voice["provider_voice"] not in k.get_voices():
            raise StoryPipeError("UNKNOWN_VOICE", f"kokoro voice {voice['provider_voice']} not in voicepack", stage="voice")
        el = self.espeak_lang(params["lang"])
        if el is None:
            raise StoryPipeError("LANGUAGE_UNSUPPORTED", f"kokoro has no model for language {params['lang']}", stage="voice")
        samples, sr = k.create(text, voice=voice["provider_voice"], speed=float(params["speed"]), lang=el)
        if samples is None or len(samples) == 0:
            raise StoryPipeError("EMPTY_AUDIO", "kokoro returned no audio", stage="voice", retryable=True)
        sf.write(str(out), samples, sr, subtype="PCM_16")
        return {"model": "Kokoro-82M-v1.0-onnx", "license": KOKORO_LICENSE,
                "provenance": "hexgrad/Kokoro-82M v1.0 via thewh1teagle/kokoro-onnx model-files-v1.0 (local CPU)",
                "cost": {"amount": 0.0, "currency": "USD", "basis": "local"}}


class ImportProvider(VoiceProvider):
    """Recorded takes: voice.provider_config.takes = {line_id: project-relative wav}."""
    name = "import"
    license = "per take (see voice entry)"

    def _src(self, voice, params):
        takes = (voice.get("provider_config") or {}).get("takes", {})
        rel = takes.get(params.get("line_id") or "_sample")
        if not rel:
            raise StoryPipeError("IMPORT_MISSING", f"voice {voice['voice_id']}: no recorded take for line {params.get('line_id')}", stage="voice")
        return self.project.file(rel)

    def identity(self, voice, params):
        src = self._src(voice, params)
        if not src.is_file():
            raise StoryPipeError("IMPORT_MISSING", f"recorded take missing: {src}", stage="voice")
        return {"provider": "import", "take_sha256": sha_file(src)}

    def synthesize(self, text, voice, params, out):
        src = self._src(voice, params)
        if not src.is_file():
            raise StoryPipeError("IMPORT_MISSING", f"recorded take missing: {src}", stage="voice")
        shutil.copyfile(src, out)
        return {"model": "imported-take", "license": voice.get("license", "per take"), "provenance": f"imported {src.name}",
                "cost": {"amount": 0.0, "currency": "USD", "basis": "recorded"}}


BUILTIN = {"kokoro": KokoroProvider, "import": ImportProvider}


def provider_class(name: str, project):
    cfg = project.data.get("voice_providers", {}).get(name, {})
    spec = cfg.get("adapter")
    if spec:
        mod, _, cls = spec.partition(":")
        if cfg.get("adapter_path"):
            ap = str(project.file(cfg["adapter_path"], "adapter_path"))
            if ap not in sys.path:
                sys.path.insert(0, ap)
        try:
            return getattr(importlib.import_module(mod), cls), f"project:{spec}"
        except (ImportError, AttributeError) as e:
            raise StoryPipeError("PROVIDER_UNAVAILABLE", f"voice adapter {spec} not importable: {e}", stage="voice")
    if name in BUILTIN:
        return BUILTIN[name], "builtin"
    for ep in metadata.entry_points(group=ENTRY_POINT_GROUP):
        if ep.name == name:
            return ep.load(), f"entry_point:{ep.value}"
    raise StoryPipeError("UNKNOWN_PROVIDER", f"unknown voice provider '{name}' (not builtin, not in project voice_providers, "
                                             f"no '{ENTRY_POINT_GROUP}' entry point)", stage="voice")


def available_providers(project) -> dict:
    out = {k: "builtin" for k in BUILTIN}
    for k, v in project.data.get("voice_providers", {}).items():
        if v.get("adapter"):
            out[k] = f"project:{v['adapter']}"
    for ep in metadata.entry_points(group=ENTRY_POINT_GROUP):
        out.setdefault(ep.name, f"entry_point:{ep.value}")
    return out


def policy_errors(cls, project, local_only: bool, allow_remote: bool) -> list[str]:
    if getattr(cls, "remote", False) or getattr(cls, "paid", False):
        if not project.data.get("voice_policy", {}).get("allow_remote"):
            return [f"provider '{cls.name}' is remote/paid; blocked (project voice_policy.allow_remote is false)"]
        if not allow_remote:
            return [f"provider '{cls.name}' is remote/paid; blocked (pass --allow-remote to opt in explicitly)"]
    return []
