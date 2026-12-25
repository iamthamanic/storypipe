# G00 evidence — Fail-closed gates + RED baseline

**Issue:** #4  
**Engine SHA (baseline tip):** `1c27e7580811ce9a508e3720add2e3cce19ec5f6`  
**Date:** 2026-12-14

## Commands

```bash
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib uv run pytest tests/test_hand_integration_gates_g00.py -q
# 14 passed

DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib uv run storypipe hand-gates --gate g00 --json
# exit 0, status PASS; archives baseline_red.json

DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib uv run storypipe hand-gates --mode ready --allow-dirty --json
# exit 1, NOT_READY (g01=FAIL + later NOT_IMPLEMENTED) — fail-closed OK
```

## RED on baseline (expected until G01+)

| Defect ID | Finding |
|-----------|---------|
| RED-POSE-POSITION-DROP | 14/14 right free bones lose `position` in `blend_bones` (quat-only keys) |
| RED-PROP-MESH-MISMATCH | export prop height 0.07 m vs calibrated GLB AABB 0.096 m; app.js uses `buildBottleFromSpec`, does not load prop GLB mesh |

Raw: `baseline_red.json`, private copy under `~/storypipe-private/evidence-hand-integration/g00/`.

## AC checklist (#4)

- [x] Pinned RED baseline assets + pre-fix tolerances in `.qa/acceptance/hand-integration-baseline.json`
- [x] Executable `storypipe hand-gates` + pytest entry per stage
- [x] Aggregator READY fail-closed; missing later checks BLOCKED/NOT_IMPLEMENTED
- [x] Negative tests: missing pin, wrong hash, SKIP, bare PASS, wrong commit, stale artefact
- [x] RED logs for pose-position + prop mismatch archived
- [x] Zero type escape hatches in new Python
