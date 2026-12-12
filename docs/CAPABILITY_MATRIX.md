# StoryPipe animation technique capability matrix (0.5.1)

Status codes:

| Code | Meaning |
|------|---------|
| **P** | Present in the SVG engine today |
| **T** | Partial / limited |
| **M** | Missing (engine) |
| **A** | Artistic / production task (not an engine feature alone) |
| **B** | Depends on chosen animation backend (SVG vs OpenToonz vs other) |

| Technique | Status | Notes |
|-----------|--------|-------|
| Model sheets & construction rules | T / A | Optional `rig.construction` + review/construction.json; no universal human proportions |
| Consistent body volume | T / A | Pose/limb data; volume QA is artistic + animqa onion/diff PNGs |
| Off-peg animation | T | Real onion-skin PNG overlays + plan; **no** automatic peg/alignment correction (gap documented) |
| Timing charts | M / B | Timeline has frame windows; no classic timing-chart UI |
| Individual keyframes | T | Pose/clip keys; not full drawing-level keys |
| Weight spacing | T / B | Spacing CV + velocity/accel when landmarks given; no authoring tool |
| Contour spacing | M / B | No contour solver; landmark path spacing only when landmarks supplied |
| Motion paths & arcs | T / B | Prop throw arcs; limb paths via posed anchors / frame_meta landmarks (prop landmarks often absent) |
| Anticipation | T / A | Authorable as early events; not auto-generated |
| The Switch | M / A | Production technique |
| Exact drawing swaps | P | Pose `parts` + cycles |
| Local smear frames | T | Body motion `smear` |
| Squash and stretch | T | Body motion squash/stretch |
| Overshoot | P | Pose easing `overshoot` |
| Holds | P | Tween end + identical frames documented by animqa |
| Recovery | M / A | Authoring |
| Follow through | M / B | |
| Overlapping action | T | Independent channels (pose/hand/look/body) |
| Independent head / body | T | Pose torso/head deltas |
| Independent wrist control | T | Hand glyphs + limb joints; not full IK |
| Contact points | T | Anchors + animqa contact; hold phases only when hand+prop landmarks exist (often missing) |
| Contact constraints | M / B | No constraint solver (OTZ IK failed to date) |
| Contact response | M | |
| Dynamic hand–prop checks | T | Static grip/side/over-layer metadata; **no** per-frame dynamic hold QA |
| Side-by-side visual outputs | M | `compare` / animqa regression are structured; no paired PNG side-by-side sheets |
| Weight communication | A | |
| Storyboards / animatics | P | `preview` / review storyboard |
| Expressive key poses | A / T | Poses + coverage stages |
| Visual & technical acceptance | P / A | Coverage stages + human `visual_review`; animqa evidence only |

## Backend decision (2026-12-12)

StoryPipe (deterministic SVG engine) stays the primary production backend. OpenToonz is **not** integrated productively; the
OTZ proof of concept stays a reference only (its findings fed the 0.5.1 prop and coverage fixes, see
`docs/reports/AQF_0.5.1.md`). Meshy / Three.js are out of scope for 0.5.1. No mesh deform, full IK or OTZ plugins.

## Roadmap after 0.5.1 (documented only, not implemented)

Each item extends an existing subsystem; none adds a parallel one. Order is a proposal, not a commitment.

| Item | Builds on (existing) | Acceptance evidence it must produce |
|------|----------------------|--------------------------------------|
| Variable drawing exposures (ones / twos / holds) on one shared timeline | `timeline.json` frame grid, `frame_state`, frame cache keys (a held drawing = same frame hash) | animqa exposure report from frame hashes; lip-sync stays on ones |
| Independent head / body views | rig `angles`, pose `head` / `torso` deltas, `look` channel | per-actor head angle + body angle in frame state; turnaround sheet per combination |
| Individual timing and overlap keys | events with `at` + `duration_frames`, `clip` keys, pose easing | per-part key offsets in clip data; animqa spacing per landmark |
| Motion arcs and breakdown poses | rig `clips` (pose keys), pose blend, frame_meta landmarks | breakdown key between extremes; arc deviation measured on landmarks |
| Extended grip anchors and contact phases | `held_by` / `hold:<actor>:<anchor>`, hand glyph `over`, rig `anchors` | named grip points per prop; approach / contact / release phases in prop state; animqa contact check with prop landmarks |
| Support for improved character rigs | library manifest + rig validation, outfits, mouth sets, `assets manifest-patch` | new rig data validates and renders through the same compose path; no engine branch per character |
| Primary / secondary motion passes | `body` motion (squash / stretch / smear), `talk_motion`, attachments | secondary pass driven by the primary pass's landmarks (follow-through, drag), toggleable per actor |
| Three.js raster integration after asset prototype acceptance | `assets stage/import`, raster layers in compose, frame cache | only after a human-accepted asset prototype; pre-rendered rasters enter as library assets, not a second renderer |

Review and acceptance stay on the existing paths: `review/`, `action_coverage.json` stages, `visual_review` (human), animqa.
