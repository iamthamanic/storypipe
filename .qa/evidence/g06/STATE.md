# G06 — fix/g06-honest-motion (Agent B motion)

**Status: OPEN** — `test_g06_gates_red.py` GREEN; independent visual (f19 ROI occlusion) still open. **NOT ready_for_review.**

## Agent D (RED gates)

- Merged @ `59fc670` into this branch — `pytest tests/test_g06_gates_red.py` **PASS** (no assertion weakening).
- Runbook: `SP_RUN/G06_AGENT_D_RED.md`

## Agent B (motion / IK)

- **Removed** `behind_body_right_flank_occluder` (job + `app.js`); flank depth from sculpted coat extrude only.
- **G04 / release table:** `release_hand_world_ty` decouples finger-open table lift from wrist-withdraw lerp; grasp→open drop model in `release_wrist_table_lift_m`.
- **Behind-body path:** earlier deep segment, higher sweep `max_step`, return `max_step` 0.064 — mesh QC 0 torso verts.

## Gates (engine)

| Check | Status |
|---|---|
| `test_g06_gates_red.py` | **PASS** (48f G04 both hands, no occluder, empty HOME BLOCKED) |
| VTK full timeline ten-stage / behind-body mesh | **PASS** |
| `test_live_threejs_behind_body_occlusion_pixels` @ f19 ≤10% ROI | **OPEN** (needs human/visual or further coat/path) |
| G02 15-region grip quota | separate; not relaxed |

## Artifacts

- Torso fixture: `.qa/fixtures/g06/torso_vertices.json`
- Mesh QC: `src/storypipe/procedural/spatial_mesh_qc.py`