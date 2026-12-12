# StoryPipe animation technique capability matrix (0.8.0)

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
| Off-peg animation | T | (0.7) landmark-registered off-peg overlays + residual diffs (`animqa --register`); no automatic correction |
| Timing charts | T | (0.6) exact key frames / exposures / holds from the plan (`animation.exposure`, keys `frames`/`tween`, channel `hold`); no chart UI |
| Individual keyframes | P | (0.6) key contract {pose, frames, kind, tween, ease, via, moving_hold}; plan clip events carry their own keys |
| Weight spacing | T | (0.7) segmented spacing per landmark and set-up from frame_meta (holds, camera-only); no authoring tool |
| Contour spacing | M / B | Not claimed from landmarks; off-peg residual diff is image evidence only |
| Motion paths & arcs | T | (0.6) key `via` arcs the root path (time from `ease`, space from `via`); limb arcs from joint rotations; prop throw arcs |
| Anticipation | P / A | (0.6) key kind `anticipation` + body `anticipate`; authored, never auto-generated |
| The Switch | P / A | (0.6) key kind `switch` with `tween: 0` (+ `key_swaps: at_key`): exact drawing change on its frame |
| Exact drawing swaps | P | Pose `parts` + cycles |
| Local smear frames | T | Body motion `smear`; (0.6) 1-frame smear drawing = key kind `smear`, `frames: 1`, `tween: 0` with a part swap (art from the series) |
| Squash and stretch | T | Body motion squash/stretch; (0.6) local head squash/stretch `head_scale`, per-joint `sx/sy` |
| Overshoot | P | Pose easing `overshoot` |
| Holds | P | (0.6) channel `hold` (exact n frames), clip `end: hold`, exposures; animqa documents identical frames |
| Recovery | P / A | (0.6) key kind `recovery` with its own tween / ease; the art and timing are authored |
| Follow through | P / B | (0.6) secondary pass on rig joints (driver velocity, delay, decay, settles to rest); needs joint art (tie, hem, earring) from the series |
| Overlapping action | T | Independent channels; (0.6) secondary joints with per-joint delay/decay (asymmetric timing) |
| Independent head / body | P / A | (0.6) `head_view` + channel `view` (head leads body); needs drawn views + `view_combinations`; no 3D head turn |
| Independent wrist control | T | Hand glyphs + limb joints; not full IK |
| Contact points | P | (0.7) frame_meta landmarks (hands, anchors, hip, feet, prop grips) + declared `contact` phases measured per frame |
| Contact constraints | T | Held props locked to the grip on the anchor; other contacts measured, not solved (no IK) |
| Contact response | M / A | Authoring (keys, secondary) — no physics |
| Dynamic hand–prop checks | P | (0.7) per held frame: hand shape shown, side, prop rotation vs grip rules; no rules -> not_evaluated |
| Side-by-side visual outputs | P | (0.7) `animqa --sbs`: paired A / B / diff sheets per shot on word-anchored time |
| Weight communication | A | |
| Storyboards / animatics | P | `preview` / review storyboard |
| Expressive key poses | A / T | Poses + coverage stages |
| Visual & technical acceptance | P / A | Coverage stages + human `visual_review`; animqa evidence only |
| Raster / 3D layers | T / A | (0.8) typed RGBA PNG / sequences; render3d contract (GLB -> validated RGBA + projected points); real PoC run through a private bridge; shared calibrated camera across views still missing in the PoC |
| Draft / final review | P | (0.8) `--draft` skips slow QA explicitly (not_evaluated); QA cache makes warm final reviews fast |

## Backend decision (2026-12-12)

StoryPipe (deterministic SVG engine) stays the primary production backend. OpenToonz is **not** integrated productively; the
OTZ proof of concept stays a reference only (its findings fed the 0.5.1 prop and coverage fixes, see
`docs/reports/AQF_0.5.1.md`). Meshy / Three.js were out of scope for 0.5.1; 0.8 adds only the optional local render3d adapter contract (no Three.js in the engine). No mesh deform, full IK or OTZ plugins.

## Roadmap after 0.5.1 (status at 0.6.0)

Each item extends an existing subsystem; none adds a parallel one. Order is a proposal, not a commitment.

| Item | Builds on (existing) | Acceptance evidence it must produce |
|------|----------------------|--------------------------------------|
| **done 0.6.0** Variable drawing exposures (ones / twos / holds) on one shared timeline | `timeline.json` frame grid, `frame_state`, frame cache keys (a held drawing = same frame hash) | animqa exposure report from frame hashes; lip-sync stays on ones |
| **done 0.6.0** Independent head / body views | rig `angles`, pose `head` / `torso` deltas, `look` channel | per-actor head angle + body angle in frame state; turnaround sheet per combination |
| **done 0.6.0** Individual timing and overlap keys | events with `at` + `duration_frames`, `clip` keys, pose easing | per-part key offsets in clip data; animqa spacing per landmark |
| **done 0.6.0** Motion arcs and breakdown poses | rig `clips` (pose keys), pose blend, frame_meta landmarks | breakdown key between extremes; arc deviation measured on landmarks |
| **done 0.7.0** Extended grip anchors and contact phases | `held_by` / `hold:<actor>:<anchor>`, hand glyph `over`, rig `anchors` | named grip points per prop; approach / contact / release phases in prop state; animqa contact check with prop landmarks |
| **done 0.6.0 (engine contract)** Support for improved character rigs | library manifest + rig validation, outfits, mouth sets, `assets manifest-patch` | new rig data validates and renders through the same compose path; no engine branch per character |
| **done 0.6.0** Primary / secondary motion passes | `body` motion (squash / stretch / smear), `talk_motion`, attachments | secondary pass driven by the primary pass's landmarks (follow-through, drag), toggleable per actor |
| **contract done 0.8.0 (real art blocked)** Three.js raster integration after asset prototype acceptance | `assets stage/import`, raster layers in compose, frame cache | only after a human-accepted asset prototype; pre-rendered rasters enter as library assets, not a second renderer |

Review and acceptance stay on the existing paths: `review/`, `action_coverage.json` stages, `visual_review` (human), animqa.
