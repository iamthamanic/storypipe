# Animation Quality Suite (`storypipe animqa`)

Backend-independent diagnostics over a finished StoryPipe run. Emits evidence for humans; **never** grants artistic approval.

## Usage

```bash
storypipe animqa <run> --project <series> --json
storypipe animqa <run> --landmarks landmarks.json --contacts contacts.json
storypipe animqa <runA> --compare <runB> --json
storypipe animqa <run> --contact-sheet
```

Outputs (default `<run>/review/`):

| File | Content |
|------|---------|
| `animqa.json` | Machine-readable report |
| `animqa.md` | Short human summary |
| `animqa_contact.png` | Optional keyframe sheet |

## Modules

1. **Frame inspector** — frame index, animation vs delivery FPS, shot/cut bounds, identical-pixel groups (holds are not auto-errors).
2. **Onion / off-peg plan** — consecutive frame pairs to overlay; landmark alignment is `not_evaluated` until anchors are supplied.
3. **Motion / spacing** — paths, spacing, jump warnings from optional landmarks JSON. Missing data → `not_evaluated` (no invented joints).
4. **Contact points** — optional contact phases with sample coordinates; incomplete → `not_evaluated`.
5. **Staging / visibility** — reuses geometric review checks; notes cropped hands/props when meta exists.
6. **Regression compare** — wraps `compare` plus shot-duration and finding deltas when both runs have `animqa.json`.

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
