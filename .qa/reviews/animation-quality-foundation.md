# Review Ticket — animation-quality-foundation

- BASE_SHA: `a02ed70ea76fec99ae585b7274380d124e2ce483`
- HEAD_SHA: (pre-closeout corrections; see tip after commit)
- Date: 2026-12-12
- Prior independent review: CHANGES_REQUESTED @ `d7024ab`
- Prior tip reviewed: `4f05c4f`
- Verdict: **ACCEPT** (after pre-closeout corrections)

## Checklist
- [x] SHA-scoped diff vs acceptance Intent
- [x] test-gate / pytest PASS (126)
- [x] composition-gate CLEAR (Prop-Event→…→Review)
- [x] No scope creep into OTZ / Three.js / main
- [x] P0 tests now fail closed on unchanged box / fake on_target / min(props)-only layering
- [x] animqa does not mutate immutable runs
- [x] construction fail-closed (no `or True`)
- [x] Tier-2 blocker documented honestly (no full E2E claim)

## Severity triage
| Severity | Item | Status |
|----------|------|--------|
| Critical | Weak P0 tests | fixed |
| Critical | animqa KeyError / invented FPS / mutate run | fixed |
| Important | Exclusive on-target + pose reuse | fixed |
| Important | Real onion/diff diagnostics | fixed |
| Minor | Capability matrix wording | updated |

## Notes
Python CLI package — composition gate exercised on the Prop→Review hop chain (not N-actor UI fan-out). No worker/outbox path → Bugbot P-06 N/A.
