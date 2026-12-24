# Procedural hand — production integration prep (docs + tests only)

**Gate:** do **not** activate on `produce` / `compose` / `interact` until external visual PASS **and** human release approval.  
This document is the concrete wiring plan + test checklist. No production path changes in this tip.

## 1. What already exists (reuse)

| Concern | Existing contract | Integration target |
|---|---|---|
| Prop verbs | `interact` `hold` / `release` / `place` / `drop` / `throw` | Keep verbs; optional grip id `wrap_M` already in library |
| Grip metadata | `props.*.views.*.grips` (`at`, `type`, `diameter_px`, `over`) | Add optional `collision: {kind: cylinder, …}` later |
| Hand layering | `compose.lift_hand_over`, SPX-20 hold-tween occlusion | Procedural RGBA / `over` as the hand layer |
| Joint anchors | SPX-19 joint-path grips | Wrist world matrix parents procedural hand |
| Arm IK | `ik.py` 2-bone | Reach wrist target **after** grasp wrist is known |
| Timeline | `timeline.py` word/action anchors | Sync procedural clip phases to existing events |
| 3D layer pattern | `render3d` job/output 1.0 | Procedural hand as verified transparent PNG sequence |
| Shared CRS | `procedural/scene.py` | Already committed; compose must use same project() |

## 2. Proposed activation steps (future, ordered)

1. **Visual PASS** from GrokBot on Three.js package (`READY_FOR_REVIEW` Review-ID).
2. Library: optional `hand_mode: procedural` on actor / performance (fail-closed if unsupported).
3. Export procedural frames via experimental Three.js → PNG sequence with projected wrist/grip points.
4. Compose: substitute glyph hand with procedural layer when `hand_mode=procedural` **and** assets verified.
5. animqa: extend grip residual checks to procedural contacts.
6. Preflight: require approved procedural capability flag + renderer hash.
7. Only then: optional produce path behind project + CLI flags (mirrors `--allow-remote` pattern).

## 3. Tests prepared now (no produce wiring)

| Test | Asserts |
|---|---|
| `tests/test_procedural_hand.py` | grasp gates, phases, scene CRS, proportions, CLI `--experimental` gate |
| `tests/test_procedural_hand_integration_prep.py` | scene schema commits; three_export schema; produce path does **not** call procedural |
| `tests/test_e6_e7_frame_meta.py` | bend / landmarks / caption_bbox (series-gated) |
| `tests/test_e1_version_consistency.py` | E-1 |
| `tests/test_e5_walk_limits.py` | E-5 planar walk contract |
| `tests/test_caption_fps_distinction.py` | animation vs delivery FPS not conflated |

## 4. Explicit non-goals until approval

- No default swap of 2D `hold_bottle.svg` glyphs.
- No second animation timeline inside Three.js.
- No private series SVGs in the public engine repo.
- No main merge / PyPI / EP001 r5 from this workstream.

## 5. Module locations

| Piece | Path |
|---|---|
| Grasp / motion / scene / SVG PoC | `src/storypipe/procedural/` |
| Experimental Three.js renderer | `experimental/procedural-hand-three/` |
| Architecture | `docs/reports/PROCEDURAL_HAND_ARCHITECTURE.md` |
| This prep | `docs/reports/PROCEDURAL_HAND_INTEGRATION_PREP.md` |
