# StoryPipe 0.5.1 — Animation Quality Foundation delivery report

**Branch:** `feat/animation-quality-foundation`  
**Base:** `a02ed70ea76fec99ae585b7274380d124e2ce483` (StoryPipe 0.5.0)  
**Worktree:** `../storypipe-aqf` (isolated from `main` / any `otz` work)  
**Date:** 2026-12-12  

## Scope completed

1. Repository analysis at v0.5.0; acceptance at `.qa/acceptance/animation-quality-foundation.md`.
2. **P0.1** Prop hide→hold `KeyError: 'from'` — fixed in `compose.prop_place` / used by `live_prop_focus`.
3. **P0.2** Target coverage — posed body+hand extents; other-actor-dominated change fails.
4. **P0.3** Multi-held layering — per-hand `lift_hand_over` after that hand’s props.
5. **animqa** suite + CLI; optional construction / hand–prop checks; capability matrix; test-environment inventory.
6. Tier-1 pytest: **117 passed**.

## Explicitly not done (per brief)

- OpenToonz integration / mesh / IK / new interpolation engine  
- Meshy / Three.js / Blender integration  
- PyPI publish, merge to `main`, changes to `otz`  
- New episodes or KATULU art edits  
- Tier-2/3 claims (no complete r4 run dir + speech models in this environment)

## Test tiers

| Tier | Result |
|------|--------|
| 1 Fixtures / no speech models | **PASS** — 117 tests |
| 2 EP001 r4 production re-render | **BLOCKED** — see `docs/TEST_ENVIRONMENT.md` (need run package from GrokBot) |
| 3 Full E2E with Qwen/Whisper/Rhubarb | **NOT RUN** — models not installed here |

## Remaining issues

- Tier-2 package still required for EP001 r4 integration proof on this machine.
- Series reference commit `2a1d50d…` not present on current shallow series tip (`25c5b8f`).
- Rhubarb binary not on PATH here.
- Capability matrix items marked M/B remain roadmap; backend choice still open.

## Commit refs

- Base: `a02ed70ea76fec99ae585b7274380d124e2ce483`
- Tip: `73041c0f4c7bf53085bb95413f50fe09e930ddd1` — Fix prop/coverage/layering P0s and add animation quality foundation.
