# Issue #15 — efficiency & reuse epic (design stub)

**Status:** NOT_STARTED. Registry in `storypipe.efficiency.design.EFFICIENCY_ISSUES`.

## Scope

- Content-addressed cache hit/miss counts per stage in `trace.jsonl`
- Run-level `efficiency_report.json` beside `production_report.md`
- No agent/LLM token accounting (out of engine scope)

## Child issues

| Issue | Deliverable |
|------:|-------------|
| #13 | Shot-level splice on rerender |
| #14 | Draft preview tier |
| #15 | Aggregate metrics + reuse policy documentation |

## Acceptance (future)

`compare <runA> <runB>` exports `cache_reuse_ratio` when lineage parent is known.

Epic remains **BLOCKED** until #13/#14 contracts are implemented behind feature flags.