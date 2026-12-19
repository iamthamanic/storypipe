# G06 — fix/g06-honest-motion (+ grip-quality merge)

**Branch:** `fix/g06-honest-motion`  
**Pinned engine:** `ca0e2be269220ef574050e650798bf72e1e28e29` (g05 + GROKBOT manifest; motion logic `653770d`; nine MP4 renders frozen @ `331cdb0`)  
**G02CD freeze:** **EXIT 0** @ pin — `KANDIDAT_FREEZE`, Ø **50.08 mm**, R/L **13/15** @ 2 mm, palm gap R **0.0** / L **1.39 mm  
**Draft PR #24:** https://github.com/iamthamanic/storypipe/pull/24  
**Overall: package ready for human G06 sight review — NOT Ben-approved, NOT program READY_FOR_REVIEW** (G07 locked)

## VTK @ shared Ø **50.08 mm**

| Side | Regions /15 @ 2 mm | Palm gap | Agent C | `distal_5_digits_pass` |
|------|---------------------|----------|---------|-------------------------|
| **R** | **13** | **0.0 mm** | PASS | **true** |
| **L** | **13** | **1.39 mm** | PASS | **true** |

Bundle: `~/storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work/summary.json` (re-frozen 2026-12-19)

## Gates @ `ca0e2be` (2026-12-19)

| Gate | Status |
|------|--------|
| G00–G04 | **PASS** (`storypipe hand-gates --private`) |
| G05 | **PASS** — `GROKBOT_REVIEW_ca0e2be2.zip` + private `g05/result.json` |
| `hand-gates --mode ready` (no `--allow-dirty`) | **PASS** (technical G00–G05 only) |
| G06 human | **OPEN** — sight review of nine MP4s + sheets |
| G07 | **LOCKED** |

## Nine review MP4s

Private stage: `~/storypipe-private/evidence-hand-integration/grokbot_review_stage/`

1. `g03_g04/g04_right_front_48f.mp4`
2. `g03_g04/g04_right_q34_48f.mp4`
3. `g03_g04/g04_right_side_48f.mp4`
4. `g03_g04/g04_left_front_48f.mp4`
5. `g03_g04/g04_left_q34_48f.mp4`
6. `g03_g04/g04_left_side_48f.mp4`
7. `spatial_hand_arm/ten_stage_perspective/ten_stage_perspective.mp4`
8. `spatial_hand_arm/ten_stage_ortho/ten_stage_ortho.mp4`
9. `spatial_hand_arm/behind_body_occlusion/behind_body_occlusion.mp4`

## Deliverables

| Artifact | Path |
|----------|------|
| GrokBot full ZIP (private) | `~/storypipe-private/evidence-hand-integration/GROKBOT_REVIEW_ca0e2be2.zip` |
| GrokBot mirror (Downloads) | `~/Downloads/storypipe/GROKBOT_REVIEW_ca0e2be2.zip` |
| ChatGPT slim pack (C2.6) | `~/Downloads/storypipe/CHATGPT_REVIEW_ca0e2be2/` |

ZIP sha256: `d12ed4e0d767e5257d53702146d5d30655357bea3ab857c85a688068ff9020fb`

PR #25 remains **paused**.