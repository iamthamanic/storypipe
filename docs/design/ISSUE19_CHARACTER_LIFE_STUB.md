# Issue #19 — deterministic character life (design stub)

**Status:** PARTIAL (contract + registry only). **No secondary driver wired.**

## Goal

Optional rig-local life profile (blink, breath, weight drift, micro gaze) that is **seed-deterministic**, **intensity-scaled**, and **never overrides** explicit `blocks[].actions`, contacts, visemes, or gaze targets.

## Proposed contract `storypipe.secondary.life_profile/0.1`

| Field | Type | Rule |
|-------|------|------|
| `seed` | int | Stable across rerun/replay |
| `intensity` | 0…1 | `0` = byte-identical legacy render path |
| `channels` | string[] | Subset of `blink`, `breath`, `weight_drift`, `saccade` |
| `suppress_when` | flags | `prop_hold`, `close_up`, `freeze`, `cut_edge` |

## Priority stack (authoritative)

1. Explicit director events (`expression`, `look`, `clip`, `hand`, `prop`, …)
2. Speech / viseme mouth channel
3. Contact locks and IK grips
4. Life profile (only on remaining degrees of freedom)

## Touch points (future)

1. Extend timeline `secondary` block with validated profile reference (contract 3.6+ TBD).
2. Reuse rigmotion secondary hooks; no render-time RNG.
3. Measure authored-event reduction on fixed sample plans (#15 metrics).

**Blockers:** #12, #16 owner GO; depends on #18 for walk-weight coherence.