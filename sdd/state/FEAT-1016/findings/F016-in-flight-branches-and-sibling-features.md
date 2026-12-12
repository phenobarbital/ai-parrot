---
id: F016
query_id: Q038
type: git_log
intent: "Unmerged remote branches / open PRs touching the same files (helix, ontology-backend, procedural-graph-plane, pageindex-llm-walk)."
executed_at: 2026-12-11T21:25:00Z
duration_ms: 2500
parent_id: null
depth: 0
merged_from: [FG-006]
---

# F016 — No remote branch or open PR competes for the registry files; sibling-feature status in the brainstorm is partly stale

## Summary

`git branch -r --no-merged origin/dev` filtered by helix|ontology|procedural|pageindex|bigquery|graph|surreal|duckdb
returns one branch, `origin/feat-255-ontology-rag-kb` (last commit 2026-06-24), and it touches
none of the eight seam files. `gh pr list --state open` shows 8 dependabot PRs and PR #1288
(FEAT-481, fireflies wiki agent); none is a graph-backend PR. No `helix*` or `surreal*` file exists
under `packages/ai-parrot/src/parrot/knowledge` on `origin/dev`. Status of the four sibling
features named in the brainstorm, from the per-spec indexes: FEAT-670 `helixdb-provider` 26/26
pending (specified, not started, no branch, no worktree); FEAT-824 `ontology-backend` 22/22 done
and merged; FEAT-891 `procedural-graph-plane` 20/20 done (`completed_at` 2026-11-13); FEAT-1010
`pageindex-llm-walk-guided-descent` in flight locally (see FG-004). The only live collision is
FEAT-1010 on `pageindex/toolkit.py`; helix is a future collision on the same four registries.

## Citations

- path: `sdd/tasks/index/helixdb-provider.json`
  symbol: `FEAT-670`
  state: 26 tasks, 26 pending, `completed_at: null`; no remote branch, no worktree

- path: `sdd/tasks/index/ontology-backend.json`
  symbol: `FEAT-824`
  state: 22 tasks, 0 pending, `completed_at: 2026-11-07T01:57:11+00:00`; merged by `91b8ab6119` (PR #2027, 2026-11-08)

- path: `sdd/tasks/index/procedural-graph-plane.json`
  symbol: `FEAT-891`
  state: 20 tasks, 0 pending, `completed_at: 2026-11-13T23:26:28+00:00`

- path: `sdd/tasks/index/pageindex-llm-walk-guided-descent.json`
  symbol: `FEAT-1010`
  state: 6 tasks, 6 pending on the main checkout; local worktree `.parrot/worktrees/feat-FEAT-1010-pageindex-llm-walk-guided-descent` at `90b083b8a8`

- path: `origin/feat-255-ontology-rag-kb`
  symbol: (remote branch)
  commits:
    - `1891a0bc6f` 2026-06-24 feat(FEAT-255): add Employee KB ontology layer and smoke tests for NAV-8350
  diff_vs_origin_dev_on_seam_files: empty (graphindex/backends.py, wiki/store.py, wiki/sources_backend.py, ontology/contracts.py, ontology/validators.py, ontology/sqlite_validation.py, pageindex/toolkit.py, stores/bigquery.py)

- path: (open PRs, `gh pr list --state open --limit 40`)
  symbol: PR #1288
  state: `feat-481-fireflies-wiki-knowledgebase-agent` → dev; 8 other open PRs are dependabot bumps

## Notes

- Brainstorm corrections: it lists `ontology-backend` as "1/22 open" and `procedural-graph-plane`
  as "1/20 open"; both are complete. It describes FEAT-824 as still "exploring" Postgres +
  SurrealDB; FEAT-824 is merged and delivered the vocabulary plane plus a SurrealDB spike only (FG-002).
- Other local worktrees matching "graph" (`feat-FEAT-938-graph-databasetoolkit`, FEAT-961/962/976
  schema-graph) concern the DatabaseToolkit schema graph, not these registries; their overlap was
  not measured.
- Because helixdb-provider (FEAT-670) has not started, any shared layer extracted now (SQL
  validator, registry helpers, tenant naming) is available to it before it writes its own copy.
- [cross-lane: type=wiki_page, intent=read sdd/specs/helixdb-provider.spec.md for the shared pieces it plans to define, so the BigQuery proposal does not define a second version]
