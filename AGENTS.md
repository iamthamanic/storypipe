# AGENTS.md - operating StoryPipe as an agent

StoryPipe is a deterministic engine. It makes no creative decisions and never calls an LLM. You (an agent or a
person) write the plan, create or approve assets, and judge the review evidence. The engine validates, resolves,
renders and records everything it did.

## Rules
- Do not edit engine code while producing an episode. Engine changes are separate versioned releases with tests.
- There is ONE input format: the episode plan contract v3 (`docs/CONTRACT.md`). Convert other formats with `storypipe import`.
- Never invent timing. Events are anchored to lines and words and resolved from the generated recordings.
- Missing assets fail closed. Fix them by adding assets through staging, or by writing an explicit substitution record in the
  series project. Never swap files silently.
- Local-only is the default and is enforced. Remote or paid providers are blocked. Nothing is ever published.
- Review output is evidence, not approval. Look at the frame PNGs and contact sheets yourself, or ask a human.

## Global options
`--project <dir>` points at the series root that holds `storypipe.project.json` (default: cwd). `--json` prints one JSON
envelope: `{"ok": bool, "command": ..., "engine_version": ..., ...}`. Exit code 0 means ok and 1 means failed or blocked. A failure carries
`error{code, message, stage, details, retryable}`.

## Commands
| Command | Purpose | Key JSON fields |
|---|---|---|
| `version` | engine version + git commit | engine |
| `doctor` | toolchain, optional packages, project tools (rhubarb, font) | required, optional, project |
| `contract schema [name]` | list the shipped JSON Schemas, or return one | schemas / schema, path |
| `contract capabilities` | machine-readable feature list: channels, anchors, views, visemes, cameras, importers, plus the project and library inventory | event_channels, library.rigs... |
| `contract validate <plan>` | schema + semantic + canon validation (uses project/library when found) | status, errors |
| `import <src> --format episode-v2\|katulu-authoring-v1 [--episode e.json] -o plan.json` | convert into contract v3, with a report of every dropped or changed field | out, import_report |
| `preflight <plan>` | per required asset: approved, present, compatible or missing, with id/version/hash and reason | items, counts, render_ready, final_ready, blocking |
| `assets index` | rebuild library_index.json from manifest.json | asset_count |
| `assets search [q] --kind --rig --angle --status --limit` | find assets | items |
| `assets show <id>` / `assets preview <id>` | descriptor / PNG preview (overlay drawn on its base) | asset / preview |
| `assets contact-sheet [q] [--ids ...] --out` | labelled grid PNG for visual review | contact_sheet |
| `assets validate` | index freshness, hashes, species/fang geometry rules | status, errors |
| `assets stage <svg> --kind --target --entry JSON` | put a candidate asset into staging (sanitised) | staged |
| `assets import <staged-dir>` | copy into the library (never overwrites), patch manifest, reindex | status |
| `validate / plan / voice / align / compile <plan>` | run production up to that stage | run, trace, production_log |
| `preview <plan>` | up to the storyboard (mid frame per shot) | storyboard |
| `render <plan>` | up to the encoded and verified MP4 (no review) | video, verify |
| `produce <plan> [--local-only] [--preview]` | full pipeline | video, storyboard, contact_sheet, thumbnail, srt, verify, transcript_wer |
| `review <run-dir>` | review packet: frame paths, contact sheet, timings, captions, checks, transcript, checklist | frames[], checklist[] |
| `log <run-dir> [--steps] [--stage S] [--all] [--write-md]` | execution log summary and steps from trace.jsonl | summary, steps |

## Typical agent loop
1. Run `storypipe contract capabilities --json` to learn the vocabulary and inventory.
2. Write `episodes/<id>.plan.json`, then run `contract validate`.
3. Run `preflight`. For every missing item, create an asset (stage + import) or add a substitution with a reason.
4. Run `produce --local-only`. Then read `review <run> --json`, open the frames and contact sheet, and check the checklist.
5. Use `log <run> --json` to see what ran, why, cache hits, and warnings.

## Run directory (`runs/<episode>/<fingerprint>/`)
`trace.jsonl`, `production_log.md`, `preflight.json`, `plan.json` (resolved), `utterances.json`, `alignment.json`,
`timeline.json`, `voice/*.wav`, `audio/mix.wav`, `deliver/*.mp4|.srt|.thumbnail.png`, `review/` (frames, storyboard, contact sheet),
`verify.json`, `review.json`, `provenance.json`. The fingerprint hashes plan, project, library, voices, substitutions and engine
version+commit. Caches are content-addressed in `<project>/cache`, so only changed lines and frames are recomputed.
