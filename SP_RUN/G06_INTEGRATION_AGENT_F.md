# G06 integration — Agent F audit pack (NOT self-approve)

**Date:** 2026-12-17 (updated after spatial green)  
**Branch HEAD:** `1bdfe6d7cc5adbb4df98f09c72b8ab54998f60b0` — `fix(g06): align behind-body IK with VTK torso and restore honest sweep`  
**Prior integration merge:** `449fcef31711b742727ac4313c06e2cd0389b9b4`  
**Stale G05 / review ZIP pin:** `8439a358b5ea3de8e1b2206a2cfdd55871fcdf9f`

**Overall status:** **NOT READY_FOR_REVIEW** — spatial automated gates **green** @ `1bdfe6d`; **grip frozen 6/15** (re-freeze running); G05 record stale; **no** nine-video / ChatGPT pack @ current HEAD.

### Delta @ `1bdfe6d` (spatial)

| Suite | @ `449fcef` | @ `1bdfe6d` |
|-------|-------------|-------------|
| `test_g06_visual_regression.py` (8 tests) | FAIL wrist return | **PASS** |
| `test_ten_stage_and_occlusion_geometry_invariants` | FAIL `wrist_flex` 86–142° | **PASS** |
| `test_g06_gates_red.py` | PASS 7/7 | **PASS 7/7** |
| F-WRIST-NUDGE / F-AABB-vs-MESH mitigations | lateral nudge + analytic half-space | VTK torso AABB + pole-only tuck; back quat removed |

`storypipe hand-gates` **g00–g04** @ `1bdfe6d`: **PASS** (`--allow-dirty`). **g05**: **BLOCKED** `engine_sha=8439a358 ≠ 1bdfe6d`.

---

## 1. Merge / integration

| Step | Result |
|------|--------|
| `fix/g06-grip-quality` into `fix/g06-honest-motion` | **Done** — merge commit `449fcef`, clean auto-merge |
| Agent C modules | `grip_contact_metrics.py`, `power_grip_fit.py`, `test_g06_grip_quality_agent_c.py`, g02cd_freeze VTK SDF refactor |

---

## 2. Automated test matrix @ `449fcef`

`DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib` for all runs.

| Suite | Result | Notes |
|-------|--------|-------|
| `tests/test_hand_integration_gates_g00.py` … `g04.py` | **PASS** | 77-collected run included these |
| `tests/test_hand_integration_gates_g05.py` | **PASS** | pytest (mock/stub portable record) |
| `storypipe hand-gates --gate g00` … `g04` | **PASS** | `--allow-dirty` |
| `storypipe hand-gates --gate g05` | **BLOCKED** | stale record: `engine_sha=8439a358` ≠ `449fcef` |
| `tests/test_g06_gates_red.py` (`g06_mandatory`) | **PASS 7/7** | VTK full-timeline mesh, no flank occluder |
| `tests/test_g06_visual_regression.py` | **FAIL 1/8** | see below |
| `tests/test_g06_grip_quality_agent_c.py` | **PASS 8/8** | ~16 min incl. VTK engine fit; frozen bundle RED tests still pass (6/15) |
| `test_live_threejs_behind_body_occlusion_pixels` | **PASS** | f19 pixels |
| `test_g06_behind_body_elbow_continuity_and_analytic_overlap_cap` | **PASS** | elbow + analytic overlap |
| `tests/test_spatial_hand_arm.py` (full) | **FAIL 1** | `test_ten_stage_and_occlusion_geometry_invariants` |

### Documented FAILs (do not loosen thresholds)

1. **`test_g06_behind_body_full_timeline_no_torso_or_table_penetration`** — VTK torso/table mesh: **PASS**; extra invariant **FAIL**: wrist return `math.dist(front₀, front₋₁) = 0.214 m` **>** 0.08 m cap (`test_g06_visual_regression.py:76`). End pose `[-0.188, 0.114, -0.069]` vs start `[-0.01, 0.11, 0.05]`.

2. **`test_ten_stage_and_occlusion_geometry_invariants`** — behind-body job frames **16–34**: `within_limits=False`, **`wrist_flex` 86–142°** (limit band ~85°). Mesh RED gates do not assert this; spatial contract does.

---

## 3. Grip metrics (frozen `g02cd_work` — **OPEN**)

Target: **≥11/15** regions within **2.0 mm** shell; palm outside gap **≤2.0 mm**.

| Side | Regions /15 | Palm outside gap (mm) | Max penetration (mm) |
|------|-------------|------------------------|----------------------|
| right | **6** | **20.265** | 0.446 |
| left | **6** | **16.833** | 0.445 |

Engine `power_grip_fit` merged; frozen `g02cd_work` **not yet rebuilt** @ `1bdfe6d` → production quota unchanged **6/15**.

**Re-freeze (2026-12-17):** `g02cd_freeze.py` restarted (prior agent run **aborted** ~18 min). Job PID **72945** @ `03:44` local; VTK mesh SDF sweep on `d48.5` in progress (>35 min CPU — Nelder–Mead + OIH grid per side). Log: `/tmp/g02cd_freeze_1bdfe6d.log`. **Do not** self-PASS when complete — read `contact_metrics_15region` and human PNGs.

**Note:** `test_engine_power_grip_fit_respects_penetration_cap` can **PASS** `evaluate_power_grip_quality` on **inscribed cylinder** SDF (no `prop_glb`); freeze evaluates on **watertight prop mesh** — quota may differ; honest BLOCKED if mesh fit cannot reach 11/15.

---

## 4. Nine-video re-render & ZIPs

**Skipped** — full automated checklist not green (spatial FAILs, G05 stale, grip &lt;11/15).

| Artifact | Path | SHA / pin |
|----------|------|-----------|
| Last private GrokBot pack | `~/storypipe-private/evidence-hand-integration/GROKBOT_REVIEW_8439a358.zip` | `4518191daaec5e42fb43cc953be12262779e7f6668ed06e4f3abf942359066d8` |
| G05 record | `~/storypipe-private/evidence-hand-integration/g05/result.json` | `@ 8439a358` |
| Local QA unpack (reference) | `SP_RUN/G06_QA_8439a358_unpacked/` | not current HEAD |
| Prior candidate zip (stale) | `~/Downloads/storypipe/g06_candidate_17_12_2026_23:50.zip` | pre-integration |

**No new** `~/Downloads/storypipe/…` ChatGPT standalone pack @ `449fcef`.

---

## 5. Agent F — audit flags (remaining risk)

| ID | Risk | Severity | Action |
|----|------|----------|--------|
| **F-WRIST-NUDGE** | Authored **wrist lateral nudge** up to **66 mm** on tuck frames **f18–f20** (`spatial_scene._solve_behind_body_frame_with_subbeat`) to clear **analytic torso AABB** while VTK mesh gates stay green. | **HIGH** | Decide if this is forbidden “data-only teleport” vs allowed IK target authoring. Correlates with **wrist return FAIL** and **wrist_flex** limit violations. |
| **F-AABB-vs-MESH** | Torso guard uses **`.qa/fixtures/g06/torso_vertices.json` AABB**; VTK uses vertex cloud; render uses rig meshes — **three bodies**. Nudge satisfies AABB, not necessarily human-visible anatomical truth. | **HIGH** | Unify collision source for IK, VTK, pixels (Agent A §2.1). |
| **F-RETURN-POSE** | Return path does not close to front wrist within **80 mm**; may read as “arm stuck behind” in video. | **MEDIUM** | Motion/B: extend flank return through f35 without nudge creep. |
| **F-WRIST-FLEX** | **15 frames** exceed `wrist_flex` limit during behind/flank/return. | **MEDIUM** | Limit policy vs. motion tradeoff; not covered by RED mandatory set. |
| **F-GRIP-QUOTA** | Frozen bundle **6/15**; Agent C code present but **no g02cd rebuild**. | **BLOCKING** for G06 human track | Re-freeze after `fit_power_grip_cylinder` + human PNG review. |
| **F-G05-STALE** | Review ZIP and g05 pin still **8439a358**. | **BLOCKING** for “ready” hand-gates | `build_grokbot_review_package.py` only after spatial + grip green. |
| **F-ENGINE-FIT-TEST** | `test_engine_power_grip_fit_respects_penetration_cap` **PASS** @ ~16 min — refit can satisfy Agent C evaluator on engine path; **does not** upgrade frozen `g02cd_work` without rebuild. | **LOW** | CI timing / gate whether slow test runs every PR. |

**Explicit non-claims:** No G06 PASS, no G07, no issue close, no threshold loosen.

---

## 6. Verify commands

```bash
cd ~/Desktop/arsvivai/2-DEV-PROJEKTE/storypipe
git checkout fix/g06-honest-motion   # @ 449fcef after merge
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib
uv run pytest tests/test_g06_gates_red.py -q
uv run pytest tests/test_g06_visual_regression.py -q
uv run pytest tests/test_spatial_hand_arm.py::test_ten_stage_and_occlusion_geometry_invariants -q
uv run storypipe hand-gates --gate g05 --allow-dirty --json
```