---
id: F022
query_id: Q001
type: wiki_query
intent: "Orient: REPL worker pool pages, prior tasks and specs."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FW-001]
parent_id: null
depth: 0
---

# F022 — Wiki map of the REPL worker pool: tasks, specs and docs

## Summary

The wiki has no page for `WorkerPool` pool-scope or a per-agent registry; the pool contract lives in TASK-1942 (FEAT-380), three later specs and one operator doc. Lineage: FEAT-380 sandbox-hardening (pool created) -> FEAT-500 bug-workerpool-repl (readiness handshake, non-lethal namespace timeouts; proposal research id FEAT-518) -> FEAT-521 idle detection and memory guardrails -> FEAT-751 repl-worker-protocol-fixes (snapshot decode only, no lifecycle impact). No wiki page mentions "one pool per agent", "pool scope" or session-exclusive leases: stage B is new design surface.

## Citations

- wiki_page: `file:sdd/tasks/completed/TASK-1942-repl-worker-pool-lifecycle.md` (score 1.00)
  path: `sdd/tasks/completed/TASK-1942-repl-worker-pool-lifecycle.md`

- wiki_page: `sym:packages/ai-parrot/tests/repl_worker/test_pool.py#TestWorkerPool.test_pool_ttl_eviction` (score 0.91)
  path: `packages/ai-parrot/tests/repl_worker/test_pool.py`

- wiki_page: `file:packages/ai-parrot/src/parrot/tools/repl_worker/__init__.py` (score 1.00, follow-up query)
  path: `packages/ai-parrot/src/parrot/tools/repl_worker/__init__.py`
  excerpt: |
    ``PythonREPLTool`` (TASK-1943) imports ``WorkerPool``/``WorkerPoolExhaustedError``
    from here to acquire its per-instance persistent worker lazily on first use.

- path: `sdd/specs/sandbox-hardening.spec.md` (FEAT-380, 715 lines)

- path: `sdd/specs/bug-workerpool-repl.spec.md` (FEAT-500, 573 lines; proposal `sdd/proposals/bug-workerpool-repl.proposal.md`, audit trail `sdd/state/FEAT-518/`)

- path: `sdd/specs/repl-worker-idle-detection-memory-guardrails.spec.md` (FEAT-521, 654 lines)

- path: `sdd/specs/repl-worker-protocol-fixes.spec.md` (FEAT-751, 283 lines)

- path: `sdd/tasks/index/bug-workerpool-repl.json` (TASK-2757..2762, all verified; TASK-2760 "WorkerPool — readiness-gated spares + restart-loop visibility")

- path: `sdd/tasks/index/repl-worker-idle-detection-memory-guardrails.json` (TASK-2774..2783; TASK-2779 "Enforce host memory reserve and pressure eviction in WorkerPool")

- path: `wiki/tools/repl-worker-sandbox.md` (operator doc, 746+ lines)

## Notes

- "FEAT-518" is only the research id of the FEAT-500 proposal, not a separate spec.
- FEAT-751 non-goals concern the pickle allowlist and `get_var()`; nothing there constrains pool lifecycle.
- `wikitoolkit related` on the TASK-1942 page returns only its containing directory (no typed edges to pool.py).
- [cross-lane: type=read, intent=confirm that pool.py still matches the TASK-1942 completion note after ccbd738fda (spare eviction of an idle pool)]
