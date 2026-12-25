# Issue #3 — StoryPipe Studio epic (design stub)

**Status:** PARTIAL (architecture note only). **CLI + AGENTS.md remain the production path.**

## Goal

Local-first workspace: multi-series projects, asset builder adapters, production UI — all reading **canonical** registry/plan/run files; no second approval truth or immutable run mutation.

## Minimal architecture (issue #3 design section)

```
storypipe CLI + Python services
        ↓ (read-only by default)
studio HTTP adapter (loopback only)
        ↓
static HTML/JS UI (16 areas per epic; phased delivery)
```

## Proposed contract `storypipe.studio.workspace/0.1`

| Field | Type | Rule |
|-------|------|------|
| `project_root` | path | Must pass `doctor` + project json |
| `mode` | `read_only` \| `staging` | `read_only` for MVP |
| `pins` | engine + assets sha | Shown in UI; never auto-bump |

## Relationship to #22

Issue **#22** delivers the **agent-first read-only snapshot** (`studio.agent_snapshot/0.1`) first — series list, run lineage, gate WAITING_HUMAN flags, review evidence paths — without mandatory GUI for agents.

**Blockers:** Epic deferred; explicit user authorization; Katulu G06/G07 not blocked by Studio work.