# AGENTS.md - operating StoryPipe as an agent

StoryPipe is a deterministic engine. It makes no creative decisions and never calls an LLM. You (an agent or a
person) write the plan, create or approve assets and voices, and judge the review evidence. The engine validates, resolves,
renders, and records everything it did in its own trace. You do not need to summarise your actions for the log.

## Rules
- Do not edit engine code while producing an episode. Engine changes are separate versioned releases with tests.
  Every run records the engine version, the git commit and an integrity check of the installed files (`environment.json`).
- There is ONE input format: the episode plan contract v3 (`docs/CONTRACT.md`). Convert other formats with `storypipe import`.
  Other languages go into the same plan (`localizations`, contract 3.1), not into copies of it.
- Characters and voices are registry data in the series project (`registry/`). Register new ones with the CLI. No code change is needed.
- An approved character voice is never swapped. Approval is always an explicit command that names who approved.
- Never invent timing. Events are anchored to lines and words, and the engine resolves them from the generated recordings.
- Missing assets fail closed. Fix them through staging or an explicit substitution record. Never swap files silently.
- Local-only is the default. A remote or paid voice provider needs `voice_policy.allow_remote` in the project AND `--allow-remote`.
- Runs are immutable. Never edit or delete files in a run directory. Make a new run instead (`rerender`, `replay`, `produce`).
- Review output is evidence, not approval. Look at the frame PNGs, sheets and contact sheets yourself, or ask a human.
- Do not put secrets in plans, registry or project files. The trace writer redacts secrets, but do not rely on that.

## Global options
`--project <dir>` points at the series root (default: cwd). `--json` prints one envelope:
`{"ok", "command", "engine_version", ...}`. Exit code 0 means ok and 1 means failed or blocked. A failure carries `error{code, message, stage, details, retryable}`.
A run argument accepts a run directory, `<episode>/<run_id>` or `<episode>/latest`.

## Agent Skills (`.agents/skills/`)
Load the matching skill before starting multi-step work:
- [`storypipe-produce`](.agents/skills/storypipe-produce/SKILL.md) — deterministic `cartoon`/`splitscreen` episode runs, macOS/font/align-cache rules, visual QA.
- [`storypipe-podclip`](.agents/skills/storypipe-podclip/SKILL.md) — unified `storypipe clip ...` bridge to `podclip` (`PODCLIP_BIN` or shared venv) and splitscreen export.
- [`storypipe-assets`](.agents/skills/storypipe-assets/SKILL.md) — SVG/PNG rigs, chroma-key sprites, turnaround lateralities, registry approval hygiene.
- [`storypipe-hand-gates`](.agents/skills/storypipe-hand-gates/SKILL.md) — G00–G07 hand-integration pipeline, portable review ZIPs, fail-closed gate rules.

## Commands
| Command | Purpose |
|---|---|
| `version`, `doctor` | engine identity (version, commit, tag, uv.lock hash); toolchain check |
| `contract schema [name]` / `capabilities` / `validate <plan>` | schemas; vocabulary + inventory; schema, semantic, canon and localization validation |
| `import <src> --format episode-v2\|katulu-authoring-v1 -o plan.json` | convert another format into contract v3 |
| `preflight <plan> [--lang L]` | per asset and per voice/language: approved, present, compatible, missing or blocked |
| `assets index\|search\|show\|preview\|contact-sheet\|validate\|stage\|import` | asset library |
| `validate / plan / align / compile / preview / render <plan>`, `voice synth <plan>` | production up to a stage (each one makes a run) |
| `produce <plan> [--lang L] [--preview] [--allow-remote]` | full pipeline: MP4, report and Production ZIP |
| `inspect <run>` | ids, lineage, status, versions, characters/voices, stages, outputs, bundle |
| `diagnose <run>` | rule-based diagnosis: failed stage and step, error, failed subprocesses, likely causes, next commands |
| `replay <run> [--keep-cache]` | runs again from the run's input snapshot with a cold, isolated cache, then compares output hashes |
| `compare <runA> <runB>` | diff of engine, inputs, assets, voices, aligner, timing, captions, frames, mix and outputs (works on 0.1 runs too) |
| `rerender <run> --shot S [--shot ...] / --stage voice\|align\|render\|mix\|encode [--current-inputs]` | new run with lineage; only the targets are recomputed |
| `trace annotate --run <run> \| --plan <plan> [--lang] --kind decision\|note\|change\|review\|issue -m ... [--rationale] [--actor]` | notes supplied by an agent, kept apart from engine events |
| `voice list\|show\|register\|audition\|approve` | voice registry |
| `character search\|gaps\|workorder\|define\|samples\|check\|register\|show\|list` | character registry and onboarding |
| `registry migrate-voices` | move a 0.1 voices.json into registry/voices |
| `review <run>`, `animqa <run>`, `log <run>` | review packet; animation quality diagnostics (evidence only); step log |

## Typical loops
**Episode:** `contract capabilities`, then write the plan, then `contract validate`, then `preflight` (fix anything missing or blocked),
then `produce`, then `review` and look at the frames, then `inspect`/`diagnose`, then fix the data and run `rerender --shot` or a new `produce`.
Record why you made a creative choice with `trace annotate --plan ... --kind decision`. The next run takes it in as an
event marked as agent-supplied.

**New character:**
1. `character search <words>` to find a rig you can reuse.
2. `voice register`, then `voice audition`.
3. `character define <id> --rig R --voice en=<voice>`.
4. `character gaps`, then `character workorder`. Create the missing SVGs, then `assets stage/import`.
5. `character samples` makes turnaround, expression and mouth sheets plus voice samples. Look at them.
6. `character check`, then `character register` (candidate).
7. Human approval: `character register --approve --by <name>` and `voice approve --by <name>`.

**Another language:**
1. Add `localizations.<lang>` to the plan: text, optional captions, and an `anchor_map` for word-anchored events.
2. Bind a voice for that language, in the character's `voices` or in `localizations.<lang>.voices`.
3. Add `canon.localized.<lang>` to the project.
4. Run `preflight --lang <lang>`, then `produce --lang <lang>`.

## Acting (0.3)
- Put every visually relevant direction item in `blocks[].actions` and link events with `action`. Neutral/substituted never counts.
- Check `review/action_coverage.json` after a run: realized_not_visible means the event changed nothing on screen.
- Poses/hands/attachments are series data (`assets manifest-patch`), never engine code.

## Acting (0.4)
- One base rig per character; clothing is an outfit (`cast/actor/shot outfit`). Never register a costume as a second rig.
- Props in hands: `prop` channel with target = prop id and value `hold:<actor>:right_hand`, then `release|throw|drop|place:x,y`; start state via `held_by`. Prop state persists across the shots of a block (0.4.2). (0.5.1) `hide` then `hold` = the prop appears in the hand (no tween); a visible prop tweens in from where it is; release/throw/drop/place of a hidden prop fails with PROP_STATE.
- Gaze: `look` channel / `actor.look_at`. Sounds: `sfx` channel with a library sfx id (stage WAVs with kind `sfx`).
- Several shots in one line: `shot.cuts`. Pose sequences: rig `clips` + `clip` channel. Sitting/walking: pose `parts`, body `walk`.
- `contract capabilities --json` lists what is supported and what is not.
- Visibility gate (0.4.4): actor events (expression, look, clip, hand, pose, body, prop hold) are measured as changed pixels relative to the target head size; an event that restates the default (line performance, shot emotion, actor look_at) changes nothing and fails - do not author it.
- Emotional mouths (0.4.5): give a rig angles.<view>.mouth_sets.<set>.<viseme> and mouth_set_for {expression: set}; the current expression picks the set, lip-sync keeps the viseme. Sets must cover every viseme of the view.
- Hands (0.5 / 0.5.1): hand glyph elements with id "over" are drawn in front of the prop that hand holds. With several held props, each hand's over-layer is lifted after that hand's props. Pointing into the lens: pose limbs.<arm>.reach / upper / hand_scale foreshorten the arm.
- Coverage (0.5 / 0.5.1, contract 3.5): items carry stages; correct_target = share of changed pixels on the target's own visible figure (alpha of the figure cut from both compared frames; dark pixels count, occluders in front are subtracted); a change on another actor fails. `event_visibility[].on_target_method` says which check ran (posed_box_exclusive only as a logged fallback). Human stages come only from visual_review. Never write visual_review for your own work without a human look.
- Animqa (0.5.1): `storypipe animqa <run>` writes JSON+MD review evidence (frames, onion plan, optional motion/contact). It never grants artistic approval. Missing landmarks → `not_evaluated`, not PASS.
- Inserts (0.4.6): camera mode prop frames the first world prop where it is at the set-up start (held props included). A prop that must sit on the background foreground layer (counter, desk front) gets z foreground.
- Crowds (0.4.1, contract 3.4): staging never pushes a body out of frame; loosen overlap for one block with `blocks[].staging` (e.g. max_overlap 0.6).

## Animation control, contacts, hybrid layers (0.6 to 0.8)
- Timing is authored data: `animation.exposure`, channel `hold`, clip `keys` (kind / tween / ease / via / moving_hold), `end: hold`.
  `cut_policy`, `key_swaps`, `channel_order` and `secondary` change renders only when set (legacy otherwise).
- Head / body views: `head_view` + channel `view`; the rig must list the pair in `view_combinations` (else plan error).
- Grips and contacts are data (`grips`, `hold:<a>:<anchor>:<grip>`, channel `contact`); the engine measures, it does not solve IK.
- Run `animqa` (`--shot/--event/--flip/--register/--sbs`) and read `review/frame_meta.json`; not_evaluated is never a pass.
- Raster / 3D layers enter only as validated library rasters (render3d job -> output -> `import_layer` -> `assets manifest-patch`).
- `produce --draft` is for iteration only; a draft is never a final candidate.

## Run directory `runs/<episode>/<run_id>/`
- `trace.jsonl`: a span tree (run, stage, step, then subprocess/asset/qa events). Each event's `source` is engine or agent.
- Reports and records: `production_report.md`, `production_log.md`, `environment.json`, `inputs/` (the exact structured inputs), `preflight.json`.
- Plan, audio and timing: `plan.json`, `utterances.json`, `alignment.json`, `timeline.json`, `frames.json`, `voice/*.wav`, `audio/mix.wav`.
- Deliverables: `deliver/*.mp4|.srt|.thumbnail.png|*_production_bundle.zip`.
- Review and verification: `review/`, `verify.json`, `review.json`, `provenance.json`.
- `run_manifest.json`: the sha256 of every file.

Rules for runs:
- Files are read-only after the run finishes.
- Agent notes about a finished run go to `runs/<episode>/annotations/<run_id>.jsonl`.
- `production_id` stays the same across reruns of one episode and language.
- Caches are content-addressed in `<project>/cache` (voice, align, frames, mix, encode).
- Runs made by 0.1 (`runs/<episode>/<fingerprint>/`) stay untouched. `inspect`, `compare` and `diagnose` can read them.
