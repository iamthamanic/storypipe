# Hand integration acceptance gates (PH-G00 … PH-G07)

Binding design: `.qa/design/storypipe-hand-integration.md`.
Immutable pins + pre-fix tolerances: `.qa/acceptance/hand-integration-baseline.json`.

## Commands

```bash
# Single gate (exit 0 only on PASS)
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib uv run storypipe hand-gates --gate g00 --json

# Aggregate READY_FOR_REVIEW (technical g00–g05; visual external separate)
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib uv run storypipe hand-gates --mode ready --json

# Pytest entry for G00 + RED proofs + negative evidence rejection
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib uv run pytest tests/test_hand_integration_gates_g00.py -q
```

## Rules (fail closed)

- Missing pinned asset or hash mismatch → FAIL / BLOCKED (never silent).
- Required check SKIP → NOT READY.
- PASS without `raw_evidence` / `command` / `pytest_nodeids` → FAIL.
- Stale/manipulated artefact hash → FAIL.
- Bare `pass_flag_only` → FAIL.
- Test count alone never implies READY.
- GrokBot / human visual PASS is **separate** from technical READY (`visual_external_separate`).
- Do not loosen tolerances in the baseline JSON after a FAIL without explicit approval.

## Gate matrix

| Gate | Issue | Meaning |
|------|-------|---------|
| g00 | #4 | Pins, gate CLI, RED archive, negative evidence tests |
| g01 | #5 | Bone position+quaternion parity; prop GLB identity |
| g02 | #6 | Skinned mesh contact vs rendered prop |
| g03 | #7 | Katulu style / series bottle calibration |
| g04 | #8 | Motion phases + fixed camera |
| g05 | #9 | Reproducible candidate package → READY_FOR_REVIEW |
| g06 | #10 | Independent visual review + human approval |
| g07 | #11 | Production opt-in (only after g06) |

Evidence: `.qa/evidence/hand-integration/<gate>/` (public pointers) and
`~/storypipe-private/evidence-hand-integration/` (private media).
