# TASK-6236: Database and DatasetManager regression fixtures

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: medium

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6225, TASK-6226, TASK-6227

**Assigned-to**: unassigned


## Context


Implement spec module(s) M12 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R6 · reuses every test and example that builds a gated toolkit · est. 0 LOC — M12: existing tests and examples

Update core test constructors and shared database conftest fixtures for explicit trusted internal operation. Keep dedicated access-control tests catalog-backed and preserve existing DDL/DML guard behavior.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: Database and DatasetManager regression fixtures: TASK-6225: consume packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py, packages/ai-parrot/src/parrot/bots/database/toolkits/influx.py, packages/ai-parrot/src/parrot/bots/database/toolkits/elastic.py, packages/ai-parrot/src/parrot/bots/database/toolkits/documentdb.py; TASK-6226: consume packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py; TASK-6227: consume packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py, packages/ai-parrot/src/parrot/tools/dataset_manager/config.py; Exclusive shared resource: loaded database conftest.py fixture state.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot/tests/bots/database/test_database_agent.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot/tests/bots/database/test_sql_toolkit_methods.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot/tests/integration/bots/database/test_feat_172_no_regression.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot/tests/tools/databasequery/test_integration.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot/tests/tools/databasequery/test_toolkit.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot/tests/tools/databasequery/test_toolkit_abstracttoolkit_contract.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot/tests/tools/databasequery/test_toolkit_ddl_guard.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot/tests/unit/bots/database/conftest.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot/tests/unit/bots/database/test_compute_active_tools.py` | MODIFY | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency


### Existing Signatures to Use


- `packages/ai-parrot/tests/bots/database/test_database_agent.py:19` — `def test_database_agent_inherits_basicagent()`; symbol `sym:packages/ai-parrot/tests/bots/database/test_database_agent.py#test_database_agent_inherits_basicagent`.

- `packages/ai-parrot/tests/bots/database/test_sql_toolkit_methods.py:50` — `class TestSearchSchema()`; symbol `sym:packages/ai-parrot/tests/bots/database/test_sql_toolkit_methods.py#TestSearchSchema`.

- `packages/ai-parrot/tests/integration/bots/database/test_feat_172_no_regression.py:36` — `class _SqlAnalystMockToolkit(DatabaseToolkit)`; symbol `sym:packages/ai-parrot/tests/integration/bots/database/test_feat_172_no_regression.py#_SqlAnalystMockToolkit`.

- `packages/ai-parrot/tests/tools/databasequery/test_integration.py:73` — `class TestThreeStepFlow()`; symbol `sym:packages/ai-parrot/tests/tools/databasequery/test_integration.py#TestThreeStepFlow`.

- `packages/ai-parrot/tests/tools/databasequery/test_toolkit.py:13` — `class TestDatabaseQueryToolkit()`; symbol `sym:packages/ai-parrot/tests/tools/databasequery/test_toolkit.py#TestDatabaseQueryToolkit`.

- `packages/ai-parrot/tests/tools/databasequery/test_toolkit_abstracttoolkit_contract.py:13` — `class TestAbstractToolkitContract()`; symbol `sym:packages/ai-parrot/tests/tools/databasequery/test_toolkit_abstracttoolkit_contract.py#TestAbstractToolkitContract`.

- `packages/ai-parrot/tests/tools/databasequery/test_toolkit_ddl_guard.py:32` — `class TestDDLGuard()`; symbol `sym:packages/ai-parrot/tests/tools/databasequery/test_toolkit_ddl_guard.py#TestDDLGuard`.

- `packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py:9` — `_utils_types_original = sys.modules.get("parrot.utils.types")`; symbol `sym:packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py#_utils_types_original`.

- `packages/ai-parrot/tests/unit/bots/database/conftest.py:37` — `class MockDatabaseToolkit(DatabaseToolkit)`; symbol `sym:packages/ai-parrot/tests/unit/bots/database/conftest.py#MockDatabaseToolkit`.

- `packages/ai-parrot/tests/unit/bots/database/test_compute_active_tools.py:44` — `class TestPrefixAwareResolution()`; symbol `sym:packages/ai-parrot/tests/unit/bots/database/test_compute_active_tools.py#TestPrefixAwareResolution`.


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
      "path": "packages/ai-parrot/tests/bots/database/test_database_agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/database/test_sql_toolkit_methods.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/integration/bots/database/test_feat_172_no_regression.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/databasequery/test_integration.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/databasequery/test_toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/databasequery/test_toolkit_abstracttoolkit_contract.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/databasequery/test_toolkit_ddl_guard.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/bots/database/conftest.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/bots/database/test_compute_active_tools.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/bots/database/test_database_agent.py#test_database_agent_inherits_basicagent",
    "sym:packages/ai-parrot/tests/bots/database/test_sql_toolkit_methods.py#TestSearchSchema",
    "sym:packages/ai-parrot/tests/integration/bots/database/test_feat_172_no_regression.py#_SqlAnalystMockToolkit",
    "sym:packages/ai-parrot/tests/tools/databasequery/test_integration.py#TestThreeStepFlow",
    "sym:packages/ai-parrot/tests/tools/databasequery/test_toolkit.py#TestDatabaseQueryToolkit",
    "sym:packages/ai-parrot/tests/tools/databasequery/test_toolkit_abstracttoolkit_contract.py#TestAbstractToolkitContract",
    "sym:packages/ai-parrot/tests/tools/databasequery/test_toolkit_ddl_guard.py#TestDDLGuard",
    "sym:packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py#_utils_types_original",
    "sym:packages/ai-parrot/tests/unit/bots/database/conftest.py#MockDatabaseToolkit",
    "sym:packages/ai-parrot/tests/unit/bots/database/test_compute_active_tools.py#TestPrefixAwareResolution"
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


### `packages/ai-parrot/tests/bots/database/test_database_agent.py` (MODIFY)


- `packages/ai-parrot/tests/bots/database/test_database_agent.py:14`; occurrences: 1; exact anchor:
```text

# ---------------------------------------------------------------------------
# Static / class-level checks
```

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/bots/database/test_sql_toolkit_methods.py` (MODIFY)


- `packages/ai-parrot/tests/bots/database/test_sql_toolkit_methods.py:11`; occurrences: 1; exact anchor:
```text

# ---------------------------------------------------------------------------
# Helpers
```

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/integration/bots/database/test_feat_172_no_regression.py` (MODIFY)


- `packages/ai-parrot/tests/integration/bots/database/test_feat_172_no_regression.py:3`; occurrences: 1; exact anchor:
```text
The ``sql_analyst`` plugin uses a single ``PostgresToolkit(tool_prefix="db")``.
```
Constructor sites verified at lines 3, 38, 124. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/tools/databasequery/test_integration.py` (MODIFY)


- `packages/ai-parrot/tests/tools/databasequery/test_integration.py:28`; occurrences: 1; exact anchor:
```text
    return DatabaseQueryToolkit()
```
Constructor sites verified at lines 28. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/tools/databasequery/test_toolkit.py` (MODIFY)


- `packages/ai-parrot/tests/tools/databasequery/test_toolkit.py:18`; occurrences: 1; exact anchor:
```text
        assert isinstance(DatabaseQueryToolkit(), AbstractToolkit)
```
Constructor sites verified at lines 18, 22, 28, 39, 46, 53, 60, 69, 78, 88, 96, 102. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/tools/databasequery/test_toolkit_abstracttoolkit_contract.py` (MODIFY)


- `packages/ai-parrot/tests/tools/databasequery/test_toolkit_abstracttoolkit_contract.py:18`; occurrences: 1; exact anchor:
```text
        assert isinstance(DatabaseQueryToolkit(), AbstractToolkit)
```
Constructor sites verified at lines 18, 22, 28, 44, 51, 77, 85, 93. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/tools/databasequery/test_toolkit_ddl_guard.py` (MODIFY)


- `packages/ai-parrot/tests/tools/databasequery/test_toolkit_ddl_guard.py:29`; occurrences: 1; exact anchor:
```text
    return DatabaseQueryToolkit()
```
Constructor sites verified at lines 29. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py` (MODIFY)


- `packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py:30`; occurrences: 1; exact anchor:
```text
def restore_extension_stubs() -> object:
```

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/unit/bots/database/conftest.py` (MODIFY)


- `packages/ai-parrot/tests/unit/bots/database/conftest.py:243`; occurrences: 1; exact anchor:
```text
    ``sql_analyst`` plugin (one ``PostgresToolkit(tool_prefix="db")``).
```
Constructor sites verified at lines 243. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/unit/bots/database/test_compute_active_tools.py` (MODIFY)


- `packages/ai-parrot/tests/unit/bots/database/test_compute_active_tools.py:203`; occurrences: 1; exact anchor:
```text
        """One PostgresToolkit(tool_prefix='db') must expose exactly the same
```
Constructor sites verified at lines 203. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### FILL IN checklist


- [ ] `packages/ai-parrot/tests/bots/database/test_database_agent.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/bots/database/test_sql_toolkit_methods.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/integration/bots/database/test_feat_172_no_regression.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/tools/databasequery/test_integration.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/tools/databasequery/test_toolkit.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/tools/databasequery/test_toolkit_abstracttoolkit_contract.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/tools/databasequery/test_toolkit_ddl_guard.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/unit/bots/database/conftest.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/unit/bots/database/test_compute_active_tools.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 47: SQL agent, databasequery and replay regressions pass with original behavior assertions.

- [ ] Only update constructor/configuration fixtures; retain the production replay implementation.

- [ ] Exclusive because the loaded database conftest changes shared test fixtures.


## Validation Commands


- `pytest packages/ai-parrot/tests/bots/database/test_database_agent.py packages/ai-parrot/tests/bots/database/test_sql_toolkit_methods.py packages/ai-parrot/tests/integration/bots/database/test_feat_172_no_regression.py packages/ai-parrot/tests/tools/databasequery/test_integration.py packages/ai-parrot/tests/tools/databasequery/test_toolkit.py packages/ai-parrot/tests/tools/databasequery/test_toolkit_abstracttoolkit_contract.py packages/ai-parrot/tests/tools/databasequery/test_toolkit_ddl_guard.py packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py packages/ai-parrot/tests/unit/bots/database/test_compute_active_tools.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6236
- Feature: data-catalog
- Implementation SHA: b29c86d47d15633e0a7d6699d5ebb9fed4b367e2
- Closed at (UTC): 2026-12-08T04:34:00+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 775.8s · core database and dataset tests green; remaining merge-tier failures are querysource and linked-surface tests owned by TASK-6234/6235/6237 |
