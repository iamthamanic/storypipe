# G06 Agent B — honest motion (fix/g06-honest-motion)

Base: `8439a358` + cherry-pick Agent D `59fc670` (`tests/test_g06_gates_red.py`).

## Done

1. **Deleted test-only occluder** — removed `behind_body_right_flank_occluder` from `spatial_scene.py` and `app.js`; `find_forbidden_test_geometry` PASS (negative test kept in RED suite).
2. **G04 table (48f)** — `release_hand_world_ty` / `release_wrist_table_lift_m`; all 48 frames both hands within 0.1 mm table tol.
3. **Empty HOME** — `preflight_mesh_qc_environment` + subprocess `pytest -m g06_mandatory` remain **BLOCKED** / non-zero.
4. **f19 pixel occlusion** — tucked `wp_behind` under coat silhouette + sculpted coat flank in `app.js`; `test_live_threejs_behind_body_occlusion_pixels` **PASS** (≤10% hand-skin ROI vs f02).
5. **Conflict doc** — `SP_RUN/G06_BEHIND_BODY_CONFLICT.md` (VTK tuck lerp vs f19 pixels; no fake PASS).

## Open (NOT ready_for_review)

- `test_red_behind_body_full_timeline_real_torso_mesh_no_penetration` — tuck **transition** frames f017–f018, f026–f027 (linear lerp through torso volume). f19 peak frame OK for pixels + VTK.
- `test_g06_behind_body_elbow_continuity` — **57 px** at f13→f14 (cap 55); flank/tuck boundary.
- G02 grip quota — coordinate Agent C branch; not relaxed here.

## Verify

```bash
cd ~/Desktop/arsvivai/2-DEV-PROJEKTE/storypipe
git checkout fix/g06-honest-motion
uv run pytest tests/test_g06_gates_red.py -q
uv run pytest tests/test_spatial_hand_arm.py::test_live_threejs_behind_body_occlusion_pixels -q
uv run pytest tests/test_g06_visual_regression.py -q
```

## Files (B owns)

- `src/storypipe/procedural/spatial_geometry.py`
- `src/storypipe/procedural/spatial_scene.py`
- `src/storypipe/procedural/handhold_grip.py` (release TY compose)
- `experimental/procedural-hand-three/src/app.js` (coat sculpt only)
- `SP_RUN/G06_BEHIND_BODY_CONFLICT.md`

**Status: NOT ready_for_review** — G06/G07 open (pixel peak OK; full-timeline mesh + elbow + grip).