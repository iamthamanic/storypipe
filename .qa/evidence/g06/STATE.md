# G06 — fix/g06-honest-motion (+ grip-quality merge)

**Branch:** `fix/g06-honest-motion`  
**Branch tip SHA:** `f31bff1f3abaf4a9691d509666c59d25018ae41c` (`f31bff1`) + **working tree** (distal shell + live Three.js refine; not yet committed)  
**Grip-engine:** `5c3c87f532b0a4ce664f42864a7ade6bf4b0e361` (`5c3c87f` — left sub-11 chase) + WT `power_grip_fit` / `g02cd_freeze`  
**Draft PR #24:** https://github.com/iamthamanic/storypipe/pull/24  
**Stale pins (do not use for review):** `e62ae49`, `69a412e`, `c881e26`, `1846883`, `1e685f8`  
**Status: OPEN — NOT READY_FOR_REVIEW** (Ben / human G06; no self-approval; G07 locked)

## Breakthrough for Ben (VTK @ shared Ø **50.08 mm**)

| Side | Regions /15 @ 2 mm | Palm outside gap | `evaluate_power_grip_quality` |
|------|---------------------|------------------|-------------------------------|
| **R** | **11** | **0.0 mm** | PASS |
| **L** | **11** | **1.39 mm** | PASS |

Sweep-only; **does not** imply live `measure-contact.mjs` PASS until freeze completes with distal + live gates.

## Root cause (1e685f8 / f31bff1 freeze attempts)

Proximal polish hit **11/15** Agent C while **index/middle/ring distals** stayed **7–14 mm** from prop shell (VTK and Three.js agree). `distal_5_digits_pass` was **false** (`distal_contact_count=1`, pinky only) but freeze ranked **`both_quality` above `distal_pass`**, then failed live contact: `independent_finger_contacts=1`, `ok=false` on right/bottle.

**Fix (WT, honest — no threshold loosen):**

1. Freeze score prioritizes `distal_pass_both` → `ok_both` → Agent C.
2. `power_grip_fit`: distal shell chase (curl + OIH nudge) before return.
3. `g02cd_freeze`: **live Three.js refine loop** (curl + OIH step) when VTK `distal_5_digits_pass` is false; fail-closed if refine exhausts.

## Freeze runs (2026-12-17)

| Run | Commit | Log | Outcome |
|-----|--------|-----|---------|
| 1 | `1e685f8` | `/tmp/g02cd_freeze_1e685f8_20261217T200324.log` | Ø **50.08** chosen; **EXIT 1** live `measure-contact` right/bottle |
| 2 | `67a5788` | `/tmp/g02cd_freeze_67a5788_20261217T212343.log` | **Killed** (stale sibling after WT fix) |
| 3 | `f31bff1` | `/tmp/g02cd_freeze_f31bff1_20261217T2145*.log` (approx) | **EXIT** @ chosen 50.08 — `distal_5_digits_pass` gate (pre-refine) |
| 4 | `f31bff1` + WT | `PID 72272` @ `21:45+` local → monitor `/tmp/g02cd_freeze_f31bff1_*` latest | **IN FLIGHT** — sweep + live refine |

## Gates

| Gate | Status |
|------|--------|
| G00–G04 | **Stale** @ `e62ae49` — re-run @ tip after freeze **PASS** |
| G05 | **BLOCKED** — no portable ZIP @ `f31bff1` |
| G06 human | **BLOCKED** until freeze PASS + Ben review |
| G07 | **LOCKED** |

## Automated tests

```bash
uv run pytest tests/test_spatial_hand_arm.py tests/test_g06_engine_regressions.py \
  tests/test_g06_grip_quality_agent_c.py tests/test_g06_gates_red.py -m g06_mandatory -q
```

## Verify

```bash
export STORYPIPE_GRIP_DEEP_COVERAGE=1
uv run python -u experimental/procedural-hand-three/src/g02cd_freeze.py 2>&1 | tee /tmp/g02cd_freeze_$(git rev-parse --short HEAD)_$(date +%Y%m%dT%H%M%S).log
```

**ZIP paths:** stale only — `~/Downloads/storypipe/GROKBOT_REVIEW_8439a358.zip` / private `GROKBOT_REVIEW_8439a358.zip`. Target after green freeze: `~/Downloads/storypipe/GROKBOT_REVIEW_<HEAD>.zip` via `scripts/build_grokbot_review_package.py`.