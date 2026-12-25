# SPX-01..21 + SPX-07a status (verified 2026-12-12, post GrokBot v2.17 handoff)

Columns distinguish: **engine capability** (API/code), **correct integration** (wired into compose/timeline/QA), **production proof** (real series run), **external asset block**.

## ID map: GrokBot handoff vs engine matrix

GrokBot’s v2.16/v2.17 notes reused **SPX-18/19/20** for new engine findings. The engine matrix already assigned **SPX-18 = Moving Holds**. Do **not** collide IDs:

| GrokBot label (series handoff) | Engine matrix ID | Topic |
|---|---|---|
| *(unchanged)* SPX-18 Moving hold | **SPX-18** | Authored `moving_hold` on keys |
| GrokBot “SPX-18” joint-anchor follow | **SPX-19** | Anchors on `skeleton.joints` parts follow posed joint matrices |
| GrokBot “SPX-19” hold-tween occlusion | **SPX-20** | Held props (incl. `prop_tween`) stay under hand `_over` layers |
| GrokBot “SPX-20” outfit part variants | **SPX-21** | `outfits.<id>.views.<view>.variants.<part>.<variant>` |

Series docs: `rig2/handoff_grokbuild/SPX-18_19_rig2_anchor_tween.md`, `SPX-20_outfit_part_variants.md` (GrokBot numbering). Engine reports use the matrix IDs above.

| ID | Acceptance | Engine capability | Correct integration | Production proof | External / ND |
|---|---|---|---|---|---|
| SPX-01 | Joint hierarchies + transform chains | **done** | `skeleton.joints` + `_apply_joints`; rig2import maps parts | Rig2 candidate import | ND-03..06 anatomical upper/fore/hand/leg parts incomplete in some views |
| SPX-02 | Analytic 2-bone IK | **done** (sign-aligned with `rigmotion.R`; fold+limits; preserve sx/sy/dx/dy) | `pose_spec` / `resolve_ik` per state; blend re-solves targets | Fixture + figure residual tests | Authored IK keys on S2/S3 for polish |
| SPX-03 | Easing per key/channel | **done** | ease_in/out/in_out + via arcs | S1/S2 plans | — |
| SPX-04 | Variable exposure @ 24 fps | **done** | `animation.exposure` Ones/Twos/Holds; project `animation_fps=24` | S1–S3 24fps refs | — |
| SPX-05 | Contact locks + parent transfer | **mostly done** | world contact + prop hold/place; grip lock fails closed without anchors | S2 grip lock **0.0 px PASS** @24fps | Grab/place approach residuals >12px (timing edges); ND-13/24 grip art |
| SPX-06 | Grip center/axis/classes + layering | **mostly done** | joint wrists + `grip_anchors_local`; glyph `_front` / contact→closed alias; joint-path `over` tagging | S2 hold | ND-13/14; professional hand library = assets later (no engine hardcode) |
| SPX-07 | Independent head/body views | **done** | `view` in CHECKED_CHANNELS; no restating-default events | S3 A_view **realized_visible** | ND-12/21 drawings |
| SPX-07a | Jaw via joints + drawing swaps | **done** (engine) | `jaw_deg` + jaw part (no head-as-jaw duplicate) | Fixture | ND-17/22 jaw drawings |
| SPX-08 | Exact part/channel drawing swaps | **done** | bend/foreshorten + hand/mouth swaps; joint hand channel → glyph/part | S1 smear keys | ND bend/smear drawings |
| SPX-09 | Cut-safe interpolation | **done** | `cut_policy: snap` + key_swaps | plans | — |
| SPX-10 | Secondary-motion channels | **done** | `animation.secondary` + joint secondary | S1–S3 | — |
| SPX-11 | Foot contacts + walk phases | **partial** | walk clip + plant QA paths | S3 walk visible | ND-10 walk drawings |
| SPX-12 | Sit / surface contacts | **mostly done** | sit **pose** + root drop; seat diagnostic measure | S3 seat contact **PASS** (0.55px); A_sit pose not pixel-visible | **ND** missing thigh/shin/foot drawings → sit joints move landmarks, no drawable delta |
| SPX-13 | Seat surface anchors | **done** | `seat_local` → `seat_world` via prop transform; `attach:screen` not misread as actor | S3 f80 hip↔seat | ND-11 art |
| SPX-14 | Full coverage + contact/anatomy QA | **partial** | action_coverage; animqa grips/contacts | S1/S2 cov PASS; S3 seat PASS | A_sit ND; grab/place contact edges |
| SPX-15 | (coverage QA cont.) | **partial** | same | same | same |
| SPX-16 | Parent transfer table↔hand↔table | **mostly done** | S2 grab→hold@f37→place; grip lock 0.0 | S2 24fps | calibrated table_top / approach windows |
| SPX-17 | Bend/foreshorten drawing selection | **done** (engine) | bend picker in rigmotion | Fixture | ND-05/15 |
| SPX-18 | Moving hold (authored only) | **done** | `moving_hold` on keys | S1/S2 | — |
| SPX-19 | Joint-follow anchors (was GB SPX-18) | **done** | `anchors.*.part` ∈ joints → posed matrix; authored `at` preferred over bare wrist | Fixture + unit | Series may drop grip_counter/grip_lift world workarounds |
| SPX-20 | Hold-tween hand occlusion (was GB SPX-19) | **done** | held+tween drawn with actor; `lift_hand_over` after; hand_r/right_hand aliases | Fixture compose order | Drawing swaps must keep `over` group |
| SPX-21 | Outfit part variants (was GB SPX-20) | **done** (engine contract) | `outfits.*.views.*.variants`; empty = hide; library index + preflight collect | Fixture validate_rig | GrokBot must author suit/turtleneck/labcoat seated variants |

## Engine fixes after CHANGES_REQUESTED @ `36bf839` → tip after `7257021`

1. **IK**: `−sin` / `atan2(−dx, dy)` matching `R()`; figure residual tests; blend re-solves IK targets; **fold-at-root respects limits**; **preserves sx/sy/dx/dy** when writing rot.
2. **rig2import**: no triple-leg / head-as-jaw / variant base layers; empty eyes/mouths not registered; candidate `production_blockers` / `final_ready=false`.
3. **Grip anchors**: joint-hierarchy wrists + metadata; glyph/phase aliases; director accepts joint hand anchors; missing → grip lock fail; authored `at` rides joint matrix (SPX-19).
4. **Seat**: `attach:screen` → screen space (not fake actor); layout props emit `seat_world`; prop-local → world.
5. **Coverage / schema**: `view` checked; diagnostic `contact`; `offset_frames` ±240; `contact_role` / `seat_local` in schema.
6. **24fps refs**: animation_fps=delivery_fps=24; S1/S2/S3 MP4s + reports under private evidence.
7. **SPX-20**: hold tweens no longer drawn in the free/front pass without hand overs; joint-path hands tag `over` → `{prefix}_{hand_r|hand_l}_over`.
8. **SPX-21**: outfit-scoped part variants for sit/bend without a second outfit runtime.

## 24fps evidence (private)

| Shot | Run | Coverage | Contact / grip | MP4 |
|---|---|---|---|---|
| S1_HOOK | `R20261212T085712Z-971e0d` | PASS (hook, zoom) | n/a | `deliverables/S1_HOOK_24fps.mp4` |
| S2_GRAB | `R20261212T085816Z-2dbad9` | PASS (grab, hold, place) | grip lock **PASS 0.0px**; grab/place/carry approach edges fail 12px | `deliverables/S2_GRAB_24fps.mp4` |
| S3_WALK_SIT | `R20261212T090254Z-0c66b5` | A_walk/A_view PASS; **A_sit realized_not_visible** | seat contact **PASS** | `deliverables/S3_WALK_SIT_24fps.mp4` |

## ND vs engine (remaining fails)

| Symptom | Blame |
|---|---|
| Missing thigh/shin/foot/hand/jaw SVGs in katulu_rig2 | **ND** (importer documents; candidate blocks approval) |
| A_sit `realized_not_visible` despite seat contact PASS | **ND** — sit joints + root move landmarks; no separate leg drawings to show lean |
| S2 grab/place contact >12px on approach/release frames | **timing/tolerance** (hold lock is 0.0); re-check after SPX-19 without world-coord grip workarounds |
| Empty source eyes/mouths in rig2 package | **ND** — engine refuses empty registration; diagnostic non-empty staged for evidence only |
| Suit/turtleneck seated coat skirts still labcoat art | **ND / SPX-21 data** — engine contract ready; GrokBot must fill `outfits.*.views.*.variants` |
| Construction QA absent | **series rules** |
