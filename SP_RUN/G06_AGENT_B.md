# G06 Agent B — honest motion (fix/g06-honest-motion)

## Done (this push)

- **`pole_prev_blend` schedule** + **continuity IK sub-beat** (f19–f24) in `spatial_scene.py`.
- **f18→f19** elbow cap **PASS** (sub-beat applies **0.95** on f19).
- RED **7/7**, VTK full timeline, f19 pixels **unchanged PASS**.

## Open (NOT ready_for_review)

- Analytic **`arm_torso_overlap`**: **10 frames** (17–26).
- Elbow continuity: **58.7 px** f24→f25 (first failure); flank f25+ ~**61 px** without breaking pixels.
- Agent C grip quota; G00–G05; nine videos; human review.

## Verify

```bash
cd ~/Desktop/arsvivai/2-DEV-PROJEKTE/storypipe
git checkout fix/g06-honest-motion
uv run pytest tests/test_g06_gates_red.py -q
uv run pytest tests/test_spatial_hand_arm.py::test_live_threejs_behind_body_occlusion_pixels -q
uv run pytest tests/test_g06_visual_regression.py::test_g06_behind_body_elbow_continuity_and_analytic_overlap_cap -q
```

**Status: NOT ready_for_review**