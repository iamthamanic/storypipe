# Split-screen productions (engine 0.9, optional)

The split-screen feature is off unless a series project or plan turns it on. Existing full-frame plans keep the previous path.

Series content (characters, badge colours, block lists, crop positions) stays in the series project. The engine registers
source media, cuts in source time, composites named regions, and draws speaker badges.

## Enable it

`storypipe.project.json`:

```json
{
  "format": {"width": 1080, "height": 1920, "animation_fps": 25, "delivery_fps": 25, "sample_rate": 48000},
  "features": {"splitscreen": {"enabled": true}},
  "layout": {
    "id": "split_vertical",
    "regions": {
      "top": {"x": 0, "y": 0, "w": 1080, "h": 960, "kind": "cartoon", "canvas": [1240, 1100]},
      "bottom": {"x": 0, "y": 960, "w": 1080, "h": 960, "kind": "source_video"}
    },
    "seam": {"y": 958, "height": 4, "color": "#E6B84C"}
  },
  "source_edit": {"crossfade_ms": 180, "crossfade_curve": "triangle", "hold_ms": 600, "cartoon_crossfade_ms": 160},
  "encode": {"crf": 18, "preset": "medium", "audio_bitrate": "192k",
             "phone": {"crf": 23, "audio_bitrate": "128k"}},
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

Painted characters may use RGBA PNG for `angles.<view>.base`, `eyes`, `mouths`, and optional `layers`.
A multi-part painted rig sets `painted_parts.<view>.<part>`:

```json
"painted_parts": {
  "front": {
    "torso": {"art": "rigs/fig/torso.png", "pivot": [18, 46], "at": [100, 180], "z": 10},
    "arm": {"art": "rigs/fig/arm.png", "pivot": [2, 6], "at": [16, -20], "parent": "torso", "z": 20},
    "vest": {"art": "rigs/fig/vest.png", "pivot": [14, 12], "at": [0, -16], "parent": "torso", "z": 15, "detachable": true}
  }
},
"poses": {"arm_up": {"painted": {"arm": {"rot": -90}}}},
"painted_motion": {
  "torso": {"breathe_px": 3, "breathe_period": 20, "sway_deg": 2, "sway_period": 36},
  "arm": {"follow": "torso", "delay": 2, "gain": 0.5}
}
```

`at` is the rest position of the part pivot in the parent part's space. A clip key may include
`painted.<part> {dx, dy, rot, sx, sy, opacity, detach}`. When `detach` is true the part leaves the parent
and follows that path. `detach: true` with `dx=dy=0` keeps the part at its worn position; the flight is then
applied in rig space. Children of a detached part keep following it. The last flight stays in later shots and blocks
until a later clip key sets `detach: false`. `end: hold` carries the painted state the same way.
SVG skeleton rigs use clip key `detach` for outfit layers (`outfits.<name>.views.<view>.add[].name`) and named parts,
with the same worn-position, flight, stagger and persist rules. The rotation pivot is the bounding-box centre of the
part art, including `<path>` curves and arcs, or an explicit `pivot` on the outfit layer or `detach_pivots.<view>.<part>`.
After detach, the worn pose and actor placement stay at the detach frame while the flight continues.
Unused SVG posing is unchanged.
Anchors `{part, at}` follow the posed part matrix.

## Plan (contract 3.9)

```json
{
  "schema_version": "3.9",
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
       "crops": [{"at_s": 0.0, "x": 420, "y": 40, "w": 1080, "h": 960}]}
    ]
  },
  "blocks": [{
    "lines": [{
      "id": "L1", "speaker": "HOST", "text": "Look at this.",
      "speaker_turns": [
        {"speaker": "GM", "word_start": 0, "word_end": 1},
        {"speaker": "HOST", "word_start": 1, "word_end": 3}
      ]
    }],
    "shots": [{
      "id": "S1", "line_id": "L1", "camera": "wide",
      "transition": "crossfade", "transition_ms": 160,
      "region_camera": {
        "from": {"zoom": 1.04, "cx": 620, "cy": 550, "rot": -2.4},
        "to": {"zoom": 1.10, "cx": 620, "cy": 540, "rot": -0.8},
        "curve": "ease_in_out"
      },
      "cuts": [{"at": {"line_id": "L1", "edge": "word_start", "word_index": 1},
                "camera": "cu", "actors": ["h"], "transition_ms": 60}],
      "events": [
        {"at": {"line_id": "L1", "edge": "start"}, "channel": "overlay", "target": "h",
         "value": "mosaic", "anchor": "hip"},
        {"at": {"line_id": "L1", "edge": "start"}, "channel": "shimmer", "target": "h", "value": "streak",
         "duration_frames": 12},
        {"at": {"line_id": "L1", "edge": "start"}, "channel": "sequence", "target": "drip", "value": "start"},
        {"at": {"line_id": "L1", "edge": "start"}, "channel": "rhythm", "target": "h", "value": 1.75,
         "sfx": "heartbeat", "duration_frames": 40}
      ]
    }]
  }]
}
```

`source_in_s` / `source_out_s` are authored timestamps in the source media, not output-time estimates. Blocks whose
source ranges touch play through with no crossfade. Other joins use the configured audio/live crossfade.

An `offscreen` role needs no actor in the block. `speaker_turns` keep every other on-screen mouth closed.

## Run

```
storypipe contract validate episodes/split.plan.json --project <series>
storypipe preflight episodes/split.plan.json --project <series>
storypipe produce episodes/split.plan.json --project <series> --local-only
storypipe compare-video <runA> <runB-or-reference.mp4> --out review/sbs.mp4
```

The tests build a synthetic source clip with FFmpeg; real series media is not required to exercise the feature.

## Limits

- Painted part trees cover pivot, parent follow, detach flight and overlay anchors. SVG skeleton joint posing still needs SVG part ids.
- The older stacked-layer PNG path remains for rigs that only set `layers` and no `painted_parts`.
- Shimmer uses the cartoon figure against its corner background as the silhouette unless a later mask asset is added.
- Phone size depends on duration and CRF; the 20 MB / 62 s figure is a target, not a hard encode cap.
