# G06 — fix/g06-honest-motion (Agent B motion)

**Status: OPEN** — full-timeline VTK + f19 pixel **PASS**; elbow f18→f19 **55.7 px** (cap 55). **NOT ready_for_review.**

## Agent D (RED gates)

- `pytest tests/test_g06_gates_red.py`: **7/7 PASS** (G04 48f, ten-stage mesh, no occluder, behind-body VTK full timeline, empty HOME).

## Agent B (motion / IK)

- **5-waypoint** behind-body arc (`wp_deep_behind` + `_eval_waypoint_chain`); no flank→tuck chord through VTK torso.
- **Removed** `behind_body_right_flank_occluder` (job + `app.js`).
- **Coat sculpt** (`app.js`) for f19 ROI without cheat geometry.

## Gates (engine)

| Check | Status |
|---|---|
| `test_g06_gates_red.py` | **PASS** |
| `test_red_behind_body_full_timeline_real_torso_mesh_no_penetration` | **PASS** |
| `test_live_threejs_behind_body_occlusion_pixels` @ f19 | **PASS** |
| `test_g06_behind_body_elbow_continuity` | **OPEN** (55.7 px f18→f19) |
| G02 15-region grip quota | separate; Agent C |

## Artifacts

- Torso fixture: `.qa/fixtures/g06/torso_vertices.json`
- Conflict: `SP_RUN/G06_BEHIND_BODY_CONFLICT.md`
- Mesh QC: `src/storypipe/procedural/spatial_mesh_qc.py`