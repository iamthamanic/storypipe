# Series presets v1

A series owns the authoring JSON and its assets. An engine install contains no series art.
Use an ID and a three-part version for the bundle and each profile. Combine profiles by
copying individual entries under profiles and bump the bundle version after any edit.

```json
{
  "id": "ink_short",
  "version": "1.0.0",
  "requires": ["svg_2d", "part_rig"],
  "profiles": {
    "production": {"id": "portrait", "version": "1.0.0", "settings": {"format": {"width": 1080, "height": 1920}}},
    "style": {"id": "ink", "version": "1.0.0", "settings": {"captions": {"color": "#fffaff"}}}
  }
}
```

Generate a candidate and inspect it before replacing the project configuration.

```sh
python -m storypipe.presets storypipe.project.json presets/ink_short.json candidate.json
```

The embedded copy and its SHA-256 travel with the project snapshot. Project.load merges
engine defaults, profile sections and finally explicit project overrides. Dictionaries
merge recursively. Lists replace. Remove redundant project overrides when adopting a
preset. Existing projects without presets keep their original behavior. A hash mismatch
blocks loading. The hash detects drift, it is not a signature. Keep the engine version
and asset snapshot for replay. Inspect contract capabilities for the active versions.

Production owns format, timing and safe_area. Style owns captions. Animation owns
character_requirements. Render owns encode. Cinematography owns director. Audio owns
loudness. Quality owns review_checklist. Physics and asset_generation are metadata only.
Metadata never activates providers. The requires list checks static engine features
(svg_2d, part_rig, captions, visemes, audio_mix), not installed binaries or scene readiness.
Run preflight before production. Optional offline tracing uses storypipe.vectorize.trace
with vtracer 1.0.0. No image generation occurs during replay.
