---
name: storypipe-hand-gates
description: Build, verify, and audit StoryPipe's fail-closed G00–G07 3D hand-integration acceptance pipeline and GrokBot review packages. Use when touching procedural hands, grip-first bundles, spatial hand/arm IK, or hand-gates.
---

# StoryPipe Hand-Integration Gates (G00–G07)

The 3D hand pipeline (WebXR skinned hands + grip-first props + spatial shoulder-elbow-wrist IK) is strictly gated off the regular episode `produce` path until human approval at G06 unlocks G07.

## Build & Verify Commands
```bash
# Ensure experimental/procedural-hand-three/node_modules is a REAL directory (NOT a symlink!)
# Rebuild portable G02–G05 review ZIP pinned to current HEAD
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib PYTHONPATH=src \
  PATH="$HOME/.hermes/node/bin:$PATH" \
  python scripts/build_grokbot_review_package.py

# Fail-closed gate check (clean git tree required; do NOT pass --allow-dirty for final checks)
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib PYTHONPATH=src \
  python -m storypipe.cli hand-gates --mode ready --json
```

## Critical Gotchas
- **`node_modules` must be a real directory, not a symlink:** `experimental/procedural-hand-three/.gitignore` uses `node_modules/` (trailing slash), which ignores directories only. A symlink makes `git status --porcelain` dirty and causes `hand-gates --mode ready` to refuse with `dirty git tree`.
- **Clean HEAD pinning:** `g05` verifies the portable ZIP, `manifest.json`, and `SHA256SUMS.txt` against the exact current `HEAD`. Never reuse an older ZIP name or stale `package_inventory.json`.
- **Private bundle boundary:** Keep `g02cd_work`, review ZIPs, and renders under `~/storypipe-private/evidence-hand-integration/`. Never commit them to public repos.
- **CI vs local tests:** `@G06_MANDATORY` and live Three.js tests skip when `g02cd_work` is absent on empty-HOME CI runners (`HOME=/tmp/empty_ci`). Locally, run:
  ```bash
  pytest tests/test_hand_integration_gates_g05.py tests/test_grip_first_contract.py \
         tests/test_spatial_hand_arm.py tests/test_g06_engine_regressions.py -q
  ```
  Note: `test_engine_power_grip_fit_respects_penetration_cap` is heavy locally when `G02A` exists; exclude it only for fast iteration and state that explicitly.

## Mandatory Visual Inspection & Gate Integrity
- Visually inspect before reporting:
  - `g03_katulu_vs_phr03_side_by_side.png`
  - `g04_7phase_q34_sheet.png` & `g04_7phase_left_q34_sheet.png`
  - `contact_sheet_ten_stage_perspective.png` & `contact_sheet_behind_body_occlusion.png`
  - `OVERLAY_right_penetration_g02cd.png` & `OVERLAY_left_penetration_g02cd.png`
- **Never weaken test thresholds** (e.g. `test_spatial_hand_arm.py` palm-dot or behind-body pixel ratios) to turn red checks green; report exact measured values vs thresholds.
- **Gate ceiling:**
  - `g00–g05 PASS` ⇒ `aggregate.status = "READY_FOR_REVIEW"` (technical readiness only).
  - `g06` **must remain `WAITING_HUMAN`** until Ben's explicit sight-review sign-off.
  - `g07` **must remain `BLOCKED`** until G06 is approved (issue #11).
