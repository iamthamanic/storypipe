# StoryPipe engine development log (pre-production)

A short record of what was built or changed before any episode production, and why. Times are Europe/Berlin.

| # | Step | Why |
|---|---|---|
| 1 | Read the v4 handoff (canon, production system, asset contract, starter `storypipe.py`, compose and compile tools, EP001/EP041) | Spec. The starter only had static preview and synthetic timing, and `produce` was a stub |
| 2 | New src-layout package `storypipe` (uv, hatchling, MIT). Engine/series split: no canon or character data in the engine | The user wants a reusable, versioned CLI; series data lives in `/workspace/katulu-series` |
| 3 | util/errors/buildinfo: hashing, safe paths, schema-major gate, engine identity (version + git commit stamped into the wheel) | Provenance and fail-closed contracts |
| 4 | trace.py: trace.jsonl per run, production_log.md, `storypipe log` | User steering: built-in execution log |
| 5 | project.py, svgsafe.py, library.py (ported from the starter): content-versioned index, search, preview, contact sheet, fang/species validation, staging gate | Reuse the starter behaviour behind stable contracts |
| 6 | director, timeline, compose, render, audio, review, produce, cli | The real pipeline. Kokoro adapter, cache, loudnorm and ffprobe verification were ported from the earlier katulu build |
| 7 | align.py: faster-whisper word timestamps plus Rhubarb visemes. Fails closed on unmeasured words | Measured timing only. No amplitude or random mouths |
| 8 | Unit tests with a generic fixture series. End-to-end run with an import voice provider and a stubbed aligner | Tests in CI without ML models |
| 9 | Dev smoke on a scratch copy of the series (not a deliverable): first run caught missing `speedlines`, which failed closed as intended | Check fail-closed coverage |
| 10 | Fixed: frame cache dir creation for black frames; review crash on black frames; `</script>` test escape | Bugs found by tests/smoke |
| 11 | Removed the Whisper `initial_prompt` with the script text (Whisper then dropped "Interesting."). Added numeral normalisation ("5,000%" becomes "five thousand percent") | Real timing. Prompting with the script biases recognition |
| 12 | ECU/insert presets can allow head crop in review checks | ECU crops the head on purpose |
| 13 | User steering: production data contract v3 (JSON Schemas), `contract schema/capabilities/validate`, `import` (episode-v2, katulu-authoring-v1), `preflight`, speech-anchored events (expression/effect/camera_zoom/pose/cut_to_black), explicit caption word ranges, examples | One binding format owned by the engine. Other formats are converted, never rendered directly |
| 14 | Recorded the Whisper model revision and ctranslate2 version in the aligner identity | Determinism/provenance |
| 15 | Full-script dev smoke at 540p on the scratch copy (DEVFULL): verify pass, WER 0.023, 39.25 s. The output was discarded and is not a deliverable | Catch engine bugs before tagging. EP001 itself is produced only with the installed wheel |

Open: one earlier smoke run had a non-reproduced alignment failure on L005 (only 3/10 words measured). Re-runs measured
all words. It is kept as a known risk: alignment fails closed, so it can block but cannot corrupt output.

## 0.2.0 (engine release, made before any 0.2 episode production)

| # | Step | Why |
|---|---|---|
| 16 | Extended trace.py instead of replacing it: span tree (event_id, span_id, parent_id, step_id), typed events, resource usage, redaction at write time. Step events keep the 0.1 field set | User request [pt4u]: observability built into the engine, not dependent on an agent's summary |
| 17 | proc.py: every subprocess goes through a traced wrapper. The ffmpeg rawvideo Popen is recorded by hand | Tool calls must show up in the trace |
| 18 | Immutable run layout runs/<ep>/<run_id> plus production_id. Each run writes: inputs snapshot, environment.json (wheel RECORD integrity, freeze hash, git state), report, run_manifest, Production ZIP. Files are read-only afterwards | Reproducibility; earlier runs must never be overwritten |
| 19 | runs.py: inspect, diagnose (rule table), compare (also 0.1 runs), replay (cold isolated cache, hash checks), rerender (forced shots or stages, lineage diff). Annotations are kept apart from engine events | Requested commands |
| 20 | Mix and encode outputs are content-addressed in the cache | Without this every rerender re-encoded, so "only the target shot is recomputed" would not hold |
| 21 | registry.py with schemas character.v1 and voice.v1. voice.py rewritten around VoiceProvider adapters (builtin, project adapter, entry points) and registry voices. Legacy voices.json is read only through migrate | Provider-neutral voices; no second registry or format |
| 22 | Contract 3.1: cast.character, tts_text, localizations with anchor_map. localize.py derives a plan per language. Whisper gets the language code; Rhubarb uses the phonetic recognizer for non-English. The English aligner identity was initially unchanged (see step 28) | Several languages without a second plan format |
| 23 | Preflight voice rows with a blocked status (Kokoro has no German), plus protection against swapping an approved voice | Requested |
| 24 | Bugs found by the new tests: span start events were written before their span_id was set; replay's voice cache ignored the isolated cache; registry save could write created_utc=null; provenance carried unredacted argv | Fixed before tagging |
| 25 | CLI conflict between 0.1 "voice <episode>" and "voice list\|...". Resolved as "voice synth", with an argv shim so the old form still works | Keep the 0.1 command working |
| 26 | Tests: 37 in total, 13 new. They cover trace completeness, immutability and the bundle, a forced failure, replay hash equality, selective rerender, redaction, compare/inspect, localization with the German blocker, an unmapped anchor, registry swap protection with CLI onboarding, a project voice adapter, a blocked remote provider, and annotations | Requested test coverage |
| 27 | Dev smoke on a scratch copy of the series found: (a) EP001 failed with LANGUAGE_UNSUPPORTED because the plan says "en" -> the voice's own language tag is used when it matches the requested language, "en" maps to en-us; (b) compare flagged every voice as changed against 0.1 runs -> only fields both runs record are compared; (c) the Spanish whole-mix Whisper check stopped transcribing early (WER 0.567) -> the primary transcript check now runs per line window on the final mix (WER 0.033), the whole-mix WER is kept as info | Found before tagging, fixed in 0.2.0 |
| 28 | Replay showed alignment/timeline hash differences: faster-whisper with automatic thread count is not deterministic (and once dropped words, the likely cause of the open 0.1 L005 risk). Whisper now runs with cpu_threads=1, recorded in the aligner identity, so 0.1 alignments are recomputed once. Replay is now byte-identical across all checked stages | Reproducibility over cache reuse |
| 29 | Onboarding smoke: character search listed no expressions for rigs whose first angle is "back"; workorder printed a non-existent --at flag; contact sheets rendered transparency as black and mixed tile sizes. All fixed | Found by the onboarding dry run |

## 0.2.1 (patch release, approved after the EP041 stop)

| # | Step | Why |
|---|---|---|
| 30 | EP041 with 0.2.0 stopped in align: L007 "they're" heard as "they are", L015 "Wi-Fi"/"terms-of-service" heard split. Production stopped, no ad-hoc patch, defect reported | Engine bugs found in production become versioned changes |
| 31 | Group matching in map_words (1-3 script tokens vs 1-3 recognised words, variants include English contraction expansions), flagged per word | Generic fix for every episode, no script rewrites |
| 32 | 0.2.0 EP001 full-res replay differed in L004/L006 word times. Measured: temperature fallback is a sampling source, and int8 CTranslate2 output depends on the input buffer layout (up to 4 distinct results in 8 calls). Fixed with temperature 0 and float32; recorded in identity/provenance/report | Replay byte identity |
| 33 | diagnose tokenisation-mismatch rule; read-only validate; 7 new tests (compounds, contractions both ways, no invented matches, decoding params, diagnose wording, validate without run, replay byte identity through the real mapper) | Regression coverage |

## 0.3.0 (engine release, acting milestone; made before any 0.3 episode production)

| # | Step | Why |
|---|---|---|
| 34 | Root cause of EP041 "0 animation events": plan 3.0 had 0 events in all 8 blocks; acting lived only in free direction text; line poses lean_in/hands_up/open_palm were substituted to neutral (6 fallbacks); 0.2.1 frame_state/compose ignored pose events; no body/hand/prop channels existed | Spec section 15 priority 1 |
| 35 | rigmotion.py part-rig posing with parent transforms, mirror handling, pose tween, procedural body motions, talk accents | Visible acting without one SVG per pose |
| 36 | Anchored attachments (earring bug: inline earring art floated in 3/4 views). Generic per-view anchor inside the parent part; regression test checks attachment-to-ear distance in every view, under head tilt and jump | User report; generic fix, not series-specific |
| 37 | Full SVG path parser: vtracer output uses relative commands; the first anchor code read only absolute numbers and found empty ear groups | Found while importing vectorised art |
| 38 | Staging solver, camera tilt/low/high warp, caption busyness placement, review geometry checks | Spec camera/readability requirements |
| 39 | Delivery + expressive provider capability; Kokoro receives exactly the 0.2 parameters (identity unchanged) | Expressive TTS without swapping approved voices |
| 40 | Action Coverage: block.actions, event/line action, planned coverage at plan stage, counterfactual visibility in review, report table and quality gates. Test: a no-op expression event is caught as realized_not_visible | Spec: verify the visible effect, not only event existence |
| 41 | Tests: 62 total (25 new in test_v03) | Regression coverage |

## 0.3.1 (patch, found while preparing BENCH01 / EP001 with the installed 0.3.0)

| # | Step | Why |
|---|---|---|
| 42 | Human rigs (no skeleton) ignored body events: EP001 needs human reactions (recoil, shake). Whole-actor motion transform for non-skeleton rigs; test checks the counterfactual render shows it | Spec: human reactions; no silent events |
| 43 | import_staged KeyError on an empty manifest patch (hit while importing the earring art). Fixed; test added | Gate must accept art-only files |
| 44 | contract capabilities not_supported list was stale | Agents read it to plan episodes |

## 0.4.0 (engine release after EP001 r2; made before any r3 production)

| # | Step | Why |
|---|---|---|
| 45 | Outfits as layers over one base rig (swap/add/hide per view, cast/actor/shot selection, coverage type outfit) | User decision t19u: one rig per character, clothes on top; generic, no character names in code |
| 46 | Drawing changes: pose parts + walk cycles | Sitting and walking need different leg drawings, not rotations |
| 47 | Body motions walk/weight_shift/anticipate/squash/stretch/smear, overshoot easing, eased zoom | Spec acting principles (anticipation, squash/stretch, overshoot) |
| 48 | Clips (pose key sequences) | Repeated actions (scroll phone, pull lever, applaud, throw, take off glasses) as data |
| 49 | Prop interaction state machine with anchor-following, tweened hand-offs, parabolic throws | EP001 r2 not_implemented: bottle shove, holding props; EP041 phone/slot/glasses |
| 50 | Gaze channel | EP001 r2 not_implemented: look between objects |
| 51 | SFX bus + audibility coverage (the first RMS check rejected an audible ping under dialogue, so it now uses masking-aware in-band SNR) | EP001 r2 not_implemented: ping, applause |
| 52 | Several shots per line (cuts) with a per-cut counterfactual | Spec: multi-shot lines / match cuts |
| 53 | Library schema + staging gate accept sfx WAV; patchable rig keys extended | Art and sound are series data, not engine code |
| 54 | Retired-rig warning | katulu_hd_labcoat retired in favour of katulu_hd + outfit labcoat |
| 55 | Report evidence prints audibility numbers for sfx | changed_ratio is not defined for sound |
| 56 | Tests: 77 total (13 new in test_v04); test_v03 walk travel bound widened (walk travels by design) | Regression coverage |
| 57 | 0.4.1: staging frame containment + per-block staging override (contract 3.4) | Found in EP041 r2 production: 6-actor crowd block pushed the speaker out of frame; fixed as a versioned patch, not in episode data |
| 58 | 0.4.2: prop state persists across the shots of a block | Found in EP041 r2 production: glasses taken off in B06 shot 1 were back on the face in shot 3 |
| 59 | 0.4.3: head-box visibility check for expression/look events | Found in EP041 r2 / benchmark produce: 20 face-level events read as invisible at 216x384 although the eyes changed |
| 60 | 0.4.4: actor-level visibility (changed px / target head area) for expression, look, clip, hand, pose, body, prop hold | 0.4.3 crop missed a walking speaker and thumb-scroll clips; measured on EP041 r2 + benchmark D runs before release (real changes 0.019-0.18, restated defaults 0) |
| 61 | 0.4.5: emotional mouth sets (rig mouth_sets + mouth_set_for; expression picks the set, viseme unchanged) | r3 requirements audit: milestone section 5 asks that emotion and lip-sync combine and a manic mouth differs from a bored one; 0.4.4 had one mouth set per view |
| 62 | 0.4.6: insert camera frames held/moving props at their real position (first frame of the set-up, order independent); world prop z foreground | Found in EP001 r3: the price list held by the employee was outside the insert, and a prop could not sit on the lab counter (foreground layer) |

## 0.5.0 (engine release from the KATULU character-quality milestone; made before the r4 renders)

| # | Step | Why |
|---|---|---|
| 63 | Hand over-layer (glyph id "over" lifted above the held prop) | Milestone section 2: fingers must wrap around held objects; a prop drawn over the whole hand reads as "hand behind the bottle" |
| 64 | Limb foreshortening factors (upper / reach / hand_scale) | Milestone section 2/7: pointing into the camera needs a short forearm and a bigger hand; rotation alone gave "fist before the chin" |
| 65 | Coverage stages + realized_wrong_kind / realized_off_target + human review stages (contract 3.5 visual_review, action components) | Milestone section 13: a pixel change (e.g. a jump for "looks shocked") was counted as realised |
| 66 | Manifest patch may re-point eyes / mouths of a view | Six human rigs share one face geometry; one expression library instead of six copies |
| 67 | Tests: 108 total (10 new) | Regression coverage |


## 0.5.1 (animation quality foundation, consolidated with fix/0.5.1 from the OpenToonz evaluation)

| # | Step | Why |
|---|---|---|
| 68 | Hide → hold: the prop appears in the hand (no tween); release/throw/drop/place of a hidden prop fail with PROP_STATE | r4: KeyError 'from' at the EP001 B05 insert; a tween from the layout spot would show a flight from an invisible place |
| 69 | correct_target = changed pixels on the target's visible figure alpha (both compared frames, occluders subtracted) | r4 Benchmark F: hand events off target with the static box; a luminance mask on the black frame rect drops dark figure pixels; boxes tie at 0.5 on overlaps |
| 70 | Figure cut from the composed frame (compose_svg layers_out + figure_svg) | reuses the pose of the frame already rendered; no second character compose |
| 71 | animqa, construction checks, model-free rerender seed, frame_meta persistence | animation diagnostics and render regression without speech models |
