"""Cached VoiceEngine synthesis and run-level voice rendering."""
from __future__ import annotations

import tempfile
from ..audio import DELIVERY_FX, apply_delivery, peak_normalize, read_mono, to_canonical, trim_silence, write_pcm16
from ..errors import StoryPipeError
from ..registry import Registry, lang_match, lang_primary
from ..util import load_json, save_json, sha_bytes, sha_file, sha_json
from .providers import KOKORO_VOICE_LANG, PIPELINE, VoiceProvider, norm_text, policy_errors, provider_class
from pathlib import Path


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
