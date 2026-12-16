# Issue #20 — artwork-preserving 2.5D face turns (design stub)

**Status:** PARTIAL (contract only). **Multi-SVG `head_view` remains authoritative; no mesh warp.**

## Goal

Bounded yaw/pitch within rig-authored limits using **existing face plates and mouth_sets**; smooth view transitions via deformation or explicit in-betweens; fail closed when required view art is missing.

## Proposed contract `storypipe.face.turn_limits/0.1`

| Field | Type | Rule |
|-------|------|------|
| `max_yaw_deg` | float | Per-rig cap from manifest |
| `max_pitch_deg` | float | Per-rig cap |
| `require_authored_view` | bool | If true, no synthetic profile/back |
| `landmark_ids` | string[] | Eyes, mouth corners, nose bridge for QA |

## Touch points (future)

1. **Now:** `head_view` + channel `view`; `view_combinations` in rig (contract 0.6+).
2. **Pilot:** landmark contact sheets on composed frames (like #17 hose pilot).
3. **Optional:** parameterized lids/pupils only where style manifest allows.

Viseme/jaw state maps into transformed coordinates; dialogue timing unchanged.

**Blockers:** #12, #16; coordinate #17 continuous limbs for sleeve/face overlap.