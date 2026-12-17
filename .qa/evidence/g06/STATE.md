# G06 — fix/g06-honest-motion (Agent B motion)

**Status: OPEN** — `test_g06_behind_body_elbow_continuity_and_analytic_overlap_cap` **PASS** @ latest local; **NOT ready_for_review** (human visual / bundle sign-off pending).

## Landed (this branch)

- **Flank return** f24–27: slower wrist `max_step` (0.044→0.056 m), decoupled **`path_u_pole_out`** with lateral tuck on return, sub-beat through **f35**.
- **`_solve_behind_body_frame_with_subbeat`**: pole blend ladder + optional **wrist lateral nudge** (≤66 mm on tuck f18–20) to clear analytic overlap while keeping elbow jumps **<55 px**.
- **`wp_tuck_flank`** + extended **`path_u_in`** / stronger **`pole_lat_tuck`** for tuck beat.
- **`pole_prev_blend` schedule**: f17 **0.85**; f18–19 **0.93**; f18–23 **0.90**; f24–33 **0.92**.

## Gates (measured @ local `g02cd_work`)

| Gate | Result |
|------|--------|
| `test_g06_gates_red.py` (all mandatory) | **PASS** |
| `test_g06_behind_body_full_timeline_no_torso_or_table_penetration` | **PASS** (in RED suite) |
| `test_live_threejs_behind_body_occlusion_pixels` @ f19 | **PASS** |
| `test_g06_behind_body_elbow_continuity_and_analytic_overlap_cap` | **PASS** |
| Max elbow jump (pair) | **~54.9 px** (f19→f20, f31→f32, f32→f33 band) |
| `arm_torso_overlap` analytic cap | **0 frames** |

## Verify (Agent B)

```bash
cd ~/Desktop/arsvivai/2-DEV-PROJEKTE/storypipe
git checkout fix/g06-honest-motion
uv run pytest tests/test_g06_gates_red.py -q
uv run pytest tests/test_spatial_hand_arm.py::test_live_threejs_behind_body_occlusion_pixels -q
uv run pytest tests/test_g06_visual_regression.py::test_g06_behind_body_elbow_continuity_and_analytic_overlap_cap -q
```

Conflict detail: `SP_RUN/G06_BEHIND_BODY_CONFLICT.md`