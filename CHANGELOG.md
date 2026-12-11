# Changelog

All notable changes to this project are documented here. The format follows Keep a Changelog; versions follow SemVer.

## [0.1.0] - 2026-12-11

### Added
- Standalone `storypipe` CLI (src layout, uv, hatchling) with `--json` output on every command.
- Production data contract: episode_plan v3 JSON Schema (cast, character instances, views, positions, poses, costumes,
  props, cameras/shot types, caption word ranges, speech-anchored events) plus project/voices/substitutions/library schemas;
  `contract schema|capabilities|validate`. Unknown major schema versions are rejected.
- Importers into the contract: StoryPipe v4 `episode-v2` and katulu-scriptwriter `katulu-authoring-v1` (`storypipe import`).
- Asset library: content-versioned index, search/show/preview/contact sheets, species/fang validation, staging gate (stage -> import, no overwrite).
- `preflight`: per-asset approved | present | compatible | missing with resolved id/version/hash and reasons.
- Production pipeline (`produce`): validate, resolve, Kokoro voice (local), faster-whisper word timing, Rhubarb visemes,
  sample-clock timeline (12 fps, half-open frames), deterministic SVG composition with camera presets, Pillow captions,
  content-addressed frame cache, loudnorm mix, H.264/AAC faststart export, ffprobe/decode verification, SRT, thumbnail,
  storyboard + contact sheet, geometric review checks, transcript check, provenance manifest.
- Execution trace: `trace.jsonl` per run (code, engine version+commit, inputs, reason, duration, outputs, status),
  generated `production_log.md`, `storypipe log <run> --json`.
