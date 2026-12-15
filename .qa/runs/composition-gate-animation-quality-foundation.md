# Composition Gate — animation-quality-foundation (0.5.1 consolidation)

- HEAD_SHA (engine + tests): `57da32e7ca49f1751b4dc4cef82769708ae17611`
- Previous gate: `bdea9c7fb34f3e994818a53eecda4a2daad8c5a9`
- Date: 2026-12-12
- Verdict: CLEAR (engine); visual review pending_human

## Event
A prop hold / pose action must produce a visible, correctly targeted on-screen change that review can verify — without false PASS when metadata or assignment is incomplete, and without inventing a prop origin.

## Hop chain
Prop-Event (plan/timeline) → Frame-State (`frame_state` / `prop_states`: hidden→hold no tween, hidden→release/throw/drop/place `PROP_STATE`) → Pose (`pose_actor`) → Prop-Placement (`prop_place`, raises for hidden / missing origin) → Compositing (`compose_svg` + per-hand `lift_hand_over`, `layers_out` ownership) → Visibility (`_event_visibility` → `coverage.figure_states` + `figure_on_target_share`; posed-box exclusive only as logged fallback) → Review (`action_coverage` incl. `on_target_method`, `on_target_check`)

## Simulations
| Case | Intended | Composed | Result |
|------|----------|----------|--------|
| visible prop grabbed | tween from its real spot into the hand | `tween.from = layout`, monotone approach (test) | pass |
| hidden prop held at an insert cut | appears in the hand on the first held frame | no tween; real EP001 B05 reconstruction renders (0.5.0: KeyError) | pass |
| hidden prop released / thrown / dropped / placed | fail closed | `PROP_STATE` at state resolution | pass |
| 1 event, 2 overlapping actors | own change on target, neighbour's change off target | figure alpha 0.981 vs 0.239 (box rule: 0.500 / 0.500) | pass |
| dark / black figure pixels | count as geometry | alpha mask keeps the #000 arm (luminance mask loses it) | pass |
| motion revealing background | counted for the target | counterfactual frame's figure included | pass |
| real Benchmark F | F01.a1–a3 visible, F02.a6 honest not_visible | 20 / 0 / 1 (0.5.0: 17 / 3 / 1) | pass |
| mask render failure | no silent PASS | fallback recorded (`COVERAGE_MASK_FALLBACK`, method field) | pass (0 fallbacks on real runs) |

## Flags
| Tag | Severity | Hops | Why local review missed it | Fix |
|-----|----------|------|----------------------------|-----|
| same-channel overlap = list order | medium | Frame-State | events overlap legitimately; last-listed wins | documented (F02.a6); later release or validate warning |
| two props in one hand | low | Compositing | props-list order is the only z within a hand | documented; authoring (hide one during the insert) |

## Skip reason
n/a
