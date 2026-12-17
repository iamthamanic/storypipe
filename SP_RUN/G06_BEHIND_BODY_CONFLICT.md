# G06 behind-body — honest occlusion vs VTK torso mesh

**Status:** VTK + pixel + return-reach **PASS**; elbow tuck **~0.6 px** over cap (55.6 vs 55); analytic overlap **9 frames**. **NOT `ready_for_review`.**

## Motion fix (Agent B)

- Replaced flank→tuck **linear lerp** with a **5-waypoint chain** (`front → flank → lat_behind → deep_behind → tuck`) via `_eval_waypoint_chain` in `spatial_scene.py`.
- Tuck timing: `path_u_in` breakpoints `[0, 0.32, 0.50, 0.56, 1.0]` plus ramped wrist `max_step` on f17–f22 so f19 reaches medial `wp_behind` without chord through `.qa/fixtures/g06/torso_vertices.json`.
- **No** `behind_body_right_flank_occluder`; coat silhouette only (`app.js` right-flank curve + extrude depth).

## Gates

| Gate | Result |
|------|--------|
| `test_g06_gates_red.py` (all mandatory) | **PASS** |
| `test_red_behind_body_full_timeline_real_torso_mesh_no_penetration` | **PASS** (0 torso verts all frames) |
| `test_live_threejs_behind_body_occlusion_pixels` @ f19 | **PASS** (≤10% hand-skin ROI vs f02) |
| `test_g06_behind_body_elbow_continuity` | **OPEN** — **55.6 px** f18→f19 (cap 55); tuck `max_step*=0.998` |
| `arm_torso_overlap` (analytic) | **OPEN** — 9 frames; need lateral elbow through medial tuck without breaking f19 ROI |

## Remaining

- Shave **<1 px** elbow jump at tuck accel (f18→f19) without losing f19 pixels or VTK clearance.
- Human visual sign-off on contact sheet + MP4; Agent C grip; full G00–G05 + nine videos.

Do **not** reintroduce test-only occluders or loosen the 10% ROI gate.