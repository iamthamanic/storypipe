# Animation Quality Suite (`storypipe animqa`)

Backend-independent diagnostics over a finished StoryPipe run. Emits evidence for humans; **never** grants artistic approval.

## Usage

```bash
storypipe animqa <run> --project <series> --json
storypipe animqa <run> --landmarks landmarks.json --contacts contacts.json
storypipe animqa <runA> --compare <runB> --json
storypipe animqa <run> --contact-sheet
storypipe animqa <run> --out /path/to/outdir   # optional; default is outside the run
```

## Outputs (immutable runs)

Finished runs must not be mutated (would invalidate `run_manifest.json`). Default outputs:

`runs/<episode>/annotations/<run_id>/animqa/`

| File | Content |
|------|---------|
| `animqa.json` | Machine-readable report |
| `animqa.md` | Short human summary |
| `onion/onion_*.png` | Real onion-skin overlays (prev/curr tinted) |
| `onion/diff_*.png` | Silhouette / frame absolute diffs |
| `animqa_contact.png` | Optional keyframe sheet from review/cache frames |

## Modules

1. **Frame inspector** — frame index, animation vs delivery FPS from real sources only (`timeline.fps` / `frames.json` / `environment` format — never invent delivery fps), shot/cut bounds (active cut among multiple inserts), identical **file** vs identical **decoded pixel** groups.
2. **Onion / off-peg** — consecutive pairs + real PNG overlays; landmark alignment stays `not_evaluated` until anchors exist. No automatic off-peg correction.
3. **Motion / spacing** — paths, distances, velocity/acceleration, jump warnings from landmarks (string or int JSON keys). Missing → `not_evaluated` (no invented joints). No contour-spacing solver.
4. **Contact points** — optional phases; can be derived from prop `hold:` events when hand+prop landmarks exist (prop landmarks are often absent in `frame_meta`).
5. **Staging / visibility** — geometric checks using **actual** frame width/height (not hardcoded 1080×1920); crop notes for hands/props/bottom edge. Missing `frame_meta` → `not_evaluated` (no geometric PASS).
6. **Table/hip/sit/foot** — measured only when landmark names exist; else `not_evaluated`.
7. **Regression compare** — wraps `compare` plus shot-duration and finding deltas.

## Frame metadata

Producers persist `review/frame_meta.json` at render (bodies, hands, landmarks from pose matrices, resolution, fps). Animqa reads that file; if absent, staging stays `not_evaluated`.

## Landmark / contact JSON (optional)

```json
{"12": {"head": [540, 400], "right_hand": [700, 900]}}
```

```json
{"hold_cup": {"anchors": {"a": "right_hand", "b": "cup_grip"}, "max_sep_px": 12,
  "samples": [{"frame": 40, "a": [700, 900], "b": [702, 905]}]}}
```

## Relationship to OpenToonz / raster backends

`animqa` only needs a timeline and optional frame PNGs / landmark files. OTZ or Three.js pipelines can feed the same contract later without SVG-specific code paths.
