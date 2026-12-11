# StoryPipe

Deterministic, data-driven production engine for 2D vertical (1080x1920) dialogue shorts: layered SVG rigs, local TTS,
measured word timing, phonetic visemes, word-chunk captions, H.264/AAC export, review packets and full provenance.

The engine has **no series content**. A series lives in its own project folder (`storypipe.project.json`, library,
character and voice registry, episodes, runs). Creative work (writing, directing, asset design, visual review) happens outside the engine,
by people or agents. The engine turns approved inputs into the same output every time.

```
uv tool install dist/storypipe-0.2.0-py3-none-any.whl --with 'storypipe[voice,align]'   # or: pip install 'storypipe[all]'
storypipe doctor --project <series> --json
storypipe contract capabilities --project <series> --json
storypipe import old_episode.json --format episode-v2 -o episodes/001.plan.json
storypipe preflight episodes/001.plan.json --project <series> --json
storypipe produce episodes/001.plan.json --project <series> --local-only --json
storypipe review <run-dir> --json
storypipe log <run-dir> --json
storypipe inspect <ep>/latest --json; storypipe diagnose <run> --json; storypipe replay <run> --json
storypipe compare <runA> <runB> --json; storypipe rerender <run> --shot B01_S02 --json
storypipe character list --json; storypipe voice list --json; storypipe produce <plan> --lang es --json
```

- One input format: the episode plan contract (`docs/CONTRACT.md`, schemas in `src/storypipe/schemas/`).
- Every command has `--json`. Agent guide: `AGENTS.md`. Voice adapters: `docs/VOICE_ADAPTERS.md`.
- Every run is immutable and fully traced: span-tree trace.jsonl, production report, environment record, inputs snapshot
  and Production ZIP. Secrets are redacted when written.
- System requirements: FFmpeg/ffprobe, Cairo, libsndfile; optional extras: `voice` (kokoro-onnx), `align` (faster-whisper),
  and the Rhubarb Lip Sync binary (path in the project `tools.rhubarb`).
- Local-only by default. No paid APIs, nothing is published.

License: MIT (see LICENSE). Third-party models/tools keep their own licenses (Kokoro-82M Apache-2.0, kokoro-onnx MIT,
espeak-ng/phonemizer GPL-3.0 as separate runtime tools, faster-whisper MIT, Whisper weights MIT, Rhubarb MIT).
