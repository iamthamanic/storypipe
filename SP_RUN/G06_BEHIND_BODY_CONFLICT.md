# G06 behind-body — honest occlusion vs VTK torso mesh

**Status:** RED / VTK / f19 pixels **PASS**; f18→f19 elbow **fixed** via sub-beat; **overlap 10 frames** (i 17–26); flank **f24→f25 58.7 px** (first elbow cap miss). **NOT `ready_for_review`.**

## Motion fix (Agent B) — pole_prev_blend + sub-beat

- **`_behind_body_pole_prev_blend`**: f18 **0.93**; otherwise **0.85** (`spatial_scene.py`).
- **Continuity sub-beat** f19–f24: on `elbow_pixel_jump ≥ 55`, retry IK with **0.95, 0.94, 0.92** (overlap not gated on continuity retries).
- f19 typically lands **pole_prev_blend_applied = 0.95** → **f18→f19 < 55 px** without breaking f19 pixel ROI.

## Remaining measured conflict

| Metric | Value |
|--------|------:|
| `arm_torso_overlap` frames | **10** (i **17–26**) |
| First elbow jump ≥ cap | **f24→f25 = 58.7 px** |
| f25→f26 / f26→f27 | **60.9 / 60.9 px** |
| f18→f19 (was 55.88 @ dfb77e0) | **PASS** with sub-beat **0.95** on f19 |

**Why not fake PASS:** Lower `pole_prev_blend` on tuck frames clears analytic overlap but raises f19 skin pixels above **10% ROI**; holding **0.95** on f19 fixes the tuck elbow pair but leaves **10** AABB overlap frames (17–26). Continuity sub-beat through f24 fixes pairs through f23→f24; f24→f25 stays **58.7 px** at fixed wrist targets.

## Gates

| Gate | Result |
|------|--------|
| `test_g06_gates_red.py` | **PASS** |
| `test_red_behind_body_full_timeline_real_torso_mesh_no_penetration` | **PASS** |
| `test_live_threejs_behind_body_occlusion_pixels` | **PASS** |
| `test_g06_behind_body_elbow_continuity` | **OPEN** |
| `arm_torso_overlap` | **OPEN** |