# Composition Gate — animation-quality-foundation

- HEAD_SHA: `0f8cdeeab7715828c6037141f233ce027d4c319f` (substantive; tip may include docs SHA sync)
- Date: 2026-12-12
- Verdict: CLEAR

## Event
A prop hold / pose action must produce a visible, correctly targeted on-screen change that review can verify — without false PASS when metadata or assignment is incomplete.

## Hop chain
Prop-Event (plan/timeline) → Frame-State (`frame_state` / `prop_states`) → Pose (`pose_actor` matrices) → Prop-Placement (`prop_place` / hide→hold tween) → Compositing (`compose_svg` + per-hand `lift_hand_over`) → Visibility (`_event_visibility` / exclusive `on_target_share`) → Review (`action_coverage` + `construction.json` + `animqa` annotations)

## Simulations
| Case | Intended | Composed | Result |
|------|----------|----------|--------|
| 1 event, N actors | Change assigned exclusively to target actor; overlap contested → no PASS | Exclusive mask vs other posed boxes; ambiguous → share < ON_TARGET_MIN | pass |
| invalid / missing | Missing frame_meta / landmarks → not_evaluated; never geometric PASS | animqa staging + construction fail closed / not_evaluated | pass |
| 2 consumers / crash | Immutable run preserved; animqa writes annotations sibling; rerender seeds parent without mutating it | Default out_dir outside run; seed copies into new run only | pass |

## Flags
| Tag | Severity | Hops | Why local review missed it | Fix |
|-----|----------|------|----------------------------|-----|
| (none open) | | | | |

## Skip reason
n/a
