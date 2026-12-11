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
adds optional fields. episode_plan is major **3**. Major 2 is the StoryPipe v4 handoff draft, which must go through `storypipe import`.
project, voices, substitutions and library_manifest are major **1**.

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
- **Word tokens** follow the regex `[A-Za-z0-9][A-Za-z0-9'’-]*` over the line text, so "can't" is one token.
- **Cameras** are names of presets in the project (`director.cameras`). The modes are world, head, group and prop.
- **Contract 3.0 limits**: one line per shot. Event anchors may only reference the shot's own line.

## Preflight statuses
`approved`: the exact asset exists, its hash is verified, and it is approved. `present`: the exact asset exists but is not approved yet (a draft); it renders, but it blocks final.
`compatible`: an explicit series substitution maps the item to an existing asset or capability with the same rig and view.
`missing`: production is blocked. `optional_absent`: an optional feature (for example blink overlays) is skipped.

## Determinism
The same plan, project, library, voices and substitutions, with the same engine version+commit and the same model hashes, give the same
outputs. The run fingerprint, asset hashes, model hashes (Kokoro onnx and voices), aligner identity, renderer versions and output hashes
are recorded in `provenance.json`.
Known limits: faster-whisper runs on CPU int8 and Kokoro on onnxruntime. Bit-identical results across different CPUs or library builds are not guaranteed.
Cached takes and alignments are reused by content hash, so a replay on the same machine is exact.

## Mismatches with katulu-scriptwriter (katulu-authoring-v1)
The skill should emit episode_plan v3 directly. Until it does, `storypipe import --format katulu-authoring-v1` converts it with these changes:
1. The skill keeps two files: episode.json (v2 dialogue) and director_plan.json. v3 is a single file.
2. `schema_version` is "katulu-authoring-v1" or "2.0-draft"; v3 requires "3.x" and `kind`.
3. `slots`/`asset_slots`/`work_order` are not part of the plan. Asset needs are derived by `storypipe preflight`, and work orders stay outside the engine.
4. Shot timing `start/end{line_id, edge}` is dropped. In 3.0, shot boundaries are line boundaries taken from the audio.
5. `camera{size, angle, target, center, scale, transition_frames}`: only `size` maps to `camera` (a preset name). Framing comes from project presets.
6. Actor `rig_id/body_view/head_view/position/expression/left_hand/right_hand` map to cast.rig, view and position. A separate head_view and hand poses are not supported and are dropped.
7. Event edges are compatible. Channel `scale` maps to `camera_zoom`. `content_variant` is unsupported and dropped with a report line. `easing` other than step is not supported.
8. Captions `{line_id, word_start, word_end, text, emphasis}` map to `captions{word_start, word_end, emphasis}`. The text is always taken from the line.
9. Per-shot `audio{voice_profile, emotion, stress, pace, sfx}`: the voice is bound through `cast.voice_profile` and the emotion through `line.performance`. stress, pace and sfx are not supported in v0.1.
10. Multiple `line_ids` per shot are rejected (not supported in 3.0).
11. v2 `draft_start_s/draft_end_s` and `estimate_seconds` are dropped. Estimated times never reach the engine.
