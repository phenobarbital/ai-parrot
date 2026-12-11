---
id: F012
query_id: Q034
type: git_log
intent: "Recent activity on the ontology stores/contracts (FEAT-998, FEAT-1008, FEAT-824)."
executed_at: 2026-12-11T21:21:00Z
duration_ms: 1100
parent_id: null
depth: 0
merged_from: [FG-002]
---

# F012 — Ontology SQL store, validator and federation are 0–2 days old; FEAT-824 delivered no instance-graph Postgres store

## Summary

89 commits touched `knowledge/ontology/` in 3 months, most of them on 2026-12-09..11.
`sqlite_validation.py` has a single commit (2026-12-09, FEAT-998 TASK-6276); `sqlite_store.py`
has three (FEAT-998 TASK-6277 on 2026-12-09, FEAT-1008 on 2026-12-11); `federated_store.py` was
created on 2026-12-11 by FEAT-1008 and was fixed three more times the same day. `validators.py`
has not changed since FEAT-540 (2026-10-15). FEAT-824 `ontology-backend` is merged (PR #2027,
2026-11-08, 22/22 tasks done), but its commits touch only `ontology/vocabulary/*`
(`postgres_store.py`, `snapshot.py`, `turtle.py`, `publisher.py`) and a SurrealDB spike under
`scripts/spikes/surrealdb_g1/`: on `origin/dev` the instance-graph store files are only
`graph_store.py` (Arango), `sqlite_store.py` and `federated_store.py`. So the BigQuery store would
be the second SQL instance-graph store, next to a SQLite one that is two days old and still moving.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py`
  symbol: `validate_sqlite_query`
  commits:
    - `94618b421b` 2026-12-09 feat(ontology-agent): TASK-6276 — engine-committed coder deliverable

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  symbol: `SQLiteOntologyGraphStore`
  commits:
    - `84e915c20d` 2026-12-09 feat(ontology-agent): TASK-6277 — SQLite ontology graph store backend and lazy factory
    - `b39b82725d` 2026-12-11 feat(ontology-knowledge-planes): TASK-6335 — engine-committed coder deliverable
    - `f6084091ff` 2026-12-11 fix(ontology-knowledge-planes): strict pattern reads, unbuilt planes, public db_template

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py`
  symbol: `FederatedGraphStore`
  commits:
    - `ea3a46e919` 2026-12-11 feat(ontology-knowledge-planes): TASK-6337 — engine-committed coder deliverable
    - `adf3470f43` 2026-12-11 feat(ontology-knowledge-planes): TASK-6338 — federated traversal surface, cross-plane edges and factory branch
    - `5b838cab75` 2026-12-11 fix(ontology-knowledge-planes): TASK-6338 review fixes
    - `c88a829c29` 2026-12-11 fix(ontology-knowledge-planes): feature code review fixes
    - `f6084091ff` 2026-12-11 fix(ontology-knowledge-planes): strict pattern reads, unbuilt planes, public db_template

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`
  symbol: `create_ontology_graph_store`
  commits:
    - `bf86780d88` 2026-10-15 feat(graphindex-core-seams): TASK-4327 — engine-committed coder deliverable
    - `94618b421b` 2026-12-09 feat(ontology-agent): TASK-6276 — engine-committed coder deliverable
    - `84e915c20d` 2026-12-09 feat(ontology-agent): TASK-6277 — SQLite ontology graph store backend and lazy factory
    - `b39b82725d` 2026-12-11 feat(ontology-knowledge-planes): TASK-6335 — engine-committed coder deliverable
    - `adf3470f43` 2026-12-11 feat(ontology-knowledge-planes): TASK-6338 — federated traversal surface, cross-plane edges and factory branch

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/validators.py`
  symbol: `register_query_validator`
  commits:
    - `bf86780d88` 2026-10-15 feat(graphindex-core-seams): TASK-4327 — engine-committed coder deliverable
    - `3bb49a82e9` 2026-10-15 style(graphindex-core-seams): TASK-4327 — engine lint autofix

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/postgres_store.py`
  symbol: (FEAT-824 vocabulary store — not an instance-graph store)
  commits:
    - `91b8ab6119` 2026-11-08 Merge pull request #2027 from phenobarbital/feat-FEAT-824-ontology-backend
    - `88d2269061` 2026-11-07 fix(ontology-backend): TASK-5261 review fixes — Postgres read-path SQL placeholders

## Notes

- The brainstorm states FEAT-824 "is exploring a PostgreSQL + SurrealDB direction" and lists
  `ontology-backend` as "1/22 open". The per-spec index on this checkout says 22 tasks, 0 pending,
  `completed_at: 2026-11-07`; the feature is merged. Its scope turned out to be the vocabulary
  plane, not `GraphDocumentStore`.
- Local worktree `feat-FEAT-1008-ontology-knowledge-planes` and
  `fix-51995d235ae2-ontology-agent-invoke-vector-context` still exist; FEAT-1008 commits are already on `origin/dev`.
- Local unmerged branches: `exp-lazy-ontology`, FEAT-1003 / FEAT-998 coder sub-branches (leftovers).
- [cross-lane: type=read, intent=read ontology/vocabulary/postgres_store.py for an existing Postgres SQL pattern (placeholders, snapshots) that a shared SQL layer should also cover]
