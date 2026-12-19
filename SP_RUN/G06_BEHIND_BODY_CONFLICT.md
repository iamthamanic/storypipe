# G06 behind-body — honest occlusion vs VTK torso mesh

**Status:** RED / VTK / f19 pixels / elbow continuity / analytic overlap **PASS** locally. **NOT `ready_for_review`.**

## Motion fix (Agent B) — flank return + sub-beat

- **Flank return f24–27:** wrist `max_step` eased (`0.044`–`0.056` m); **`path_u_pole_out`** holds lateral tuck early on return; sub-beat **f17–f35**.
- **`_solve_behind_body_frame_with_subbeat`:** searches `pole_prev_blend` ladder; prefers lowest blend that meets elbow continuity; optional **wrist lateral nudge** (up to **66 mm** on f18–20) to clear analytic torso AABB without loosening caps.
- **Tuck path:** `wp_tuck_flank`, extended `path_u_in`, `pole_lat_tuck` at **(-0.72, 0.02, -0.29)**.

## Measured (local)

| Metric | Value |
|--------|------:|
| `arm_torso_overlap` frames | **0** |
| Max elbow jump | **~54.9 px** (under **55** cap) |
| f18→f19 | **PASS** (sub-beat + tuck nudge as needed) |
| f24→f25 | **PASS** (return pacing + pole schedule) |

**Tradeoff (documented):** Tuck frames **f18–f20** may apply small **authored wrist lateral nudges** (data-only IK targets) so forearm segments stay outside the sternum AABB while f19 skin ROI and VTK mesh gates remain green. No threshold loosen, no synthetic occluders.

## Gates

| Gate | Result |
|------|--------|
| `test_g06_gates_red.py` | **PASS** |
| `test_red_behind_body_full_timeline_real_torso_mesh_no_penetration` | **PASS** |
| `test_live_threejs_behind_body_occlusion_pixels` | **PASS** |
| `test_g06_behind_body_elbow_continuity` | **PASS** |
| `arm_torso_overlap` | **PASS** |