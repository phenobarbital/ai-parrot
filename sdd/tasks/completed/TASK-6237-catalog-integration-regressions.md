# TASK-6237: Server linked-surface and semantic regression fixtures

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: medium

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6223, TASK-6232

**Assigned-to**: unassigned


## Context


Implement spec module(s) M12 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R6 · reuses every test and example that builds a gated toolkit · est. 0 LOC — M12: existing tests and examples

Update linked-surface and accounting runtime test constructors to state their trusted or catalog-backed intent explicitly. Preserve semantic governance tests and tenant boundary assertions.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: Server linked-surface and semantic regression fixtures: TASK-6223: consume packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py, packages/ai-parrot-tools/src/parrot_tools/querysource/config.py, packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml; TASK-6232: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py, packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py, packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py, packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py, packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot-semantic/tests/accounting/test_runtime.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-server/tests/integration/test_linked_surfaces_e2e.py` | MODIFY | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency


### Existing Signatures to Use


- `packages/ai-parrot-semantic/tests/accounting/test_runtime.py:48` — `class _FakeExecutor()`; symbol `sym:packages/ai-parrot-semantic/tests/accounting/test_runtime.py#_FakeExecutor`.

- `packages/ai-parrot-server/tests/integration/test_linked_surfaces_e2e.py:34` — `class _FakeConnCtx()`; symbol `sym:packages/ai-parrot-server/tests/integration/test_linked_surfaces_e2e.py#_FakeConnCtx`.


### Does NOT Exist


- `parrot.catalog` and `ResourceType.CATALOG` are not catalog APIs; do not invent them.

- A named connection registry is not provided. Resolve declared environment variable names only.

- Feature-created files and methods in this task do not exist in the verified baseline; follow the CREATE blocks and producer dependencies.

- `RequestScope.tenants` is not present before FEAT-989; core callers must not import server runtime modules.


## Complexity Contract


```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-semantic/tests/accounting/test_runtime.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/integration/test_linked_surfaces_e2e.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-semantic/tests/accounting/test_runtime.py#_FakeExecutor",
    "sym:packages/ai-parrot-server/tests/integration/test_linked_surfaces_e2e.py#_FakeConnCtx"
  ]
}
```


## Implementation Notes


Use async I/O and existing logging. Preserve existing behavior behind the explicit trusted sentinel; configuration never grants that sentinel. Dependencies are already in the workspace; do not install new libraries. Planning FILL IN markers are permitted here only; completed implementation must contain no placeholders.


## Implementation Blueprint


### Steps (in order)


1. Verify dependency outputs and the anchors below — because code may have moved after decomposition.

2. Apply each declared file block, preserving existing method arguments and return shapes — because callers rely on those contracts.

3. Complete the task-specific scope and acceptance cases — because both successful and denied paths must be observable.

4. Run only the listed validation commands with package PYTHONPATH set for the worktree — because the shared venv points at the main checkout.


### `packages/ai-parrot-semantic/tests/accounting/test_runtime.py` (MODIFY)


- `packages/ai-parrot-semantic/tests/accounting/test_runtime.py:216`; occurrences: 1; exact anchor:
```text
    database = DatabaseRuntime(Executor(DatabaseQueryToolkit(), ConnectionResolver(env)))
```
Constructor sites verified at lines 216. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-server/tests/integration/test_linked_surfaces_e2e.py` (MODIFY)


- `packages/ai-parrot-server/tests/integration/test_linked_surfaces_e2e.py:313`; occurrences: 1; exact anchor:
```text
    toolkit = QuerysourceToolkit(dsn="postgres://fake")
```
Constructor sites verified at lines 313. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### FILL IN checklist


- [ ] `packages/ai-parrot-semantic/tests/accounting/test_runtime.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-server/tests/integration/test_linked_surfaces_e2e.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 44, 47: existing integration tests keep their coverage and required fixture/skip semantics.

- [ ] No live external services are introduced into unit validation; existing integration prerequisites remain documented.


## Validation Commands


- `pytest packages/ai-parrot-semantic/tests/accounting/test_runtime.py packages/ai-parrot-server/tests/integration/test_linked_surfaces_e2e.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note


Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 232.4s · Tokens: 126753/12311.
Reviewed with no corrections. The guard-call count change (3 to 4) comes from a44cf79608, already on `dev`.
Merge validation green.
Closed with `close_task.sh`: the task merge was no longer HEAD, so `finalize` could not run.
