# Depth-assisted cel plates

Use a filmset recipe with the following top-level entries.

```json
{
  "look": "cel",
  "cel": {
    "ink": "242332",
    "ramp": ["252532","454755","6c7584","96a3b2","b9c9d0","e1e4dc","fff7e2"],
    "saturation": 1.15,
    "strength": 0.82,
    "width": 1.0
  }
}
```

All cel parameters are optional. Supply 3–16 RRGGBB tones from dark to light. Width scales with resolution (0.5–2), strength controls ink opacity (0–1) and saturation scales local chroma (0–2). The neutral palette and ink above are defaults. Legacy natural and toon recipes keep their own rendering.

Guided smoothing precedes a fixed soft-stepped luminance ramp and chroma restoration. Thin luminance and log-depth edges are inked before compositing. The front layer keeps its original depth test. This changes neither geometry nor actors. For cached plates call filmsets.layers(rgb, depth, plane_mm, "cel", options) with the original 16-bit depth pass (65535 = 100 m). Avoid processing the same plate twice. Fixed mapping avoids frame-specific normalization but there is no temporal stabilization. Check moving cameras for shimmer.
