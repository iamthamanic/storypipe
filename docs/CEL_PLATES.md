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

## Moving-camera extension

Set cel.contour from 0 (unchanged) to 1 (strong structural strokes). This is independent of fine-line strength. The following explicit Python passes are optional for a static, horizontal set. The one-frame filmsets CLI does not infer a light or a receiver.

1. Construct storypipe.cel.tracking.Camera(frame, (width,height)) from each filmset pose. Use camera-axis depth in **mm**, with a 36 mm horizontal sensor and no roll.
2. Before layers(), use stabilize(camera,z,rgb,neighbors) on prefiltered RGB. Neighbors are (other_camera, other_z, other_rgb) triplets, e.g. two frames on either side from the same uncut shot. Use original plates only. Reprojection rejects inconsistent depths, weights RGB differences and cannot track moving geometry. Supply the original encoded 16-bit depth to layers().
3. For an upright camera-facing sprite supply its frame-sized alpha as L, world-space foot XYZ and height in mm. cast_mask(camera,z,alpha,foot,height,run,opacity) returns a coverage image. run gives the horizontal X,Z displacement of the top of the shadow in mm. Composite shadow tint on the plate before contact, sprite and foreground. Flat ground only. Edge-on projections are singular. This is an art-directed silhouette, without bounce light or physical self-shadow.
4. registered() also supports diagnostics. Compare only valid pixels. Residuals include real view-dependent lighting and aliasing.
