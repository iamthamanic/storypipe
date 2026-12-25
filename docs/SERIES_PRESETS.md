# Series presets 1.0

A preset is portable data. Keep the JSON in the series repository. Run
`storypipe contract schema series_preset --json` to inspect the installed contract.
The following synthetic example uses the defaults for unspecified values.

```json
{
  "schema_version": "1.0",
  "id": "ink_portrait",
  "version": "1.0.0",
  "requires": ["part_rig", "svg_2d"],
  "modules": {"auto_blink": true, "transition_fx": false},
  "profiles": {
    "production": {"id": "portrait", "version": "1.0.0",
      "settings": {"format": {"width": 1080, "height": 1920}}},
    "style": {"id": "ink", "version": "2.0.0",
      "settings": {"captions": {"color": "#fffaff"}}},
    "animation": {"id": "quiet", "version": "1.0.0",
      "settings": {"blink": {"interval_frames": 48}}},
    "render": {"id": "delivery", "version": "1.0.0",
      "settings": {"encode": {"crf": 18}}}
  }
}
```

Save the example as preset.json. Bind into a fresh output file for review.

```sh
python -m storypipe.presets storypipe.project.json preset.json candidate.json
```

Use the reviewed candidate as storypipe.project.json in an isolated series checkout with its library.
Inspect `storypipe contract capabilities --project . --json` and run preflight before production.
The loader combines engine defaults, profile settings and explicit project values in that order.
Objects merge recursively and arrays replace. A project can mask every preset setting.
When migrating an existing project, remove duplicate sections from the candidate only after verifying equality.
Changing the preset file alone has no effect on a bound project. Bump each edited profile version and the
bundle version and rebind explicitly. Version history belongs to source control.

| Profile | Runtime sections |
|---|---|
| production | format, timing, safe_area |
| style | captions |
| animation | character_requirements, blink mapped to director.blink |
| render | encode, director excluding blink |
| audio (optional) | loudness |
| quality (optional) | review_checklist |

Metadata such as the drawing palette, asset recipes, duration class or physics notes has no executable behavior.
The optional physics and asset_generation entries accept metadata and empty settings only.
Tools, registry paths, approval state and voice policy remain outside the preset.
Static capabilities describe engine features. Local binaries and asset availability need separate checks.

Module switches apply after project overrides. Disabling auto_blink suppresses generated blinks.
Disabling transition_fx clears automatic transition effects. Explicit shot events remain intact.
Unknown switches and disabled required modules fail at load. No providers are contacted.
Adjust safe areas, shot layouts, camera and assets when changing dimensions.

The bound source and digest travel in inputs/files/storypipe.project.json. The run additionally writes
inputs/resolved_preset.json with profile versions, module switches, effective sections and digests.
The source digest detects edits to embedded data. It does not authenticate the author.
Reproduce with the same engine commit, snapshot, media and runtime. Unbound projects retain the original
loader behavior and produce no extra record. Unversioned prototype bundles use their original section owners,
including cinematography for director. New bundles use schema 1.0.

Run `python -m pytest -q tests/test_series_presets.py tests/test_contract.py` from the engine checkout.
