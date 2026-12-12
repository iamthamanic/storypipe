# Test environment inventory (Animation Quality Foundation)

Three test tiers. Do **not** claim a lower tier as full E2E with real speech models.

## Tier 1 — Unit / regression (generic fixtures)

| Item | Status in this agent environment |
|------|----------------------------------|
| StoryPipe source + `uv` + pytest | Available (`feat/animation-quality-foundation` worktree) |
| Generic fixture series (`tests/conftest.py`) | Available |
| FFmpeg / ffprobe | Available (Homebrew) |
| Cairo (for cairosvg) | Available (Homebrew `cairo`; use `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib` if needed) |
| Qwen3-TTS / Kokoro models | **Not installed** (not required for Tier 1) |
| faster-whisper weights | **Not installed** (tests stub aligner via `no_ml`) |
| Rhubarb binary | Not on the default PATH; the perf-audit `tools/` copy was used for Tier 2 |
| Result | `pytest` Tier 1: 137 passed (see AQF report) |

## Tier 2 — Render / integration with EP001 r4 production data

Goal: re-render / compare using existing voice WAVs + alignment / timeline without regenerating speech.

| Artifact | Needed | Found here |
|----------|--------|------------|
| Private `katulu-series` checkout | Yes | Shallow clone to `/tmp` for inspection only — **not** in public storypipe |
| `episodes/001r4.plan.json` | Yes | Present in series repo |
| `inputs_r4/001/*.wav` + hashes | Yes | Present (13 lines) |
| Immutable reference **run dir** (`runs/001/...` with `timeline.json`, `alignment.json`, `plan.json`, `utterances.json`, `inputs/`, `frames.json`, `review/`) | Yes | **Missing** from the shallow series clone (`runs/` not in repo tree) |
| Content-addressed `cache/` for that run | Helpful | Missing |
| Series `library/` + registry matching r4 asset hashes | Yes | Present in series clone |
| Engine wheel / commit used for r4 (`a02ed70` / 0.5.0) | Baseline | Available as branch base |

### Commands that avoid re-voice (when a full run exists)

| Command | Voice synth? | Use for Tier 2 |
|---------|--------------|----------------|
| `inspect` / `diagnose` / `compare` | No | Yes |
| `review` / `animqa` | No | Yes (needs timeline + optional frames) |
| `rerender <run> --stage render` (or mix/encode) | No if parent has utterances+alignment+timeline — seeds those stages (model-free) | Preferred |
| `rerender --stage voice` / full `produce` | Yes | Tier 3 |
| `replay` | Re-executes pipeline (may hit voice/align unless caches identical) | Only with cold-cache policy understood |

**Model-free seed (0.5.1):** when `rerender` forces only post-compile stages and the parent run contains `utterances.json`, `alignment.json`, and `timeline.json`, Production hydrates voice/align/compile from the parent, expands shortened voice refs from the registry for provenance, verifies WAV hashes (fail closed), and sets review transcript status to `not_evaluated` (Whisper is not invoked). Tier-1 fixture E2E covers produce → `rerender --stage render`. With `--current-inputs`, parent timeline is reused only when input hashes still match; otherwise compile re-runs. EP001 r4 package E2E remains Tier-2 blocked.

**Tier-2 status (2026-12-12):** the frozen r4 run directories are still not on this machine. Tier 2 was run instead on the
same real inputs: parents are complete 0.5.0 runs of EP001 r4 with the imported r4 voice takes
(`storypipe-perf-audit/series/runs/001_PERFFULL/R20261211T234840Z-7efd75`, copied into a scratch series) and a 0.5.0
Benchmark F run built from those takes; the tip re-rendered them model-free (its venv has no faster-whisper). Results, run ids
and caveats: `docs/reports/AQF_0.5.1.md` → "Real production evidence". Evidence bundle (private art, not in git):
`../storypipe-evidence-0.5.1/`.

**Rule:** never mutate the immutable r4 reference run; always create a new lineage run.

## Tier 3 — Full E2E with real speech models

Requires GrokBot’s production stack (Qwen3-TTS, Whisper, Rhubarb, models, caches). **Not set up in this environment.** Not a blocker for engine P0 fixes or animqa.

## Requested test package (for GrokBot)

If Tier 2 should run here without rebuilding models, please provide a **read-only tarball or sibling directory** (outside the public storypipe git tree) containing:

1. One complete EP001 r4 run directory, e.g. `R20261211T211608Z-24b397/` (or documented final3 id), with:
   - `plan.json`, `timeline.json`, `alignment.json`, `utterances.json`, `frames.json`
   - `voice/*.wav` (or paths resolvable via cache)
   - `inputs/` snapshot (`inputs.json` + `files/`)
   - `environment.json`, `run_manifest.json`, `trace.jsonl`
   - `review/` (optional but useful for animqa)
2. Matching `inputs_hashes.json` / asset versions from `environment.json`
3. Pointer to series commit (wanted: `2a1d50dde8e915068b536d442b8a31762c655c0d` — not present in current shallow tip `25c5b8f`)
4. Optional: content-addressed frame/voice cache slice for that run
5. Confirmation that no secrets are included

Do **not** commit this package into `iamthamanic/storypipe`.
