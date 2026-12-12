# Final integration evidence — StoryPipe 0.8.1 (Rig2)

Draft PR: https://github.com/iamthamanic/storypipe/pull/1  
Branch: `feat/animation-quality-foundation`  
Series art: private `katulu-series` `rig2` @ `012c1af` (not in public git)  
Contract for GrokBot: `docs/RIG2_NATIVE_CONTRACT.md`

## Constraints respected

No merge to main, no PyPI, no EP001 r5, no OpenToonz, no second runtime, no general physics / mesh engine.

## Pytest

189 passed (`DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`), including 7 new `tests/test_v081.py`.

## S1 / S2 / S3 (productive pipeline, 24 fps delivery)

Private project: `~/storypipe-private/evidence-0.8.1-rig2/`  
Runner: `docs/run_s123.py` (model-free align + review whisper stub; workers=1).

| Seq | Anim frames @12 | Delivery @24 | Verify | Action coverage | Video |
|---|---|---|---|---|---|
| S1 hook | 48 | **96** | pass | **pass** (hook+zoom visible) | `deliverables/S1_HOOK.mp4` |
| S2 grab/hold/place | 60 | **120** | pass | **pass**; hold 19–47 with **14 unique** PNGs under grip | `deliverables/S2_GRAB.mp4` |
| S3 walk/turn/sit | 78 | **156** | pass | **fail** (walk visible; view+sit not_visible → ND-11/12/21) | `deliverables/S3_WALK_SIT.mp4` |

Latest ok runs (examples):  
- S1 `…/runs/S1_HOOK/R20261212T081139Z-d1508e`  
- S2 `…/runs/S2_GRAB/R20261212T081933Z-f247e1`  
- S3 `…/runs/S3_WALK_SIT/R20261212T081141Z-794e3e`  

Preview width 540 (productive path). Not claimed VERIFIED_PRODUCTION for fixture-only unit tests.

## Hybrid Three.js PoC

Private: `~/storypipe-private/evidence-0.8.1-hybrid/` + `bridge/poc_bridge.py`.  
Existing Meshy GLBs only (phone, chair/counter). Job size 540×960, shared orthographic camera in job; RGBA letterbox; contacts projected.  
Results: `docs/hybrid_render3d_results.json` — phone/chair/counter **ok**. PoC still auto-fits px/m per asset (FR-025 follow-up for asset agent).

## Tier-2 regressions (model-free)

| Case | Result | Run |
|---|---|---|
| EP001 r4 rerender `--stage render` | ok, verify pass, engine 0.8.0 | `~/storypipe-private/evidence/series/runs/001/R20261212T081337Z-fabd05` |
| Benchmark F rerender | ok, verify pass, engine 0.8.0 | `…/runs/BENCH_F/R20261212T081354Z-6571df` |

Parents: prior ok package/series runs; speech models not required.

## PERF (new rig)

Forced preview re-render S2 (`katulu_rig2`): **wall 2.306 s** (`docs/perf_s2_rig2.json`). Prior PERF_0.8.md remains EP001/old assets; this number is the Rig2 candidate path.

## Gates

- pytest 189: **run**  
- EP001 / Bench F: **run**  
- Hybrid render3d validate: **run** (private)  
- GitHub CI / ECC / composition: re-run on push of this tip  

## Explicit non-claims

- No VERIFIED_PRODUCTION for S3 view/sit until ND art lands.  
- No PASS for unrun security/ECC until CI on new tip.  
- Grip ≤1 px lock: **not** claimed while anchors are `[0,0]` (ND-13).
