# G06 behind-body — honest occlusion vs VTK torso mesh

**Status:** VTK + pixel + return-reach **PASS**; decoupled **pole schedule** landed; elbow **~0.6 px** over cap (55.6 vs 55); analytic overlap **9 frames**. **NOT `ready_for_review`.**

## Motion fix (Agent B) — architecture decouple

- **Decoupled pole timeline** from wrist medial tuck: `path_u_pole_in` holds `pole_lat_tuck` through f19 while wrist still follows the original 5-waypoint chain (`spatial_scene.py`).
- **`pole_prev_blend`** on `ArmSpec` (default 0.85) so lateral pole authority can be tuned without forked IK.
- Replaced flank→tuck **linear lerp** with a **5-waypoint chain** (`front → flank → lat_behind → deep_behind → tuck`) via `_eval_waypoint_chain`.
- **No** `behind_body_right_flank_occluder`; coat silhouette only (`app.js` right-flank curve + extrude depth).

## Gates

| Gate | Result |
|------|--------|
| `test_g06_gates_red.py` (all mandatory) | **PASS** |
| `test_red_behind_body_full_timeline_real_torso_mesh_no_penetration` | **PASS** (0 torso verts all frames) |
| `test_live_threejs_behind_body_occlusion_pixels` @ f19 | **PASS** (≤10% hand-skin ROI vs f02) |
| `test_g06_behind_body_elbow_continuity` | **OPEN** — **55.6 px** f18→f19 (cap 55) |
| `arm_torso_overlap` (analytic) | **OPEN** — 9 frames; lateral pole schedule needs paired pole-authority beat (no threshold relax) |

## Remaining

- Close **<1 px** elbow jump at tuck accel without losing f19 pixels or VTK clearance (wrist easing alone insufficient; pole/wrist decouple is in, pole-authority schedule still tuning).
- Drive **arm_torso_overlap** to 0 with lateral elbow path under default `pole_prev_blend` or explicit secondary IK beat that respects continuity cap.
- Human visual sign-off on contact sheet + MP4; Agent C grip; full G00–G05 + nine videos.

Do **not** reintroduce test-only occluders or loosen the 10% ROI gate.