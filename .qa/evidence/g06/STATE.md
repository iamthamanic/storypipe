# G06 — fix/g06-honest-motion (+ grip-quality merge)

**Branch:** `fix/g06-honest-motion`  
**Tip:** `653770d` (wrist_twist canonical limits) · freeze **EXIT 0** @ `dc67d7c` (g02cd KANDIDAT_FREEZE) · docs @ `50faaef`  
**Draft PR #24:** https://github.com/iamthamanic/storypipe/pull/24  
**Overall: technical candidate — NOT READY_FOR_REVIEW** (G06 human OPEN; G07 locked; no self-approval)

## VTK @ shared Ø **50.08 mm**

| Side | Regions /15 @ 2 mm | Palm gap | Agent C | `distal_5_digits_pass` |
|------|---------------------|----------|---------|-------------------------|
| **R** | **13** | **0.0 mm** | PASS | **true** |
| **L** | **13** | **1.39 mm** | PASS | **true** |

Bundle: `~/storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work/summary.json`

## Gates @ `50faaef` (2026-12-18 P0 residuals)

| Gate | Status |
|------|--------|
| G00–G04 | **PASS** (`hand-gates --private`) |
| G05 | **PASS** — `GROKBOT_REVIEW_50faaef0.zip` + private `g05/result.json` |
| G06 human | **OPEN** (automated spatial + grip freeze green @ `dc67d7c`; g06 record still stale @ `1bdfe6d`) |
| G07 | **LOCKED** |

`hand-gates --mode ready --allow-dirty`: technical matrix G00–G05 PASS; **does not** imply program READY_FOR_REVIEW until G06 human + Ben.

## Spatial contract (wrist_twist f22)

**Fixed** `arm_ik.py`: anatomical twist limits use canonical (−180°,180°] angle, not temporal unwrap (was falsely flagging `wrist_twist:235.9°` on behind-body f22). `test_ten_stage_and_occlusion_geometry_invariants` **PASS**.

## Deliverables under `~/Downloads/storypipe/`

| Artifact | Path |
|----------|------|
| GrokBot full ZIP @ freeze engine | `GROKBOT_REVIEW_dc67d7c5.zip` |
| GrokBot full ZIP @ doc HEAD | `GROKBOT_REVIEW_50faaef0.zip` |
| ChatGPT slim pack (C2.6) | `CHATGPT_REVIEW_50faaef0/` |
| Katulu Track B | `katulu_track_b_18_12_2026_20:40/` |

PR #25 remains **paused**.