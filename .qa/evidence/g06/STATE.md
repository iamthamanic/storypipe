# G06 — fix/g06-honest-motion (Agent B motion)

**Status: OPEN** — f19 **pixel** occlusion PASS; full-timeline VTK tuck transitions + elbow still open. **NOT ready_for_review.**

## Agent D (RED gates)

- Merged @ `59fc670` — `pytest tests/test_g06_gates_red.py`: **6 PASS / 1 FAIL** (`test_red_behind_body_full_timeline_real_torso_mesh_no_penetration` on tuck transition frames). Other mandatory RED checks (G04 48f, ten-stage mesh, no occluder, empty HOME) **PASS**.
- Runbook: `SP_RUN/G06_AGENT_D_RED.md`

## Agent B (motion / IK)

- **Removed** `behind_body_right_flank_occluder` (job + `app.js`).
- **G04 / release table:** grasp→open drop in `release_wrist_table_lift_m`.
- **Behind-body:** `wp_behind` tucked under coat for f19 pixels; lateral `wp_flank` mesh-safe; see `SP_RUN/G06_BEHIND_BODY_CONFLICT.md`.

## Gates (engine)

| Check | Status |
|---|---|
| `test_g06_gates_red.py` (no occluder, G04 48f, ten-stage, empty HOME) | **PASS** |
| `test_red_behind_body_full_timeline_real_torso_mesh_no_penetration` | **FAIL** (f017–f018, f026–f027 transition) |
| `test_live_threejs_behind_body_occlusion_pixels` @ f19 ≤10% ROI | **PASS** |
| `test_g06_behind_body_elbow_continuity` | **OPEN** (57 px vs 55) |
| G02 15-region grip quota | separate; coordinate Agent C |

## Artifacts

- Torso fixture: `.qa/fixtures/g06/torso_vertices.json`
- Conflict: `SP_RUN/G06_BEHIND_BODY_CONFLICT.md`
- Mesh QC: `src/storypipe/procedural/spatial_mesh_qc.py`