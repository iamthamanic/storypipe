# StoryPipe 0.5.1 — Animation Quality Foundation delivery report

**Branch:** `feat/animation-quality-foundation`  
**Base:** `a02ed70ea76fec99ae585b7274380d124e2ce483` (StoryPipe 0.5.0)  
**Worktree:** `../storypipe-aqf` (isolated from `main` / any `otz` work)  
**Date:** 2026-12-12  
**Review:** independent review CHANGES_REQUESTED at `d7024ab` → corrections on this tip

## Scope completed

1. Repository analysis at v0.5.0; acceptance at `.qa/acceptance/animation-quality-foundation.md`.
2. **P0.1** Prop hide→hold `KeyError: 'from'` — fixed; tests assert visibility, placement, insert focus (not only no-crash).
3. **P0.2** Target coverage — posed body+hand extents; exclusive pixel assignment for overlaps; reuse compose pose matrices (no unjustified correct_target PASS when ambiguous).
4. **P0.3** Multi-held layering — per-hand `_over` after that hand’s props; left-only / right-only / behind_holder / regrip tests.
5. **animqa** suite: real onion/diff PNGs, motion velocity/accel, contact derivation from holds, production-format frame_index, FPS from real sources only, staging uses actual resolution, outputs outside immutable runs.
6. **construction** wired into `review/construction.json`; removed `or True` placeholder.
7. **Tier-1 model-free path:** `rerender --stage render` seeds voice/align/compile from parent when those artifacts exist; review Whisper is not run (`transcript` → `not_evaluated`). Covered by fixture produce→rerender E2E (not hydrate-only). Full EP001 r4 package still missing here.
8. Hydration expands shortened `utterances.json` voice refs to full registry records for provenance; WAV missing/hash mismatch fail closed. `--current-inputs` recompiles when input hashes diverge (no stale parent timeline).
9. Tier-1 pytest: see tip commit / gate notes.

## Coverage / geometry runtime (path touched)

Measured on fixture puppet `point_up` (N=40, local Mac):

| Path | ms / call |
|------|-----------|
| Before: `screen_body_boxes` without posed reuse (second `pose_actor`) | ~0.58 ms |
| After: reuse already-computed `posed` from compose | ~0.006 ms (~94× vs second compose) |
| Compose + reuse (full frame path) | ~0.66 ms |

No speculative new rendering architecture — only optional `posed_out` / `posed=` reuse.

## Explicitly not done (per brief)

- OpenToonz integration / mesh / IK / new interpolation engine  
- Meshy / Three.js / Blender integration  
- PyPI publish, merge to `main`, changes to `otz`  
- New episodes or KATULU art edits  
- Full Tier-2/3 E2E claims (no complete r4 run dir + speech models in this environment)

## Test tiers

| Tier | Result |
|------|--------|
| 1 Fixtures / no speech models | **PASS** — 123 tests |
| 2 EP001 r4 production re-render | **BLOCKED** — see `docs/TEST_ENVIRONMENT.md` (need run package from GrokBot). Seeded `rerender --stage render` path is implemented and unit-covered via hydrate logic; cannot execute against missing package. |
| 3 Full E2E with Qwen/Whisper/Rhubarb | **NOT RUN** — models not installed here |

## Remaining issues / blockers

- **Tier-2 package still required:** complete immutable EP001 r4 run dir (`timeline.json`, `alignment.json`, `utterances.json`, `voice/*.wav`, `inputs/`, `frames.json`, `run_manifest.json`) outside the public repo.
- Series reference commit `2a1d50d…` not present on current shallow series tip (`25c5b8f`).
- Rhubarb / Whisper / Qwen not on PATH here (Tier-3 not claimed).
- Capability matrix items marked M/B remain roadmap; backend choice still open.

### Honest AQF measurement gaps (not implemented this round)

| Gap | Status |
|-----|--------|
| Prop landmarks in `frame_meta` for contact/hold derivation | Missing — contact stays `not_evaluated` without optional landmark/contact JSON |
| Automatic off-peg / alignment correction | Missing — onion/diff PNGs are evidence only |
| Contour spacing solver | Missing — landmark path spacing only when landmarks supplied |
| Dynamic hand–prop compatibility during held motion | Partial — static metadata rules only; no per-frame grip dynamics |
| Real side-by-side compare image outputs | Missing — `compare` is structured/json; no paired PNG sheets |

## Commit refs

- Base: `a02ed70ea76fec99ae585b7274380d124e2ce483`
- Reviewed HEAD (CHANGES_REQUESTED): `d7024ab8b1eb4bdb157beca40496995838eeca5f`
- Prior tip reviewed: `4f05c4fe9d32a99756aa7234d744946fe509f5a0`
- Tip: `bdea9c7fb34f3e994818a53eecda4a2daad8c5a9` — pre-closeout corrections 1–5
