# Issue #14 — draft preview render tier (design stub)

**Status:** NOT_STARTED. **`produce --preview` today = half-res final path; this issue adds an explicit tier registry.**

## Distinction

| Mechanism | Purpose |
|-----------|---------|
| `assets preview` | Single-asset raster for library QA |
| `storyboard preview` | Mid-frame storyboard per shot |
| `produce --preview` | Half-resolution traced run (existing) |
| **#14 draft tier** | Named tiers (`draft`, `review`, `final`) with skip rules for mix beds and caption burn-in |

## Proposed contract `storypipe.produce.preview_tier/0.1`

```json
{ "tier": "draft", "scale": 0.5, "skip_mix_bed": true, "burn_captions": false }
```

## Dependencies

Issue #13 splice reduces cost of iterative shot fixes; draft tier reduces cost before splice is needed.

**No human visual PASS implied.**