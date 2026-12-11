# StoryPipe engine development log (pre-production)

A short record of what was built or changed before any episode production, and why. Times are Europe/Berlin.

| # | Step | Why |
|---|---|---|
| 1 | Read the v4 handoff (canon, production system, asset contract, starter `storypipe.py`, compose and compile tools, EP001/EP041) | Spec. The starter only had static preview and synthetic timing, and `produce` was a stub |
| 2 | New src-layout package `storypipe` (uv, hatchling, MIT). Engine/series split: no canon or character data in the engine | The user wants a reusable, versioned CLI; series data lives in `/workspace/katulu-series` |
| 3 | util/errors/buildinfo: hashing, safe paths, schema-major gate, engine identity (version + git commit stamped into the wheel) | Provenance and fail-closed contracts |
| 4 | trace.py: trace.jsonl per run, production_log.md, `storypipe log` | User steering: built-in execution log |
| 5 | project.py, svgsafe.py, library.py (ported from the starter): content-versioned index, search, preview, contact sheet, fang/species validation, staging gate | Reuse the starter behaviour behind stable contracts |
| 6 | director, timeline, compose, render, audio, review, produce, cli | The real pipeline. Kokoro adapter, cache, loudnorm and ffprobe verification were ported from the earlier katulu build |
| 7 | align.py: faster-whisper word timestamps plus Rhubarb visemes. Fails closed on unmeasured words | Measured timing only. No amplitude or random mouths |
| 8 | Unit tests with a generic fixture series. End-to-end run with an import voice provider and a stubbed aligner | Tests in CI without ML models |
| 9 | Dev smoke on a scratch copy of the series (not a deliverable): first run caught missing `speedlines`, which failed closed as intended | Check fail-closed coverage |
| 10 | Fixed: frame cache dir creation for black frames; review crash on black frames; `</script>` test escape | Bugs found by tests/smoke |
| 11 | Removed the Whisper `initial_prompt` with the script text (Whisper then dropped "Interesting."). Added numeral normalisation ("5,000%" becomes "five thousand percent") | Real timing. Prompting with the script biases recognition |
| 12 | ECU/insert presets can allow head crop in review checks | ECU crops the head on purpose |
| 13 | User steering: production data contract v3 (JSON Schemas), `contract schema/capabilities/validate`, `import` (episode-v2, katulu-authoring-v1), `preflight`, speech-anchored events (expression/effect/camera_zoom/pose/cut_to_black), explicit caption word ranges, examples | One binding format owned by the engine. Other formats are converted, never rendered directly |
| 14 | Recorded the Whisper model revision and ctranslate2 version in the aligner identity | Determinism/provenance |
| 15 | Full-script dev smoke at 540p on the scratch copy (DEVFULL): verify pass, WER 0.023, 39.25 s. The output was discarded and is not a deliverable | Catch engine bugs before tagging. EP001 itself is produced only with the installed wheel |

Open: one earlier smoke run had a non-reproduced alignment failure on L005 (only 3/10 words measured). Re-runs measured
all words. It is kept as a known risk: alignment fails closed, so it can block but cannot corrupt output.
