# Changelog

All notable changes to this project are documented here. The format follows Keep a Changelog; versions follow SemVer.

## [0.9.0] - unreleased (release/0.9.0-consolidated)

Consolidated engine uniting AP2–AP5.7 (`integration/ap25`), optional Split-Screen 0.9.0 (PR #30),
MotionLib WP12 inline FK pose specs (`integration/motionlib-wp12`), explicit production modes,
and all 4 Codex P1/P2 fixes from PR #29.

### Added
- Explicit first-class production modes (`storypipe.modes`): `cartoon` (default, full-frame scripted 2D/hybrid)
  and `splitscreen` (source media + synchronized cartoon, e.g. Podclip -> StoryPipe shorts).
- Optional `"mode"` field on `storypipe.project.json` and `episode_plan` v3 schemas, `--mode` flag on
  `produce`/`preflight`/stage commands, `storypipe modes [--json]` CLI subcommand, and `docs/MODES.md`.
- MotionLib WP12 inline FK pose spec support (`pose.to.spec`) inside `compose.py`.

### Fixed
- **PR #29 Codex P1 (`runs.py`):** `rerender --current-inputs` now invalidates seeded `voice`/`align` when
  dialogue lines, speakers, text, `registry`, or `substitutions` changed.
- **PR #29 Codex P1 (`director.py`):** Overlapping `head:` + `body:` view events are now validated together
  against `view_combinations` during planning.
- **PR #29 Codex P2 (`review.py`):** `geometric_checks` compares head/body boxes against `design_w`/`design_h`
  instead of half-resolution preview output dimensions.
- **PR #29 Codex P2 (`library.py`):** `Library.resolve()` verifies full raster sequence hashes once per
  `Library` instance instead of re-hashing every PNG on every rendered frame (selected frames remain verified on use).

### Consolidated Split-Screen Feature

Optional split-screen production feature. Plans and projects that do not enable it stay on the 0.8 path.
Contract **3.8** (optional fields only). Series content is not hardcoded.

### Added
- Self-contained `storypipe.splitscreen` package: source-media registration, source-time edit list with original
  stereo audio and crossfades, live video layer locked to the same source range, named layout regions with a
  dividing seam, off-screen speakers, speaker-badge captions.
- Library `source_media`, project `features.splitscreen` / `layout` / `source_edit` / `captions.style=speaker_badge`,
  plan `source_edit` and `cast.<role>.offscreen`.
- Format time-base checks at validate (25/25 fps allowed; delivery_fps must be a multiple of animation_fps).
- Usage: `docs/SPLITSCREEN.md`. Tests use synthetic FFmpeg media.

- Region camera (E6): `layout.regions.<cartoon>.canvas` plus shot/cut `region_camera` `{from, to, curve}` for zoom, pan,
  push-in and Dutch rotation. Dutch frames are scaled so the crop stays filled.
- Composition cuts (E7): `shot.cuts[]` may change `background`, visible `actors` / `hide_actors`, `props`, and `region_camera`.
- Cartoon crossfades (E8): `transition: crossfade` and `transition_ms` (defaults 160 ms / insert 60 ms via the plan). Duration unchanged.
- Speaker turns (E9): `lines[].speaker_turns [{speaker, word_start, word_end}]`; only the active turn's character lip-syncs.
- Painted PNG rigs (E10): rig base, eyes, mouths, layers and part variants may be RGBA PNG; SVG rigs unchanged.
- Painted part trees: `painted_parts.<view>.<part>` with art, pivot, parent, draw order, and per-part
  translate/rotate/scale/opacity. Poses and clip keys may carry `painted` transforms. `painted_motion` applies
  breathing, sway, tremble and delayed follow-through through the parent chain. Detached parts animate away
  on their own path. A detach with dx=dy=0 keeps the part where it was worn; children follow a detached parent.
  Anchored overlays follow the transformed part anchor.
  A detach, or a clip with `end: hold`, keeps the last part flight across later shots and blocks until a later key
  sets `detach: false`. SVG skeleton outfit layers and named parts use the same flight map on clip key `detach`.
  SVG detach pivots use the path/polygon bounding-box centre, including curves, arcs, nested transforms and `<use>`,
  or an explicit outfit-layer / `detach_pivots` value. After detach the worn pose and actor placement stay frozen.
- Sequence events hold the first image until the start frame.
- Anchored overlays and shimmer (E11): channels `overlay` (anchor on the target actor) and `shimmer` (light streak masked to the figure).
- Sequences and rhythm (E12): channel `sequence` starts a PNG sequence at the anchor; channel `rhythm` (Hz) repeats sfx and body bounce on peaks.
- Phone output and compare video (E14): optional `encode.phone`; `storypipe compare-video <a> <b> --out file.mp4`.
- E1: `storypipe version` reports the git commit from a source checkout; project `format` fields are schema-checked.

## [0.8.1] - unreleased (feat/animation-quality-foundation)

Rig 2.0 native contract close-out + GrokBot v2.17–v2.21 alignment (SPX-19/20/21). No PyPI / no main merge.

### Fixed
- **E-1**: `__version__` / `pyproject.toml` aligned to `0.8.1` (runtime was still reporting `0.8.0`).
- **SPX-19**: anchors whose `part` is a `skeleton.joints` name follow the posed joint matrix; authored `at` preferred over bare wrist (series may drop world-coord grip workarounds).
- **SPX-20**: hold tweens stay on the holder draw pass with hand `_over` lift; joint-path hands tag bare `over` → `{prefix}_hand_r|_l_over`; both-hand aliases for lift.
- **IK**: fully folded equal-length limbs respect joint limits; `apply_ik_to_pose` preserves sx/sy/dx/dy when writing rot.
- **E-6**: `frame_meta.part_variants` records bend/pose swaps actually applied; regressions prove bend135 changes fore_arm art.
- **E-7**: `joint_tip:*` distal landmarks + `joint_angles` in frame_meta so pose changes are measurable when a pivot is stationary under pure local rotation.
- **caption_bbox**: always persist design-space bbox when a caption is laid out; add `caption_bbox_screen` in output px; animation vs delivery FPS stay distinct.
- **Grasp scoring**: signed tip distances (no false “contact” from clearance=0); wrap chords no longer count as digs; tighter tip penetration relax.
- **Three.js PoC**: continuous palm+thenar, joint swell, Katulu bottle materials, grip-framed ortho; cylindrical cap no longer mushroom-scaled.

### Added
- **SPX-21**: `outfits.<id>.views.<view>.variants.<part>.<variant>` (empty string = hide); library index + preflight collect; no second outfit runtime.
- Regression tests + series gate script `scripts/aqf_series_gates_v217.py`; SPX ID remap documented in `docs/reports/SPX_STATUS_0.8.1.md`.
- **Procedural hand P2**: anatomical wrap_M gates — required thumb opposition, palm contact, ≥3 distinct fingers (not score bonuses).
- **Procedural hand P1/P3**: `three_export.py` shared-CRS pose job; **in-repo** `experimental/procedural-hand-three/` (versioned; private series assets stay out); `VISUAL_COMPARE_THREEJS/` package beside intact SVG GrokBot inbox.
- Docs: `E_FINDINGS_0.8.1.md`, `PROCEDURAL_HAND_INTEGRATION_PREP.md` (docs+tests only — produce untouched).
- **E-5**: documented planar walk limit (no vertical bob expansion without reproducible series need).

## [0.8.0] - 2026-12-12

Hybrid raster / 3D layers and measured performance work (master brief FR-023 to FR-032). Plan contract unchanged (3.7);
new library / project data only. Real EP001 r4 and Benchmark F plans compose byte-identical SVGs to 0.5.1 (512/512, 204/204).

### Added
- Typed raster assets: RGBA PNGs and PNG sequences (exposure, loop, per-frame grips) as prop views and background /
  foreground layers; library-root bound, PNG / size / alpha checks, frame hashes re-verified, engine-made `<image>` with a
  data URI (the SVG sanitizer still rejects images in authored art).
- `render3d` adapter contract (job / output 1.0): hashed local GLB (embedded data only, uniform scale unless an approval is
  recorded), explicit camera, sandboxed renderer subprocess (argv, scrubbed env, timeout), output validation, import as a
  raster layer whose anchor and grips are the projected pivot / contact points. Reference renderer for the contract tests;
  the KATULU Three.js PoC runs through a private bridge outside the repo.
- QA cache for the visibility counterfactual (`cache/qa/visibility`), `produce --draft` review profile,
  `scripts/bench_pipeline.py`, `scripts/bench_render.py`.

### Changed
- Encode feeds FFmpeg the PNG sequence (image2) instead of a Pillow rawvideo pipe: EP001 2.39 s vs 4.97 s, decoded frames
  identical. Encode cache key versioned; cache copy atomic.
- Render pool uses `forkserver` (renderer preloaded) instead of `fork`: a fork pool in a multi-threaded parent deadlocked in a
  reproduction; wall time unchanged.

### Fixed
- A truncated / corrupt cached frame PNG was reused; now re-rendered. A forced re-render with different bytes for the same
  key overwrote the cached reference (which older runs point at); the reference is kept and the new bytes are reported.

### Measured (EP001 r4 package, model-free, 3 runs)
- warm rerender 39.2 s (0.7) → 13.4 s (0.8); cold 39.5 s → 41.0–41.6 s. Details and every GO / NO-GO: `docs/reports/PERF_0.8.md`.

## [0.7.0] - 2026-12-12

Contacts, interactions and the completed animation quality suite (master brief FR-014 to FR-022). Contract **3.7**
(optional). Plans without the new fields compose byte-identical SVGs to 0.6.0 / 0.5.1 (checked on the real EP001 r4 and
Benchmark F plans: 512/512 and 204/204 frames).

### Added
- Named prop grips with rules (hand shapes, sides, rotation range), `hold:<actor>:<anchor>:<grip>`, `held_by.grip`.
- Channel `contact` (declared contact phases measured per frame; background contact points in the library).
- Stepped, stride-locked walk cycles with planted-foot landmarks (`cycles.walk.travel/stride_px/feet/plant`).
- `review/frame_meta.json` 1.1: world and screen landmarks, prop states, hand shapes, planted foot, coordinate spec.
- animqa: frame / shot / event selection, 3-frame onions that never cross a cut, flipbook loops, landmark-registered off-peg,
  segmented spacing, per-frame grip checks, contact distances, foot slide, prop over face, laterality, side-by-side sheets of
  two runs aligned on word anchors; CLI options `--shot --frames --event --flip --register --register2 --sbs --limit`.

### Fixed
- animqa looked for the project cache one directory too high (`<project>/runs/cache`), so production runs in the standard
  layout resolved no frame PNGs from the project cache; it now also uses the cache recorded in the run's trace.
- A finished stepped walk does not add a step after its last frame.

### Real-data evidence
- EP001 r4 frozen parent re-rendered model-free with 0.7 (`001/R20261212T012511Z-816928`) and compared with animqa
  `--sbs` against the package run: B09 differs only in the finger over-layer frames, B11 identical, B02 = text raster drift.
  Grips / laterality `not_evaluated` (no grip rules or side rules in the series data yet).

## [0.6.0] - 2026-12-12

Animation control and rig contract (master brief FR-006 to FR-013) on the `feat/animation-quality-foundation` draft line.
Contract **3.6** (optional fields only). Plans without the new fields resolve and render exactly as in 0.5.1 (frame states
compared frame by frame in tests; full 0.5.1 suite unchanged). No PyPI publish, no merge.

### Added
- `animation` block (plan; defaults from project `director.animation`): `exposure {body, face, camera}` (on ones / twos / n's,
  cells restart at every camera set-up), `cut_policy` continue | snap, `key_swaps` blend_half | at_key, `channel_order`
  list | start, `secondary`. Per-shot `exposure`.
- Channel `hold` (body | face | camera | all): exact holds of a channel group for the event window.
- Key-pose contract for clips: `kind`, per-key `tween` (0 = exact drawing change), `ease` (linear, overshoot, ease_in,
  ease_out, ease_in_out), `via` (root arc), `moving_hold`; plan clip events may carry their own `keys`; clip `end: hold`.
- Independent head / body views: `actors[].head_view`, channel `view` (`<view>`, `head:<view>`, `body:<view>`), rig
  `view_combinations` and `skeleton.necks`; unlisted combinations and missing views fail at plan time.
- Rig 2.0 joints: `skeleton.joints` with parents, per-view pivots, `rot/sx/sy/dx/dy` pose channels, nested parts transformed
  once; pose `head_scale` (local head squash / stretch).
- Secondary pass: joint `secondary {driver, gain, delay, decay, max_deg}`, follow-through from the driver's velocity, settles
  to rest, never crosses a set-up start, primary pass unchanged; hands cannot be secondary.
- camera_zoom `curve` and `persist`; validation warning for list-order shadowing of one channel (Benchmark F F02.a6 pattern).
- 24 fps projects: `format.animation_fps: 24` on the same 48 kHz clock (2000 samples / frame); audio, captions and word
  anchors unchanged (E2E test).

### Fixed
- Secret redaction no longer masks requirement pins such as `tokenizers==0.23.3` (handoff finding: `tokenizers=[REDACTED]`
  in `environment.json`); `token=…`, `API_KEY: …` are still masked.
- `contract capabilities` described the pre-consolidation hide → hold behaviour; it now states the 0.5.1 semantics.

### Tests
- `tests/test_v060.py` (26): exposure / cut restart / hold 10 frames / legacy equality, key landing / tween 0 / end hold /
  swap at key / director key validation, arcs and easing, cut snap, hand landmark on an arc, head-view transplant (neck
  registration, mirrored side, body unchanged), head lead + VIEW_COMBINATION / MISSING_VIEW, joint pivots and nested part
  (no double transform), rigs without joints byte-identical, joint validation, secondary delay / settle / no cut leak /
  compose, moving hold + head squash, zoom curve / snap / persist, contract 3.6 + resolution, list-order warning +
  channel_order start, redaction, 24 fps E2E determinism, composition gate through `Production` with every 0.6 feature.

## [0.5.1] - 2026-12-12

Patch on the `feat/animation-quality-foundation` branch (engine stabilization + animation diagnostics). Contract unchanged (3.5). No PyPI publish from this milestone. No OpenToonz / Three.js integration.

Consolidated with the independent `fix/0.5.1` branch (`f7682c0`, from the OpenToonz evaluation) after the architecture decision
"StoryPipe stays primary, OpenToonz is reference only". Vetted ideas and tests were ported, not the branch; see
`docs/reports/AQF_0.5.1.md` (section "Consolidation vs fix/0.5.1").

### Fixed
- **Prop hide → hold KeyError `'from'`** (EP001 r4 insert / `live_prop_focus`): a hidden prop has no on-screen origin, so
  `hold` makes it appear in the hand without a tween (an earlier tip of this branch tweened it in from the layout spot, i.e. a
  visible flight from an invisible place). A visible prop still tweens into the hand from where it is. `release` / `throw` /
  `drop` / `place` of a hidden prop and any placement of a state without an origin now fail with a clear `PROP_STATE` error
  (no silent layout-spot substitute).
- **Target coverage (`correct_target`)**: the share of changed pixels that lie on the target's own visible figure in either
  compared frame. The figure is cut from the already composed frame (no second pose compose) and rasterised on a transparent
  canvas; its alpha is the mask, so black outlines / dark clothing count as geometry (a luminance mask on the black frame
  rect would drop them). Actors drawn in front are subtracted (occlusion); the counterfactual frame's figure covers
  background revealed by the motion. Fixes false `realized_off_target` for hands/arms outside the static body box (r4
  Benchmark F pattern) and the box rule's 0.5 tie on overlapping actors. The posed-box exclusive share remains only as a
  logged fallback (`COVERAGE_MASK_FALLBACK`); `event_visibility[].on_target_method` and `action_coverage.on_target_check`
  (rasters, seconds, fallbacks) record which check ran and what it cost.
- **Multi-held prop hand over-layer**: each held hand’s `_over` fingers are lifted after that hand’s props.
- **animqa**: string-key landmarks no longer KeyError after int conversion; relative `frames.json` cache paths resolve against cache roots; FPS from real sources only; active cut among multiple inserts; staging uses actual resolution; missing frame_meta → not_evaluated; outputs outside immutable runs.
- **construction**: removed dead `or True` laterality placeholder; fail-closed when listed joints are absent.

### Added
- **`storypipe animqa`**: frame inspector, real onion/diff PNGs, motion velocity/accel, contact derivation from holds, regression compare; default outputs under `runs/<ep>/annotations/<run_id>/animqa/`.
- **Optional construction / hand–prop checks** wired into `review/construction.json`.
- **Model-free rerender seed**: `rerender --stage render` hydrates voice/align/compile from parent artifacts when present; review Whisper skipped with transcript `not_evaluated`; voice refs expanded from registry for provenance; WAV missing/hash fail closed.
- `--current-inputs` timeline reuse only when input hashes match; otherwise recompile.
- `coverage.exclusive_on_target_share` — shared production path for correct_target (tests call this, not a reimplementation).
- Persist `review/frame_meta.json` (+ fps on `frames.json`) at render for transferred packages.
- Docs: `docs/ANIMATION_QUALITY.md`, `docs/CAPABILITY_MATRIX.md`, `docs/TEST_ENVIRONMENT.md`, `docs/reports/AQF_0.5.1.md` (honest gaps: prop landmarks, off-peg correction, contour spacing, dynamic hand–prop, side-by-side PNGs).

### Tests
- `tests/test_v051.py`: P0/animqa/construction plus model-free fixture E2E, hydration fail-closed, `--current-inputs` recompile; Tier-1 fixtures.
- Prop semantics: visible prop grabbed tweens monotonically from its spot; hidden prop appears in the hand on the first held
  frame; hide → release/throw/drop/place raise `PROP_STATE`; hide → show → hold tweens from the layout spot.
- Coverage: black figure pixels are in the alpha mask; overlapping actors (own change on target, neighbour's change off
  target); revealed background counted for the target. Ported from `f7682c0`: hide → hold at an insert cut through the full
  production path, and a pointing arm outside a tight static body box (both via `Production`).

### Roadmap after 0.5.1 (documented only)
Variable exposures on a shared timeline, independent head/body views, per-part timing/overlap keys, motion arcs and breakdown
poses, extended grip anchors and contact phases, improved character rigs, primary/secondary motion passes, Three.js raster
integration after asset prototype acceptance. Each extends the existing pose/clip/timeline/review subsystems; see
`docs/CAPABILITY_MATRIX.md`.

## [0.5.0] - 2026-12-11

Minor release from the KATULU "Character Quality, Acting & Cinematography" milestone (hands, perspective, coverage honesty).
Contract 3.4 -> 3.5 (additive, optional fields; 3.0-3.4 plans stay valid). Generic: no series or character names in code.

### Added
- **Hand over-layer**: elements of a hand glyph with id "over" (the finger art of a grip) are drawn in front of the prop
  that hand holds, so fingers wrap around a bottle / phone / document instead of the prop covering the whole hand.
  Without a held prop the over-layer stays inside the hand (no change in look).
- **Limb foreshortening**: pose limbs.<arm>.upper / reach / hand_scale (factors 0.2-2.0) shorten the upper arm / forearm
  and scale the hand for limbs pointing at or away from the camera (e.g. pointing into the lens). Blends lerp from 1.0;
  validate_rig rejects out-of-range factors.
- **Coverage stages** (milestone section 13): every coverage item carries stages {executed, visible_change, correct_target,
  kind_match, components} (automatic) and {recognizable, staged_correctly, artistic_review, final_approval} (human).
  correct_target = share of the changed pixels inside the target actor's on-screen body box (>= 0.5); kind_match = the
  event channels can realise the action kind (a jump does not realise an expression, a zoom does not realise a pose);
  components = each declared action component realised by its own visible event. New states realized_wrong_kind and
  realized_off_target fail coverage. Human stages come from the plan's visual_review; missing = pending_human and listed
  as final-approval blockers (the report no longer implies "visible change = action reads").
- **Contract 3.5**: optional episode visual_review {action_id: {recognizable, staged_correctly, artistic_review,
  final_approval: pass|fail|pending_human, by, note}} and blocks[].actions[].components.
- **Face art patch**: Library.patch_manifest may re-point rigs.<rig>.angles.<view>.eyes / mouths (art must be imported),
  so one shared expression library can serve several rigs.

### Tests
- tests/test_v050.py (3), tests/test_v050_coverage.py (6), tests/test_v050_patch.py (1): fingers in front of a held prop,
  over-layer without a prop, foreshortening + blend + validation, coverage stages (wrong kind, components, off target,
  human sign-off), contract 3.5 schema, face art patch; 108 total.

## [0.4.6] - 2026-12-11

Patch found in EP001 r3 production (price-list insert). Contract unchanged (3.4); one documented value added to the
optional blocks[].props[].z override.

### Fixed
- **Insert camera framed the layout spot, not the prop**: camera mode prop solved from the prop's static layout, so a prop
  held in a hand (or mid-throw / placed) was out of the insert. The insert now frames the prop where it really is at the
  first frame of its set-up (shot start or cut start). With the timeline passed in, that frame is used whichever frame asks
  first, so the solve is independent of render / caption / review order (replay-safe). Props at their layout spot solve as before.

### Added
- **z "foreground"** for world props (blocks[].props[].z or project prop_layout): drawn over the background foreground layer,
  e.g. a document lying on a counter. Previously every world prop was drawn under that layer and could not sit on it.
  Such props are exempt from the prop-occlusion push-back.

### Tests
- tests/test_v046.py (3 tests): held prop framed at the hand and closer to the insert centre than the layout solve; same
  solve from the first and the last frame; foreground z draw order; 98 total.

## [0.4.5] - 2026-12-11

Patch from the r3 requirements audit (milestone section 5: "a manic mouth must not have the same emotional effect as a bored
mouth"). Contract unchanged (3.4); library manifest gains two optional rig keys (backwards compatible).

### Added
- **Emotional mouth sets**: rig angles.<view>.mouth_sets.<set>.<viseme> plus rig mouth_set_for {expression: set}. The
  actor's current expression (line performance or expression event; a blink does not change it) picks the set; lip-sync
  keeps the viseme. Falls back to the default visemes when the rig has no set for that expression or view. Generic, data
  driven, no character names in code.
- Library indexes set art as character/<rig>/<view>/mouthset/<set>/<viseme> (kind mouth). Validation: every set covers all
  default visemes of its view, fang rules apply to set art, back views have no sets, mouth_set_for targets must exist.
- Manifest patch accepts rigs.<rig>.mouth_set_for and rigs.<rig>.angles.<view>.mouth_sets (art must be imported first).
- Frame state rows carry mood (the current expression); contract capabilities list mouth_sets.

### Tests
- tests/test_v045.py (6 tests): indexing/validation, three invalid cases, selection with fallback, end-to-end render where
  the mouth set follows the expression while lip-sync runs; 95 total.

## [0.4.4] - 2026-12-11

Patch found in production (EP041 r2 / benchmark D). Contract unchanged (3.4).

### Changed
- **Actor-level visibility check** replaces the 0.4.3 head-box crop: for actor events (expression, look, clip, hand, pose,
  body, and prop hold:<actor>) the counterfactual counts changed pixels anywhere in the half-resolution frame and divides by
  the target's on-screen head-box area (threshold 0.5 %). The 0.4.3 static crop missed figures that move (walk) and ignored
  hand/phone motion (thumb scroll, glasses into the hand) that is clearly visible at full size. The whole-frame check stays;
  either passing counts. Evidence prints the actor ratio.

### Tests
- tests/test_v043.py now also checks that an event restating the default stays invisible; 89 total.

## [0.4.3] - 2026-12-11

Patch found in production (EP041 r2 / benchmarks). Contract unchanged (3.4).

### Fixed
- **Face-level events reported as invisible**: the counterfactual visibility check compared whole frames at 216x384 px, where
  eye and brow changes of a character in a wide or two-shot are below one pixel. Expression and look events are now also
  measured inside the target actor's on-screen head box at half resolution (threshold 0.4 % of the head box); the event is
  visible if either check passes. The report evidence prints both ratios.
- Events that restate the state the frame already has (e.g. an expression equal to the line's performance) still measure 0
  and are still reported as not visible - by design.

### Tests
- tests/test_v043.py: a small eye change in a full-frame shot is invisible to the frame check but visible in the head box; 88 total.

## [0.4.2] - 2026-12-11

Patch found in production (EP041 r2 B06). Contract unchanged (3.4).

### Fixed
- **Prop state reset at every shot**: prop events were evaluated per shot, so a prop taken off the face in one shot was back on
  the face in the next shot of the same block. Prop state now carries across all shots of a block; a new block still starts
  from its own `held_by` / layout.

### Tests
- tests/test_v042.py: hold in shot 1 persists in shot 2, does not leak into the next block; 87 total.

## [0.4.1] - 2026-12-11

Patch found in production (EP041 r2 crowd block). Contract 3.4 (one optional field, backwards compatible).

### Fixed
- **Staging pushed a body out of frame**: with many actors in one block the overlap pass could move an actor past the frame
  edge (EP041 r2 B07: the speaking actor ended at x = -0.08). A final containment pass now keeps every body inside the frame
  margins; containment wins over the overlap limit. Corrections are still reported as staging warnings.

### Added
- **Block staging override** (contract 3.4): `blocks[].staging` with `enabled`, `margin_px`, `max_overlap`, `min_scale_factor`,
  merged over the project `director.staging` for that block only (e.g. a crowd that may overlap more). Unknown keys are rejected.

### Tests
- tests/test_v041.py (3 tests): frame containment, per-block override, schema; 86 total.

## [0.4.0] - 2026-12-11

Acting/production release requested after EP001 r2 (docs/DEVELOPMENT_LOG.md steps 45-56). Contract 3.3 (optional, backwards compatible).

### Added
- **Outfits**: one base rig per character with clothing layers. Rig `outfits.<name>.views.<angle>` = `swap` (replace a part's art),
  `add` (extra layers with parent and z) and `hide`. Chosen per shot (`shot.outfits[role]`), per actor (`actor.outfit`) or per cast
  (`cast.outfit`); a `costume` name that is an outfit also works. Poses keep driving swapped parts. Missing outfits are reported
  as coverage `outfit` (`rig:outfit`).
- **Drawing changes**: pose `parts {part: variant}` swaps part drawings (sit legs); rig `cycles.walk` swaps
  drawings by walk phase. Assets `character/<rig>[/<angle>]/part/<part>/<variant>`.
- **Body motions** `walk` (travel + bob, drawing cycle), `weight_shift`, `anticipate`, `squash`, `stretch`, `smear`; pose easing
  `director.pose_ease` = linear|overshoot; `camera_zoom` `ease_frames`.
- **Clips**: rig `clips {name: {keys: [{pose, frames}], loop}}` played by the `clip` channel; blends back afterwards.
- **Prop interaction** (interact.py): `prop` channel verbs hold:<actor>:<anchor> | release | throw[:dx,dy] | drop | place:x,y | hide | show;
  block props `held_by` and `instance`. Hand anchors follow the posed wrist (+ `skeleton.grip_px`); rig `anchors` add named
  points (face, head...). State changes tween over `director.prop_tween_frames` (default 3) with no position jumps.
- **Gaze** channel `look` (actor id | camera | left | right | up | down | away) and `actor.look_at`; moves pupils, eye overlay and
  mouth by rig `gaze` amounts.
- **SFX bus**: library `sfx` entries (48 kHz PCM WAV, staged through the same gate, kind `sfx`), channel `sfx`, mixed before
  loudness normalisation, part of the mix cache key. Action coverage verifies sfx by an audibility check (peak level and
  masking-aware in-band SNR against the dialogue) instead of a pixel diff; the report prints both numbers.
- **Several shots per line**: `shot.cuts [{id?, at: anchor, camera, focus?, action?}]`; each cut is its own coverage item
  (channel `cut`) with a counterfactual render.
- Plan `purpose: benchmark` for capability tests with excerpted lines (canon first/last lines become a warning).
- Pose validation rejects unknown pose keys (caught `lean` instead of `torso` in series data).
- Gaze target `scene_partner` (the speaker, or the focus/nearest other actor).
- Block props can override the project `prop_layout` (`at`, `scale`, `z`, `allow_cover`).
- A finished `walk` keeps its travel until the end of the shot (it snapped back before).
- Retakes: `lines[].take` for providers with the `takes` capability (seeded local models); recorded per utterance.
- Retired rigs (`status: retired`, `retired_by`) still render for replay, but the plan carries a warning naming the successor.
- Capabilities list: prop_interaction, outfits, drawing_changes, multi_shot_lines, body_motions, pose_easing.

### Changed
- Action coverage channels: + prop, look, clip, cut (visual) and sfx (audio); action kind `sound`.
- Library manifest schema: `outfits`, `parts`, `cycles`, `clips`, `anchors`, `gaze`, `retired_by`, `sfx`.

### Compatibility
- Plans 3.0-3.2 render as before (no new field is required). Runs made by 0.3.x stay untouched; replay uses their own inputs.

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
