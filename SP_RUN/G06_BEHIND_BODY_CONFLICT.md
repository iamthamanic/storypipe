# G06 behind-body — honest occlusion vs VTK torso mesh

**Status:** partially resolved on `fix/g06-honest-motion` (NOT `ready_for_review`).

## What changed

- **Removed** test-only `behind_body_right_flank_occluder` (RED gate `test_red_no_test_only_flank_occluder_geometry`).
- **Tuck waypoint** `wp_behind ≈ (-0.178, 0.151, -0.328)` places the right wrist under the sculpted coat silhouette from the front camera (not at lateral x≈−0.41 beside the torso).
- **Sculpted coat** in `app.js`: slightly wider character-right flank + deeper extrude (real torso mesh, not a job hook).

## Gates

| Gate | Result |
|------|--------|
| `test_live_threejs_behind_body_occlusion_pixels` @ f19 | **PASS** (hand skin ROI ≤10% of f02) |
| `test_red_behind_body_full_timeline_real_torso_mesh_no_penetration` | **FAIL** on tuck **transition** frames only |
| `test_g06_behind_body_elbow_continuity` | **FAIL** by ~2 px (57 vs 55 cap at f13→f14) |

## VTK conflict (not faked)

Linear wrist lerp from mesh-safe lateral `wp_flank` to tucked `wp_behind` cuts through the VTK torso volume. A straight segment cannot stay outside `.qa/fixtures/g06/torso_vertices.json` on every frame **and** reach the tucked pose required for f19 pixels.

Typical failing frames (tuck in / return): **f017–f018**, **f026–f027**. **f019** can satisfy both pixel occlusion and near-zero torso penetration when the achieved wrist settles on `wp_behind`.

**Honest next steps (require design, not threshold tweaks):**

1. Non-linear path (arc/spline) outside the torso mesh, or phased hold at `wp_lat_behind` with mesh-validated tuck timing.
2. Regenerate torso fixture if coat sculpt changes materially.
3. Human visual sign-off on f19 contact sheet + MP4.

Do **not** reintroduce `behind_body_right_flank_occluder` or loosen the 10% ROI gate to claim PASS.