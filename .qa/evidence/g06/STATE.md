# G06 candidate — fix/g06-qc-motion-4573f7e7 @ 8439a358

**Status: OPEN** (G07 locked). Independent visual + Ben approval still required.

## Gates (engine)

| Check | 4573f7e7 (QA) | This branch |
|---|---|---|
| Occlusion pixel threshold | 28% loosened; **fails** 10% and 28% @ f19 | **10% restored**; live f19 **0 / 5702** ROI skin (flank coat occluder + mesh-safe path) |
| `test_g06_visual_regression` (5 sparse points) | all PASS, missed 17 mesh collisions | **full VTK timeline** — ten-stage, G04 hold, behind-body **0 torso verts** |
| `prop_table_clearance_mm` only | fingers could pierce table | **hand vertex** table/prop/torso QC on every frame |
| Behind return @ f35 | **235 mm** short | **< 4 cm** wrist error vs f0 |
| Release table | f114–116 to **6.9 mm** | staggered release + `release_wrist_table_lift_m` |

## Remaining (documented)

- G06 CLI `hand-gates --gate g06` → **BLOCKED / WAITING_HUMAN** (by design; no self-approval).
- G02 grip 15-region quota — separate from motion gates; not relaxed.

## Fix note (8439a358)

Behind-body job keeps **lateral mesh-safe wrist sweep**. Occlusion job adds `behind_body_right_flank_occluder` (coat shell in Three.js `app.js`) so f19 satisfies **10% ROI skin** without VTK torso penetration.

## Artifacts

- Torso fixture: `.qa/fixtures/g06/torso_vertices.json`
- Mesh QC: `src/storypipe/procedural/spatial_mesh_qc.py`
- Private ZIP: `~/storypipe-private/evidence-hand-integration/GROKBOT_REVIEW_8439a358.zip` (`4518191daaec5e42fb43cc953be12262779e7f6668ed06e4f3abf942359066d8`)
- ChatGPT standalone: `~/Downloads/storypipe/g06_candidate_17_12_2026_00:48/` (extracted, no symlinks)