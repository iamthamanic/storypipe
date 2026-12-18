# G06 — fix/g06-honest-motion (+ grip-quality merge)

**Branch:** `fix/g06-honest-motion`  
**Tip:** `dc67d7c` — stale measure-contact guard; keep VTK sweep fit; freeze **EXIT 0** @ Ø50.08  
**Draft PR #24:** https://github.com/iamthamanic/storypipe/pull/24  
**Status: OPEN — candidate freeze green; G06 human still required** (no self-approval; G07 locked)

## VTK @ shared Ø **50.08 mm** (`--shared-diameter-mm 50.08`) — `de9c6f2` freeze run

| Side | Regions /15 @ 2 mm | Palm gap | Agent C | `distal_5_digits_pass` | len Δ% | rad Δ% |
|------|---------------------|----------|---------|-------------------------|--------|--------|
| **R** | **13** | **0.0 mm** | PASS | **true** | −2.95 | −2.28 |
| **L** | **13** | **1.39 mm** | PASS | **true** | −2.38 | −2.61 |

Pre-live `finalize_power_grip_vtk_hold` closes distal shells before live refine (was **false** on `06efaa5`).

## Freeze @ `dc67d7c` (2026-12-18)

| Run | Log | Exit |
|-----|-----|------|
| PID 54857 restart @ `6cc0fcf` | `/tmp/g02cd_freeze_6cc0fcf_20261218T194412_d50.08_restart.log` | **1** — prop re-eval → `hand-length relax` exhausted (−4.37%) |
| **`dc67d7c` refreeze** | `/tmp/g02cd_freeze_dc67d7c_manual.log` | **0** — `summary.json` **KANDIDAT_FREEZE**; live bottle+reagent **ok** both hands |

**Bundle:** `~/storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work/summary.json` (2026-12-18 20:25).

## CI (PR #24)

- Public runners: `pytest -m "not g06_mandatory"` (no private `g02cd_work`).
- Removed stale `.qa/evidence/hand-integration/g05/result.json`.

## Gates

| Gate | Status |
|------|--------|
| G00–G04 | **PASS** @ `dc67d7c` (`hand-gates --private`) |
| G05 | **pending** — `build_grokbot_review_package.py` in progress |
| G06 human | **OPEN** (automated G06 suite green @ freeze) |
| G07 | **LOCKED** |

## Verify

```bash
export STORYPIPE_GRIP_DEEP_COVERAGE=1
uv run python -u experimental/procedural-hand-three/src/g02cd_freeze.py \
  --shared-diameter-mm 50.08 2>&1 | tee /tmp/g02cd_freeze_$(git rev-parse --short HEAD)_$(date +%Y%m%dT%H%M%S)_d50.08.log
```

**ZIP:** none until green freeze → `~/Downloads/storypipe/GROKBOT_REVIEW_<HEAD>.zip`