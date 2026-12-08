---
id: FW-001
query_id: Q032
type: wiki_query
intent: "FEAT-228 data-plane authorization spec."
executed_at: 2026-12-08T01:39:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-001 — FEAT-228 data-plane authorization is fail-open by design, and `DatabaseQueryTool` is the precedent for gating free SQL

## Summary

FEAT-228 (`dataplane-authz` spec) chose an `AuthorizingDataSource(inner, guard, pctx_provider)` decorator plus a
central `_make_source()` factory. Its chain is `driver:connect` → `table:read` / `source:read` → RLS injection →
`inner.fetch()`. The spec keeps "fail-open backward compatibility when no guard is configured" and treats a missing
`PermissionContext` as fail-open; only the sensitive path fails closed. The same feature already wired a free-SQL
tool: `DatabaseQueryTool._execute(driver, query)` builds a temporary `SQLQuerySource`, runs `authorize_source` and
the RLS rewrite, then executes the rewritten SQL; DML/DDL is rejected by the resolver (`ReadOnlyViolation`).

## Citations

- wiki: `file:sdd/specs/dataplane-authz.spec.md` (Q032 score=36.93), `file:sdd/state/FEAT-880/findings/F015-datasetmanager-dataplane-authz-design.md` (score=33.80), `file:sdd/tasks/completed/TASK-1498-databasequerytool-integration.md` (score=31.24)

- path: `sdd/specs/dataplane-authz.spec.md`
  lines: 56-58
  symbol: `Goals`
  excerpt: |
    - Ensure fail-open backward compatibility when no guard is configured (matching
    - Enforce fail-closed on the sensitive path (SQL parse failure, missing session,

- path: `sdd/specs/dataplane-authz.spec.md`
  lines: 117
  symbol: `Enforcement Chain`
  excerpt: |
    1. ctx = _pctx_var.get()                # None → fail-open (backwards compat)

- path: `sdd/tasks/completed/TASK-1498-databasequerytool-integration.md`
  symbol: `DatabaseQueryTool._execute`
  excerpt: |
    In `_execute()`, added guard gate that runs steps 1-6 of the enforcement chain (authorize_source + RLS
    injection) directly without calling AuthorizingDataSource.fetch() to avoid double-executing the query.
    `_pctx_var` imported from `parrot.tools.dataset_manager.tool` (module-level ContextVar).

- path: `packages/ai-parrot/src/parrot/tools/databasequery/tool.py`
  symbol: `DatabaseQueryTool`
  excerpt: |
    (wiki page `file:packages/ai-parrot/src/parrot/tools/databasequery/tool.py`, score=27.17; line numbers not read in this lane)

## Notes

- **Meaning for the data catalog — decision reversed.** Owner decision 1 (no context means deny) reverses the
  FEAT-228 fail-open rule for `ctx is None` and for "no guard configured". The proposal must say which callers
  keep the old rule (plain `DatasetManager` without a catalog) and which lose it (`DatabaseToolkit`,
  `QuerysourceToolkit`).
- **Pattern to follow.** The `DatabaseQueryTool` gate (temporary `SQLQuerySource` → `resolve_physical_resources`
  → `authorize_source` → RLS-rewritten SQL) is the existing shape for "validate free SQL against allowed tables".
  The catalog check for `DatabaseToolkit.execute_query` can sit at the same point, before the guard.
- `get_supported_drivers()` was left unfiltered in TASK-1498 (documented deviation).
- The FEAT-880 finding states the wrapping happens only when a `DataPlanePolicyGuard` is configured; the parent
  already saw `pbac.py:355` construct one.
- [cross-lane: type=read, intent=confirm in tools/databasequery/tool.py that the guard gate and the `_pctx_var` import are still present, and whether DatabaseQueryTool (TOOL_REGISTRY "database_query") is also in scope of the hard cut]
