# G06 — fix/g06-honest-motion (+ grip-quality merge)

**Branch:** `fix/g06-honest-motion`  
**Branch tip SHA:** `fe6e24a8ce68b18ce09cb08eb4ad138f0cb7703d` (`fe6e24a`)  
**Grip-engine SHA:** `5c3c87f532b0a4ce664f42864a7ade6bf4b0e361` (`5c3c87f` — left sub-11 chase)  
**Draft PR #24:** https://github.com/iamthamanic/storypipe/pull/24  
**Stale pins (do not use for review):** `e62ae49`, `69a412e`, `c881e26`, `1846883`  
**Status: OPEN — NOT READY_FOR_REVIEW** (Ben / human G06; no self-approval; G07 locked)

## In-flight freeze @ `c881e26` (2026-12-17)

| Item | Value |
|------|--------|
| **PID** | sibling agent ~24192 @ 18:36+01:00 |
| **Log** | `/tmp/g02cd_freeze_c881e26_20261217T183643.log` |
| **Stage** | diameter sweep (candidates 48.6–50.1 mm); left-chase fitter delta vs `69a412e` |

## Freeze outcome @ `69a412e` (2026-12-17)

| Item | Value |
|------|--------|
| **Result** | **FAILED** — `RuntimeError` right palm gap @ write (`49.1` mm shared Ø) |
| **Exit** | `1` @ `2026-12-17T16:40:20+01:00` |
| **Primary log** | `/tmp/g02cd_freeze_69a412e_20261217T160440.log` |
| **Sweep** | R **12/15** palm **3.73–3.82 mm**; L **6–7/15** palm **4.27–4.29 mm** (d=48.6–49.6); `50.1` excluded (L tol upper **50.08** mm) |
| **Dec 15 bundle** | `g02cd_work/summary.json` unchanged until freeze PASS |

Prior @ `1846883`: **FAILED** 7/15 regions, palm ~4.3 mm (R @ 48.5 mm mesh).

## Grip metrics (engine `fit_power_grip_cylinder` on watertight bottle mesh)

| Config | R regions / palm gap | L regions / palm gap | `evaluate_power_grip_quality` |
|--------|------------------------|------------------------|--------------------------------|
| d=48.5 mm (pre-`69a412e`) | 7 / 4.33 mm | 7 / 4.96 mm | FAIL both |
| d=49.1 mm @ `69a412e` | **12** / 3.85 mm | 7 / 4.27 mm | FAIL (R palm; L quota) |
| d=50.0 mm @ `69a412e` | **11** / **2.64** mm | 7 / 3.89 mm | FAIL (R palm; L quota) |

**Residual blocker:** shared L/R prop Ø + fitter reaches **≥11/15 on right** at d≈49–50 mm, but **left stalls at 7/15** (thumb-metacarpal ~16 mm, ring/pinky distal ~10 mm). Palm gap ~2.6–3.9 mm on best runs (need ≤2.0 mm both hands). No threshold loosening.

**Fit improvements in `69a412e`:** `_phys_ok` vs contact shell; thumb-metacarpal opposition; palm-only OIH minimize; diameter candidates in ∩[inscribed±2 mm]; coupled OIH `_better` apply fix; freeze `_freeze_log` + quality in sweep score.

## Gates @ `e62ae49`

| Gate | Status |
|------|--------|
| G00–G04 | **PASS** (`--allow-dirty` @ `e62ae49`) |
| G05 | **BLOCKED** — review ZIP pin stale; no portable package @ `e62ae49` |
| G06 human | **BLOCKED** — freeze + left-hand contact quota + nine-video pack |
| G07 | **LOCKED** |

## Automated tests

```bash
uv run pytest tests/test_spatial_hand_arm.py tests/test_g06_engine_regressions.py \
  tests/test_g06_grip_quality_agent_c.py tests/test_g06_gates_red.py -m g06_mandatory -q
# Fast grip regressions green @ 69a412e; full engine VTK fit test still RED region/palm on mesh
```

## Verify

```bash
export STORYPIPE_GRIP_DEEP_COVERAGE=1
uv run python -u experimental/procedural-hand-three/src/g02cd_freeze.py 2>&1 | tee /tmp/g02cd_freeze_$(git rev-parse --short HEAD)_$(date +%Y%m%dT%H%M%S).log
```

**ZIP paths:** none @ `e62ae49` — stale `~/Downloads/storypipe/GROKBOT_REVIEW_8439a358.zip` only.

Evidence sweep log: `/tmp/g06_fit_final.txt` (d=49.5 / 50.0, both hands).