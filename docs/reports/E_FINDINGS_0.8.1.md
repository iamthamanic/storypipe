# Engine findings E-1 / E-5 / E-6 / E-7 / caption_bbox (0.8.1)

Series pin for this pass: private `katulu-series-rig2` @ `9f6ae4b` (`v2.21.0-candidate`).  
Engine branch: `feat/animation-quality-foundation`. Produce path unchanged.

## E-1 — consistent version display

| Surface | Expected | Status |
|---|---|---|
| `storypipe.__version__` | `0.8.1` | **fixed** (was stuck at `0.8.0` while CHANGELOG already listed 0.8.1) |
| `pyproject.toml` `[project].version` | `0.8.1` | **fixed** |
| CLI JSON envelope `engine_version` | same as `__version__` | ok (reads `__version__`) |
| Run `environment.json` / reports | engine version from runtime | ok |

**Test:** `tests/test_e1_version_consistency.py`.

## E-5 — vertical walk motion (limits, no expansion)

**Functional limit (documented, not expanded):**

- `rigmotion.motion()` walk travel is primarily **planar** (`dx` from facing + optional `stride_px`).
- **Continuous** (legacy) walk adds only a mild synthetic bob: `|dy| ≤ 3 px` at intensity 1 — not a measured hip/foot plant channel.
- **Stepped** stride-locked walk (`travel: stepped` + `stride_px`) advances horizontally only — **no** walk `dy`.
- Real vertical silhouette still comes from `cycles.walk` leg drawings, seat / `ground_y`, and lean keys — not an authored vertical walk cycle.

**Why not expand now:** v2.21 series still lacks a reproducible failing plan that needs a measured vertical walk channel. Asset gap (cycle drawings / plant heights) remains series-side. Expanding the engine without that need would invent a second animation layer.

**Status:** investigated + documented. No engine change in this tip.  
**Test:** `tests/test_e5_walk_limits.py`.

## E-6 — bend135 visible render difference

`select_bend_parts` + outfit-scoped / shared bend tables must swap `fore_arm` art; `frame_meta.part_variants` records the swap.  
**Regression:** `tests/test_e6_e7_frame_meta.py::test_e6_bend_drawings_change_part_art` (requires private series library; **skipped** when absent).

## E-7 — joint landmarks match rendered pose

`joint_tip:*` distal landmarks + `joint_angles` in frame_meta; tips must move across poses even when a pivot stays put under pure local rotation.  
**Regression:** `tests/test_e6_e7_frame_meta.py::test_e7_landmarks_and_tips_track_pose` (series-gated skip).

## caption_bbox — animation FPS vs delivery FPS

- `caption_bbox` = design-space glyph box (geometric checks vs heads).
- `caption_bbox_screen` = same box scaled to **output** resolution.
- `review/frame_meta.json` and `frames.json` carry **both** `animation_fps` and `delivery_fps` (never silently copy one into the other).
- animqa resolves FPS with explicit sources; missing delivery stays `None` / `not_evaluated`.

**Tests:** `test_e6_e7_frame_meta.py::test_caption_bbox_present_when_caption_laid_out`, `tests/test_caption_fps_distinction.py`.

## Series regressions

Prefer GrokBot v2.21 plans under `episodes/RIG2_*` + `library/hd/katulu_rig2/v2.21.0-candidate`.  
When the private series tree is missing (CI), series-dependent tests **skip** explicitly — never fake PASS.
