# Final integration evidence — StoryPipe 0.8.1 (Rig2)

Draft PR: https://github.com/iamthamanic/storypipe/pull/1  
Branch: `feat/animation-quality-foundation`  
Series art: private `katulu-series` `rig2` @ `012c1af` (not in public git)  
Contract for GrokBot: `docs/RIG2_NATIVE_CONTRACT.md`  
SPX matrix: `docs/reports/SPX_STATUS_0.8.1.md`

## Constraints respected

No merge to main, no PyPI, no EP001 r5, no OpenToonz, no second runtime, no general physics / mesh engine.

## Pytest

**197 passed** (`DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`), including expanded `tests/test_v081.py` (IK↔R, figure residual, importer, seat world, grip fail-closed, screen-attach prop_matrix).

## S1 / S2 / S3 — true 24 fps timebase

Private project: `~/storypipe-private/evidence-0.8.1-rig2/`  
`format.animation_fps = 24`, `delivery_fps = 24` (Ones/Twos/Holds via `animation.exposure`).  
Runner: `docs/run_s123_24fps.py` / `run_s23_24fps.py` / `run_s3_only.py` (model-free align; workers=1; DYLD set in-script).

| Seq | Run | Frames @24 | Coverage | Contact / grip | MP4 |
|---|---|---|---|---|---|
| S1 hook | `R20261212T085712Z-971e0d` | 96 | PASS | n/a | `deliverables/S1_HOOK_24fps.mp4` |
| S2 grab | `R20261212T085816Z-2dbad9` | 120 | PASS | grip lock **0.0 px PASS**; grab/place edge residuals | `deliverables/S2_GRAB_24fps.mp4` |
| S3 walk/sit | `R20261212T090254Z-0c66b5` | 156 | A_walk/A_view PASS; A_sit not_visible | seat contact **PASS** (~0.55 px) | `deliverables/S3_WALK_SIT_24fps.mp4` |

Reports: `deliverables/S*_24fps_reports/` (coverage, frame_meta, animqa). Preview width 540; design space 1080×1920.

### A_view / A_sit

- A_view: engine counterfactual **PASS** after dropping restating `view:front`.
- A_sit: seat diagnostic contact **PASS**; pose pixel visibility **ND** (missing thigh/shin/foot drawings — joints move landmarks only).

## Hybrid Three.js PoC

Private: `~/storypipe-private/evidence-0.8.1-hybrid/` + `bridge/poc_bridge.py`.  
Results: `docs/hybrid_render3d_results.json` — phone/chair/counter **ok**.

## Tier-2 regressions (model-free)

| Case | Result | Run |
|---|---|---|
| EP001 r4 rerender `--stage render` | ok, verify pass | `~/storypipe-private/evidence/series/runs/001/R20261212T081337Z-fabd05` |
| Benchmark F rerender | ok, verify pass | `…/runs/BENCH_F/R20261212T081354Z-6571df` |

### Re-verified on tip after review-corrections closeout

Parents unchanged (`001/R20261212T021019Z-fb855e`, `BENCH_F/R20261212T005315Z-1bf149`); model-free `rerender --stage render` on engine tip that includes the grip unknown-shape restore:

| Case | Result | Run |
|---|---|---|
| EP001 r4 | ok, verify pass | `…/runs/001/R20261212T090707Z-ba8987` |
| Benchmark F | ok, verify pass | `…/runs/BENCH_F/R20261212T090723Z-54bb75` |

Notes: frames_per_shot_vs_parent all identical; BenchF review PNGs EQ vs prior tip; EP001 B09/B10 (and SVG-text blocks) DIFF vs package 0.5.0 PNGs as previously documented, EQ vs prior 0.8 tip. CI on `94e780c` failed `test_grip_checks_find_the_wrong_hand_shape…` (unknown shape skipped); restored 0.7 fail-closed for missing shape while keeping `_shape_matches_grip` aliases.

## Gates

- pytest 197: **pass**
- composition-gate: **pass** (1 test)
- EP001 / Bench F: re-verified on tip (above)
- ECC: `.qa/runs/ecc-check-2026-12-12.md` (re-check on push tip)

## Explicit non-claims

Incomplete Rig2 candidate: missing anatomical thigh/shin/foot/hand/jaw SVGs documented; `final_ready=false`. Diagnostic face SVGs staged for evidence only. No human visual approval claimed.
