# ND blockers for GrokBot (Rig 2.0 → native StoryPipe)

From series `rig2` @ `154012d` (v2.17.0-candidate). Engine tip on `feat/animation-quality-foundation` consumes what exists; these IDs block production-grade S1/S2/S3 / hybrid / outfit sit proof.

## Hard blockers seen in productive S1–S3 / MT runs

| ND | Why it blocks | Observed |
|---|---|---|
| **ND-13** | Grip centers / hand length across form changes | Improved vs placeholders when `grip_anchors_local` is filled (v2.12+); still need calibrated centers for every production grip shape/view |
| **ND-14** | Release / place hand sequence drawings | S2 place works in timeline; finger-open release readability weak without sequence drawings |
| **ND-11** | Sit pose + real chair seat_surface height | S3 `A_sit` = `realized_not_visible` (hip@chair:seat changes no pixels vs default) |
| **ND-12 / ND-21** | Head/body turn drawings (incl. in-betweens) | S3 view events need readable head/body turn art |
| **ND-10** | Walk phases readable front/back | S3 walk clip visible but weight-shift / plant clarity still partial |
| **ND-03..06** | Split arm/torso parts for real IK chains | Engine IK + hierarchies ready; missing part drawings in profile/back |
| **ND-05 / ND-15** | Elbow bend + foreshorten arm drawings | Bend picker ready; few angle drawings |
| **ND-17 / ND-22** | Jaw / EASY mouth extremes | `jaw_deg` + mouth_sets wired; impact mouths partial |
| **ND-16 / ND-20** | Hook extreme / smear drawings | S1 hook clip visible; extremes still composed poses |
| **ND-24** | Stable anatomical part IDs / grip anchors in all views | Required for construction QA (`no construction rules on rig`) |
| **SPX-21 data** | Outfit-specific sit/bend part variants | Engine contract ready (`outfits.*.views.*.variants`); **v2.17 has suit/turtleneck/labcoat swap layers but no authored seated variants yet** — suit sit still shows labcoat skirt until GrokBot fills variants (empty string to hide) |

## Engine gaps closed (no longer ND excuses)

| Was | Now |
|---|---|
| Joint anchors stuck at rest (GB “SPX-18”) | **SPX-19** — `anchors.part` ∈ joints follows posed matrix; authored `at` preferred |
| Prop over fingers during hold tween (GB “SPX-19”) | **SPX-20** — held tweens keep hand `_over` lift; joint-path `over` tagging |
| Outfit sit uses shared labcoat seated part (GB “SPX-20”) | **SPX-21** engine ready — waiting on asset `variants` tables |
| IK drops sx/sy/dx/dy; fold ignores limits | Fixed in `ik.py` |

Series may drop lasting `grip_counter` / `grip_lift` world-coord workarounds once S2 holds use `right_hand` again.

## Hybrid (phone / counter / chair)

| Need | Owner |
|---|---|
| Shared **px/m** honoured by Three.js PoC (job camera currently overridden per-asset fit) | asset / PoC bridge |
| Split furniture **front/back** occlusion layers registered in library for compose with `katulu_rig2` | GrokBot + series import |
| Calibrated contact IDs matching native `seat_surface` / `table_top` / grip names | asset metadata |

Engine contract: `docs/RIG2_NATIVE_CONTRACT.md`. Import: `storypipe import … --format katulu-rig2-library`. Private bridge: `~/storypipe-private/bridge/poc_bridge.py` (not in public git).

## Not blockers for engine RC

- ND-01, 02, 07–09, 18–19, 23: improve quality but did not fail S1/S2 pipeline verify.
- Independent hand library v1 present under `library/hands/independent_v1` (catalog); production selection/registration of glyphs remains series work.
- No further Meshy generations required for the hybrid PoC (existing GLBs reused).
