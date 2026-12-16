# Issue #18 — distance-driven locomotion (design stub)

**Status:** PARTIAL — `cel/walk_phase.py`, `cycles.walk.phase_mode: distance` @ engine HEAD; **no plant/heel channel, no production authorization.**

## Goal

Walk cycle variant index follows **world displacement** (stride-locked), with future channels for stance drift tolerance, heel-toe roll, and weight transfer — without per-step new drawings or LLM timing.

## Proposed contract `storypipe.locomotion.profile/0.1`

| Field | Type | Rule |
|-------|------|------|
| `rig_id` | string | Registry character rig |
| `stride_px` | float | Horizontal travel per full cycle |
| `phase_mode` | `frame` \| `distance` | Default `frame` (legacy); opt-in `distance` |
| `plant_tolerance_mm` | float | Max foot slide during stance (future animqa) |
| `profiles` | map | speed / exaggeration presets per intent |

## Touch points (future)

1. **Now:** `walk_phase_from_distance()` + rigmotion `phase_mode: distance` (tests in `test_issue16_cel_audit.py`).
2. **Next slice:** `channel contact` + IK foot locks during stance; animqa planted-foot metric on synthetic fixtures.
3. **Transitions:** walk→stop→stand only if gap confirmed vs existing clips; fail closed on missing side/back art.

## Cleanroom

Behavior reference: Cel `Take.walk(cycle, stride)` — symbol map in `cel/audit.py` (#16). No upstream source copy.

**Blockers:** #12 G06/G07 human gate; explicit owner GO; P2 not eligible for autonomous implementation.