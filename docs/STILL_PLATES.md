# 2D still authoring

Use a matched pair from any renderer. The still step has no Blender or browser dependency.

```bash
python -m storypipe.cel.still color.png depth.png style.json new-view
```

Color is an opaque sRGB image of the set alone. Depth is single channel 16-bit PNG. Encode positive camera-axis distance in metres as round(65535 * min(1,distance/100)). Reserve 65535 for the far plane. Both buffers must use the same camera and resolution, top row first. With Three.js, convert view-space negative Z to positive distance. Raw nonlinear WebGL depth is incompatible. The existing hand viewer is independent of this command.

Optional offline capture with storypipe.filmsets uses a filmset recipe with capture set to "albedo" and look set to "natural". This bypasses lighting for opaque Principled GLB base color, leaving the GLB untouched. Use the resulting uncomposited back and depth PNGs. Default capture remains "lit".

Example style.json

```json
{"tones":["242431","526475","97aaa9","e3ebdb"],"levels":[60,132,205],"accent":["183153","5298bf","7adced"],"channel":"blue","ink":"262436"}
```

Levels separate neutral luminance bands. The dominant channel selects a single accent ramp. At most 64 total colors, RRGGBB. Depth and luminance guide flat fills, short screen-space shading and lines. Flecks are replaced by nearest surviving regions. The vector pass traces pixel boundaries with even-odd holes and simplifies contours. It does not infer objects. The largest fill is the base. Other paths overlap slightly to reduce seams. SVG edges approximate the source. Inspect thin features and compare byte sizes before selecting a format.

Register either back.png or back.svg as the back layer of a draft library view. Match the viewBox to the original dimensions. Keep actors, foreground holdouts and projected shadows separate. This does not perform scrolling, temporal tracking or multi-layer reconstruction. Repeated outputs should be checked with pinned dependencies.
