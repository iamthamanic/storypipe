# G06 — fix/g06-honest-motion (+ grip-quality merge)

**Branch:** `fix/g06-honest-motion` (post `449fcef` merge)  
**Status: OPEN — NOT READY_FOR_REVIEW** (grip quota + G05 stale pin; see `SP_RUN/G06_INTEGRATION_AGENT_F.md`).

## Motion fix (F-WRIST-NUDGE / F-AABB-vs-MESH)

- **Torso IK guard** aligns with `.qa/fixtures/g06/torso_vertices.json` closed AABB (`TORSO_Z_BACK`…`TORSO_Z_FRONT`), not the `z < back` half-space that falsely flagged behind-back reach.
- **Behind-body path** restored to mesh-validated 3-waypoint sweep; **front wrist orientation only** (no back-quaternion slerp — fixes `wrist_flex` 86–142° violations).
- **Removed lateral wrist nudge**; tuck uses pole sub-beat only (f17–24), preferring `within_limits` + mesh-consistent overlap clearance.

## Gates (measured @ local `g02cd_work`, `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`)

| Gate | Result |
|------|--------|
| `test_g06_gates_red.py` (mandatory) | **PASS 7/7** |
| `test_g06_visual_regression.py` (incl. behind-body VTK + wrist return) | **PASS** |
| `test_ten_stage_and_occlusion_geometry_invariants` | **PASS** |
| `test_live_threejs_behind_body_occlusion_pixels` @ f19 | **PASS** |
| `test_g06_behind_body_elbow_continuity_and_analytic_overlap_cap` | **PASS** |
| Grip frozen 15-region | **6/15** (re-freeze in flight) |

## Verify

```bash
cd ~/Desktop/arsvivai/2-DEV-PROJEKTE/storypipe
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib
uv run pytest tests/test_g06_gates_red.py tests/test_g06_visual_regression.py -q
uv run pytest tests/test_spatial_hand_arm.py::test_ten_stage_and_occlusion_geometry_invariants -q
```