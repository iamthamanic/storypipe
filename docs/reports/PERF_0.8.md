# StoryPipe 0.8 performance: measurements and GO / NO-GO decisions (FR-028 to FR-032)

Machine: Apple M4 Pro (12 cores), macOS 26.3.1, Python 3.12.11, CairoSVG 2.9.1, Pillow 13.0.0, FFmpeg 8.0.1.
Workload: EP001 r4 from the immutable handoff package (frozen parent `001/R20261211T211608Z-24b397`, 13 shots, 512 frames,
290 unique, preview width 540), model-free `rerender --stage render --current-inputs` (voice / align seeded, Whisper absent,
transcript `not_evaluated`). Tool: `scripts/bench_pipeline.py` (3 repetitions per case, raw CSV next to this report in the
private evidence bundle `../storypipe-evidence-0.5.1/bench_*.csv`). The earlier perf audit (`storypipe-perf-audit/REPORT.md`,
0.5.0) was the baseline input: warm EP001 dominated by review (visibility ≈ 26 s + Whisper ≈ 28 s).

Note: `rerender --stage render` forces re-rasterising every frame by contract, so "warm" still renders 290 frames; a
plain warm `produce` reuses them from the frame cache.

## End-to-end (median wall seconds, 3 runs each)

| Engine | cold | warm | delta (one expression event changed) |
|---|---|---|---|
| 0.7.0 (`7b12162`), fork pool, no QA cache | 39.5 | **39.2** | — |
| 0.8 QA cache, fork pool (`67f8415`) | 40.6 | **13.4** | 22.3 (first run: 8 QA misses, 94 hits) |
| 0.8 final (`3f95903`, forkserver pool) | 41.0–41.6 (2 runs) | **13.4–14.0** | — |

Stage medians, 0.8 warm: render 8.1 s (forced), review 2.1 s (visibility 1.5 s, all 102 QA hits), rest ≈ 3 s.
0.7 warm: review 27.5 s (visibility 26.9 s). Warm wall time −66 %; cold +1 s (the QA key composes each sampled SVG once more).
Results are identical: cached `event_visibility` equals the computed one (test), coverage 65/65 unchanged on EP001.
Peak RSS of the bench process 216–254 MB (0.7: 220–247 MB); a child peak of ≈ 0.9 GB appears only when the 1080×1920
H.264 encode actually runs (x264). Under forkserver the render workers are not children of the bench process, so its CPU
column excludes them (wall time is the comparable figure).

## Decisions

| Candidate | Measurement | Decision |
|---|---|---|
| QA cache for the visibility counterfactual (FR-029) | warm EP001 39.2 s → 13.4 s; delta recomputes only changed jobs; corrupt entries recomputed | **GO** (implemented, `cache/qa/visibility`) |
| Frame cache integrity (FR-029) | truncated PNG was reused before; forced re-render could overwrite a reference with drifted text pixels (111 r4 frames) | **GO** (complete-PNG check, divergent bytes parked in `frames_diverged/`) |
| Font *path* in the frame key (FR-029) | identical font at another path misses every cached frame (handoff on macOS) | **NO-GO for now**: keying on the font hash would change every frame key and invalidate all existing caches; do it together with the next renderer-version bump |
| CairoSVG → resvg (FR-030) | 40 EP001 SVGs: resvg 31.6 ms vs 63.6 ms median per frame (incl. process start); max channel diff 146–201, up to 0.45 % of pixels > 16 on text frames, 0.14 % without text | **NO-GO**: not pixel-equivalent, extra binary; render is ≈ 20 % of cold time, so at most ≈ 4 s per EP001. CairoSVG stays the reference |
| ffmpeg image2 instead of Pillow → rawvideo pipe (FR-030) | 512 frames: 2.39 s vs 4.97 s median (3 runs); framemd5 of the decoded video identical | **GO** (implemented; encode cache key versioned) |
| Worker count (FR-030) | 80 frames: 1 → 3.35 s, 4 → 1.10 s, 8 → 0.70 s, 12 → 0.63 s | **NO-GO** to raise the default `min(8, cpus)`: +10 % for 50 % more workers and RAM |
| Persistent worker pool (FR-030) | pool start/stop ≈ 10 ms (fork), 47 ms (forkserver incl. server start), 69 ms (spawn) | **NO-GO** (≤ 0.2 s per episode) |
| Pool start method | a second fork pool in one multi-threaded process deadlocked at 0 % CPU (reproduced) | **GO forkserver** with the renderer preloaded: same wall time as fork (above) |
| Text to paths (FR-030) | SVG-text raster drift is the 111-frame cause; converting would need a derived asset per text drawing | **NO-GO in the engine**: series-side derived assets (originals and fonts kept) if the reference must be reproducible across machines |
| Layer / atlas / dirty-layer compositing (FR-031) | perf audit microbench: mouth-only bbox 11× on a synthetic frame; on EP001 the whole render is 8 s cold, 0 s on a normal warm produce | **NO-GO**: bounded gain (Amdahl ≤ 20 % of cold) versus masks, warp, tilt, captions, figure-alpha QA and drawing swaps that must stay exact |
| Draft / final review (FR-032) | draft skips visibility (≈ 27 s cold EP001) and Whisper (≈ 28 s per audit) | **GO** (`produce --draft`, every skipped check `not_evaluated`, never final) |
| Parallel review stages / GPU audio inference (FR-032) | review after the QA cache is 2 s warm; Whisper is not run model-free | **NO-GO** (no measured bottleneck left that it would remove) |

No speed-up is extrapolated to other episodes or machines.

## Rig 2.0 candidate (0.8.1 addendum)

Workload: private evidence `S2_GRAB` on `katulu_rig2` (60 anim / 120 delivery frames, preview 540), model-free produce with
`force_stages=("render",)`, render pool workers=1. Wall **2.306 s**, verify pass (`INTEGRATION_0.8.1.md`,
`~/storypipe-private/evidence-0.8.1-rig2/docs/perf_s2_rig2.json`). Not comparable 1:1 to EP001 (different shot count /
library); establishes a baseline for the more complex rig before art completion.
