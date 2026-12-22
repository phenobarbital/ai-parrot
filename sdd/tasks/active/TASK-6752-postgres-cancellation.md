# TASK-6752 — Preserve PostgreSQL cancellation and timeout signals

**Feature**: FEAT-1079 — Isolate asyncdb row state and propagate PostgreSQL cancellation in ai-parrot
**Spec**: `sdd/specs/scheduler-models-fixes.spec.md`
**Status**: pending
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
