# StoryPipe 0.5.1 — Animation Quality Foundation delivery report (consolidated)

**Branch:** `feat/animation-quality-foundation` (Draft PR #1, no merge)  
**Base:** `a02ed70ea76fec99ae585b7274380d124e2ce483` (StoryPipe 0.5.0)  
**Compared with:** `fix/0.5.1` @ `f7682c0c4c7cb2445d9dedb1acbd85ad68e07d51` (OpenToonz evaluation side branch, not merged)  
**Engine commit of all evidence runs below:** `57da32e7ca49f1751b4dc4cef82769708ae17611` (git_dirty = false in every `environment.json`)  
**Date:** 2026-12-12

## Architecture decision

StoryPipe stays the primary engine. OpenToonz is not integrated productively; the OTZ proof of concept is a reference only.
No Meshy / Three.js integration this milestone. The separate performance audit (`storypipe-perf-audit`) was only read, never
written.

## Consolidation vs fix/0.5.1 (`f7682c0`)

`f7682c0` is two engine fixes + two regression tests on top of 0.5.0. It was compared diff by diff; nothing was merged or
cherry-picked wholesale.

| Topic | This branch before | f7682c0 | Consolidated tip | Why |
|-------|--------------------|---------|------------------|-----|
| hide → hold | tween from the **layout spot** (`prop_place` returned it for `hidden`) | no tween; appears in the hand | **Adopted f7682c0 semantics** in `interact.prop_states` | a tween from an invisible place shows a flight from the layout spot; a visible prop still tweens from where it is |
| release / throw / drop / place of a hidden prop | silently started at the layout spot | `PROP_STATE` only if `prop_place` reaches a state without `from` | **`PROP_STATE` at state resolution** (fails on the first affected frame, any camera) + `prop_place` raises for `hidden` / missing `from` | fail closed instead of an invented origin |
| correct_target region | static box ∪ posed hand anchors (±36 px), exclusive assignment on box overlaps | static box (+15 %) ∪ target rendered alone on the black frame rect, `L > 0`, 2 px dilation | **Figure alpha**: the target's own elements cut from the already composed frame, transparent canvas, `alpha > 0`, both compared frames, actors drawn in front subtracted, 2 px dilation; posed-box exclusive only as logged fallback | see measurements below |
| Insert-cut repro test (full `Production`) | — | `test_rehold_hidden_prop_at_insert_cut_renders` | **Ported** | real production path |
| Tight body box + pointing arm (full `Production`) | — | `test_visible_hand_outside_the_static_body_box_is_on_target` | **Ported**, plus asserts `on_target_method` and the recorded mask cost | Benchmark F pattern |
| Version bump / CHANGELOG / DEVELOPMENT_LOG text | own | own | own text, f7682c0 facts folded in | no duplicate release notes |

**Rejected from f7682c0:** the solo mask as written. It renders the actor on the frame's `#000` rect and thresholds luminance,
so black outlines, dark hair or clothing count as "no geometry" (the fixture puppet's pointing arm is pure `#000`:
`test_figure_alpha_counts_black_figure_pixels` shows > 40 lost pixels). It also renders a second full compose per state and
ignores occlusion, and the static box is still unioned in (background around the body counts as target).

**Rejected from this branch's earlier tip:** the posed-box exclusive rule as the primary check. On two overlapping actors it
scores the target's own change and a neighbour's change both at ≈ 0.50 (the threshold), i.e. it cannot tell them apart:

| Case (fixture, two overlapping actors, front actor drawn last) | figure alpha (tip) | posed-box exclusive |
|------|------|------|
| target points (own change) | **0.981** | 0.500 |
| neighbour points, scored for the target | **0.239** | 0.500 |

Comparison criteria (brief §2):

| Criterion | Box (static / posed) | f7682c0 solo luminance | Tip figure alpha |
|-----------|----------------------|------------------------|------------------|
| Outstretched hands | posed anchors ± pad: approximate | yes | yes (actual pixels) |
| Overlaps | exclusive rule ties at 0.5 | target pixels win; neighbours' pixels inside the target silhouette count | occluders in front subtracted per frame |
| Visible figure geometry | box includes background | loses black / dark pixels | alpha: every drawn pixel |
| Occlusion | no | no | yes (draw order) |
| Motion revealing background | only if inside box | yes (both states) | yes (both states) |
| Perspective / tilt / foreshortening | box only | yes | yes (same camera + tilt chain) |
| FP risk (other actor's change counted) | high on overlaps | medium (box union) | low (dilation 2 px only) |
| FN risk (own change missed) | hands outside box / anchor pad | dark pixels | none seen on fixtures or production |
| Extra render time | ~0 | 1 compose + 1 raster per state | 1 raster per state + 1 per overlapping front actor (pose reused) |

## Tier 2 on the immutable handoff package (supersedes the evidence below for EP001 r4 and Benchmark F)

Package: private `katulu-series` branch `handoff/grokbuild-r4` (`4c358f2`), `handoff/grokbuild_r4_2026-12-12/`, cloned outside
this repo. `MANIFEST.sha256`: **657 / 657 hashes OK**. Series library = `katulu-series@2a1d50d` (`git archive`). Parents =
copies of the frozen run dirs `001/R20261211T211608Z-24b397` (EP001 r4) and `BENCH_F/R20261211T210836Z-9c2f55`; their cache
entries copied from the package `frame_cache/` (package originals untouched). Engine = detached worktree at `d071aa3`
(engine code identical to `57da32e`; every child `environment.json`: `git_commit d071aa3…`, `git_dirty false`), venv without
faster-whisper. Command: `rerender <parent> --stage render --current-inputs`.

One environment deviation, recorded, not hidden: the caption font path in the project is Linux-only
(`/usr/share/fonts/…/Inter-VariableFont_opsz,wght.ttf`); macOS cannot create it (SIP). The project copy points at
`~/Library/Fonts/Inter-VariableFont_opsz,wght.ttf`, **same SHA-256 `0be2399e…`** as the run's renderer identity. The frame
cache key contains the font *path*, so cached PNGs cannot be hit here; every frame was re-rasterised and compared to the
package PNGs by decoded pixels. Because the project file changed, the engine recompiled the timeline from the seeded
voice/align (`timeline_reuse: recompile (inputs changed: [project])`).

| | Benchmark F | EP001 r4 |
|---|---|---|
| child run | `BENCH_F/R20261212T005315Z-1bf149` | `001/R20261212T005332Z-1db4a2` |
| timeline.json / alignment.json / plan.json vs parent | identical / identical / identical | identical / identical / identical |
| audio/mix.wav | max 1 LSB (16-bit) difference: FFmpeg 8.0.1 here vs 7.1.6 in the run (loudnorm) | **bit-identical** |
| speech models | none installed; review transcript `not_evaluated` | same |
| frames pixel-identical to package PNGs | **204 / 204** | 391 / 502 content frames (9 / 14 shots fully) |
| coverage parent → tip | 17 visible, 3 off_target, 1 not_visible → **20 visible, 0 off_target, 1 not_visible** | 65 visible → 65 visible (no item changed) |
| items changed | F01.a1, a2, a3: off_target → **realized_visible** (on_target 0.0 → 1.0, `figure_alpha`) | none |
| F02.a6 | **realized_not_visible**, not forced (cause below) | — |
| figure masks | 82 rasters, 1.90 s, 0 fallbacks | 322 rasters, 6.74 s, 0 fallbacks |

**Which EP001 frame differences are engine changes.** Every frame's composed SVG was hashed with 0.5.0 (`a02ed70`) and the
tip on the same plan + timeline (`svg_hashes.py`, no rasterisation):

| Shots | SVG 0.5.0 vs tip | pixels vs package | Cause |
|---|---|---|---|
| B09_S01 (31 frames), B10_S01 (17 frames) | **differ** in exactly those frames | differ in exactly those frames | intended: per-hand over-layer (fingers in front of the bottle, `B09_B10_pkg_vs_tip.png`) |
| B02_S01 (79), B03_S01 (22 of 59), B05_S01 (10 of 24) | identical | differ | identical SVG, different raster: **79 + 22 + 10 = 111 frames**, exactly the handoff's "111 of 502 SVG-text frames do not re-render bit-identically" (price list, screens, stamp). Package PNGs stay the reference. |
| other 8 shots | identical | identical | — |

So on real production data the tip changes exactly the two multi-prop shots and nothing else.

**Original B05 insert (hide → hold at the insert cut).** The pre-workaround plan was reconstructed from the package's
`001r4.plan.json` (only `bank_app`: `held_by` Katulu's right hand instead of `at/scale/z foreground`, and
`hold:katulu_1:right_hand` instead of `show` at the `insert_low` cut). On the package plan + timeline:
0.5.0 → **`KeyError: 'from'`** (r4 crash reproduced); `fix/0.5.1` → renders; tip → renders
(`001/R20261212T005429Z-b46746`): frame 247 `bank_app` hidden, frame 248 (first insert frame) `held` with **no tween**,
frame 258 (cut to `cu`) hidden again; coverage 65/65 visible. Both props sit in the same hand, so the phone back covers the
lower half of the app screen (`B05_original_insert_tip.png`): per contract, but the plan should also hide `phone_back` for
the insert (authoring, not engine).

**Not possible model-free here:** 0.5.0 and `fix/0.5.1` cannot rerender these parents without speech tools: they have no
seeding path, so `rerender` runs the align stage and fails with `RHUBARB_MISSING`. Their Benchmark F control is the package's
own Linux replay (`tests/benchF_coverage_051.json`: 0.5.0 = 3 off_target, 0.5.1 = 0, F02.a6 not_visible), which the tip
matches item for item.

Evidence (private, not in git): `../storypipe-evidence-0.5.1/handoff_r4/` (analysis JSON per run, SVG hash tables, the three
comparison sheets, the scripts). Engine findings from the package, carried into later milestones: the frame key contains the
font path rather than only its hash (FR-029), and the handoff's `tokenizers=[REDACTED]` redaction false positive (fixed in 0.6).

## Earlier evidence (0.5.0-built parents, before the package arrived)

**Package status (at that time):** the frozen r4 run directories (`/workspace/katulu-series/runs/...`) were not delivered to this machine
(searched `~/Downloads`, `/tmp`, `/private/tmp`, Desktop, `storypipe-perf-audit`). What exists: the series inputs
(`001r4.plan.json`, `BENCH_F.plan.json`, library, registry, the 13 imported r4 voice takes) and complete 0.5.0 runs of EP001 r4
with those takes in `storypipe-perf-audit/series/runs/001_PERFFULL/`. Evidence was produced in a scratch copy
`/tmp/sp051-evidence/series` (perf-audit copy of katulu-series `25c5b8f`; the perf audit's own tree was not touched).
Summaries, coverage JSON and review crops: `../storypipe-evidence-0.5.1/` (sibling of the repo, not in git; private art).

Engines: tip = this branch's venv, which has **no faster-whisper installed** (so its runs cannot have used a speech model);
0.5.0 and f7682c0 = the perf-audit venv (with aligner, cache hits).

### Benchmark F (voices rebound to the imported r4 takes; same line texts as EP001 r4)

Parent produced with 0.5.0 (`BENCH_F/R20261212T004159Z-d8c685`), then `rerender --stage render` (tip: voice/align/compile
seeded from the parent).

| Engine | Run | visible | off_target | not_visible | F01.a1 / a2 / a3 on_target_share | F02.a6 |
|--------|-----|---------|------------|-------------|------|------|
| 0.5.0 | `R20261212T004159Z-d8c685` | 17 | **3** | 1 | 0.0 / 0.0 / 0.0 | not_visible |
| f7682c0 | `R20261212T004242Z-c29970` | 20 | 0 | 1 | 1.0 / 1.0 / 1.0 | not_visible |
| tip | `R20261212T004226Z-a225be` | **20** | **0** | **1** | **1.0 / 1.0 / 1.0** (`figure_alpha`) | **not_visible** |

0.5.0 reproduces r4 exactly. The OTZ report's claim (F01.a1–a3 → realized_visible, F02.a6 stays not_visible) is reproduced on
the consolidated code. F02.a6 was **not** forced: its changed_ratio is 0.0 at every sample frame. Root cause (new finding):
`frame_state` resolves overlapping events of one channel in plan-list order (last wins). The line-start `fake_sincerity`
expression (frames 67–130) is listed after `manic_joy_extreme` (word 5, frames 99–130), so it overrides the extreme expression
for its whole window. Not changed in this milestone (it would change existing renders); fix options are in "Remaining gaps".

### EP001 r4 (parent `001_PERFFULL/R20261211T234840Z-7efd75`, 0.5.0, imported r4 takes)

`rerender --stage render` on the tip → `R20261212T004306Z-390a18` (seeded voice/align/compile, timeline reused).

| | 0.5.0 parent | tip |
|-|-----|-----|
| Coverage items | 63 visible, 2 not_visible | 63 visible, 2 not_visible (unchanged) |
| not_visible items | B01.a7s, B08.a4 (both `sfx` audibility) | same |
| on_target_share changes | — | 18 events rose to 1.0 (lowest before: B06_S01 #4 = 0.079, B01_S01 #2 = 0.626, B09_S01 #0 = 0.56); none below 0.8 |
| Frames vs parent | — | 11 shots identical; B09 (31 frames), B10 (17 frames) changed |

B09/B10 hold a blood bag (left hand) and the medicine bottle (right hand). On 0.5.0 all hand over-layers were lifted once
after the first held prop, so the bottle covered the right hand's fingers (bottle floats, no visible hand). On the tip each
hand's fingers are lifted after that hand's props and are in front of the bottle. Frame review: layering is now correct; the
finger glyph sits mid-label, slightly detached from the sleeve, which is grip-point / glyph art (series data), not engine.
Needs a human look (`b09_wide.png`).

### Hide → hold on the original insert + multi-prop layering

The original pre-workaround B05 plan was not preserved (series history is squashed). It was **reconstructed** from the r4
report and the generator comment: `bank_app` and `phone_back` both `held_by` Katulu's right hand, `hide bank_app` at L007
start, `hold:katulu_1:right_hand` at the `insert_low` cut (word 1), `hide` at word 4. Applied with `rerender --stage render
--current-inputs` (voice/align seeded, timeline recompiled because the episode hash changed).

| Engine | Result |
|--------|--------|
| 0.5.0 | **fails** `INTERNAL KeyError: 'from'` (same crash as r4 `R20261211T210758Z-084ca8`) |
| f7682c0 | renders; in the insert the phone back covers the grip fingers (phones float) |
| tip (`R20261212T004357Z-53e60a`) | renders; frame 248 (first insert frame): `bank_app` `held`, **no tween**; fingers in front of the topmost held prop; coverage 63/2 unchanged |

Frame review (`b05orig_strip.png`, `b05_f768_vs_tip.png`): no fly-in from the layout spot. The two props in one hand stack in
props-list order, so the phone back covers the lower half of the app screen. Deterministic and per contract, but it does not
read as one phone; the plan would also need `hide phone_back` during the insert. Authoring / human review, not an engine fix.

### Runtime cost of the figure masks (measured, same machine)

| Run | figure rasters | mask seconds | `action_coverage_visible` step |
|-----|----------------|--------------|--------------------------------|
| BENCH_F | 82 | 1.79 s | 9.70 s (0.5.0) → 9.93 s (tip) |
| EP001 r4 | 322 | 5.60 s | 27.35 s (0.5.0) → 30.88 s (tip), +13 % |
| EP001 original B05 | 320 | 6.27 s | — |
| fallbacks | 0 | | |

Recorded per run in `review/action_coverage.json` → `on_target_check` and the trace metric `COVERAGE_FIGURE_MASKS`.

## Gates

| Gate | Result |
|------|--------|
| Tier 1 pytest (fixtures, no speech models), `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib` | **137 passed** (55 s) on `57da32e` |
| Tier 2 model-free render on the immutable handoff package (frozen r4 / F parents) | **PASS**: timeline/alignment/plan identical, F01.a1–a3 fixed, F02.a6 honest fail, only B09/B10 changed by the engine; caveats: font path, 111 text-raster frames, 1-LSB mix on F (FFmpeg version) |
| Tier 3 full E2E with Qwen3-TTS | **not run** (Qwen3 not available; voices are the imported r4 takes) |
| Human visual review | **pending_human** — nothing in `visual_review` was written |

## Remaining gaps (honest)

- Frozen r4 run dirs: now verified on this machine (see "Tier 2 on the immutable handoff package").
- Original B05 plan is a reconstruction (two fields of the package plan); the real one may differ.
- F02.a6: same-channel overlap resolution is list order, not start time. Options for a later release: resolve by
  `(start_frame, index)` (changes existing renders, needs a contract note) or a validate-time warning when a later-listed event
  fully covers an earlier one. Data fix today: list the line-start expression before the word event.
- Two props in one hand: order is props-list order; no per-prop z within a hand.
- Grip glyph placement on the medicine bottle (B09/B10) needs a human look.
- From the earlier AQF round (unchanged): no prop landmarks in frame_meta, no automatic off-peg correction, no contour
  spacing solver, no per-frame dynamic hand–prop checks, no side-by-side PNG sheets in `compare`.

## Roadmap after 0.5.1

Documented only, not implemented: `docs/CAPABILITY_MATRIX.md` → "Roadmap after 0.5.1" (variable exposures, independent
head/body views, timing/overlap keys, arcs and breakdowns, grip anchors and contact phases, improved rigs, primary/secondary
passes, Three.js raster after asset prototype acceptance), each on the existing pose / clip / timeline / review subsystems.

## Explicitly not done

OpenToonz integration, mesh / IK, Meshy / Three.js / Blender, PyPI, merge to `main`, changes to `otz`, new episodes or
KATULU art edits, writes into the perf-audit tree.

## Commit refs

- Base: `a02ed70ea76fec99ae585b7274380d124e2ce483`
- Compared: `fix/0.5.1` @ `f7682c0c4c7cb2445d9dedb1acbd85ad68e07d51`
- Previous tip: `f100279`
- Consolidation (engine + tests): `57da32e7ca49f1751b4dc4cef82769708ae17611`
- Docs / report: the commit that adds this file version
