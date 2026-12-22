---
type: feature
base_branch: dev
feature_id: FEAT-1079
projects: [ai-parrot, ai-parrot-server, ai-parrot-tools]
docs:
  policy: none
---

# Isolate asyncdb row state and propagate PostgreSQL cancellation in ai-parrot

**Feature ID**: FEAT-1079
**Status**: approved

## Objective

Protect ai-parrot consumers of the two library behaviours reported in issue:f5cf427a3aec. The owner limited the work to this repository. Implement on a feature branch off dev.

## Codebase contract and module breakdown

### Give each asyncdb row its own persisted values

Extract the existing ServiceSchedule instance-state initialization into core and apply it before generated field assignment for local asyncdb Model subclasses. Keep the unknown-column filter specific to ServiceSchedule. Preserve constructor argument handling, Meta configuration, hydration and post-init hooks. Verify derived models inherit the fix. Never modify a dependency class or installed files.

### Preserve PostgreSQL cancellation and timeout signals

Trace production query()/execute() calls to the concrete driver. Start with the shared DBInterface, both product reads and the three server stores. Inventory additional confirmed PostgreSQL sites and identify any remaining unprotected callers explicitly in completion evidence. Reuse an existing exception-preserving API or a small ai-parrot adapter on the acquired native connection. Keep bound arguments, active transaction, codecs, result shape, ordinary error contracts and non-pg drivers intact. Inspect installed driver APIs before selecting an adapter. FEAT-1078 owns scheduler/base.py.

## Acceptance criteria and validation

- Construct two real rows of each affected model with distinct keys, interleave field changes and assert independent original-value maps. Exercise update/delete key selection for two rows with a recording connection, and retain the scheduler unknown-field test. Record any intentionally excluded models with evidence.
- Through public caller entry points, cancel a task blocked inside a simulated native operation and inject a statement timeout on reads and writes. Verify exceptions reach the caller, resources are released, failed DDL leaves readiness false, and success, empty results and ordinary errors preserve each caller contract. Use deterministic synchronization and exercise realistic wrapper behavior that swallows cancellation. Classify remaining candidates by actual driver and method rather than name alone.

### Validation Contract

tests:
- packages/ai-parrot-server/tests/scheduler/test_models.py
- packages/ai-parrot-server/tests/handlers/test_asyncdb_row_identity.py
- packages/ai-parrot/tests/unit/interfaces/test_pg_cancellation.py
- packages/ai-parrot-server/tests/handlers/test_metric_definitions_store.py
- packages/ai-parrot-server/tests/handlers/test_infographic_recipes.py
- packages/ai-parrot-server/tests/handlers/test_ui_surfaces_store.py
- packages/ai-parrot-tools/tests/test_product_pg_cancellation.py
markers: none

## Worktree strategy

Use the FEAT-1079 worktree. Serialize the tasks because both edit the product module.
