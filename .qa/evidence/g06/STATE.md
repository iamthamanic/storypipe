# G06 — fix/g06-honest-motion (Agent B motion)

**Status: OPEN** — elbow f18→f19 **55.6 px** (cap 55); analytic `arm_torso_overlap` **9 frames**. **NOT ready_for_review.**

## Agent D (RED gates)

- `pytest tests/test_g06_gates_red.py`: **7/7 PASS** (G04 48f, ten-stage mesh, no occluder, behind-body VTK full timeline, empty HOME).

## Agent B (motion / IK)

- **Decoupled pole schedule** (`path_u_pole_in` + `pole_lat_tuck` hold) vs wrist medial tuck on independent timelines.
- **`ArmSpec.pole_prev_blend`** (default 0.85) for tunable pole vs continuity in `arm_ik.py`.
- **5-waypoint** behind-body arc (`wp_deep_behind` + `_eval_waypoint_chain`); no flank→tuck chord through VTK torso.
- **Removed** `behind_body_right_flank_occluder` (job + `app.js`).
- **Coat sculpt** (`app.js`) for f19 ROI without cheat geometry.
- **Tuck wrist clamp** f18/f19 `max_step *= 0.998` (elbow **55.6 px**; f19 pixel gate **PASS**).
- **Return sweep** higher `max_step` f28+ so last frame reaches front wrist (`test_g06_behind_body_full_timeline` reach check **PASS**).

## Gates (engine)

| Check | Status |
|---|---|
| `test_g06_gates_red.py` | **PASS** |
| `test_red_behind_body_full_timeline_real_torso_mesh_no_penetration` | **PASS** |
| `test_live_threejs_behind_body_occlusion_pixels` @ f19 | **PASS** |
| `test_g06_behind_body_full_timeline_no_torso_or_table_penetration` (reach) | **PASS** |
| `test_g06_behind_body_elbow_continuity` | **OPEN** (55.6 px f18→f19) |
| `arm_torso_overlap` analytic cap | **OPEN** (9 frames; pole decoupled; need lateral elbow + continuity) |
| G02 15-region grip quota | separate; Agent C |

## Artifacts

- Torso fixture: `.qa/fixtures/g06/torso_vertices.json`
- Conflict: `SP_RUN/G06_BEHIND_BODY_CONFLICT.md`
- Mesh QC: `src/storypipe/procedural/spatial_mesh_qc.py`