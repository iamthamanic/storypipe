# Issue #22 — agent-first studio overview (design stub)

**Status:** PARTIAL — review `ISSUE_MATRIX.md` + `summary.json` are informal prototypes; **no `inspect --agent-snapshot` CLI yet.**

## Goal

Agents and humans get a **single JSON read model** over existing artifacts: no new database, no invented progress, CLI fully functional when “studio” is absent.

## Proposed contract `storypipe.studio.agent_snapshot/0.1`

| Field | Type | Source |
|-------|------|--------|
| `project_root` | string | `--project` |
| `run_id` | string | `inspect <run>` |
| `engine_version` | string | `run_manifest` / `environment.json` |
| `gates` | object | `hand-gates --json` when applicable |
| `issues_partial` | int[] | Review ISSUE_MATRIX or embedded `review/summary.json` |
| `evidence` | path[] | `review/`, `deliver/`, `verify.json` |
| `waiting_human` | string[] | e.g. `g06`, `visual_review` |

## Touch points (future)

1. `storypipe inspect <run> --json` extension or `storypipe review --agent-snapshot` emitting validated snapshot.
2. Series repo may host `review/current/summary.json` (katulu-series `review/sp-v3`).
3. Optional thin MCP adapter only after measured CLI friction (#22 non-goals).

**Blockers:** #3 epic sequencing; #12 for production integration claims.