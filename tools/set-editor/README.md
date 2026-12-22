# Offline set editor

Build with Node 20+ in this directory using npm install then npm run build. Open StoryPipe-Set.html locally in Chrome with WebGL 2. Load an opaque, static GLB room and add self-contained GLB props. Coordinates are Y-up millimetres, floor-centered on each model, positive Z toward the front. X/Z drag translates the selected prop. Height sets uniform scale. Yaw is in degrees. The yellow marker is at the origin.

Save one or more views. Update a view with Ersetzen after changing the camera. Save set.json to persist transforms and cameras. On reopening, select the same GLBs before loading set.json. They are matched by SHA-256. Export rebuilds all saved views, or the current one when none is saved. Local GLBs are never uploaded. Keep JSON files private.

Process the paired 1440 × 960 WebGL passes with the installed engine:

```bash
python -m storypipe.cel.sets plates.json style.json output
```

See docs/STILL_PLATES.md for the style format. Use a new destination. The importer produces draft library views, linear camera depth in 16-bit PNG, marks.json, and static PNG and SVG backgrounds. The foreground is an RGBA depth cutout for a single upright actor (--foot X Y Z, --height mm, --facing degrees). Recalculate for a different mark. Missing rig angles must be provided explicitly. The current consumer can select front, profile and three-quarter views from the camera bearing, with rear views requiring matching drawings.

Movable props export separately from the clean background with their own depth and transparent PNG. The assembled snapshot resolves nearest surfaces and uses the raster library only when such props exist. Re-export after changes. No animation, physical contact solving, automatic layout, transparency, compressed GLBs or hidden-surface reconstruction. Large models and many views can exceed browser memory.

Project preflight defaults to capability_policy=strict. verified_availability is an explicit opt-in for existing camera, costume and pose capabilities only. The report lists them separately without modifying a library status. Draft assets, substitutions, missing capabilities and voice blockers remain blocking for final readiness.
