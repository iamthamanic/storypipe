---
name: storypipe-podclip
description: Turn podcast or TTRPG video recordings into StoryPipe splitscreen or cartoon shorts via the unified `storypipe clip` CLI bridge to podclip. Use for video ingest, highlight scoring, source_edit cutting, speaker mapping, and podclip-to-storypipe exports.
---

# StoryPipe + Podclip (`storypipe clip`)

`podclip` stays a separate repository so StoryPipe's core render engine stays 100% deterministic and LLM-free. Use the unified CLI bridge `storypipe clip ...` for day-to-day workflows (Option A).

## Bridge Setup & Check
```bash
storypipe clip --status --json
# If podclip lives in its own venv:
export PODCLIP_BIN=/path/to/podclip/.venv/bin/podclip
```
Discovery order: `PODCLIP_BIN` → in-process `podclip.cli` import → `podclip` on `PATH`. Missing podclip fails closed with `PODCLIP_MISSING` (exit 1).

## End-to-End Podcast → Short Workflow
1. **Analyze & score candidates:**
   ```bash
   storypipe clip analyze <episode.mp4> --out <manifest.json> --series-repo <series-repo> --llm-mode agent
   ```
   - `--llm-mode agent` exits with code `2` and writes JSON prompts under `agent_tasks/prompts/`. Answer them in `agent_tasks/responses/` and re-run the exact command.
   - Check progress with `storypipe clip agent-status <agent_dir>`.
2. **Export into the series repo (`splitscreen` or `cartoon`):**
   ```bash
   storypipe clip export --mode storypipe --storypipe-mode splitscreen --series-repo <series-repo>
   # Or full-frame cartoon reusing original WAV takes (no TTS):
   storypipe clip export --mode storypipe --storypipe-mode cartoon --series-repo <series-repo>
   ```
   Outputs: per-line WAVs, `episode.plan.json`, and `scene_brief.json`.
3. **Configure splitscreen in the series repo (`storypipe.project.json` + plan):**
   - `mode: "splitscreen"`
   - `source_media` (hashed raw video; keep large `library/media/episode.mp4` gitignored)
   - `source_edit` cut list preserving **original stereo audio** (no TTS)
   - `layout.regions` (`cartoon` + `source_video` + `seam`)
   - `speaker_turns`, `speaker_badge`, optional `region_camera` and `encode.phone`
   - Mark GM/narrator roles `offscreen: true` when no avatar is on screen (requires StoryPipe `dd20fa4+` so `preflight` guards `speaker=None`).
4. **Validate & produce with `storypipe-produce` flow:**
   ```bash
   storypipe contract validate --json --project <series-repo> <plan.json>
   storypipe preflight --json --mode splitscreen --project <series-repo> <plan.json>
   storypipe preview --json --mode splitscreen --local-only --project <series-repo> <plan.json>
   storypipe produce --json --mode splitscreen --local-only --project <series-repo> <plan.json>
   ```

## Common Gotchas
- **Fonts & German umlauts:** Use `Arial Bold.ttf` or `Inter-VariableFont_opsz,wght.ttf` so `speaker_badge` and captions never show tofu boxes.
- **Podclip tests:** Pass `STORYPIPE_ROOT=/path/to/storypipe` when running podclip pytest so schema checks resolve locally.
- **Homebrew `ffmpeg` without `libass`:** Only breaks podclip's standalone `video_clip` render tests; StoryPipe renders captions with Pillow and is unaffected.
- **Verify `audio/video` visually & by duration:** Check `transcript_wer` note carefully on noisy multi-speaker comedy audio — original stereo stays authoritative.
- **Never commit large raw MP4s, `runs/`, or `cache/`** into the series repository.
