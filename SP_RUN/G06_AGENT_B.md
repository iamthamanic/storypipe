# G06 Agent B — honest motion (fix/g06-honest-motion)

Base: `8439a358` + Agent D RED suite `59fc670`.

## Done

1. **Test-only occluder removed** — `find_forbidden_test_geometry` PASS (RED negative test).
2. **G04 table (48f)** — release lift; both hands 0.1 mm table tol.
3. **Behind-body VTK full timeline** — `_eval_waypoint_chain` with `wp_lat_behind`, `wp_deep_behind`, medial `wp_behind`; transition frames clear (no f017–f018 / f026–f027 penetration).
4. **f19 pixel occlusion** — tuck timing + sculpted coat (`app.js`); `test_live_threejs_behind_body_occlusion_pixels` **PASS**.
5. **Elbow (partial)** — f13→f14 under 55 px; f18→f19 **55.7 px** (was 57 px at f13→f14 on base).

## Open (NOT ready_for_review)

- `test_g06_behind_body_elbow_continuity` — **55.6 px** f18→f19 (need &lt;55); decoupled pole schedule landed.
- Agent C grip quota; G00–G05; nine videos; human review.

## Verify

```bash
cd ~/Desktop/arsvivai/2-DEV-PROJEKTE/storypipe
git checkout fix/g06-honest-motion
uv run pytest tests/test_g06_gates_red.py -q
uv run pytest tests/test_spatial_hand_arm.py::test_live_threejs_behind_body_occlusion_pixels -q
uv run pytest tests/test_g06_visual_regression.py::test_g06_behind_body_elbow_continuity_and_analytic_overlap_cap -q
```

## Files (B)

- `src/storypipe/procedural/spatial_scene.py` — waypoint path, tuck timing
- `experimental/procedural-hand-three/src/app.js` — coat sculpt
- `SP_RUN/G06_BEHIND_BODY_CONFLICT.md`

**Status: NOT ready_for_review**