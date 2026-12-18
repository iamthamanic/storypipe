# G06 — fix/g06-honest-motion (+ grip-quality merge)

**Branch:** `fix/g06-honest-motion`  
**Tip:** `06efaa5` — fail-closed distal/live; OIH-only + joint OIH/micro-relax when live OK  
**Reverted freigabe path:** `473c0a5` WARN-only `distal_5_digits_pass` — **not** acceptable  
**Draft PR #24:** https://github.com/iamthamanic/storypipe/pull/24  
**Status: OPEN — NOT READY_FOR_REVIEW** (Ben / human G06; no self-approval; G07 locked)

## VTK @ shared Ø **50.08 mm** (`--shared-diameter-mm 50.08`)

| Side | Regions /15 @ 2 mm | Palm gap | Agent C | `distal_5_digits_pass` |
|------|---------------------|----------|---------|-------------------------|
| **R** | **12** | **0.0 mm** | PASS | **false** |
| **L** | **13** | **1.39 mm** | PASS | **false** |

## Live `measure-contact` (right/bottle, freeze refine round 0 @ `06efaa5`)

| Field | Value |
|-------|--------|
| `ok` | **true** |
| `independent_finger_contacts` | **2** |
| VTK co-gate @ same curls | `distal_5_digits_pass=false`, `hand_length_delta_pct=-4.31`, `hand_radius_delta_pct=-3.91`, regions **12/15** |

No OIH/micro-relax path found that keeps **live OK** and achieves **`_vtk_hold_ok`** (distal_5 + ±3% length + Agent C) within 56 refine rounds.

## Latest freeze runs

| Run | Commit | Log | Exit |
|-----|--------|-----|------|
| 8 | `06efaa5` | `/tmp/g02cd_freeze_06efaa5_20261218T103039_d50.08.log` | **1** — right live refine exhausted |
| 7 | `57e7fbd` | `/tmp/g02cd_freeze_57e7fbd_20261218T100815_d50.08.log` | **1** |
| 6 | `a34070f` | `/tmp/g02cd_freeze_a34070f_20261218T094636_d50.08.log` | **1** |

**`g02cd_work/summary.json`:** still stale Dec 15 (`shared_diameter_mm=49.0`) until a freeze completes with **EXIT 0**.

## Gates

| Gate | Status |
|------|--------|
| G00–G04 | **Stale** — re-run @ tip after freeze **PASS** |
| G05 | **BLOCKED** — no portable ZIP |
| G06 human | **BLOCKED** |
| G07 | **LOCKED** |

## Verify

```bash
export STORYPIPE_GRIP_DEEP_COVERAGE=1
uv run python -u experimental/procedural-hand-three/src/g02cd_freeze.py \
  --shared-diameter-mm 50.08 2>&1 | tee /tmp/g02cd_freeze_$(git rev-parse --short HEAD)_$(date +%Y%m%dT%H%M%S)_d50.08.log
```

**ZIP:** none — target after green freeze: `~/Downloads/storypipe/GROKBOT_REVIEW_<HEAD>.zip`