# Split-screen productions (engine 0.9, optional)

The split-screen feature is off unless a series project or plan turns it on. Existing full-frame plans keep the 0.8 path.

Series content (characters, badge colours, block lists, crop positions) stays in the series project. The engine only
registers source media, cuts in source time, composites named regions, and draws speaker badges.

## Enable it

`storypipe.project.json`:

```json
{
  "format": {"width": 1080, "height": 1920, "animation_fps": 25, "delivery_fps": 25, "sample_rate": 48000},
  "features": {"splitscreen": {"enabled": true}},
  "layout": {
    "id": "split_vertical",
    "regions": {
      "top": {"x": 0, "y": 0, "w": 1080, "h": 960, "kind": "cartoon"},
      "bottom": {"x": 0, "y": 960, "w": 1080, "h": 960, "kind": "source_video"}
    },
    "seam": {"y": 958, "height": 4, "color": "#E6B84C"}
  },
  "source_edit": {"crossfade_ms": 180, "crossfade_curve": "triangle", "hold_ms": 600},
  "captions": {
    "style": "speaker_badge",
    "speakers": {
      "HOST": {"label": "HOST", "color": "#e67e22"},
      "GM": {"label": "GM", "color": "#3b82f6"}
    }
  }
}
```

Library manifest:

```json
"source_media": {
  "episode": {"path": "media/episode.mp4", "status": "approved", "description": "original episode picture and sound"}
}
```

Then `storypipe assets index`. Paths must stay inside the library root. A missing or changed file fails preflight.

## Plan (contract 3.8)

```json
{
  "schema_version": "3.8",
  "cast": {
    "HOST": {"rig": "host", "species": "human", "voice_profile": "host.en", "character": "host"},
    "GM": {"rig": "host", "species": "human", "voice_profile": "gm.en", "character": "host", "offscreen": true}
  },
  "source_edit": {
    "media": "episode",
    "crossfade_ms": 180,
    "hold_ms": 400,
    "blocks": [
      {"id": "B1", "source_in_s": 0.4, "source_out_s": 2.0,
       "crops": [{"at_s": 0.0, "x": 420, "y": 40, "w": 1080, "h": 960}]},
      {"id": "B2", "source_in_s": 3.0, "source_out_s": 4.6,
       "crops": [{"at_s": 0.0, "x": 200, "y": 40, "w": 1080, "h": 960},
                 {"at_s": 0.8, "x": 0, "y": 40, "w": 1080, "h": 960}]}
    ]
  }
}
```

`source_in_s` / `source_out_s` are authored timestamps in the source media, not output-time estimates. Blocks whose
source ranges touch (`out` of one equals `in` of the next) play through with no crossfade. Other joins use the configured
crossfade (default 180 ms) on both the original stereo audio and the live picture.

An `offscreen` role needs no actor in the block. On-screen mouths stay closed while that role speaks.

## Run

```
storypipe contract validate episodes/split.plan.json --project <series>
storypipe preflight episodes/split.plan.json --project <series>
storypipe produce episodes/split.plan.json --project <series> --local-only
```

The tests build a synthetic source clip with FFmpeg; real series media is not required to exercise the feature.

## Not in this release

Region camera push-in / Dutch (E6), composition cuts inside a line (E7), cartoon-only shot crossfades (E8), painted PNG
rigs (E10), anchored mosaic / shimmer (E11), event-started sequences and rhythm coupling (E12), phone encode + side-by-side
video (E14).
