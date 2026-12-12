# SPX-01..18 + SPX-07a status (verified 2026-12-12)

Independent re-check vs handoff claim (5 done / 10 partial / 4 missing). Engine tip after 0.8.1 Rig2 integration (this commit). Art gaps are ND-IDs for GrokBot — not engine bugs.

| ID | Title | Verified state | Engine evidence | Still blocked by art / series |
|---|---|---|---|---|
| SPX-01 | Joint hierarchies + transform chains | **done** (engine) | `skeleton` + `_rewrite_limb` / part swaps; Rig2 import maps parts | ND-03..06 real upper/fore drawings incomplete in some views |
| SPX-02 | Analytic 2-bone IK | **done** (engine) | `storypipe.ik` (bend, limits, residual, unreachable); pose_spec IK | Needs authored IK keys on S2/S3 for production polish |
| SPX-03 | Easing per key/channel | **done** | ease_in/out/in_out + via arcs in clip keys (S1/S2 plans) | — |
| SPX-04 | Variable exposure @ 24 fps | **done** | `animation.exposure` + delivery_fps 24 (S1=96, S2=120, S3=156 packets) | — |
| SPX-05 | Contact locks + parent transfer | **partial→mostly done** | world contact + prop hold/place; S2 hold 19–47 anim with 14 unique hold frames | Anchor `[0,0]` placeholders → ND-13/24 grip centers |
| SPX-06 | Grip center/axis/classes + layering | **partial** | wrap_S/M/L + hand variants in library; hold residual QA | ND-13/14 calibrated grip_center per view |
| SPX-07 | Independent head/body views | **partial** | per-frame view eval; S3 authored view events | A_view `realized_not_visible` — ND-12/21 drawings |
| SPX-07a | Jaw via joints + drawing swaps | **done** (engine) | `jaw_deg` joint channel + mouth set swaps | ND-17/22 jaw drawings |
| SPX-08 | Exact part/channel drawing swaps | **done** | bend/foreshorten selection + hand/mouth swaps | ND bend angle coverage |
| SPX-09 | Cut-safe interpolation | **done** | `cut_policy: snap` + key_swaps | — |
| SPX-10 | Secondary-motion channels | **done** | `animation.secondary` + joint secondary specs | — |
| SPX-11 | Foot contacts + walk phases | **partial** | walk clip + plant QA paths | ND-10 walk drawings weak front/back |
| SPX-12 | Sit / surface contacts | **partial** | `seat_surface` index + hip@prop:chair:seat | S3 A_sit not_visible — ND-11 seat height / drawings |
| SPX-13 | Seat surface anchors | **done** (engine) | library seat_surface + director sit contact | ND-11 |
| SPX-14 | Full coverage + contact/anatomy QA | **partial** | action_coverage S1/S2 pass; construction rules absent on rig2 | series construction rules |
| SPX-15 | (coverage QA cont.) | **partial** | same | same |
| SPX-16 | Parent transfer table↔hand↔table | **partial→mostly done** | S2 grab→hold→place event chain | calibrated table_top / grip anchors |
| SPX-17 | Bend/foreshorten drawing selection | **done** (engine) | bend drawing picker in rigmotion | ND-05/15 angle drawings |
| SPX-18 | Moving hold (authored only) | **done** | `moving_hold` on keys; no idle auto-drift | — |

## Re-verified tallies (engine capability vs production-ready)

| Bucket | Count | IDs |
|---|---|---|
| Engine **done** | 10 | 01, 02, 03, 04, 07a, 08, 09, 10, 13, 17, 18 (11 if counting 07a separately from 07) |
| **Partial** (engine ok, art/anchors/QA incomplete) | 7 | 05, 06, 07, 11, 12, 14/15, 16 |
| **Missing** as production-ready end-to-end | 0 for engine APIs; art still blocks visual PASS on S3 view/sit |

Handoff “4 missing” mapped to features that were incomplete before this tip (IK, jaw_deg, seat_surface, bend picker, hold residual). Those engine gaps are closed; remaining fails are art/anchor.
