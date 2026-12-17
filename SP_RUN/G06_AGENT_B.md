# G06 Agent B — honest motion (fix/g06-honest-motion)

Base: `8439a358` + cherry-pick Agent D `59fc670` (`tests/test_g06_gates_red.py`).

## Done

1. **Deleted test-only occluder** — removed `behind_body_right_flank_occluder` from `spatial_scene.py` and `app.js`; `find_forbidden_test_geometry` PASS.
2. **G04 table (48f)** — `release_hand_world_ty` applies table lift as fingers open (not gated on wrist withdraw lerp). `release_wrist_table_lift_m` interpolates grasp→open fingertip drop. Right f044 peak was **-6.86 mm**; now within **0.1 mm** tol on all 48 frames both hands.
3. **Empty HOME** — unchanged Agent D contract: `preflight_mesh_qc_environment` + `check_g06_mesh_environment` **BLOCKED**; subprocess `pytest -m g06_mandatory` exits non-zero.
4. **Behind-body mesh** — lateral sweep + sculpted coat extrude (no helper box); VTK **0 torso verts** full timeline.
5. **Elbow continuity** — pole hint smoothing + ramped wrist step; `test_g06_behind_body_elbow_continuity` PASS (&lt;55 px).

## Open (not blocking RED gates)

- `test_live_threejs_behind_body_occlusion_pixels` — f19 hand skin ROI still **~55%** of front (target ≤10%) without fake geometry. Needs visual review or further coat/path work.

## Verify

```bash
cd ~/Desktop/arsvivai/2-DEV-PROJEKTE/storypipe
git checkout fix/g06-honest-motion
uv run pytest tests/test_g06_gates_red.py -q
uv run pytest tests/test_g06_visual_regression.py -q
```

## Files (B owns)

- `src/storypipe/procedural/spatial_geometry.py`
- `src/storypipe/procedural/spatial_scene.py`
- `src/storypipe/procedural/handhold_grip.py` (release TY compose)
- `experimental/procedural-hand-three/src/app.js` (coat sculpt only)

**Status: NOT ready_for_review** — mandatory RED gates GREEN; f19 pixel occlusion + human G06 still open.