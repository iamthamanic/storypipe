# StoryPipe Production Modes (0.9.0)

StoryPipe supports two first-class production modes inside one consolidated engine. Series content (characters, palettes, backgrounds, episode plans) stays in each series repository; the engine provides the mode plumbing.

## Available Modes

Inspect modes anytime via:

```bash
storypipe modes
storypipe modes --json
```

### 1. `cartoon` (default)
- **Use case:** Scripted full-frame 2D or hybrid cartoon episodes (e.g. Katulu-style series).
- **Pipeline:** `episode.plan.json` -> TTS / Rhubarb alignment -> frame-accurate timeline -> SVG/PNG rig composition (optional 3D GLB filmsets/plates, procedural hands, MotionLib inline FK poses) -> FFmpeg MP4 + QA.
- **Typical format:** `1080x1920` (or `1920x1080`), `24/24` fps.
- **Opt-in:** Default when no split-screen config is present, or explicitly `"mode": "cartoon"` in `storypipe.project.json`, the episode plan, or `--mode cartoon`.

### 2. `splitscreen`
- **Use case:** Podcast-to-cartoon shorts pairing original live video and original stereo audio with a synchronized cartoon region (e.g. **Podclip -> StoryPipe** workflows such as VMD).
- **Pipeline:** Hashed `source_media` -> `source_edit` cut list (original stereo preserved) -> named `layout.regions` (`cartoon` + `source_video` + seam) -> `speaker_badge` captions -> `painted_parts`, SVG/PNG detach paths, `region_camera`, `speaker_turns`, `shimmer`, `rhythm`, optional `encode.phone`.
- **Typical format:** `1080x1920`, `25/25` fps.
- **Opt-in:** Explicitly `"mode": "splitscreen"` (requires `layout.regions` in `storypipe.project.json` or `source_edit` in the plan), or backwards-compatibly inferred when `features.splitscreen.enabled: true`, `layout.regions`, or `source_edit` is configured.
- **Full split-screen reference:** see [`docs/SPLITSCREEN.md`](SPLITSCREEN.md).

## Mode Precedence & Fail-Closed Checks

Resolution order:
1. CLI `--mode <cartoon|splitscreen>`
2. Plan `"mode"`
3. Project `storypipe.project.json` `"mode"`
4. Backwards-compatible inference (`splitscreen` if split-screen config present, else `cartoon`)

Fail-closed errors:
- `INVALID_MODE` — unknown mode name
- `MODE_CONFLICT` — e.g. `mode: "cartoon"` paired with `features.splitscreen.enabled: true` (or `mode: "splitscreen"` with `enabled: false`)
- `MODE_REQUIREMENT` — explicit `mode: "splitscreen"` with neither `layout.regions` nor `source_edit` configured

## Podclip Integration (Unified CLI)

`podclip` stays a separate repository so StoryPipe's core engine remains 100% deterministic and LLM-free, while `storypipe clip ...` delegates directly to `podclip` for a single-CLI workflow:

```bash
# Verify bridge discovery (env PODCLIP_BIN, Python import, or PATH)
storypipe clip --status --json

# Optional: point to a separate podclip virtualenv
export PODCLIP_BIN=/path/to/podclip/.venv/bin/podclip

# Analyze, score, and export straight into a series repository
storypipe clip analyze episode.mp4 --out manifest.json --series-repo ../vmd-series
storypipe clip export --mode storypipe --storypipe-mode splitscreen --series-repo ../vmd-series
```

`storypipe clip export` emits:
- per-line WAV takes (for `cartoon` / TTS-free alignment),
- `episode.plan.json` (ready for StoryPipe validation & rendering), and
- `scene_brief.json` (GM scene context, props, characters, visual beats).

For split-screen shorts, pair the exported plan with `mode: "splitscreen"`, `source_media`, `source_edit`, and `layout.regions` inside the series repository (e.g. `vmd-series`).
