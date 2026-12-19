# Issue #13 — partial rerender + encode/mix splice (design stub)

**Status:** NOT_STARTED (contract only @ engine `efficiency/design.py`). **No splice in `runs.rerender` yet.**

## Goal

When `storypipe rerender <run> --shot S …` recomputes only selected shots, unchanged shots should reuse parent `frames.json` / per-shot WAV segments and splice at encode/mix instead of re-rendering the full timeline.

## Proposed contract `storypipe.rerender.shot_splice/0.1`

| Field | Type | Rule |
|-------|------|------|
| `parent_run_id` | string | Lineage parent with full deliverables |
| `forced_shots` | string[] | Shots whose frame cache keys differ |
| `reuse_shots` | string[] | Shots copied verbatim from parent manifest |
| `splice_points` | frame[] | Boundaries from parent `timeline.json` |

## Touch points (future)

1. `runs.rerender` — populate `ShotSplicePlan` after `compare` shows `per_shot: changed`.
2. `render` stage — skip frame gen for `reuse_shots` when cache hit matches parent hash.
3. `encode` / `mix` — concatenate segment paths with ffmpeg `concat` demuxer (content-addressed temp under run cache).

## Tests (scaffolding)

`tests/test_issue13_15_efficiency_stubs.py` validates plan invariants only.

**Blocker:** P3; G07 / produce path unchanged until epic #15 metrics agreed.