---
id: F011
query_id: Q033
type: git_log
intent: "Recent activity on the GraphIndex persistence backends and registry."
executed_at: 2026-12-11T21:20:00Z
duration_ms: 900
parent_id: null
depth: 0
merged_from: [FG-001]
---

# F011 — GraphIndex persistence: quiet since FEAT-540 (2026-10-15); no shared-layer refactor has been done

## Summary

30 commits touched `knowledge/graphindex/` on `origin/dev` in the last 3 months; all but three
(FEAT-760, 2026-10-27, unrelated to persistence) belong to FEAT-540 `graphindex-core-seams` on
2026-10-15. `persist_postgres.py` was built by FEAT-520 `graphindex-postgres-backend` on 2026-09-03
in one task per capability (commit protocol, temporal plane, embeddings + KNN, hybrid retrieve) and
has had only FEAT-540 touch-ups since. `persist_sqlite.py` dates from 2026-06-16 with one feature
addition (2026-07-26). No commit extracts logic shared by the two SQL backends: each was written
on its own. The registry file `backends.py` has exactly three commits, all FEAT-540. Nothing is in
flight on these files, so a refactor here has no merge competitor on `origin/dev`.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  symbol: `PostgresPersistence`
  commits:
    - `89b7e12db4` 2026-09-03 feat(graphindex-postgres-backend): TASK-2766 — commit protocol on real transactions
    - `f6613544f3` 2026-09-03 feat(graphindex-postgres-backend): TASK-2767 — temporal plane (as_of/history/diff)
    - `77e9ce6561` 2026-09-03 feat(graphindex-postgres-backend): TASK-2769 — in-schema embeddings + KNN path
    - `a27df8ac7c` 2026-09-03 feat(graphindex-postgres-backend): TASK-2771 — hybrid_retrieve one-pass SQL + rerank
    - `671e0d8a8e` 2026-09-03 fix(graphindex-postgres-backend): address adversarial code review findings
    - `55833a2f98` 2026-10-15 feat(graphindex-core-seams): TASK-4319 — graph backend registry, NullPersistence, file_hashes, conformance suite
    - `3fcb5271ea` 2026-10-15 fix(graphindex-core-seams): actionable PG DSN error, accurate settings docs, …

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py`
  symbol: `SQLitePersistence`
  commits:
    - `ca60db7147` 2026-06-16 feat(odoo-graphindex-code): TASK-1573 — SQLitePersistence with WAL, FTS5, staleness tracking
    - `514a54478c` 2026-07-26 feat(graphindex): durable agent graph memory — provenance schema + GraphPublisher + toolkit writes
    - `55833a2f98` 2026-10-15 feat(graphindex-core-seams): TASK-4319 — … file_hashes, conformance suite
    - `3fcb5271ea` 2026-10-15 fix(graphindex-core-seams): …

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py`
  symbol: `register_graph_backend`
  commits:
    - `55833a2f98` 2026-10-15 feat(graphindex-core-seams): TASK-4319 — graph backend registry, NullPersistence, file_hashes, conformance suite
    - `aa8d7f2421` 2026-10-15 fix(graphindex-core-seams): review fixes — database namespaces with local default backend, NullPersistence.list_commits signature, …
    - `3fcb5271ea` 2026-10-15 fix(graphindex-core-seams): …

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_arango.py`
  symbol: `ArangoPersistence`
  commits:
    - `4a2944dcf2` 2026-10-15 feat(graphindex-core-seams): TASK-4320 — persist.py → persist_arango.py (ArangoPersistence)
    - `416c5676f0` 2026-10-15 feat(graphindex-core-seams): TASK-4321 — persistence dispatch sites

## Notes

- The conformance suite named by the brainstorm was introduced by `55833a2f98` (TASK-4319).
- [cross-lane: type=read, intent=compare apply_update / revert_commit / as_of bodies of persist_postgres.py and persist_sqlite.py to size the duplicated logic; git history shows no common module was ever extracted]
