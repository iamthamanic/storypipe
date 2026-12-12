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

## Backend decision (open)

OpenToonz headless and Meshy/Three.js experiments are **out of scope** for this milestone. Do not implement mesh deform, full IK, or OTZ plugins until those results are reviewed.
