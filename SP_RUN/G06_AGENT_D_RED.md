# G06 Agent D — RED gate protocol @ 8439a358

**Branch:** `fix/g06-gates-red-only` (worktree `../storypipe-g06-red-only`)  
**Engine pin under test:** `8439a358b5ea3de8e1b2206a2cfdd55871fcdf9f`  
**Motion:** NOT fixed on this branch — tests only.

## QA inputs (01-GrokBuild.md)

Source: `~/Downloads/storypipe/G06_QA_8439a358/01-GrokBuild.md` (same metrics as private ZIP `GROKBOT_REVIEW_8439a358.zip`).

| Finding (documented) | Frames | Peak |
|---|---|---|
| G04 right table penetration | f044, f045 | **6.86 mm**, 1.46 mm |
| Ten-stage release table | f114–f116 | 0.15 / **6.86** / 2.54 mm |
| Behind-body mantle penetration | f017–f021, f025–f028 | f019: **184** hand pts in torso, 37 mm |
| Behind-body return | f035 | wrist **235 mm** short vs front |
| Test-only flank occluder | f019 pixel pass | `behind_body_right_flank_occluder` in job + `app.js` |
| Empty HOME manifest pytest | review package | four skips + `/nonexistent` fallback → **exit 0** |

Unpacked ZIP (local): `SP_RUN/G06_QA_8439a358_unpacked/spatial_hand_arm/spatial_acceptance_report.json` — 120+120+36 frames, full `frame_metrics` sidecars.

## Commands (prove RED)

```bash
cd ../storypipe-g06-red-only
export STORYPIPE_GRIP_BUNDLE="$HOME/storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work"
export PYTHONPATH=src
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib

# Mandatory RED suite (expect failures on 8439a358 before B/C motion fix)
../storypipe/.venv/bin/python -m pytest tests/test_g06_gates_red.py -v --tb=short
echo "exit=$?"   # must be non-zero

# Empty HOME must BLOCK/FAIL, never skip→0
HOME= ../storypipe/.venv/bin/python -m pytest tests/test_g06_gates_red.py -m g06_mandatory -q
echo "exit=$?"   # must be non-zero

# CLI mesh preflight
../storypipe/.venv/bin/python -c "
from storypipe.procedural import gate_check as gc
import os
os.environ['HOME']=''
os.environ.pop('STORYPIPE_GRIP_BUNDLE', None)
r=gc.check_g06_mesh_environment()
print(r.status, r.exit_code, r.reasons)
"
# expect BLOCKED, exit_code != 0
```

## Failing assertions on 8439a358 (2025-12-17 run)

| Test | Expected on 8439a358 | Observed |
|---|---|---|
| `test_red_no_test_only_flank_occluder_geometry` | **FAIL** | `job.scene.character.behind_body_right_flank_occluder`, `app.js` hook |
| `test_red_g04_both_hands_all_48_frames_table_mesh_clearance` | **FAIL** | `f044 release hand/table -6.857 mm` (matches 6.86 mm QA) |
| `test_red_ten_stage_full_timeline_approach_close_release_mesh` | guard (GREEN on live job at pin; RED on frozen 4573f7e7 QA CSV) | PASS on regenerated job |
| `test_red_behind_body_full_timeline_real_torso_mesh_no_penetration` | FAIL if torso verts > 0 | PASS (mesh-safe sweep; flank cheat caught by occluder test) |
| `test_red_empty_home_blocks_mesh_environment` | **PASS** | BLOCKED |
| `test_red_empty_home_g06_red_pytest_suite_exits_nonzero` | **PASS** | subprocess exit 1 |
| `test_qa_zip_metrics_targets_documented` | **PASS** | live f044 reproduces ≤ -6 mm |

Pytest summary at pin: **2 failed, 5 passed** (exit code 1).

## Files added

- `tests/test_g06_gates_red.py` — mandatory gates (`g06_mandatory` marker)
- `src/storypipe/procedural/spatial_mesh_qc.py` — `preflight_mesh_qc_environment`, `find_forbidden_test_geometry`
- `src/storypipe/procedural/gate_check.py` — `check_g06_mesh_environment()` fail-closed before human G06

## Coordination

- Agents B/C: motion fixes target GREEN on this branch; do **not** loosen assertions here.
- Human G06 / G07 remain BLOCKED; no self-approval.