# Offline GLB sets

Requires StoryPipe, Blender 4.3 with glTF and Cycles and a new output directory. Use local trusted static GLB 2.0 files with triangle meshes and embedded PNG/JPEG textures, no animations, skins, external resources or required extensions. The existing 256 MiB limit applies per file. No network service is invoked.

```json
{
  "schema":"storypipe.filmset/1","id":"interior","resolution":[1080,1920],
  "samples":16,"ambient":1,"sun":2.4,"look":"natural",
  "room":{"id":"room","file":"room.glb","height_mm":3100,"offset_mm":[0,-100,0],
          "yaw":0,"source":"original test room","license":"original","version":"1"},
  "props":[],"cutaway_nodes":[],"marks_mm":{"speaker":[0,0,0]},
  "shots":[
    {"id":"front","eye_mm":[0,1500,3500],"target_mm":[0,1200,0],"lens_mm":35},
    {"id":"slide","eye_mm":[-700,1500,3500],"end_eye_mm":[700,1500,3500],
     "target_mm":[0,1200,0],"frames":12}
  ]
}
```

Save beside the model as set.json. Update provenance, dimensions, floor and camera positions to match the actual set. Props use the same fields as room with unique IDs. Optional sha256 pins input bytes. Model paths are relative to the recipe. X right, Y up, Z toward the open front. Yaw is 0, 90, 180 or 270 degrees. After rotation the importer centres each model horizontally, puts its lowest point at zero, scales uniformly to total height and applies offset_mm. For a base plinth subtract its thickness from Y. Placement is explicit. No generated walls, collision solver or automatic walkable-floor detection.

```bash
python -m storypipe.filmsets set.json bundle
python -m storypipe.filmsets bundle candidate-library --with-library project/library
```

The first command produces a standalone draft library, input copies, job.json, set.json with node names, per-frame hidden walls and projected marks [x px,y px,axial depth mm], 16-bit depth PNGs scaled across 100 m, backgrounds and RGBA foregrounds. The second merges raster assets into a separate copy with a fresh index. Existing IDs and existing output folders are rejected. Keep the original bundle as provenance. No approval follows.

Select the background by id and shot view. Match output size to the project. Disable extra 2D parallax and compose at neutral 2D zoom for registered layers. Both raster sequences use shot_local=true, one image per internal frame, holding the final frame. Existing raster timing is unchanged by default. Camera motion interpolates eye and optional end_target_mm linearly. Shots use perspective with horizontal 36 mm sensor. Rendering is offline. No 2D rig retargeting is implied.

List only separately modelled wall node names in cutaway_nodes. The first mesh intersecting the centre sightline is hidden if listed, then the ray is retried. Visibility resets each frame. This cannot separate a fused wall or detect edge-only occlusion. Depth mattes cover a single camera-facing actor plane per frame at target distance or explicit shot plane_mm. Foreground pixels must be over 2 mm closer. Opaque geometry only, single-sample depth edges, no automatic multi-actor sorting. Natural retains materials. Toon is a posterisation and depth-edge postprocess, not a relighting or final art approval.
