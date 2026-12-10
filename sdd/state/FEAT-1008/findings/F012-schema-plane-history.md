---
id: F012
query_id: Q022
type: git_log
intent: "History of the schema plane and rootless service (FEAT-600, FEAT-569)."
executed_at: 2026-12-10T12:45:30Z
duration_ms: 0
parent_id: null
depth: 0
---

# F012 — Schema plane is under heavy churn (20 commits in 4 days); no plane-federation work in it

## Summary

The 20 most recent commits under `knowledge/wiki/schema/` all fall between 2026-12-04 and 2026-12-08 and
belong to schema-graph-enrichment-fixes(-2), schema-graph-runtime-fixes and data-catalog (TASK-6137..6155,
TASK-6232). They concern enrichment budgets, withheld routes, a `graph_service` import fix and
`TRUSTED_INTERNAL` exemptions — nothing about opening a plane without a repository or composing planes.
The `-n 20` window did not reach the FEAT-600 / FEAT-569 commits, so this query does not answer whether
`SchemaPlaneService.from_dir` exists; that stays with the codebase lane (Q005).

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py`
  lines: n/a (commit 32fe00fda3, 2026-12-05)
  symbol: `encode_column_id`
  excerpt: |
    fix(schema-graph-runtime-fixes): import encode_column_id in graph_service (pre-existing undefined name)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/`
  lines: n/a (commits 007dd9abbd, c00b3aa4b2, 2026-12-08)
  symbol: `TRUSTED_INTERNAL`
  excerpt: |
    feat(data-catalog): TASK-6232 — explicit TRUSTED_INTERNAL exemptions for trusted infrastructure
    fix(data-catalog): one scope-aware CTE check, and read only guarding rows for the gates

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/`
  lines: n/a (commits f3eeb33f0c..e846d91ef3, 2026-12-05)
  symbol: `schema-graph-enrichment-fixes-2`
  excerpt: |
    TASK-6137..6142 — engine-committed coder deliverables; TASK-6142 budget fallback and rung independence
    TASK-6153..6155 (schema-graph-runtime-fixes) — engine-committed coder deliverables

## Notes

- Merged from lanes: FG-004.
- Risk for FEAT-1008: any module that imports schema-plane internals (reader, graph service) lands on a
  surface that changed 20 times in the last week. Depend on the public service/reader protocol only, and
  re-verify signatures at `/sdd-task` time.
- The schema plane has a `graph_service` and a data-catalog gate layer ("guarding rows", scope-aware
  checks) — an existing fail-closed access rule on a plane. Possible precedent for FEAT-1008's
  "policy reads fail closed"; not inspected.
  [cross-lane: type=read, intent=schema/graph_service.py — what graph the schema plane already serves and through which contract]
  [cross-lane: type=grep, intent=TRUSTED_INTERNAL and the data-catalog gate in knowledge/wiki/schema — existing fail-closed rule on plane reads]
