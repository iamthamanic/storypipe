# Issue #21 — animation polish & style profiles (design stub)

**Status:** PARTIAL (contract only). **Existing `animation.exposure`, holds, and smear channels unchanged at default.**

## Goal

Versioned **style polish profiles** comparing Cel hold/smear/stage patterns to StoryPipe timeline exposure — opt-in per series, deterministic, no forced style change.

## Proposed contract `storypipe.style.polish_profile/0.1`

| Field | Type | Rule |
|-------|------|------|
| `profile_id` | string | Series-registered preset |
| `exposure_policy` | object | on-ones / on-twos rules for action vs hold |
| `smear` | object | max frames, allowed channels, style gate |
| `scene_fx` | object | parallax/shadow/rim — compositor presets only |
| `intensity` | 0…1 | `0` disables all polish deltas |

## Touch points (future)

1. Audit `timeline.py` exposure + `cut_policy` vs Cel `style.boil` / smear (see `cel/audit.py`).
2. animqa motion strips for fast action under held drawings.
3. Coordinate #2 overlay captions and #15 efficiency metrics.

**Blockers:** #12, #16; independent slices per effect class to avoid renderer rewrite.