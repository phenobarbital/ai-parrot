# TASK-6240: Adversarial catalog discovery and execution matrix

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6221, TASK-6226, TASK-6227, TASK-6232, TASK-6233

**Assigned-to**: unassigned


## Context


Implement spec module(s) M4, M5, M6, M7, M8 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `physical_tables` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py:69`; `inject_rls_sql` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/rls.py:72`. Does NOT Exist `DataCatalog`, `CatalogView` (same query as M1) · est. ~220 LOC — M4: resolver and view

**Ladder**: R7 · reuses `SlugCatalog.get_allowed` — verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:202`; `TenantGuard` — verified: `catalog.py:119`; `forced_conditions` — verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py:110`. No caller check exists: `_pre_execute` at `toolkit.py:860` only blocks the write tool · est. ~120 LOC — M5: QuerySource gate

**Ladder**: R7 · reuses `SQLToolkit._check_query_safety` — verified: `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:578`; `PostgresToolkit._resolve_table` — verified: `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py:343`. No table gate exists: `execute_query` at `sql.py:297` calls only `_check_query_safety` · est. ~150 LOC — M6: SQL toolkit gate

**Ladder**: R7 · reuses `resolve_physical_resources` — verified: `resolver.py:120`; existing guard chain — verified: `packages/ai-parrot/src/parrot/tools/databasequery/tool.py:591` · est. ~80 LOC — M7: DatabaseQueryToolkit gate

**Ladder**: R7 · reuses `DatasetManager.replay_datasources` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2444`; `_register_context_datasources` — verified: `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:556` · est. ~70 LOC — M8: DatasetManager adapter

Complete the spec cross-path matrix across resolver, QuerySource, SQL, databasequery and DatasetManager after their individual gates land. Assert discovery and execution together, using the same anonymous, single-tenant, multi-tenant, narrowed and insufficient-clearance identities.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: Adversarial catalog discovery and execution matrix: TASK-6221: serialize writes to packages/ai-parrot/tests/datacatalog/test_catalog.py; TASK-6226: serialize writes to packages/ai-parrot/tests/datacatalog/test_dbquery_gate.py; TASK-6227: serialize writes to packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py; TASK-6232: serialize writes to packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py; TASK-6233: serialize writes to packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot/tests/datacatalog/test_catalog.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot/tests/datacatalog/test_dbquery_gate.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` | MODIFY | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
import pytest
```
standard library / installed project dependency

```python
from unittest.mock import AsyncMock, MagicMock
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency


### Existing Signatures to Use


No existing Python symbols are consumed; retain the verified file anchors below.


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
      "path": "packages/ai-parrot/tests/datacatalog/test_catalog.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_dbquery_gate.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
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


### `packages/ai-parrot/tests/datacatalog/test_catalog.py` (MODIFY)


File does not exist in the baseline; it is created by TASK-6221. Do not CREATE it again. After that dependency lands, verify this declared anchor (expected occurrence: 1) before appending:
```text
async def test_view_grant_tenant_clearance_intersection() -> None:
```

```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL
# APPEND cases and local fixtures; preserve all previous tests.
@pytest.mark.asyncio
async def test_cross_path_matrix() -> None:
    """Verify this task scope and acceptance matrix using real catalog boundaries."""
    # FILL IN: scope-specific cases, recording I/O fakes, negative assertions and concurrency.
    raise NotImplementedError
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py` (MODIFY)


File does not exist in the baseline; it is created by TASK-6224. Do not CREATE it again. After that dependency lands, verify this declared anchor (expected occurrence: 1) before appending:
```text
async def test_execute_query_table_gate() -> None:
```

```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL
# APPEND cases and local fixtures; preserve all previous tests.
@pytest.mark.asyncio
async def test_cross_path_matrix() -> None:
    """Verify this task scope and acceptance matrix using real catalog boundaries."""
    # FILL IN: scope-specific cases, recording I/O fakes, negative assertions and concurrency.
    raise NotImplementedError
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/datacatalog/test_dbquery_gate.py` (MODIFY)


File does not exist in the baseline; it is created by TASK-6226. Do not CREATE it again. After that dependency lands, verify this declared anchor (expected occurrence: 1) before appending:
```text
async def test_dbquery_gate() -> None:
```

```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL
# APPEND cases and local fixtures; preserve all previous tests.
@pytest.mark.asyncio
async def test_cross_path_matrix() -> None:
    """Verify this task scope and acceptance matrix using real catalog boundaries."""
    # FILL IN: scope-specific cases, recording I/O fakes, negative assertions and concurrency.
    raise NotImplementedError
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py` (MODIFY)


File does not exist in the baseline; it is created by TASK-6222. Do not CREATE it again. After that dependency lands, verify this declared anchor (expected occurrence: 1) before appending:
```text
async def test_slug_gate_matrix() -> None:
```

```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL
# APPEND cases and local fixtures; preserve all previous tests.
@pytest.mark.asyncio
async def test_cross_path_matrix() -> None:
    """Verify this task scope and acceptance matrix using real catalog boundaries."""
    # FILL IN: scope-specific cases, recording I/O fakes, negative assertions and concurrency.
    raise NotImplementedError
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` (MODIFY)


File does not exist in the baseline; it is created by TASK-6227. Do not CREATE it again. After that dependency lands, verify this declared anchor (expected occurrence: 1) before appending:
```text
async def test_load_catalog_registers_view() -> None:
```

```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL
# APPEND cases and local fixtures; preserve all previous tests.
@pytest.mark.asyncio
async def test_cross_path_matrix() -> None:
    """Verify this task scope and acceptance matrix using real catalog boundaries."""
    # FILL IN: scope-specific cases, recording I/O fakes, negative assertions and concurrency.
    raise NotImplementedError
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### FILL IN checklist


- [ ] `packages/ai-parrot/tests/datacatalog/test_catalog.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_dbquery_gate.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 4–5, 10–21, 23–35, 50: direct and ToolkitTool calls agree; concurrency and cache reuse cannot cross caller boundaries.

- [ ] Include catalogued-but-invisible migration refusal, misfiled slug tenant, mixed connection SQL and nested/aggregate tenant predicates.

- [ ] No shared conftest: keep fixtures local to the already-declared test modules.


## Validation Commands


- `pytest packages/ai-parrot/tests/datacatalog/test_catalog.py packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py packages/ai-parrot/tests/datacatalog/test_dbquery_gate.py packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6240
- Feature: data-catalog
- Implementation SHA: 0f408fc85c54e58fcf3278794f40754ac264b353
- Closed at (UTC): 2026-12-08T05:52:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 2 (native haiku delivered nothing: auto mode gave no verdict on its Bash calls) · Duration: 346.6s · merge validation green |
