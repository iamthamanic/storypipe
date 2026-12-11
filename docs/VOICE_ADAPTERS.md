# Voice adapters

StoryPipe's voice engine does not depend on any one provider. A **voice registry entry** (`registry/voices/<id>.json`, schema `voice.v1`)
names a `provider`. The provider is an adapter class that implements `storypipe.voice.VoiceProvider`.

## Where adapters come from (first match wins)
1. **Project configuration** (no engine change):
   ```json
   "voice_providers": { "mytts": { "adapter": "my_tts_adapter:MyTTS", "adapter_path": "adapters", "any": "config" } }
   ```
   `adapter_path` is a project-relative directory that is put on `sys.path`. The adapter receives the whole `voice_providers.<name>` object as `cfg`.
2. **Built-ins**: `kokoro` (local Kokoro-82M v1.0 through kokoro-onnx) and `import` (recorded takes).
3. **Python entry points** in group `storypipe.voice_providers`, for adapters shipped as their own package:
   ```toml
   [project.entry-points."storypipe.voice_providers"]
   mytts = "my_tts_adapter:MyTTS"
   ```

## Interface
```python
from storypipe.voice import VoiceProvider

class MyTTS(VoiceProvider):
    name = "mytts"
    remote = False          # True if it calls a network service
    paid = False            # True if a call can cost money
    license = "..."

    def capabilities(self):  # used by preflight
        return {"languages": ["en", "es"], "speed_control": True, "performances": ["neutral", "angry"], "max_chars": 500}

    def probe(self):         # availability + model version, for 'voice show'
        return {"provider": self.name, "available": True, "model_version": "..."}

    def identity(self, voice, params):   # everything that changes the audio -> cache key + provenance
        return {"provider": self.name, "model_version": "...", "voice": voice["provider_voice"], **params}

    def estimate_cost(self, text, voice):
        return {"amount": 0.0, "currency": "USD", "basis": "local"}

    def synthesize(self, text, voice, params, out):   # write a WAV file to 'out'
        ...
        return {"model": "...", "license": self.license, "provenance": "...",
                "cost": {"amount": 0.0, "currency": "USD", "basis": "local"}}
```
`params` holds `speed` (voice acting profile x line performance), `lang`, and `line_id` for `import`.
The engine converts the WAV to 48 kHz mono PCM16, trims silence and peak-normalises it. It caches by `identity`, and records
the result, cost and model version for each line in `utterances.json`, `provenance.json` and `trace.jsonl`.

## Policy
- Adapters with `remote=True` or `paid=True` are refused unless the project sets `"voice_policy": {"allow_remote": true}`
  **and** the command passes `--allow-remote`. The default is local-only. Costs are recorded per line and summed per run.
- No silent substitution: a missing model, voice, language or take is an error. The engine never falls back to another voice or provider.
- An **approved** character voice is never swapped automatically (`storypipe character define --allow-voice-change --reason`).
- Never put API keys in registry or project files. Read them from environment variables inside the adapter. When the trace and report are written,
  secret-looking values are redacted, as are the values of env vars named like *KEY*, *TOKEN*, *SECRET* or *PASSWORD*.

## Built-in providers
| Provider | Languages | Notes |
|---|---|---|
| `kokoro` | en-us, en-gb, es, fr, hi, it, ja, pt-br, zh | Runs locally on CPU. Model and voicepack sha256 are pinned in `voice_providers.kokoro.sha256`. **No German**, so preflight blocks `de`. Performances map to speed only. |
| `import` | any | `provider_config.takes = {line_id: wav}`. `_sample` is used for auditions and character samples. |

## Registering a voice (data only)
```
storypipe voice register --id katulu.es --provider kokoro --provider-voice em_alex --language es-ES \
   --performance-speed '{"manic": 1.08}' --performances manic smug --sample-text "es=¿Quieres saber cómo ganar dinero rápido?" --json
storypipe voice audition katulu.es --json        # WAVs + Whisper intelligibility (technical check, not approval)
storypipe voice approve katulu.es --by "<name>"  # explicit human approval
```

## Expressive providers (0.3)
A provider whose `capabilities()` returns `"expressive": True` receives, per line, `performance` (emotion label),
`delivery` ({style, intensity}) and `provider_params` (from the voice's acting_profile `performance_params` /
`delivery_params`, e.g. an instruct text). Non-expressive providers get exactly the 0.2 call, so approved voices keep their
identity. Post FX per delivery style can be disabled with acting_profile `delivery_fx: false`.
Heavy local models (e.g. a separate venv) are best wrapped as a project adapter that talks to a worker subprocess; the adapter
file lives in the series project or an adapter directory, never in core.

## Takes (0.4)
An adapter whose `capabilities()` returns `"takes": True` receives `params["take"]` (int > 0) when a plan line sets `take`. It must produce a different, deterministic take (e.g. derive the seed from the voice seed and the take) and include the take in `identity()` so the voice cache separates takes.
