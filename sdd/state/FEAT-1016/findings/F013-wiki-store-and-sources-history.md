---
id: F013
query_id: Q035
type: git_log
intent: "Recent activity on wiki/store.py and sources_backend.py."
executed_at: 2026-12-11T21:22:00Z
duration_ms: 1000
parent_id: null
depth: 0
merged_from: [FG-003]
---

# F013 — `knowledge/wiki/` is the busiest tree (679 commits / 3 months); the two seam files are stable

## Summary

679 commits touched `knowledge/wiki/` in 3 months (ledger, Jira sync, data catalog, schema graph,
experience) — the directory is a hot merge zone. The two files the brainstorm modifies are much
calmer: `wiki/store.py` received its registry (`WikiBackendSpec`) in FEAT-540 TASK-4323
(2026-10-15) and since then only SQLite-side changes (2026-11-05, 2026-11-16, 2026-12-05);
`wiki/sources_backend.py` has two commits, both FEAT-540. A BigQuery registration in either file
is an additive edit with low conflict risk, but `store.py` is a large shared file that SQLite
hardening work keeps touching, so new store classes belong in their own module.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  symbol: `WikiBackendSpec`
  commits:
    - `6791d81ce4` 2026-10-15 feat(graphindex-core-seams): TASK-4323 — WikiBackendSpec registry and backend-neutral namespace…
    - `3850087e56` 2026-11-02 feat(parrot-installer): FEAT-633 — parrot sdd installer + C30 noun-grouped CLI
    - `40be89c3a3` 2026-11-05 fix(wiki): prune stale wiki.db.bak-* sidecars after a successful migration
    - `bd53f92910` 2026-11-16 feat(wiki-ledger-sqlite-hardening): TASK-5716 — engine-committed coder deliverable
    - `b802c86aed` 2026-12-05 fix(wiki): make SQLite timing records opt-in; keep mcp-local logging at WARNING
    - `4abb8e42f7` 2026-10-03 feat(wikitoolkit-standup): TASK-4023 — transactional SQLite page attrs

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py`
  symbol: `AsyncSourceBackendBridge`
  commits:
    - `56149fa84a` 2026-10-15 feat(graphindex-core-seams): TASK-4326 — engine-committed coder deliverable
    - `c8a36682ca` 2026-10-15 fix(graphindex-core-seams): sync source backends, no per-call asyncio.run, drop monkeypatching

## Notes

- Open PR #1288 (`feat-481-fireflies-wiki-knowledgebase-agent` → dev) is the only open non-dependabot PR; its overlap with `wiki/store.py` was not measured (git-call budget spent).
- [cross-lane: type=grep, intent=locate the module that defines PostgresWikiStore — git log of wiki/store.py shows no FEAT-520 commit in its last 8, so it may live in another file]
