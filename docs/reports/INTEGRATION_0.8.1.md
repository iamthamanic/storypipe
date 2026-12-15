# Final integration evidence — StoryPipe 0.8.1 (Rig2)

Draft PR: https://github.com/iamthamanic/storypipe/pull/1  
Branch: `feat/animation-quality-foundation`  
Series art: private `katulu-series` `rig2` @ `154012d` (v2.17.0-candidate; not in public git)  
Contract for GrokBot: `docs/RIG2_NATIVE_CONTRACT.md`  
SPX matrix: `docs/reports/SPX_STATUS_0.8.1.md` (GrokBot SPX-18/19/20 remapped → matrix SPX-19/20/21)

## Constraints respected

No merge to main, no PyPI, no EP001 r5, no OpenToonz, no second runtime, no general physics / mesh engine. No character drawing edits.

## Pytest

**205 passed** (`DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`), including expanded `tests/test_v081.py` (IK↔R, figure residual, importer, seat world, grip fail-closed, SPX-19/20/21, IK channel preserve + fold limits).

## SPX-19/20/21 (this tip, after `7257021`)

| Matrix ID | GrokBot label | Before | After |
|---|---|---|---|
| SPX-19 | GB SPX-18 joint anchors | Series used world-coord `grip_*` workarounds; rest-space risk | Authored `at` rides joint matrix; series gate **right_hand Δ ≈ 171 px** when forearm rotates 45° |
| SPX-20 | GB SPX-19 hold tween occlusion | Tweened holds drawn in free pass → prop over fingers | Held+tween on holder pass + `lift_hand_over`; joint-path `over` tagging |
| SPX-21 | GB SPX-20 outfit variants | Sit variants always from shared `rig.parts` | `outfits.*.views.*.variants` (+ hide via `""`); **asset tables still empty in v2.17** |
| IK edges | independent review | Fold ignored limits; IK wiped sx/sy/dx/dy | Limits on fold-at-root; non-rot channels preserved |

Series gate JSON: `~/storypipe-private/evidence-0.8.1-rig2/docs/aqf_v217_gates.json` (`scripts/aqf_series_gates_v217.py`).

## S1 / S2 / S3 — true 24 fps timebase

Private project: `~/storypipe-private/evidence-0.8.1-rig2/`  
`format.animation_fps = 24`, `delivery_fps = 24` (Ones/Twos/Holds via `animation.exposure`).  
Runner: `docs/run_s123_24fps.py` / `run_s23_24fps.py` / `run_s3_only.py` (model-free align; workers=1; DYLD set in-script).

| Seq | Run | Frames @24 | Coverage | Contact / grip | MP4 |
|---|---|---|---|---|---|
| S1 hook | `R20261212T085712Z-971e0d` | 96 | PASS | n/a | `deliverables/S1_HOOK_24fps.mp4` |
| S2 grab | `R20261212T085816Z-2dbad9` | 120 | PASS | grip lock **0.0 px PASS**; grab/place edge residuals | `deliverables/S2_GRAB_24fps.mp4` |
| S3 walk/sit | `R20261212T090254Z-0c66b5` | 156 | A_walk/A_view PASS; A_sit not_visible | seat contact **PASS** | `deliverables/S3_WALK_SIT_24fps.mp4` |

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
| EP001 r4 rerender `--stage render` | ok, verify pass | `~/storypipe-private/evidence/series/runs/001/R20261212T100952Z-9cf855` |
| Benchmark F rerender | ok, verify pass | `…/runs/BENCH_F/R20261212T101011Z-6a3ac7` |

Parents unchanged (`001/R20261212T021019Z-fb855e`, `BENCH_F/R20261212T005315Z-1bf149`).

## Outfit / hand library status (v2.17)

- Outfits registered: **labcoat**, **suit**, **turtleneck** (swap layers present).
- `outfits.*.views.*.variants` for seated/bend: **not authored yet** → SPX-21 production proof blocked on GrokBot data.
- Hand glyphs on rig: 28; `parts.hand_r` variants: relaxed/open/point/grip_M_*/fist.
- Independent hand library v1: present at `library/hands/independent_v1` (catalog).

## Gates

- pytest 205: **pass**
- composition-gate: prior CLEAR; SPX-20 extends held-tween layering (tests updated)
- EP001 / Bench F: re-verified on this tip (above)
- Series v2.17 validate: RIG2_S2/S3 + MT suit/turtleneck **ok**; SPX-19 landmark **pass**
- ECC: `.qa/runs/ecc-check-2026-12-12.md` (re-check on push tip)

## Explicit non-claims

Incomplete Rig2 candidate: missing anatomical thigh/shin/foot/hand/jaw SVGs documented; `final_ready=false`. Outfit sit variants not yet in series data. No human visual approval claimed. Grab/place approach residuals remain timing/tolerance (hold lock still 0.0 when anchors follow joints).
