# Issue #2 — HyperFrames caption & motion graphics (design stub)

**Status:** PARTIAL (epic phases defined; **Phase 1 spike not started**). **Legacy Pillow captions remain default.**

## Goal

Agent-authored, schema-validated motion directives anchored to **measured word times**; optional HyperFrames transparent overlay composited at delivery FPS via FFmpeg; immutable runs + separate overlay artifacts.

## Phase slice order (from issue #2)

| Phase | Deliverable | Engine touch |
|------:|-------------|--------------|
| 1 | HyperFrames local spike (alpha, timing, license) | Thin Python adapter + encode concat |
| 2 | Typed caption/motion plan fields + presets | `timeline.py`, CONTRACT extension |
| 3 | External semantic director (out of engine) | Plan + `trace annotate` |
| 4 | Reusable motion graphics library ids | assets + `sfx` |
| 5 | Spatial compositing with masks / z-order | compose layers |
| 6 | Studio FX view (optional) | #3 / #22 |
| 7 | Production QA, selective rerender | runs + cache keys |

## Proposed contract `storypipe.motion.caption_overlay/0.1`

| Field | Type | Rule |
|-------|------|------|
| `preset_id` | string | Registry-approved preset |
| `anchor` | line + word range | Resolved post-align only |
| `renderer` | `legacy` \| `hyperframes` | Default `legacy` |
| `overlay_path` | path | Content-addressed under run cache |

**Blockers:** #3 Studio not required for Phase 1; depends on #12 gate for production enablement.