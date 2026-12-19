# G06 — fix/g06-honest-motion (+ grip-quality merge)

**Branch:** `fix/g06-honest-motion`  
**Pinned engine:** `331cdb0b2b00af1ac19382f733a7202812bc770e` (docs STATE @ tip; motion fix `653770d` wrist_twist)  
**G02CD freeze:** **EXIT 0** @ pin — `KANDIDAT_FREEZE`, Ø **50.08 mm**, R/L **13/15** @ 2 mm, palm gap R **0.0** / L **1.39 mm  
**Draft PR #24:** https://github.com/iamthamanic/storypipe/pull/24  
**Overall: technical candidate — NOT READY_FOR_REVIEW** (G06 human OPEN; Ben/human sight review required; G07 locked; no self-approval)

## VTK @ shared Ø **50.08 mm**

| Side | Regions /15 @ 2 mm | Palm gap | Agent C | `distal_5_digits_pass` |
|------|---------------------|----------|---------|-------------------------|
| **R** | **13** | **0.0 mm** | PASS | **true** |
| **L** | **13** | **1.39 mm** | PASS | **true** |

Bundle: `~/storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work/summary.json` (re-frozen 2026-12-19)

## Gates @ `331cdb0` (2026-12-19 autonomous pack)

| Gate | Status |
|------|--------|
| G00–G04 | **PASS** (`storypipe hand-gates --private`) |
| G05 | **PASS** — `GROKBOT_REVIEW_331cdb0b.zip` + private `g05/result.json` |
| G06 human | **OPEN** — nine-video + dual ZIP pack ready for human sight review |
| G07 | **LOCKED** |

`storypipe hand-gates --mode ready` (no `--allow-dirty`): requires **clean** git tree after evidence commit.

## Nine review MP4s (stage + ZIP)

| # | Path (under `grokbot_review_stage/`) |
|---|--------------------------------------|
| 1–3 | `g03_g04/g04_right_{front,q34,side}_48f.mp4` |
| 4–6 | `g03_g04/g04_left_{front,q34,side}_48f.mp4` |
| 7 | `spatial_hand_arm/ten_stage_perspective/ten_stage_perspective.mp4` |
| 8 | `spatial_hand_arm/ten_stage_ortho/ten_stage_ortho.mp4` |
| 9 | `spatial_hand_arm/behind_body_occlusion/behind_body_occlusion.mp4` |

## Deliverables

| Artifact | Path |
|----------|------|
| GrokBot full ZIP (private) | `~/storypipe-private/evidence-hand-integration/GROKBOT_REVIEW_331cdb0b.zip` |
| GrokBot mirror (Downloads) | `~/Downloads/storypipe/GROKBOT_REVIEW_331cdb0b.zip` |
| ChatGPT slim pack (C2.6) | `~/Downloads/storypipe/CHATGPT_REVIEW_331cdb0b/` |
| G05 record | `~/storypipe-private/evidence-hand-integration/g05/result.json` |

ZIP sha256: `d9ddfabc3b5747b5b7d76d35fd872b1141e2c01b45d8712a6e544c887601df48`

PR #25 remains **paused**.