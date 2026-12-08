# TASK-6224: DatabaseToolkit caller binding and SQL discovery/execution gate

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6221

**Assigned-to**: unassigned


## Context


Implement spec module(s) M6 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `SQLToolkit._check_query_safety` — verified: `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:578`; `PostgresToolkit._resolve_table` — verified: `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py:343`. No table gate exists: `execute_query` at `sql.py:297` calls only `_check_query_safety` · est. ~150 LOC — M6: SQL toolkit gate

Add data_catalog/catalog_connection constructor arguments and _catalog_view to DatabaseToolkit. Implement SQLToolkit._gate_sql and invoke before execution, explain and validation; qualify unqualified tables using primary_schema. Filter schema search, describe and generate_query after shared cache lookup without storing caller-specific metadata.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: DatabaseToolkit caller binding and SQL discovery/execution gate: TASK-6221: consume packages/ai-parrot/src/parrot/datacatalog/catalog.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py` | CREATE | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from typing import Any
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.datacatalog.caller import bind_caller, current_caller
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/caller.py`; available after its producer dependency

```python
from parrot.datacatalog.catalog import DataCatalog, CatalogView
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/catalog.py`; available after its producer dependency

```python
from parrot.datacatalog.models import CatalogAccessDenied, TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency

```python
from parrot.datacatalog.models import CatalogAccessDenied
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency

```python
import pytest
```
standard library / installed project dependency

```python
from unittest.mock import AsyncMock, MagicMock
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.bots.database.toolkits.sql import SQLToolkit
```
verified current source `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py`


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/bots/database/agent.py:548` — `async def create_system_prompt(self, **kwargs: Any) -> str`; symbol `sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent.create_system_prompt`.

- `packages/ai-parrot/src/parrot/bots/database/agent.py:588` — `async def ask(self, question: str, user_role: Optional[UserRole]=None, database: Optional[str]=None, context: Optional[str]=None, output_components: Optional[Union[str, OutputComponent]]=None, output_format: Optional[Any]=None, session_id: Optional[str]=None, user_id: Optional[str]=None, structured_output: Optional[Any]=None, output_mode: Optional[OutputMode]=None, **kwargs: Any) -> AIMessage`; symbol `sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent.ask`.

- `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py:31` — `class DatabaseToolkitConfig(BaseModel)`; symbol `sym:packages/ai-parrot/src/parrot/bots/database/toolkits/base.py#DatabaseToolkitConfig`.

- `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:46` — `class SQLToolkit(DatabaseToolkit)`; symbol `sym:packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py#SQLToolkit`.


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
      "path": "packages/ai-parrot/src/parrot/bots/database/toolkits/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent.create_system_prompt",
    "sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent.ask",
    "sym:packages/ai-parrot/src/parrot/bots/database/toolkits/base.py#DatabaseToolkitConfig",
    "sym:packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py#SQLToolkit"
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


### `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py` (MODIFY)


- `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py:137`; occurrences: 1; exact anchor:
```text
        self.tables = tables
```

```python
from typing import Any
from parrot.datacatalog.caller import bind_caller, current_caller
from parrot.datacatalog.catalog import DataCatalog, CatalogView
from parrot.datacatalog.models import CatalogAccessDenied, TRUSTED_INTERNAL
# Extend the existing constructor with data_catalog: Any = None and catalog_connection: str | None = None.
# Retain existing arguments and base initialization; normalize before exposing any tool.
# ADD these methods inside DatabaseToolkit:
async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
    """Bind the current caller on every wrapped tool call."""
    bind_caller(kwargs.get("_permission_context"))
async def _catalog_view(self) -> CatalogView | None:
    """Return None only for trusted code; otherwise resolve the current caller or deny."""
    # FILL IN: sentinel identity, missing-catalog denial, await catalog.resolve(current_caller()).
    raise NotImplementedError
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py` (MODIFY)


- `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:327`; occurrences: 1; exact anchor:
```text
        safety_error = self._check_query_safety(query)
```
- `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:205`; occurrences: 1; exact anchor:
```text
    async def generate_query(
```
- `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:384`; occurrences: 1; exact anchor:
```text
    async def explain_query(self, query: str) -> str:
```
- `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:520`; occurrences: 1; exact anchor:
```text
    async def validate_query(self, sql: str) -> Dict[str, Any]:
```
- `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:97`; occurrences: 1; exact anchor:
```text
    async def search_schema(
```
- `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:172`; occurrences: 1; exact anchor:
```text
    async def describe_table(
```

```python
from parrot.datacatalog.models import CatalogAccessDenied
# ADD inside SQLToolkit:
async def _gate_sql(self, sql: str) -> str:
    """Authorize physical tables using this toolkit's driver, schema, dialect and connection."""
    view = await self._catalog_view()
    if view is None:
        return sql
    # FILL IN: qualify unqualified tables safely, then view.authorize_sql with actual driver/dialect.
    raise NotImplementedError
# FILL IN: execute_query/explain_query/validate_query call _gate_sql before data access.
# Preserve QueryExecutionResponse, RetryContext, dict and string error contracts.
# FILL IN: search_schema, describe_table and generate_query filter after metadata lookup.
# Do not place caller-specific decisions into cache_partition or shared instance attributes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.bots.database.toolkits.sql import SQLToolkit
from parrot.datacatalog.models import CatalogAccessDenied, TRUSTED_INTERNAL

@pytest.mark.asyncio
async def test_execute_query_table_gate() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_search_schema_filtered_after_cache() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_explain_validate_execute_sql_gated() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### FILL IN checklist


- [ ] `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 13, 23–25, 28–29: all SQL/discovery surfaces obey the same connection-scoped view; denial uses existing response shapes.

- [ ] A second caller cannot observe tables warmed by another caller; errors do not reveal hidden entries.

- [ ] DatabaseAgent.create_system_prompt at agent.py:548 delegates supplied context; ask at :707–732 adds schema names only, not a table catalog. Cover prompt table discovery through filtered toolkit results; do not modify agent.py.


## Validation Commands


- `pytest packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6224
- Feature: data-catalog
- Implementation SHA: 94161f5b71701d3daed037805e705ecd9a955cc1
- Closed at (UTC): 2026-12-08T03:14:00+00:00
- Fix commits: 94161f5b71701d3daed037805e705ecd9a955cc1

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 600.5s · Tokens: 206054/55118 · feedback coder-feedback:9a89011c92db213de4ae6f84 · MERGE VALIDATION RED: 15 default-deny failures in tests/bots/database/test_sql_toolkit_methods.py, to be migrated by TASK-6236 (task tests 8 passed) · ledger issue:9576af7c30c0 |
