# G06 candidate — fix/g06-qc-motion-4573f7e7

**Status: OPEN** (G07 locked). Independent visual + Ben approval still required.

## Gates (engine)

| Check | 4573f7e7 (QA) | This branch |
|---|---|---|
| Occlusion pixel threshold | 28% loosened; **fails** 10% and 28% @ f19 | **10% restored**; live f19 still **~53%** hand ROI (mesh-safe flank path) |
| `test_g06_visual_regression` (5 sparse points) | all PASS, missed 17 mesh collisions | **full VTK timeline** — ten-stage, G04 hold, behind-body **0 torso verts** |
| `prop_table_clearance_mm` only | fingers could pierce table | **hand vertex** table/prop/torso QC on every frame |
| Behind return @ f35 | **235 mm** short | **< 4 cm** wrist error vs f0 |
| Release table | f114–116 to **6.9 mm** | staggered release + `release_wrist_table_lift_m` |

## Remaining RED (documented)

- `test_live_threejs_behind_body_occlusion_pixels` — ROI skin census vs flank path (mesh QC green). Needs depth-occluded render or path that satisfies both mesh and pixel (not achieved this cut).
- G02 grip 15-region quota — separate from motion gates; not relaxed.

## Artifacts

- Torso fixture: `.qa/fixtures/g06/torso_vertices.json`
- Mesh QC: `src/storypipe/procedural/spatial_mesh_qc.py`