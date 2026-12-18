# G06 — fix/g06-honest-motion (+ grip-quality merge)

**Branch:** `fix/g06-honest-motion`  
**Engine pin for sweep / re-freeze:** `c2c2474` (fail-closed distal + `polish_distal_digit_shells` + guarded live refine)  
**Reverted freigabe path:** `473c0a5` WARN-only `distal_5_digits_pass` when Agent C passes — **not** acceptable  
**Draft PR #24:** https://github.com/iamthamanic/storypipe/pull/24  
**Status: OPEN — NOT READY_FOR_REVIEW** (Ben / human G06; no self-approval; G07 locked)

## Breakthrough for Ben (VTK @ shared Ø **50.08 mm**, sweep)

| Side | Regions /15 @ 2 mm | Palm outside gap | `evaluate_power_grip_quality` | `distal_5_digits_pass` |
|------|---------------------|------------------|-------------------------------|-------------------------|
| **R** | **12** | **0.0 mm** | PASS | **false** |
| **L** | **13** | **1.39 mm** | PASS | **false** |

Live Three.js gate still **FAIL** after refine (thumb + 2 independent digits + full-hand pen ≤ 2 mm).

## Latest freeze runs

| Run | Commit | Log | Outcome |
|-----|--------|-----|---------|
| 6 | `bda1d74` | `/tmp/g02cd_freeze_bda1d74_20261218T050649.log` | Ø **50.08** chosen; **EXIT 1** right live refine exhausted (56 rds); bundle **stale** `shared_diameter_mm=49.0` |
| 7 | `bda1d74` | `/tmp/g02cd_freeze_bda1d74_20261218T090353_d50.08.log` | Fixed **d=50.08**; Agent C both; hand-length relax R; **EXIT 1** right live refine exhausted (~2 min) |
| — | `c2c2474` | (pending) | Re-freeze @ **50.08** with VTK `polish_distal_digit_shells` + guarded refine — **not yet run to completion** |

## Gates

| Gate | Status |
|------|--------|
| G00–G04 | **Stale** — re-run @ tip after freeze **PASS** |
| G05 | **BLOCKED** — no portable ZIP @ tip |
| G06 human | **BLOCKED** until freeze PASS + Ben review |
| G07 | **LOCKED** |

## Automated tests (@ `c2c2474`)

```bash
export STORYPIPE_GRIP_DEEP_COVERAGE=1
uv run pytest tests/test_spatial_hand_arm.py tests/test_g06_engine_regressions.py \
  tests/test_g06_grip_quality_agent_c.py tests/test_g06_gates_red.py -m g06_mandatory -q
```

## Verify

```bash
export STORYPIPE_GRIP_DEEP_COVERAGE=1
uv run python -u experimental/procedural-hand-three/src/g02cd_freeze.py \
  --shared-diameter-mm 50.08 2>&1 | tee /tmp/g02cd_freeze_$(git rev-parse --short HEAD)_$(date +%Y%m%dT%H%M%S)_d50.08.log
```

**ZIP:** none @ tip — target after green freeze: `~/Downloads/storypipe/GROKBOT_REVIEW_<HEAD>.zip` via `scripts/build_grokbot_review_package.py`.