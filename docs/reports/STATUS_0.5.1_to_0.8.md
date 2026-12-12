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
| 0.7.0 docs / version | this commit (see `git log`) | 173 passed | pytest, build, twine check; real EP001 animqa + SBS | VERIFIED_FIXTURE + real-data QA run |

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
| FR-023–FR-032 | 0.8 | NOT_STARTED | — |
| FR-033 handoff | final | NOT_STARTED | — |

## Findings carried forward (from the handoff package)
- Frame cache key holds the caption font *path* (not only its hash): a different install path misses the cache although the
  font is identical (FR-029).
- `render_frames(force=True)` rewrites a content-addressed PNG in place; with the 111 non-reproducible text frames this would
  change the bytes behind an older run's `frames.json` (FR-029, EDGE-003/009).
- Redaction false positive `tokenizers=[REDACTED]`: fixed in 0.6.0.

## External blockers (exact needs)
| Needed | Owner | Blocks |
|---|---|---|
| Katulu views (back-3/4, high/low), neck/collar, shoulder, elbow/wrist parts with pivots, tie / earring / hem joint art, impact / smear drawings, hand/grip variants | GrokBot (Rigging 2.0) | production evidence for FR-009–FR-012, FR-014–FR-016, FR-021 |
| Tier 3 stack (Qwen3-TTS, Whisper, Rhubarb) | GrokBot | Tier-3 smoke before production release |
| Human visual review of B09/B10 grips and the B05 two-props-in-one-hand insert | Ben / GrokBot | final approval (not engine) |
