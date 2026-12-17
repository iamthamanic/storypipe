# G06 — fix/g06-honest-motion (Agent B motion)

**Status: OPEN** — analytic `arm_torso_overlap` **10 frames** (17–26); first elbow cap miss **f24→f25 58.7 px** (cap 55). **NOT ready_for_review.**

## Landed (this branch)

- **`ArmSpec.pole_prev_blend`** schedule: **0.93** on f18; default **0.85** elsewhere.
- **Continuity IK sub-beat** on f19–f24: if `elbow_pixel_jump ≥ 55`, re-solve with blends **0.95 → 0.92** (f19 applies **0.95**, clears f18→f19).
- Baseline `path_u_pole_in` / wrist path unchanged for f19 pixel ROI.

## Gates (measured @ local `g02cd_work`)

| Gate | Result |
|------|--------|
| `test_g06_gates_red.py` (all mandatory) | **PASS** |
| `test_g06_behind_body_full_timeline_no_torso_or_table_penetration` | **PASS** |
| `test_live_threejs_behind_body_occlusion_pixels` @ f19 | **PASS** |
| `test_g06_behind_body_elbow_continuity` | **OPEN** — **58.7 px** f24→f25 (first miss); f25+ worsen if sub-beat extended |
| `arm_torso_overlap` analytic cap | **OPEN** — **10 frames** (i **17–26**) |

## Verify (Agent B)

```bash
cd ~/Desktop/arsvivai/2-DEV-PROJEKTE/storypipe
git checkout fix/g06-honest-motion
uv run pytest tests/test_g06_gates_red.py -q
uv run pytest tests/test_spatial_hand_arm.py::test_live_threejs_behind_body_occlusion_pixels -q
uv run pytest tests/test_g06_visual_regression.py::test_g06_behind_body_elbow_continuity_and_analytic_overlap_cap -q
```

Conflict detail: `SP_RUN/G06_BEHIND_BODY_CONFLICT.md`