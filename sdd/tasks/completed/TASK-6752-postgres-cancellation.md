# TASK-6752 — Preserve PostgreSQL cancellation and timeout signals

**Feature**: FEAT-1079 — Isolate asyncdb row state and propagate PostgreSQL cancellation in ai-parrot
**Spec**: `sdd/specs/scheduler-models-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6751
**Discovered-from**: `issue:f5cf427a3aec`

## Context

The scheduler row constructor already initializes its own dictionary. Other local models inherit asyncdb defaults. PostgreSQL query and execute wrappers can suppress cancellation or statement timeouts in a finally block.

## Scope

Trace production query()/execute() calls to the concrete driver. Start with the shared DBInterface, both product reads and the three server stores. Inventory additional confirmed PostgreSQL sites and identify any remaining unprotected callers explicitly in completion evidence. Reuse an existing exception-preserving API or a small ai-parrot adapter on the acquired native connection. Keep bound arguments, active transaction, codecs, result shape, ordinary error contracts and non-pg drivers intact. Inspect installed driver APIs before selecting an adapter. FEAT-1078 owns scheduler/base.py.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/interfaces/database.py` | MODIFY |
| `packages/ai-parrot-tools/src/parrot_tools/products/__init__.py` | MODIFY |
| `packages/ai-parrot-server/src/parrot/handlers/models/ui_surfaces.py` | MODIFY |
| `packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py` | MODIFY |
| `packages/ai-parrot-server/src/parrot/handlers/models/recipes.py` | MODIFY |
| `packages/ai-parrot/tests/unit/interfaces/test_pg_cancellation.py` | CREATE |
| `packages/ai-parrot-server/tests/handlers/test_metric_definitions_store.py` | MODIFY |
| `packages/ai-parrot-server/tests/handlers/test_infographic_recipes.py` | MODIFY |
| `packages/ai-parrot-server/tests/handlers/test_ui_surfaces_store.py` | MODIFY |
| `packages/ai-parrot-tools/tests/test_product_pg_cancellation.py` | CREATE |

## Codebase Contract

- `sym:packages/ai-parrot/src/parrot/interfaces/database.py#DBInterface.execute`
- `sym:packages/ai-parrot-tools/src/parrot_tools/products/__init__.py#ProductInfoTool._execute`
- `sym:packages/ai-parrot-tools/src/parrot_tools/products/__init__.py#ProductListTool._execute`
- `sym:packages/ai-parrot-server/src/parrot/handlers/models/ui_surfaces.py#_exec`
- `sym:packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py#_exec`
- `sym:packages/ai-parrot-server/src/parrot/handlers/models/recipes.py#PgRecipeStore.ensure_schema`
- `sym:packages/ai-parrot-server/src/parrot/handlers/models/recipes.py#PgRecipeStore.save`

Does NOT Exist: a dependency-wide fix owned by this repository.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/interfaces/database.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/products/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/models/ui_surfaces.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/models/recipes.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/interfaces/test_pg_cancellation.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_metric_definitions_store.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_infographic_recipes.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_ui_surfaces_store.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_product_pg_cancellation.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/interfaces/database.py#DBInterface.execute",
    "sym:packages/ai-parrot-tools/src/parrot_tools/products/__init__.py#ProductInfoTool._execute",
    "sym:packages/ai-parrot-tools/src/parrot_tools/products/__init__.py#ProductListTool._execute",
    "sym:packages/ai-parrot-server/src/parrot/handlers/models/ui_surfaces.py#_exec",
    "sym:packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py#_exec",
    "sym:packages/ai-parrot-server/src/parrot/handlers/models/recipes.py#PgRecipeStore.ensure_schema",
    "sym:packages/ai-parrot-server/src/parrot/handlers/models/recipes.py#PgRecipeStore.save"
  ]
}
```

## Implementation Blueprint

Trace production query()/execute() calls to the concrete driver. Start with the shared DBInterface, both product reads and the three server stores. Inventory additional confirmed PostgreSQL sites and identify any remaining unprotected callers explicitly in completion evidence. Reuse an existing exception-preserving API or a small ai-parrot adapter on the acquired native connection. Keep bound arguments, active transaction, codecs, result shape, ordinary error contracts and non-pg drivers intact. Inspect installed driver APIs before selecting an adapter. FEAT-1078 owns scheduler/base.py.

- `packages/ai-parrot/src/parrot/interfaces/database.py` — `DBInterface.execute` (1 matching declarations for `def execute(`)
- `packages/ai-parrot-tools/src/parrot_tools/products/__init__.py` — `ProductInfoTool._execute` (2 matching declarations for `def _execute(`), `ProductListTool._execute` (2 matching declarations for `def _execute(`)
- `packages/ai-parrot-server/src/parrot/handlers/models/ui_surfaces.py` — `_exec` (1 matching declarations for `def _exec(`)
- `packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py` — `_exec` (1 matching declarations for `def _exec(`)
- `packages/ai-parrot-server/src/parrot/handlers/models/recipes.py` — `PgRecipeStore.ensure_schema` (1 matching declarations for `def ensure_schema(`), `PgRecipeStore.save` (1 matching declarations for `def save(`)

Extend the following regression modules through the normal entry points.

- `packages/ai-parrot/tests/unit/interfaces/test_pg_cancellation.py`
- `packages/ai-parrot-server/tests/handlers/test_metric_definitions_store.py`
- `packages/ai-parrot-server/tests/handlers/test_infographic_recipes.py`
- `packages/ai-parrot-server/tests/handlers/test_ui_surfaces_store.py`
- `packages/ai-parrot-tools/tests/test_product_pg_cancellation.py`

## Acceptance Criteria

- [ ] Through public caller entry points, cancel a task blocked inside a simulated native operation and inject a statement timeout on reads and writes. Verify exceptions reach the caller, resources are released, failed DDL leaves readiness false, and success, empty results and ordinary errors preserve each caller contract. Use deterministic synchronization and exercise realistic wrapper behavior that swallows cancellation. Classify remaining candidates by actual driver and method rather than name alone.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/interfaces/test_pg_cancellation.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_metric_definitions_store.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_infographic_recipes.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_ui_surfaces_store.py -q`
- `pytest packages/ai-parrot-tools/tests/test_product_pg_cancellation.py -q`

## Completion Note

- Task: TASK-6752
- Feature: scheduler-models-fixes
- Implementation SHA: 3628ba83d15073b12a68f82eece243cb41393a75
- Closed at (UTC): 2026-12-22T16:41:28+00:00
- Fix commits: 3628ba83d15073b12a68f82eece243cb41393a75

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 1 |
| limits | No cancellation or timeout was exercised against a real PostgreSQL server. The adapters skip the wrapper's empty-sentence check. |
| reuse | Reuse Assessment: reused asyncdb pg.get_connection() and conn.output(). Decision: R2. |
| review_fix | Unique, foreign-key and not-null violations keep asyncdb's effective [None, None] result (pre-existing silent success, issue:4c56fef563a3). Feedback coder-feedback:00b9b8cd893fac01aceb23e2. |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 557s · Tokens: n/a |
| unprotected_callers | scheduler/base.py (FEAT-1078 scope), storage/security_reports/store.py, handlers/crew/postgres_persistence.py, datacatalog/pg.py, bots/flows/core/storage/backends/postgres.py (issue:d77898ca0a3f). |

### Final review additions

- Fix commit 4f257decdd1c340a6fdc41bf0f820e8f851cfa73: a failed recipe DDL now leaves the store not ready (feedback coder-feedback:3a4c357ffd25ac92669f8788).
- More unprotected callers (issue:8107b7fa6636). pg: `handlers/studio/storage/repositories.py` `_exec` (execute), `planogram/migration_runner.py` (execute), `networkninja.py` (queryrow). Configurable driver (query): `dataset_manager/sources/sql.py`, `sources/table.py`, `spatial/compiler.py`, `databasequery/tool.py`, `parrot_tools/db.py`, `querytoolkit.py`.
- Still open: issue:6b02dc96ef9e, issue:3b716eb23068, issue:2a739a9701df.

**Post-completion ledger fixes (commits 04cc915a9e, a5c0f6f0fa; supersede the statements above).**
- Integrity violations are now reported, and `PgRecipeStore.save`, the durable checkpoint store and the security
  report store raise on a failed write.
- The listed unprotected callers are routed through the adapters, except `scheduler/base.py` (PR #2477,
  `issue:2a6be232824b`).
- Deploy note: `CREATE UNIQUE INDEX` over existing duplicate rows (`data_catalog`, `metric_definitions`) now fails
  schema setup instead of passing silently.
- Not reviewed independently: a5c0f6f0fa. Not run against a real database.
