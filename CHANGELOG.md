# Changelog

All notable changes to this project are documented here. The format follows Keep a Changelog; versions follow SemVer.

## [0.3.1] - 2026-12-11

Patch from the BENCH01/EP001 preparation (docs/DEVELOPMENT_LOG.md steps 42-44). No contract change (3.2).

### Fixed
- Rigs without a skeleton ignored `body` events (human reactions such as recoil/shake/lean were silent). They now get the
  procedural motion as one whole-actor transform about the rig's ground point. Talk accents stay skeleton-only.
- `assets import` crashed after copying the file when the staged item had no manifest entry (attachment art).
- `contract capabilities` still listed limb rigs as unsupported; the list now names the real gaps (props channel, gaze, walk cycles).

### Compatibility
- Frames of plans that use `body` events on non-skeleton rigs change (they were not animated before). Earlier runs stay untouched.

## [0.3.0] - 2026-12-11

Acting release from the EP041 root cause ("569 frames, 0 animation events"): the 0.2.x plan carried acting only as free
direction text, line poses were substituted with neutral, and frame state/compose ignored pose events. Contract 3.2.

### Added
- **Part-rig posing** (rigmotion.py): optional rig `skeleton` (pivots, limbs as 3-point polylines, hand groups, hip/neck),
  named `poses` (limb angles, torso lean, head tilt, root offset, hand glyphs, z-front parts, per-angle overrides), procedural
  `body` motions (lean_in, jump, bounce, recoil, shake, nod, ...), talk accents. Parent transforms (root -> torso -> head -> attachments)
  apply to children. Mirror-wrapped views are handled (overlay = W·D·W⁻¹). Pose changes tween over `director.pose_tween_frames` (default 3).
- **Anchored attachments**: rig `attachments` place an art file on a per-view anchor (part + path + point + offset) inside the parent part,
  with z front/back/before:<id> or hidden per view; they follow head/body transforms and mirroring. Fixes free-floating earrings generically.
- Channels `body` and `hand` (left|right|both:<shape>), event `intensity`.
- **Action Coverage**: `blocks[].actions` (id, text, kind, required, status static|not_implemented + reason), `event.action` and `line.action`.
  plan stage writes `action_coverage_planned.json`; review renders every visual event counterfactually (frame with vs without the event,
  low-res raster) and writes `review/action_coverage.json` with states realized_visible / realized_not_visible / substituted / missing /
  static / not_implemented. QA checks `action_coverage` and `events_have_visible_effect`. Direction text without an action list fails the check.
  Substituted events (e.g. pose -> neutral) never count as implemented.
- Report: animation events by channel, action-coverage table, separate quality gates (technically validated / assets resolved /
  preview renderable / visually checked / audio checked / final approved).
- Camera: `tilt_deg` (dutch), `vertical` low/high perspective warp with background parallax, group framing `fit: bodies`.
- Staging solver (margins, overlap, scale-down; corrections recorded in `plan.staging_corrections`); props that cover a head/body go behind.
- Captions: placement chosen per chunk by a busyness score over candidate boxes; optional backdrop plate (auto/always/never).
- Delivery: `line.delivery` {style normal|soft|whisper|loud|shout, intensity}. Providers that declare `capabilities()["expressive"]`
  receive performance/delivery/provider_params; others (Kokoro) are unchanged. Optional post FX (whisperize, drive, gain).
- `assets manifest-patch --at rigs.<rig>.{skeleton,poses,body_box,attachments}` (validated, logged to library/manifest_patches.jsonl).
- Review checks bodies_inside_frame, actors_not_overlapping, captions_readable_backdrop.
- Full SVG path parser (relative commands) for anchors.

### Changed
- episode_plan contract 3.2 (3.0/3.1 plans remain valid). Library manifest schema: poses list|object, skeleton, hands, body_box, attachments.
- RENDERER_VERSION frame-r2: frame cache keys change, frames re-render once. Earlier runs stay untouched.

### Not in this release (open)
- Prop attach/detach/throw channel with hand anchors, gaze/look channel, walk cycles, sit poses, smears/squash as rig features.



Patch release from the EP041 production stop (see docs/DEVELOPMENT_LOG.md steps 30-33). No contract change (episode_plan stays 3.1).

### Fixed
- Aligner word mapping: script tokens are matched to groups of 1-3 recognised words (and the reverse) when their normalised
  spellings agree. Hyphenated compounds ("Wi-Fi" ~ "Wi" "-Fi", "terms-of-service" ~ "terms of service") and English contractions
  ("they're" ~ "they are", "can't" ~ "cannot", and back) now get measured timing. Matches are flagged per word ("group match with ...")
  and listed in the line report as group_matched. Genuinely missing words still fail.
- Deterministic Whisper decoding: temperature 0 only (no temperature fallback), beam 5, one CPU thread, and compute type float32.
  int8 kernels were measured to return different words/probabilities for identical audio depending on buffer memory layout.
  Decoding settings, thread count and compute type are recorded in the aligner identity, provenance, the review transcript step and the report.
- diagnose: ALIGNMENT_FAILED distinguishes "tokenisation mismatch" (words present in the recognised text) from "recogniser did not hear".
  The line report now lists unmatched words even when the min-ratio check fails.
- validate is read-only and no longer creates a run directory.

### Compatibility
- Aligner identity changes (decoding, compute type, mapper version, cache v5): alignments are recomputed once. Earlier runs stay untouched.
- Alignment is about 2x slower (float32).

## [0.2.0] - 2026-12-11

### Added
- **Tracing and observability.** The trace is now a span tree: `event_id`, `span_id`/`parent_id`, a stable `step_id`, `stage_start/stage_end` and `step_start/step`.
  - New event kinds: subprocess, environment, inputs_snapshot, voice_use, character_use, asset_use, model_use, animation_event, qa_check, warning, error, retry, fallback, correction, agent_annotation.
  - Each event's `source` is `engine` or `agent`.
  - Every step and span records CPU time (self and children) and peak RSS. Each run records its wall time and its cost (0 for local providers).
- All engine subprocesses (ffmpeg, ffprobe, rhubarb, git) now go through `storypipe.proc` and are traced: argv, return code, duration, child CPU and stderr tail.
- **Secret redaction** at write time (`storypipe.redact`). It covers trace, report, provenance, environment, bundle, argv and annotations, and works from key/token patterns plus the values of env vars with secret-like names. Only env var names are ever recorded.
- **Immutable runs**: `runs/<episode>/<run_id>/` with a stable `production_id` (project + episode + language + preview). Each run writes:
  - `environment.json`: engine identity, installed-wheel integrity against RECORD, dependency freeze and hash, tool versions, series git state.
  - `inputs/`: a snapshot of every structured input.
  - `production_report.md`.
  - `run_manifest.json`: the sha256 of every file.
  - A **Production ZIP**: trace, report, provenance, manifests, inputs, schemas, schema versions, and refs.json with media referenced by hash.
  - Files are read-only once the run ends.
- Failed runs are fully documented: `run_end` with the failed stage, error events, tracebacks, report, manifest and bundle.
- Code-change detection: engine files are checked against the wheel RECORD at run start and end, and a dirty series-project git state is recorded.
- New commands, all with `--json`:
  - `inspect`.
  - `diagnose` (rule-based).
  - `replay`: cold isolated cache, then hash checks on takes, alignment, timeline, frames, mix and MP4.
  - `compare`: also reads 0.1 runs.
  - `rerender --shot/--stage`: a new run with lineage. Only the forced shots are re-rendered; everything else comes from cache.
  - `trace annotate`: agent notes and decisions, recorded as agent-supplied events.
- Mix and encode outputs are content-addressed in the project cache, so they are reused across runs.
- **Character registry** (`registry/characters/<id>.json`, schema character.v1). Entries are versioned with history, approval, samples and QA.
  Onboarding: `character search|gaps|workorder|define|samples|check|register|show|list`.
- **Voice registry** (`registry/voices/<id>.json`, schema voice.v1): provider, model version, voice id, language, accent, acting profile, capabilities, license, approval.
  - Commands: `voice list|show|register|audition|approve`, plus `voice synth` (the old `voice <episode>` still works).
  - An approved character voice is never swapped automatically (`VOICE_SWAP_BLOCKED`).
- **Pluggable voice providers** (`VoiceProvider`): built-ins kokoro and import, project-configured adapters (`voice_providers.<name>.adapter`), and entry points (`storypipe.voice_providers`).
  A remote or paid provider needs `voice_policy.allow_remote` plus `--allow-remote`, and its cost is recorded. See docs/VOICE_ADAPTERS.md.
- **Contract 3.1** (minor; optional fields only): `cast.character`, `lines[].tts_text`, and a `localizations` layer with per-line text, captions and `anchor_map`. A word anchor without a mapping is an error.
  - `produce/preflight --lang` recompute audio, word timing (Whisper in that language), visemes (Rhubarb phonetic for non-English), captions and timeline.
  - Localized canon comes from `canon.localized`.
- Preflight voice rows `voice/<ROLE>/<lang>` check the registry entry, language match, provider policy, provider language support, model hash and performance capabilities. A row can be `blocked` (Kokoro has no German).
- `registry migrate-voices` (0.1 voices.json -> registry). The build stamp now includes the uv.lock sha256 and the git tag.

### Changed
- Word tokens are Unicode-aware (ASCII results unchanged), and token normalisation strips diacritics.
- `preflight.json` moves to schema 1.1 (language, blocked_voices). `provenance.json` moves to 1.1 (run_id, production_id, language, lineage, characters, voice_registry, cost).
- `voices.json` (voices.v1) is now legacy. The engine reads voices from the registry only.

### Fixed (found in pre-tag smoke runs)
- Language tag "en" now resolves to the voice's own tag (en-us) instead of failing with LANGUAGE_UNSUPPORTED.
- compare against 0.1 runs only compares fields both runs record.
- Transcript QA runs per line window on the final mix; whole-mix WER is informational.
- faster-whisper runs with cpu_threads=1 (in the aligner identity) for deterministic alignment; 0.1 alignment caches are recomputed once.
- character search expression list, character workorder stage command (--entry), contact sheets (light background, uniform tiles).

### Compatibility
- 0.1 runs are never modified. `inspect`, `compare` and `diagnose` can read them. They cannot be replayed exactly because they have no input snapshot.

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
