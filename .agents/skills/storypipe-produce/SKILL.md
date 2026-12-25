---
name: storypipe-produce
description: Produce, validate, preview, and inspect deterministic StoryPipe 0.9.0 cartoon or splitscreen episodes end-to-end. Use whenever running storypipe assets/contract/preflight/preview/produce, debugging alignment/font/cache issues, or checking QA reports.
---

# StoryPipe Produce (0.9.0)

StoryPipe is a deterministic, LLM-free engine. It validates, aligns, renders, encodes, and records full provenance. Creative decisions live in the episode plan (`contract v3`) and series repository — never in engine code.

## Modes & Precedence
Inspect anytime: `storypipe modes --json`.
- `cartoon` (default): full-frame 2D/hybrid episode (`episode.plan.json` → TTS/import WAVs → Whisper + Rhubarb → SVG/PNG rigs → FFmpeg MP4).
- `splitscreen`: live video + original stereo audio paired with a synchronized cartoon region (`source_media` + `source_edit` + `layout.regions`).

Precedence: CLI `--mode` > plan `"mode"` > `storypipe.project.json` `"mode"` > backwards-compatible inference. Conflicts fail closed (`INVALID_MODE`, `MODE_CONFLICT`, `MODE_REQUIREMENT`).

## Canonical Command Order
Always run from the series project root (or pass `--project <dir>`):

```bash
storypipe assets index --json --project <proj>
storypipe assets validate --json --project <proj>
storypipe contract validate --json --project <proj> <plan.json>
storypipe preflight --json --mode <cartoon|splitscreen> --project <proj> <plan.json>
storypipe preview --json --mode <cartoon|splitscreen> --local-only --project <proj> <plan.json>
# MANDATORY: visually inspect review/storyboard.png before full render
storypipe produce --json --mode <cartoon|splitscreen> --local-only --project <proj> <plan.json>
# MANDATORY: extract and visually inspect a 9-panel contact sheet from deliver/*.mp4
```

- CLI entry point when running from source checkout: `python -m storypipe.cli ...` (no `__main__.py`).
- `--local-only` is mandatory default; remote/paid voice providers require BOTH `voice_policy.allow_remote` and `--allow-remote`.
- Runs under `runs/<episode>/<run_id>/` are immutable. Never edit/delete them; re-run with `rerender`, `replay`, or a new `produce`.

## macOS, Font & Cache Rules
- `cairosvg` on macOS: `export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`.
- **German umlauts (`äöüß`):** StoryPipe's default fallback font renders tofu boxes. Set `captions.font` to a real glyph-complete TTF, e.g.:
  - `/Users/halteverbotsocialmacpro/Library/Fonts/Inter-VariableFont_opsz,wght.ttf`
  - `/System/Library/Fonts/Supplemental/Arial Bold.ttf`
- **Deterministic align cache parity:** `aligner_identity()` hashes `ctranslate2` version, `whisper_model_revision`, and `rhubarb_sha256`.
  - To reuse pinned baseline align caches (e.g. Katulu EP001 SFX lines like `*SNIFF*`), match the pinned `ctranslate2` version (e.g. `4.9.3`), keep `tools.rhubarb` unchanged, and isolate `HOME="$PWD/work-home"` while pointing `HF_HOME="$ORIG_HOME/.cache/huggingface"` so the final Whisper `s_review` check still finds local models offline (`HF_HUB_OFFLINE=1`).
- Rhubarb v1.14.0 path varies per machine — verify with `storypipe doctor --json` (`project.rhubarb_ok`, `project.font_ok`).

## Non-Negotiables
- Never forge approvals (`approved`, `final_ready`, `visual_review`, `character register --approve`, `voice approve`).
- Never claim pass from JSON flags alone — inspect `storyboard.png`, `contact_sheet.png`, and frames extracted from the **encoded MP4**.
- Report ALL findings and severities (including Low / Info / warnings such as `action_coverage`, `prop_layout`, cast-binding warnings, and `transcript_wer`).
- Use `storypipe inspect <run>` and `storypipe diagnose <run>` before guessing why a stage failed.
