# StoryPipe version train 0.5.1 -> 0.8 (living status)

Branch `feat/animation-quality-foundation`, Draft PR https://github.com/iamthamanic/storypipe/pull/1 (never merged here).
Master brief: "StoryPipe – Autonomer Masterauftrag bis 0.8" v1.0. Status per FR uses the brief's states; VERIFIED_FIXTURE is
never relabelled VERIFIED_PRODUCTION. Machine: Apple M4 Pro, macOS 26.3.1, Python 3.12 venv (`uv`), FFmpeg 8.0.1,
`DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`.

## Milestones

| Milestone | Commit | pytest | Gates | State |
|---|---|---|---|---|
| 0.5.1 consolidation (engine + tests) | `57da32e` | 137 passed | composition / review / ECC (prior agent, `.qa/runs/`) | done |
| 0.5.1 docs | `d071aa3` | — | — | done |
| 0.5.1 Tier 2 on the immutable handoff package | `8b61f7b` | — | real EP001 r4 + Benchmark F model-free rerender | VERIFIED_PRODUCTION (with documented caveats) |
| 0.6.0 animation control + rig contract | `f2ae114` | 163 passed | pytest, wheel+sdist, twine check, src lint delta 0, composition gate test; real-data legacy: 0.6 SVG = 0.5.1 SVG (EP001 512/512, F 204/204) | VERIFIED_FIXTURE |
| 0.7 engine | `7b12162` | 173 passed | pytest | — |
| 0.7.0 docs / version | `79f229b` | 173 passed | pytest, build, twine check; real EP001 animqa + SBS | VERIFIED_FIXTURE + real-data QA run |
| 0.8 hybrid layers | `f652cc1` | 179 passed | pytest; real PoC renderer through the contract | VERIFIED_FIXTURE + real PoC run |
| 0.8 cache / draft | `67b414c` | 182 passed | pytest | VERIFIED_FIXTURE |
| 0.8 measured optimisations | `3aefd0a`, `3f95903` | 182 passed | pytest; EP001 benchmarks (3 runs) | BENCHMARK_GO / NO_GO list in `PERF_0.8.md` |
| 0.8.0 docs / version | `4599e37` | 182 passed | pytest, build, twine check; legacy SVG identity 512/512 + 204/204; **GitHub CI green (py 3.11 + 3.13, Linux)** | candidate |
| 0.8.1 Rig2 native contract + SPX close + S1–S3 + hybrid | *(prior tip)* | **197 passed** | pytest; model-free EP001 r4 + Bench F ok; private S1/S2/S3 produce; Three.js bridge phone/chair/counter | candidate + art ND blockers |
| 0.8.1 SPX-19/20/21 + IK edges vs GrokBot v2.17 | *(this tip)* | **205 passed** | pytest; series @154012d SPX-19 landmark pass; EP001/BenchF rerender ok; outfit variants contract (asset pending) | candidate + ND / SPX-21 data (`ND_BLOCKERS_GROKBOT.md`, `SPX_STATUS_0.8.1.md`) |

## FR status

| FR | Milestone | State | Evidence |
|---|---|---|---|
| FR-001 hide→hold | 0.5.1 | VERIFIED_PRODUCTION | `test_v051.py`; package B05 original insert: 0.5.0 KeyError, tip renders, no tween (`AQF_0.5.1.md`) |
| FR-002 correct target | 0.5.1 | VERIFIED_PRODUCTION | package Benchmark F: F01.a1–a3 visible, F02.a6 not_visible kept |
| FR-003 multi-prop layering | 0.5.1 | VERIFIED_PRODUCTION | package EP001: only B09/B10 SVGs change (per-hand over-layer) |
| FR-004 model-free regression | 0.5.1 | VERIFIED_PRODUCTION | package parents re-rendered without speech models; timeline/alignment/plan identical |
| FR-005 real regression | 0.5.1 | VERIFIED_PRODUCTION (caveats) | 204/204 F frames pixel-identical; EP001 391/502, the 111 others = SVG-text raster drift with identical SVG; 14 r4 findings: see below |
| FR-006 time base / exposure | 0.6 | VERIFIED_FIXTURE | `test_v060.py` exposure / hold / 24 fps E2E |
| FR-007 keys | 0.6 | VERIFIED_FIXTURE | key tests + director validation |
| FR-008 arcs / easing | 0.6 | VERIFIED_FIXTURE | arc + landmark + snap tests |
| FR-009 views | 0.6 | VERIFIED_FIXTURE (art BLOCKED_EXTERNAL) | transplant + combination tests; Katulu back-3/4, high/low drawings = GrokBot |
| FR-010 rig 2.0 | 0.6 | VERIFIED_FIXTURE (art BLOCKED_EXTERNAL) | joint tests; Rigging 2.0 assets in flight (GrokBot) |
| FR-011 secondary | 0.6 | VERIFIED_FIXTURE | secondary tests |
| FR-012 expressive | 0.6 | VERIFIED_FIXTURE (art BLOCKED_EXTERNAL) | key kinds, moving hold, head squash; impact / smear drawings = series art |
| FR-013 camera | 0.6 | VERIFIED_FIXTURE | zoom curve / snap / persist; 21-cut reference not re-run (no new camera feature needs it) |
| FR-014 grips | 0.7 | VERIFIED_FIXTURE (series grip rules BLOCKED_EXTERNAL) | `test_v070.py` grip tests; real EP001: 4 hold phases, not_evaluated (no rules) |
| FR-015 contacts | 0.7 | VERIFIED_FIXTURE; measurement only, no solver | contact test |
| FR-016 walk / sit | 0.7 | VERIFIED_FIXTURE (walk); sit = pose + contact (no transition clip); art BLOCKED_EXTERNAL | walk tests |
| FR-017 landmarks | 0.7 | VERIFIED_FIXTURE + real run (frame_meta 1.1 on EP001) | landmark test |
| FR-018 inspector / onion | 0.7 | VERIFIED_FIXTURE + real run | selection/onion/flip tests; EP001 B09 |
| FR-019 off-peg / spacing | 0.7 | VERIFIED_FIXTURE + real run | registration test |
| FR-020 contact / staging QA | 0.7 | VERIFIED_FIXTURE | prop-over-face / foot slide / crops |
| FR-021 construction / canon | 0.7 | VERIFIED_FIXTURE (series side rules BLOCKED_EXTERNAL) | laterality test; existing construction checks |
| FR-022 side-by-side | 0.7 | VERIFIED_PRODUCTION (EP001 package vs 0.7 run) | SBS test + EP001 sheets |
| FR-023 raster assets | 0.8 | VERIFIED_FIXTURE | `test_v080.py` |
| FR-024 Three.js adapter | 0.8 | IMPLEMENTED_VERIFIED (contract) + real PoC run (private bridge) | `test_v080.py`; `v08_render3d/` |
| FR-025 shared camera / projection | 0.8 | VERIFIED_FIXTURE; real multi-view BLOCKED_EXTERNAL (PoC fits camera per view) | projected-grip test; import refusal on PoC output |
| FR-026 hybrid compositing | 0.8 | VERIFIED_FIXTURE; real Katulu scenes BLOCKED_EXTERNAL (approved rig + split furniture layers) | raster FG / held raster tests |
| FR-027 phone display / scale | 0.8 | VERIFIED_FIXTURE (UI swap, back view, uniform scale, non-uniform rejected); final scale = canon decision Q-002 | UI test |
| FR-028 profiling | 0.8 | DONE (EP001 package, 3 runs, CSV) | `PERF_0.8.md` |
| FR-029 cache / invalidation | 0.8 | BENCHMARK_GO (QA cache, integrity); font-path key BENCHMARK_NO_GO (deferred to a renderer bump) | `test_v080_perf.py` |
| FR-030 renderer / encode | 0.8 | image2 encode GO; forkserver GO; resvg NO_GO; workers / persistent pool NO_GO; text-to-path NO_GO (engine) | `PERF_0.8.md` |
| FR-031 layer / atlas | 0.8 | BENCHMARK_NO_GO (Amdahl-bounded, exactness risks) | `PERF_0.8.md` |
| FR-032 draft / final | 0.8 | IMPLEMENTED_VERIFIED | draft test |
| FR-033 handoff | final | REVIEW_READY as a technical candidate with the external blockers below; not merged | this report, PR #1 |

## Findings carried forward (from the handoff package)
- Frame cache key holds the caption font *path* (not only its hash): a different install path misses the cache although the
  font is identical (FR-029).
- `render_frames(force=True)` rewrites a content-addressed PNG in place; with the 111 non-reproducible text frames this would
  change the bytes behind an older run's `frames.json` (FR-029, EDGE-003/009).
- Redaction false positive `tokenizers=[REDACTED]`: fixed in 0.6.0.

## 14 r4 findings: engine evidence vs art / direction
| # | Engine (this train) | Still needs (art / direction, GrokBot) |
|---|---|---|
| 1 neck / collar | rig joints, head views, construction checks (0.6/0.7) | separate neck / collar parts with pivots |
| 2 shoulders / arms / gaps | joints with pivots, nested parts once, landmarks | new upper / lower arm + shoulder art |
| 3 pointing into camera | limb foreshortening (0.5), head views, camera keys | perspective arm / hand drawing |
| 4 extreme emotion | key kinds impact / switch / smear, head squash | impact / smear drawings |
| 5 fangs across visemes | library fang validation (existing), laterality checks | review of all mouth sets |
| 6 EASY! abrupt | keys, exposure on ones, zoom curves, cut policy | the authored EASY! hook |
| 7 high / low static | head / body views, view combinations | high / low views drawn and approved |
| 8 head and body coupled | independent views + head lead | turn drawings |
| 9 actions glued to lines | per-key timing, offsets, exposures, holds | re-directed timing |
| 10 props / hands / contact | grips with rules, contact channel, per-frame grip QA, multi-prop layering (0.5.1, real B09/B10) | grip rules + hand variants per prop |
| 11 hands / props out of frame | landmarks + crop / prop-over-face QA | staging decisions |
| 12 outro point held too long | moving hold, end hold, secondary | new outro direction |
| 13 static views instead of turns | in-shot view swaps, breakdown keys | back-3/4 art |
| 14 Benchmark F | F01.a1–a3 fixed on the real package; F02.a6 honest fail + list-order warning / channel_order | re-staged F02.a6 |

## External blockers (exact needs)
| Needed | Owner | Blocks |
|---|---|---|
| Katulu views (back-3/4, high/low), neck/collar, shoulder, elbow/wrist parts with pivots, tie / earring / hem joint art, impact / smear drawings, hand/grip variants | GrokBot (Rigging 2.0) | production evidence for FR-009–FR-012, FR-014–FR-016, FR-021 |
| Tier 3 stack (Qwen3-TTS, Whisper, Rhubarb) | GrokBot | Tier-3 smoke before production release |
| Human visual review of B09/B10 grips and the B05 two-props-in-one-hand insert | Ben / GrokBot | final approval (not engine) |
| Calibrated shared camera across views in the Three.js PoC (fixed px/m, fixed pivot) + split furniture layers (front / back) | 3D asset agent | real FR-025 / FR-026 multi-view sequences |
| Approved phone scale and hand proportions (0.481 design vs 0.509 model; 15 / 24 cm) | Ben / GrokBot | FR-027 production scale |
| Grip rules, contact points, walk feet, construction side rules in the series library | GrokBot | production grip / contact / laterality QA (now not_evaluated) |

## Gates actually run
Deterministic: full pytest after every package, `uv build` + `twine check`, ruff F/E9 delta on `src/` (0 new findings),
composition-gate E2E tests through `Production`, real-data model-free reruns on the handoff package, GitHub CI on the final
head. Not run in this train: separate AI review subagents (review-ticket / security-review / ECC narrative review); the new
file / renderer boundaries are covered by negative tests listed in `.qa/acceptance/0.8-hybrid-performance.md`.
