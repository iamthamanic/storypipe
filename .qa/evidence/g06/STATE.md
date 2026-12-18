# G06 — fix/g06-honest-motion (+ grip-quality merge)

**Branch:** `fix/g06-honest-motion`  
**Tip:** `61abf68` — pre-live `finalize_power_grip_vtk_hold`; live-aware length relax  
**Draft PR #24:** https://github.com/iamthamanic/storypipe/pull/24  
**Status: OPEN — NOT READY_FOR_REVIEW** (Ben / human G06; no self-approval; G07 locked)

## VTK @ shared Ø **50.08 mm** (`--shared-diameter-mm 50.08`) — `de9c6f2` freeze run

| Side | Regions /15 @ 2 mm | Palm gap | Agent C | `distal_5_digits_pass` | len Δ% | rad Δ% |
|------|---------------------|----------|---------|-------------------------|--------|--------|
| **R** | **13** | **0.0 mm** | PASS | **true** | −2.95 | −2.28 |
| **L** | **13** | **1.39 mm** | PASS | **true** | −2.38 | −2.61 |

Pre-live `finalize_power_grip_vtk_hold` closes distal shells before live refine (was **false** on `06efaa5`).

## Freeze residual

| Run | Log | Exit |
|-----|-----|------|
| `de9c6f2` | `/tmp/g02cd_freeze_bbd9c1a_20261218T170018_d50.08.log` | **1** — right blind `hand-length relax` broke live (`ok=false`, contacts=0) |
| `6cc0fcf` | `/tmp/g02cd_freeze_6cc0fcf_20261218T192930_d50.08.log` | **143** — SIGTERM during left VTK fit (right fit OK: `distal_5=True`) |
| restart | `/tmp/g02cd_freeze_6cc0fcf_*_restart.log` | **in flight** @ `6cc0fcf` |

**`g02cd_work/summary.json`:** stale until freeze **EXIT 0**.

## CI (PR #24)

- Public runners: `pytest -m "not g06_mandatory"` (no private `g02cd_work`).
- Removed stale `.qa/evidence/hand-integration/g05/result.json`.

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

**ZIP:** none until green freeze → `~/Downloads/storypipe/GROKBOT_REVIEW_<HEAD>.zip`