# G06 — fix/g06-honest-motion (+ grip-quality merge)

**Branch:** `fix/g06-honest-motion` (integration in progress)  
**Status: OPEN — NOT READY_FOR_REVIEW**

## Bugfixes (ChatGPT-confirmed)

- **`g02cd_freeze.py`:** `sha256_file` from `g02b_retarget_cup` (was undefined `_sha256_file`).
- **`power_grip_fit.py`:** `_better()` defined before first use (grip-quality @ `086316c1` `UnboundLocalError`).

## Spatial reproduction (Three.js @ 640×480, pinned `g02cd_work` assets)

| Check | ChatGPT / disputed | Local after hybrid tuck path |
|--------|-------------------|------------------------------|
| f19 `hand_skin_pixels_in_roi` vs 10% of f2 | **3017** vs cap **568** | **~337** vs cap **570** (`test_live_threejs_behind_body_occlusion_pixels` **PASS**) |
| Ten-stage R wrist f41→f42 | **105.69 mm** (disputed) | **14.96 mm** (same job builder @ `1bdfe6d`) |

Behind-body motion: VTK-validated deep tuck inbound (waypoint chain + back wrist quat) + 48f return homing; **no** wrist lateral nudge, **no** test occluders.

## Residual blockers

- **Grip:** frozen `g02cd_work` still **6/15** regions; palm **~17–20 mm**; **`g02cd_freeze.py` in flight** (PID watch; prior `/tmp/g02cd_freeze_1bdfe6d_*` and nohup @ 11:19 aborted empty).
- **G00–G05 / 9 videos / review ZIP:** blocked on freeze + evidenced commit **`967a144`** (AABB+nudge; not review-candidate until grip ≥11/15).

## Fixed @ `967a144` (after `eeff478`)

- **`test_g06_behind_body_elbow_continuity_and_analytic_overlap_cap`:** **PASS** — tuck peak `wp_tuck_peak` @ **-0.17** + authored **`wrist_lateral_nudge_m`** (e.g. **-18 mm** on f19) clears sternum AABB; f19 pixels still **PASS**.

## Verify

```bash
cd ~/Desktop/arsvivai/2-DEV-PROJEKTE/storypipe
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib
uv run pytest tests/test_g06_engine_regressions.py -q
uv run pytest tests/test_g06_gates_red.py tests/test_g06_visual_regression.py -q
uv run pytest tests/test_spatial_hand_arm.py::test_ten_stage_and_occlusion_geometry_invariants \
  tests/test_spatial_hand_arm.py::test_live_threejs_behind_body_occlusion_pixels -q
```