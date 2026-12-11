"""Provider-neutral voice engine.

A voice registry entry (registry/voices/<id>.json) names a provider; providers are adapters implementing VoiceProvider.
Adapters are found, in order: built-ins (kokoro, import) -> project voice_providers.<name>.adapter = "module:Class"
(optionally with adapter_path, a project-relative directory put on sys.path) -> Python entry points in group
'storypipe.voice_providers'. See docs/VOICE_ADAPTERS.md.

Policy: adapters declaring remote=True or paid=True are refused unless the project sets voice_policy.allow_remote=true
AND the command passes --allow-remote; their estimated/actual cost is recorded per line. No silent substitution: a
missing voice/model/language is an error, never a fallback to another voice or engine.
"""
from __future__ import annotations

import importlib
import shutil
import sys
import tempfile
import unicodedata
from importlib import metadata
from pathlib import Path

from .audio import DELIVERY_FX, apply_delivery, peak_normalize, read_mono, to_canonical, trim_silence, write_pcm16
from .errors import StoryPipeError
from .registry import Registry, lang_match, lang_primary
from .util import load_json, save_json, sha_bytes, sha_file, sha_json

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


class VoiceEngine:
    def __init__(self, project, local_only: bool = True, allow_remote: bool = False, tracer=None, registry: Registry | None = None,
                 force: bool = False, cache_root: Path | None = None):
        self.project = project
        self.registry = registry or Registry(project)
        self.local_only = local_only
        self.allow_remote = allow_remote and not local_only
        self.cache = Path(cache_root or project.path("cache")) / "voice"
        self.sr = project.fmt["sample_rate"]
        self._prov = {}
        self.tracer = tracer
        self.force = force

    def provider(self, name) -> VoiceProvider:
        if name not in self._prov:
            cls, origin = provider_class(name, self.project)
            errs = policy_errors(cls, self.project, self.local_only, self.allow_remote)
            if errs:
                raise StoryPipeError("PROVIDER_BLOCKED", "; ".join(errs), stage="voice")
            self._prov[name] = cls(self.project.data.get("voice_providers", {}).get(name, {}), self.project)
            self._prov[name].origin = origin
        return self._prov[name]

    def _synth_cached(self, text, voice, params):
        prov = self.provider(voice["provider"])
        ident = {**prov.identity(voice, params), "text": text, "pipeline": PIPELINE, "sr": self.sr}
        key = sha_json(ident)
        wav, meta_p = self.cache / f"{key}.wav", self.cache / f"{key}.json"
        reason = "cache_hit"
        if self.force or not (wav.is_file() and meta_p.is_file() and load_json(meta_p).get("wav_sha256") == sha_file(wav)):
            reason = "forced" if self.force and wav.is_file() else "cache_miss"
            self.cache.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=self.cache) as td:
                raw = Path(td) / "raw.wav"
                info = prov.synthesize(text, voice, params, raw)
                canon = Path(td) / "canon.wav"
                to_canonical(raw, canon, self.sr)
                canon.replace(wav)
            meta = {"cache_key": key, "identity": ident, **info, "wav_sha256": sha_file(wav)}
            meta.setdefault("cost", prov.estimate_cost(text, voice))
            save_json(meta_p, meta)
        return key, wav, load_json(meta_p), ident, reason, prov

    def line(self, line: dict, voice: dict, lang: str, out_dir: Path) -> tuple[dict, str]:
        """Synthesize/reuse one line with a registry voice. Returns (utterance record, reason)."""
        perf = line.get("performance", "neutral")
        ap = voice.get("acting_profile", {})
        speed = float(ap.get("speed", 1.0)) * float(ap.get("performance_speed", {}).get(perf, 1.0))
        text = norm_text(line.get("tts_text") or line["text"])
        if lang_match(voice["language"], lang):
            lang = voice["language"]  # the voice's own regional tag (en -> en-GB) drives the phonemizer
        delivery = line.get("delivery") or {}
        style = delivery.get("style", "normal")
        params = {"speed": speed, "lang": lang, "line_id": line["id"]} if voice["provider"] == "import" else {"speed": speed, "lang": lang}
        prov0 = self.provider(voice["provider"])
        if prov0.capabilities().get("expressive"):  # (0.3) only expressive adapters see performance data (Kokoro identity unchanged)
            pp = dict((ap.get("performance_params") or {}).get(perf) or {})
            pp.update((ap.get("delivery_params") or {}).get(style) or {})
            params.update({"performance": perf, "delivery": {"style": style, "intensity": delivery.get("intensity", 0.7)}, "provider_params": pp})
        take = int(line.get("take") or 0)
        if take and prov0.capabilities().get("takes"):  # (0.4) retakes: only providers that declare takes see the index
            params["take"] = take
        key, wav, meta, ident, reason, prov = self._synth_cached(text, voice, params)
        a, _ = read_mono(wav)
        t, s0, s1 = trim_silence(a, self.sr)
        if len(t) == 0:
            raise StoryPipeError("SILENT_AUDIO", f"{line['id']}: silent take", stage="voice")
        t = peak_normalize(t)
        fx = None
        if delivery:
            fx_cfg = ap.get("delivery_fx", {})
            if fx_cfg is not False:
                fx = {**DELIVERY_FX.get(style, {}), **((fx_cfg or {}).get(style) or {})}
                t = apply_delivery(t, self.sr, fx, float(delivery.get("intensity", 0.7)), seed=int(sha_bytes(line["id"].encode())[:8], 16))
        out = out_dir / f"{line['id']}.wav"
        write_pcm16(out, t, self.sr)
        rec = {"line_id": line["id"], "role": line["speaker"], "text": line["text"], "spoken_text": text, "language": lang_primary(lang) if lang else lang,
               "text_sha256": sha_bytes(text.encode()), "performance": perf, "provider": voice["provider"], "take": int(line.get("take") or 0),
               "provider_origin": getattr(prov, "origin", None), "voice_id": voice["voice_id"], "voice_version": voice["version"],
               "voice": voice.get("provider_voice"), "lang": ident.get("lang"), "speed": round(speed, 4),
               "model": meta.get("model"), "model_version": ident.get("model_version"), "package": ident.get("package"),
               "license": meta.get("license"), "provenance": meta.get("provenance"), "approval": voice["approval"]["status"],
               "cache_key": key, "cache_wav": str(wav), "trim": [s0, s1], "samples": int(len(t)), "sample_rate": self.sr,
               "duration_ms": round(len(t) * 1000 / self.sr, 1), "wav": str(out), "wav_sha256": sha_file(out),
               "cost": meta.get("cost") or {"amount": 0.0, "currency": "USD", "basis": "local"}}
        if delivery:
            rec["delivery"] = {"style": style, "intensity": delivery.get("intensity", 0.7), "fx": fx}
        if "provider_params" in params:
            rec["provider_params"] = params["provider_params"]
        return rec, reason

    def render_sample(self, voice: dict, text: str, out: Path, lang: str | None = None) -> dict:
        lang = lang or voice["language"]
        prov = self.provider(voice["provider"])
        if not prov.supports_language(lang):
            raise StoryPipeError("LANGUAGE_UNSUPPORTED", f"provider {voice['provider']} does not support {lang}", stage="voice")
        key, wav, meta, ident, reason, _ = self._synth_cached(norm_text(text), voice, {"speed": float(voice.get("acting_profile", {}).get("speed", 1.0)),
                                                                                    "lang": lang, "line_id": "_sample"} if voice["provider"] == "import"
                                                            else {"speed": float(voice.get("acting_profile", {}).get("speed", 1.0)), "lang": lang})
        a, _ = read_mono(wav)
        t, _, _ = trim_silence(a, self.sr)
        out.parent.mkdir(parents=True, exist_ok=True)
        write_pcm16(out, peak_normalize(t), self.sr)
        return {"wav": str(out), "wav_sha256": sha_file(out), "duration_ms": round(len(t) * 1000 / self.sr, 1), "cache_key": key,
                "model_version": ident.get("model_version"), "reason": reason, "cost": meta.get("cost")}


def voice_checks(voice: dict, lang: str, project, performances=(), local_only=True, allow_remote=False) -> list[dict]:
    """Preflight checks for one voice in one language (no synthesis): registry/lang/provider/policy/model/capabilities."""
    rows = []

    def add(check, status, reason):
        rows.append({"check": check, "status": status, "reason": reason})
    if not lang_match(voice["language"], lang):
        add("language_match", "blocked", f"voice language {voice['language']} != requested {lang}")
    else:
        add("language_match", "ok", voice["language"])
    try:
        cls, origin = provider_class(voice["provider"], project)
    except StoryPipeError as e:
        add("provider", "blocked", e.message)
        return rows
    errs = policy_errors(cls, project, local_only, allow_remote)
    add("provider_policy", "blocked" if errs else "ok", "; ".join(errs) or f"{voice['provider']} ({origin}, local)")
    if errs:
        return rows
    try:
        prov = cls(project.data.get("voice_providers", {}).get(voice["provider"], {}), project)
    except StoryPipeError as e:
        add("provider_config", "blocked", e.message)
        return rows
    if not prov.supports_language(lang):
        add("provider_language", "blocked", f"provider {voice['provider']} has no model for '{lang}' "
                                             f"(supported: {', '.join(prov.capabilities().get('languages', []))})")
    else:
        add("provider_language", "ok", f"{voice['provider']} supports {lang}")
    if voice["provider"] == "kokoro":
        try:
            mv = prov.model_version()
            add("model", "ok" if not voice.get("model_version") or voice["model_version"] == mv else "warning",
                mv if not voice.get("model_version") or voice["model_version"] == mv else f"model changed: registry {voice['model_version']} vs installed {mv}")
        except StoryPipeError as e:
            add("model", "blocked", e.message)
        pv = voice.get("provider_voice") or ""
        vl = KOKORO_VOICE_LANG.get(pv[:1])
        if vl and not lang_match(vl, lang):
            add("voice_language", "warning", f"kokoro voice {pv} is trained for {vl}, used for {lang} (accent will be non-native)")
    caps = set(voice.get("capabilities", {}).get("performances", []))
    unsupported = sorted({p for p in performances if p and p != "neutral" and caps and p not in caps})
    if unsupported:
        add("performances", "unsupported", f"voice cannot act {unsupported}; rendered as neutral delivery (speed only)")
    elif performances:
        add("performances", "ok", "all requested performances mapped")
    return rows
