# StoryPipe production data contract

StoryPipe owns this contract. Authoring tools (for example the katulu-scriptwriter skill) produce it, or convert into it
with `storypipe import`. The renderer accepts no other format.

Machine-readable sources:
- Schemas ship inside the package: `src/storypipe/schemas/*.schema.json` (`storypipe contract schema [name] --json`).
- Capabilities: `storypipe contract capabilities [--project P] --json`.
- Validator: `storypipe contract validate <plan> --json`. Asset readiness: `storypipe preflight <plan> --json`.
- Examples (validated in CI): `examples/two_hander.plan.json`, `examples/legacy_episode_v2.json` with its imported plan.

## Versioning
Every document carries `schema_version` as MAJOR.MINOR. The engine rejects majors it does not know. A minor version only
adds optional fields. episode_plan is major **3** (current minor **3.9**). Major 2 is the StoryPipe v4 handoff draft, which must go through `storypipe import`.
project, voices (legacy), substitutions, library_manifest, **voice** and **character** are major **1**.

## Three stages
1. **Authored plan** (episode_plan v3, written by humans or agents). Immutable dialogue, cast, blocking, cameras, props,
   caption word ranges, and events anchored to speech. It contains no seconds anywhere. The schema rejects estimate fields
   such as `draft_start_s`.
2. **Resolved plan** (`runs/.../plan.json`, written by the engine). Exact asset ids, substitutions used, camera presets, and
   `preflight.json`. Asset ids, versions and hashes are verified against the library index.
3. **Compiled timeline** (`timeline.json`, written by the engine). Built from the generated 48 kHz recordings: measured word
   times (faster-whisper), Rhubarb visemes, integer half-open frame ranges at 12 fps, caption, event and blink windows.

## episode_plan v3 (summary - schema is authoritative)
```
{ "schema_version": "3.0", "kind": "storypipe.episode_plan", "episode_id", "title", "language", "status",
  "cast": { "<ROLE>": { "rig", "species", "voice_profile" } },              # speaker -> character + voice
  "blocks": [ { "id", "background": { "id", "view" }, "direction",
      "actors": [ { "id", "role", "view", "position": [x, ground_y], "scale", "z", "costume", "pose", "look_at" } ],
      "props":  [ { "id", "view", "attach": "speaker|focus|<actor id>|screen" } ],
      "lines":  [ { "id", "speaker", "text", "performance", "pose", "after_pause_ms" } ],
      "shots":  [ { "id", "line_id", "camera", "focus", "transition", "emotion",
                    "captions": [ { "word_start", "word_end", "emphasis": "normal|punch" } ],   # [start,end) word tokens
                    "events":   [ { "at": ANCHOR, "until": ANCHOR?, "duration_frames"?, "channel", "target"?, "value" } ] } ] } ] }
ANCHOR = { "line_id", "edge": "start|end|after_pause|word_start|word_end", "word_index"?, "offset_frames"? }
```
- **Event channels in v0.1**: `expression` (eye overlay swap), `effect` (screen effect asset), `camera_zoom` (0.5 to 3.0),
  `pose` (needs a pose-capable rig or an explicit substitution), `cut_to_black`.
- **Word tokens** are runs of Unicode letters/digits with inner apostrophes or hyphens (`[^\W_](?:[^\W_]|['’-])*`), so
  "can't" is one token and "¿Quieres" gives "Quieres". For ASCII text this is identical to 0.1.
  Since 0.2.1 the aligner matches one script token to several recognised words (and the reverse) when their normalised
  spellings agree: "Wi-Fi" ~ "Wi -Fi", "terms-of-service" ~ "terms of service", "they're" ~ "they are" (English contractions).
  Such words count as measured and are flagged "group match" in alignment.json. Write dialogue naturally; do not respell for the aligner.
- **Cameras** are names of presets in the project (`director.cameras`). The modes are world, head, group and prop.
- **Contract 3.0 limits**: one line per shot. Event anchors may only reference the shot's own line.

## Contract 3.1 additions (optional fields, backwards compatible)
```
"cast": { "<ROLE>": { "rig", "species", "voice_profile": "<voice registry id>", "character": "<character registry id>" } },
"lines": [ { ..., "tts_text"? } ],
"localizations": { "<lang>": { "status"?, "title"?, "voices"?: { "<ROLE>": "<voice id>" },
    "lines": { "<line id>": { "text", "tts_text"?, "captions"?: [ {word_start, word_end, emphasis} ],
                              "anchor_map"?: { "<source word_index>": <localized word_index> } } } } }
```
- `cast.character` binds a role to a registered character. Its rig and species must match the registry entry.
- `cast.voice_profile` names a **voice registry entry** (`registry/voices/<id>.json`) for the base language. 0.1 used a
  key in `voices.json`; migrate with `storypipe registry migrate-voices`.
- Voice resolution for language L: `localizations.L.voices[role]`, otherwise the character's `voices[L]`. In the base
  language: `cast.voice_profile`. If it differs from the character's bound voice and either is approved: `VOICE_SWAP_BLOCKED`.
- A localization must cover every line. Word-anchored events need an `anchor_map` entry (an unmapped anchor is an error, never guessed).
  Captions come from the localization or the automatic chunker.
- `produce --lang L` derives the plan for L (`localized_from` records base language and plan hash) and recomputes audio,
  word timing (Whisper with language L), visemes (Rhubarb phonetic recogniser for non-English), captions and timeline.
- Canon for L comes from project `canon.localized.L`; if it is absent you get a warning.

## Contract 3.2 additions (optional, backwards compatible)
```
"blocks": [ { ..., "actions"?: [ { "id", "text", "kind"?: gesture|pose|expression|look|movement|prop|camera|effect|static|other,
                                    "required"?: true, "status"?: static|not_implemented, "reason"? } ],
              "lines": [ { ..., "action"?: "<action id realised by line.pose>", "delivery"?: { "style": normal|soft|whisper|loud|shout, "intensity"? } } ],
              "shots": [ { "events": [ { ..., "channel": ...|body|hand, "intensity"?, "action"?: "<action id>" } ] } ] } ]
```
- Every visually relevant direction item should be an action. An action is covered when an event (or line pose) with its id
  resolves without substitution AND the counterfactual render shows a pixel change; `static` / `not_implemented` need a reason.
  A block with direction text but no actions fails the `action_coverage` QA check (it is a review failure, not a render blocker).
- `pose` values are rig pose names (rig `poses`); `body` values are motion names (`contract capabilities`); `hand` is
  `left|right|both:<shape>` with `character/<rig>/hand/<shape>` in the library.
- Rig data (series library manifest): `skeleton`, `poses`, `hands`, `body_box`, `attachments`
  ({name: {art, replaces[], views{angle: {parent, anchor{part, path|at, point, offset}, z, hidden}}}}). Change them with `assets manifest-patch`.

## Contract 3.4 addition (0.4.1; optional, backwards compatible)

- `blocks[].staging`: per-block override of the project `director.staging` (`enabled`, `margin_px`, `max_overlap` 0-0.9,
  `min_scale_factor` 0.2-1). Example use: a crowd standing behind the speaker may overlap more instead of being shrunk.
- Staging guarantee (engine 0.4.1): no body is moved outside the frame margins, regardless of the overlap limit.

## Contract 3.3 additions (0.4.0; optional, backwards compatible)
- `cast.<role>.outfit`, `blocks[].actors[].outfit`, `blocks[].shots[].outfits {role: outfit}`: clothing layer over the base rig
  (precedence shot > actor > cast). Rig data `outfits.<name>.views.<angle> = {swap {part: art}, add [{name, art, parent, z}], hide [part]}`.
- `blocks[].actors[].look_at`: default gaze target (actor id | camera | left | right | up | down | away). Channel `look` changes it.
- `blocks[].props[].at / scale / z / allow_cover`: per-block overrides of the project prop_layout.
- `blocks[].props[].held_by {actor, anchor}`, `instance`: a prop starts in a hand or anchor. Channel `prop` (target = block
  prop id, value = verb) with verbs hold:<actor>:<anchor>, release, throw[:dx,dy], drop, place:x,y, hide, show.
  (0.5.1, no schema change) A visible prop (at its spot, free, placed, in another hand) tweens into the hand from where it is
  (`director.prop_tween_frames`). A hidden prop has no on-screen position: `hold` makes it appear in the hand at once (no
  flight from the layout spot); `release`, `throw`, `drop` and `place` of a hidden prop fail with `PROP_STATE` (show or hold
  it first).
- (0.4.6) `blocks[].props[].z` = `foreground` draws a world prop over the background foreground layer; an insert camera (mode prop) frames a held or moving prop at its position at the first frame of the set-up.
- (0.4.5) Rig data `mouth_sets` per view (`angles.<view>.mouth_sets.<set>.<viseme>`) and `mouth_set_for {expression: set}`: the current expression of the actor selects the mouth set; visemes and lip-sync timing are unchanged. Library ids `character/<rig>/<view>/mouthset/<set>/<viseme>`.
- Channels `clip` (rig clip name), `sfx` (library sfx id; `intensity` scales the gain), `look`. Action kind `sound`.
- `blocks[].shots[].cuts [{id?, at, camera, focus?, action?}]`: extra camera cuts inside one line; `at` uses the event anchors.
- `lines[].take` (int): retake index. Providers that declare the `takes` capability (seeded models) make a new take of the same text and direction; others ignore it. Recorded per utterance.
- Top-level `purpose`: episode (default) | benchmark. A benchmark plan excerpts lines, so the series first/last-line canon is reported as a warning instead of an error.
- `camera_zoom` events: `ease_frames`. Body motions: walk, weight_shift, anticipate, squash, stretch, smear.
- Rig data: `parts {part: {variant: art | {angle: art}}}` + pose `parts`, `cycles.walk {part, variants}`,
  `clips {name: {keys [{pose, frames}], loop}}`, `anchors {name: {part, at {angle: [x, y]}}}`, `gaze {pupil_px, pupil_max_r, face_px}`,
  `skeleton.grip_px`, `status: retired` + `retired_by`.
- Library `sfx {id: {path, gain_db, license, source, status}}` (48 kHz PCM WAV). Action coverage checks sfx events by
  audibility (peak >= -40 dBFS and in-band SNR >= -10 dB vs. dialogue) instead of pixels.

## Contract 3.5 additions (0.5.0; optional, backwards compatible)

- episode visual_review: {action_id: {recognizable, staged_correctly, artistic_review, final_approval (pass | fail |
  pending_human), by, note}}. The human half of the coverage stages; without an entry every human stage is pending_human
  and the action is a final-approval blocker.
- blocks[].actions[].components: e.g. ["expression", "hand"]; each component must be realised by its own visible event.
- Rig data (library manifest, not the plan): pose limbs.<arm>.upper / reach / hand_scale (0.2-2.0) for foreshortened
  limbs; hand glyph elements with id "over" are drawn in front of the prop that hand holds.

## Contract 3.6 additions (0.6.0; optional, backwards compatible)

Nothing here changes a plan that does not use it: without an `animation` block (and no project `director.animation`) the
resolved plan has no `animation` key and every frame state / frame hash is the 3.5 one (tested).
```
"animation"?: { "exposure"?: {"body"?, "face"?, "camera"?: 1-24},      # frames per drawing (on ones / twos / ...)
                "cut_policy"?: "continue" | "snap",                       # default continue
                "key_swaps"?: "blend_half" | "at_key",                    # default blend_half
                "channel_order"?: "list" | "start",                       # default list
                "secondary"?: bool },                                     # default false
"blocks": [ { "actors": [ { ..., "head_view"?: <view>, "secondary"?: false } ],
              "shots":  [ { ..., "exposure"?: {...},                        # per-shot override of animation.exposure
                            "events": [ { ..., "channel": ...|view|hold,
                                          "keys"?: [KEY], "end"?: "rest"|"hold",            # clip
                                          "curve"?: EASE, "persist"?: bool } ] } ] } ]      # camera_zoom
KEY = { "pose", "frames"?: 4, "kind"?: key|start|anticipation|breakdown|switch|impact|recovery|hold|end|smear,
        "tween"?: 0..frames, "ease"?: linear|overshoot|ease_in|ease_out|ease_in_out, "via"?: [dx, dy],
        "moving_hold"?: { "torso"?, "head"?, "root"?: [dx, dy] } }
```
- **Time base.** One 48 kHz sample clock stays the master. `format.animation_fps` may be 24 (2000 samples per frame) as well as
  12 (legacy, delivered 12→24). Speech, captions, word anchors and total duration are in samples and do not change with the
  frame rate; only the number of frames does.
- **Exposure.** A channel group shot on n's shows, on every frame of a cell, the state of the cell's first frame. Groups: `body`
  (pose / clip / hands / body motion / walk / held props, which follow their hand), `face` (viseme, eyes, blink), `camera`
  (zoom). Cells restart at every camera set-up (shot start and each cut), so no cell spans a cut. Lip-sync stays on ones unless
  `face` is set. Held frames give identical SVG, i.e. the same frame cache key.
- **Channel `hold`** (value `body|face|camera|all`, `target` actor or none): for exactly the event window the group shows its
  state at the event start (e.g. a 10-frame hold = `duration_frames: 10`).
- **Keys.** Clip keys (rig `clips` or `keys` on the plan event) are played in order for `frames` each. A key's `tween` is its
  transition length into that pose (`0` = an exact drawing change on the key's first frame, never a half-weight swap), `ease` its
  timing curve. `via` bends the root path into a quadratic arc (space) independently of the ease (time). `moving_hold` drifts the
  pose to the authored offset over the rest of the key (ease in-out). `end: hold` keeps the last key (with its drift) after the
  clip until the next pose / clip event; default `rest` blends back (legacy). Invalid keys: `CLIP_KEYS`.
- **key_swaps `at_key`:** hands, part variants and front order switch on the first frame of a transition.
- **cut_policy `snap`:** a pose / clip transition still running at a cut completes on the cut frame; a `camera_zoom` belongs to
  its set-up and ends at a cut unless `persist: true` (then it keeps its target value). `continue` keeps continuity of action
  across cuts (legacy). `curve` picks the zoom curve over `ease_frames` (legacy: smoothstep of linear).
- **channel_order `start`:** overlapping events of one channel and target resolve by latest start instead of last listed.
  With the default `list`, validation warns when a line-start, open-ended event is listed after a word-anchored one of the same
  channel and target (it hides the later one for the whole overlap: Benchmark F F02.a6).
- **Views.** `actors[].head_view` and channel `view` (`<view>` = head and body, `head:<view>`, `body:<view>`) let head and body
  turn separately (e.g. the head leads by two frames). The rig must list the combination in `view_combinations
  {body_view: [head_views]}`; otherwise `VIEW_COMBINATION`, a missing view `MISSING_VIEW`, both at plan time. The head part
  of the head view's base drawing is placed at the body view's neck (`skeleton.necks {view: [x, y]}`, default `skeleton.neck`);
  eyes, mouth and head attachments come from the head view. Drawings are swapped, not turned in 3D.
- **Rig 2.0 joints (library manifest).** `skeleton.joints {name: {part, parent: root|upper|head|<hand id>|<joint>,
  pivot: [x, y] | {view: [x, y]}, secondary?}}`; pose `joints {name: degrees | {rot, sx, sy, dx, dy}}` (lerped per channel)
  and `head_scale [sx, sy]` (0.5-1.6, about the neck). A part nested in an already transformed part gets only its relative
  matrix. Validation: unknown parent, cycle, missing part in a view that has a pivot. Rigs without `joints` are unchanged.
- **Secondary pass.** With `animation.secondary` a joint's `secondary {driver: torso|head|root_x|root_y, gain, delay (frames),
  decay (frames), max_deg}` rotates against the delayed, decaying velocity of its driver and settles to rest when the driver
  stops. The primary pass is unchanged (tested equal with and without), history never crosses a set-up start, hands cannot be
  secondary joints. `actors[].secondary: false` turns it off per actor.

## Contract 3.7 additions (0.7.0; optional, backwards compatible)

- **Grips (library manifest):** `props.<id>.views.<view>.grips {name: {at: [x, y] (prop art px), type?, hand_shapes?: [..],
  sides?: [left_hand|right_hand|...], rot_range?: [min, max] (deg), over?}}`. `hold:<actor>:<anchor>:<grip>` and
  `blocks[].props[].held_by.grip` put that point on the anchor (unknown grip: `PROP_GRIP` at plan time). Without a grip name
  the layout grip / prop pivot is used (legacy).
- **Channel `contact`:** value `<anchor>@<target>`, anchor = a landmark of the event's actor (hand id, rig anchor, `hip`,
  `neck`, `ground`, `joint:<name>`, walk-cycle foot), target = `prop:<id>` (its grip point), `bg:<point>` (library
  `backgrounds.<id>.contacts.<view>.<point>` in world px, resolved at plan time), `ground` (the actor's ground line) or
  `<actor id>:<landmark>`; `tolerance_px` (world px, default 12), `kind` (grab|carry|place|release|tap|scroll|table|hip|seat|
  foot|touch). The engine does not move limbs to reach a contact (no solver); animqa measures the declared phase per frame
  (pass / fail / partial / not_evaluated).
- **Walk (rig data):** `cycles.walk {part, variants, phase_frames (default 3), travel: stepped, stride_px, feet {variant:
  {foot: [x, y]}}, plant {variant: foot}}`. `stepped` advances one stride per drawing phase, the arrival is the last walking
  frame (no extra step); legacy continuous travel stays the default.
- **frame_meta 1.1** (`review/frame_meta.json`, QA artifact): `coordinates` (the spec), `landmarks` (world px: hands
  `[x, y, rot]`, rig anchors, hip, neck, ground, `joint:<n>`, walk feet, `prop:<id>` grip points), `landmarks_screen` (through
  the frame camera incl. tilt / warp, output px), `prop_states`, `props` (screen boxes), `hand_shapes`, `planted`. Landmarks
  come from the pose matrices of the render's own compose (no second compose).
- **animqa (0.7):** `--shot`, `--frames a:b`, `--event <shot>#<i>` select frames; set-ups (shot start, cuts) are never mixed.
  Outputs: 3-frame onions + diffs (missing files listed), `--flip` PNG sequence + loop GIF per set-up (no loop when a frame is
  missing), `--register <landmark> [--register2 <landmark>]` off-peg overlays after registration, segmented spacing (holds,
  camera-only moves), grips, contacts, foot slide, prop over face, laterality (rig `construction.sides {landmark: left|right}`,
  front/back views only), `--sbs <run>` side-by-side sheets paired by word-anchored time (unequal lengths documented, never
  stretched). Every check reports its basis; missing data is `not_evaluated`, partial checks are never aggregated to pass.

## 0.8.0 additions (library / project data and CLI; the plan contract stays 3.7)

- **Typed raster assets (library manifest):** a prop view `{"raster": "<file>.png" | ["<f1>.png", ...], "anchor": [x, y],
  "exposure"?: 1-24, "loop"?: true, "frame_grips"?: [{grip: [x, y]}, ...], "grips"?: {...}, "source"?: {...}}` or a background
  layer given as a `.png` path / `{"raster": ...}`. Only PNG, inside the library root (symlinks resolved), at most 8192 px a side
  and 64 MB, sequences of equal size; props and foreground layers must be straight-alpha RGBA, a background `back` layer may be
  opaque. The index stores every frame hash (re-verified at use); the engine embeds the image as a data URI in its own
  `<image>` (frame key covers the pixels). Authored SVG files still may not contain `<image>`.
- **render3d (project):** `"render3d": {"command": [argv...], "version": "<pinned>", "timeout_s": 300, "env": {allowlisted}}`.
  Job `storypipe.render3d.job/1.0` = hashed local GLB (binary glTF 2, embedded buffers / images only), normalisation
  (metres, +Y up, +Z front, one uniform size; `axis_scale` other than uniform only with `nonuniform_approval {by, reason}`),
  camera (orthographic | perspective, explicit), size, frames (yaw / pitch, optional screen UI PNG), contacts in bbox space.
  The renderer writes `output.json` (`storypipe.render3d.output/1.0`: job hash, renderer name / version, frames with
  projected `pivot` and contact points `[x, y, visible]`); the engine validates hashes, sizes, RGBA and points, then
  `render3d.import_layer` turns it into a raster prop spec (anchor = projected pivot, grips = projected points, `source` =
  job / renderer). A sequence whose projected pivot moves is refused (needs one calibrated camera). Errors:
  `RENDER3D_NOT_CONFIGURED | RENDER3D_FAILED | RENDER3D_TIMEOUT | RENDER3D_NO_OUTPUT | RENDER3D_OUTPUT | GLB_INVALID |
  GLB_EXTERNAL_URI | GLB_NONUNIFORM_SCALE`. SVG-only projects never load this path.
- **Caches:** the visibility counterfactual is cached under `cache/qa/visibility` keyed by the composed SVG hashes of every
  sample frame (actual + counterfactual), the method version, thresholds and the CairoSVG version; entries are written
  atomically and a corrupt entry is recomputed (`QA_CACHE_CORRUPT`). A frame PNG is reused only when complete (PNG signature +
  IEND). A forced re-render that yields different bytes for the same key keeps the cached reference and parks the new bytes in
  `cache/frames_diverged/` (reported).
- **Review profiles:** `produce --draft` (Production `review_profile="draft"`) skips the visibility counterfactual and
  Whisper; those checks and a `review_profile` check are `not_evaluated`, so a draft is never a final candidate.

## Contract 3.9 additions (0.9.0; optional, backwards compatible)

- `lines[].speaker_turns`, `shots[].region_camera` / `transition_ms`, composition fields on `shot.cuts`.
- Channels `overlay`, `shimmer`, `sequence`, `rhythm`.
- Painted rig art may be PNG. See `docs/SPLITSCREEN.md`.

## Contract 3.8 additions (0.9.0; optional, backwards compatible)

Split-screen is off unless the project or plan enables it. Details: `docs/SPLITSCREEN.md`.
- `cast.<role>.offscreen`: the role may speak without a staged actor.
- Plan `source_edit {media, blocks[{id, source_in_s, source_out_s, crops?}], crossfade_ms?, hold_ms?}`: authored
  source-media timestamps, not output-time estimates.
- Library `source_media.<id> {path}`: hashed local picture and sound.
- Project `layout`, `features.splitscreen`, `captions.style=speaker_badge`.

## Registries (series data, engine schemas)
- `registry/characters/<id>.json` (character.v1): `character_id, version, rig, species, views, expressions, poses, costumes,
  mouth_set, voices{lang: voice_id}, approval{status, by, at}, samples, qa, changes[]`. Older versions in `<id>/history/vN.json`.
- `registry/voices/<id>.json` (voice.v1): `voice_id, version, provider, provider_voice, model, model_version, language, accent,
  acting_profile{speed, performance_speed}, capabilities{performances, speed_control}, license, approval, provider_config, sample_texts`.
- Providers are configured in the project (`voice_providers`) and are pluggable (docs/VOICE_ADAPTERS.md).

## Preflight statuses
`approved`: the exact asset exists, its hash is verified, and it is approved. `present`: the exact asset exists but is not approved yet (a draft); it renders, but it blocks final.
`compatible`: an explicit series substitution maps the item to an existing asset or capability with the same rig and view.
`missing`: production is blocked. `optional_absent`: an optional feature (for example blink overlays) is skipped.
`blocked` (voice rows `voice/<ROLE>/<lang>`): the voice cannot speak this language (for example Kokoro and German), its provider
is blocked by policy, a model is missing, or an approved voice would be swapped. Production is blocked.
Voice rows also report unsupported performances (`compatible`: delivered as neutral, speed mapping only).

## Determinism
The same plan, project, library, voices and substitutions, with the same engine version+commit and the same model hashes, give the same
outputs. The run fingerprint, asset hashes, model hashes (Kokoro onnx and voices), aligner identity, renderer versions and output hashes
are recorded in `provenance.json`.
Since 0.2.1 faster-whisper runs on CPU float32 with one thread and temperature 0 (int8 output depended on buffer memory layout); Kokoro runs on onnxruntime. Known limits: Bit-identical results across different CPUs or library builds are not guaranteed.
Cached takes and alignments are reused by content hash, so a replay on the same machine is exact.
`storypipe replay <run>` checks this. It re-executes from the run's `inputs/` snapshot with a cold, isolated cache and compares
the hashes of every take, alignment, the timeline, frame keys and pixels, the mix and the MP4.

## Mismatches with katulu-scriptwriter (katulu-authoring-v1)
Machine-readable copy: `docs/deviations.json`.
The skill should emit episode_plan v3 directly. Until it does, `storypipe import --format katulu-authoring-v1` converts it with these changes:
1. The skill keeps two files: episode.json (v2 dialogue) and director_plan.json. v3 is a single file.
2. `schema_version` is "katulu-authoring-v1" or "2.0-draft"; v3 requires "3.x" and `kind`.
3. `slots`/`asset_slots`/`work_order` are not part of the plan. Asset needs are derived by `storypipe preflight`, and work orders stay outside the engine.
4. Shot timing `start/end{line_id, edge}` is dropped. In 3.0, shot boundaries are line boundaries taken from the audio.
5. `camera{size, angle, target, center, scale, transition_frames}`: only `size` maps to `camera` (a preset name). Framing comes from project presets.
6. Actor `rig_id/body_view/head_view/position/expression/left_hand/right_hand` map to cast.rig, view and position. A separate head_view and hand poses are not supported and are dropped.
7. Event edges are compatible. Channel `scale` maps to `camera_zoom`. `content_variant` is unsupported and dropped with a report line. `easing` other than step is not supported.
8. Captions `{line_id, word_start, word_end, text, emphasis}` map to `captions{word_start, word_end, emphasis}`. The text is always taken from the line.
9. Per-shot `audio{voice_profile, emotion, stress, pace, sfx}`: the voice is bound through `cast.voice_profile` and the emotion through `line.performance`. stress, pace and sfx are not supported (0.2 still maps performance to speed only).
10. Multiple `line_ids` per shot are rejected (not supported in 3.0).
11. v2 `draft_start_s/draft_end_s` and `estimate_seconds` are dropped. Estimated times never reach the engine.
