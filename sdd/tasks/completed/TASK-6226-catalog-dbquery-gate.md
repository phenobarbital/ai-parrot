# TASK-6226: DatabaseQueryToolkit query and metadata gate

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6221

**Assigned-to**: unassigned


## Context


Implement spec module(s) M7 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `resolve_physical_resources` — verified: `resolver.py:120`; existing guard chain — verified: `packages/ai-parrot/src/parrot/tools/databasequery/tool.py:591` · est. ~80 LOC — M7: DatabaseQueryToolkit gate

Pop data_catalog before superclass construction; bind callers; implement _gate and apply to query, row, validate and table metadata paths. Reject model credentials and non-SQL drivers before source resolution, select one catalog connection, and filter database metadata.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Existing tests may go red (expected — do NOT edit them)**: default deny breaks pre-existing tests that build a gated
toolkit without `data_catalog`; TASK-6234 to TASK-6237 migrate them. Edit ONLY the files listed under "Files to Create /
Modify": editing any other file rejects the whole delivery. Run only the listed Validation Commands.

**Parallelism**: DatabaseQueryToolkit query and metadata gate: TASK-6221: consume packages/ai-parrot/src/parrot/datacatalog/catalog.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/tests/datacatalog/test_dbquery_gate.py` | CREATE | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from parrot.datacatalog.caller import bind_caller, current_caller
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/caller.py`; available after its producer dependency

```python
from parrot.datacatalog.catalog import DataCatalog
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/catalog.py`; available after its producer dependency

```python
from parrot.datacatalog.models import CatalogAccessDenied, TRUSTED_INTERNAL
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
from parrot.tools.databasequery.toolkit import DatabaseQueryToolkit
```
verified current source `packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py`


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/tools/databasequery/tool.py:546` — `async def _execute(self, driver: str, query: str, credentials: Optional[Dict[str, Any]]=None, dsn: Optional[str]=None, output_format: str='pandas', query_timeout: int=300, max_rows: int=10000, **kwargs) -> Union[pd.DataFrame, str]`; symbol `sym:packages/ai-parrot/src/parrot/tools/databasequery/tool.py#DatabaseQueryTool._execute`.

- `packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py:115` — `class DatabaseQueryToolkit(AbstractToolkit)`; symbol `sym:packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py#DatabaseQueryToolkit`.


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
      "path": "packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_dbquery_gate.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/databasequery/tool.py#DatabaseQueryTool._execute",
    "sym:packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py#DatabaseQueryToolkit"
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


### `packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py` (MODIFY)


- `packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py:166`; occurrences: 1; exact anchor:
```text
        output_dir = kwargs.pop("output_dir", None)
```
- `packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py:355`; occurrences: 1; exact anchor:
```text
    async def execute_database_query(
```

```python
from parrot.datacatalog.caller import bind_caller, current_caller
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import CatalogAccessDenied, TRUSTED_INTERNAL
# Pop data_catalog in __init__ before calling super; preserve the trusted sentinel by identity.
# ADD inside DatabaseQueryToolkit:
async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
    """Bind caller context for each wrapped tool invocation."""
    bind_caller(kwargs.get("_permission_context"))
async def _gate(self, driver: str, query: str | None,
                credentials: dict[str, Any] | None) -> tuple[str | None, dict[str, Any] | None]:
    """Authorize before resolving any source; return only server-resolved credentials."""
    # FILL IN: missing/trusted/catalog modes, reject credentials, match one connection, authorize SQL.
    raise NotImplementedError
# FILL IN: query/row/validate/table-metadata call the gate; database metadata is view-filtered.
# test_connection denies unless trusted. Existing safety validator and source cleanup remain.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/datacatalog/test_dbquery_gate.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.tools.databasequery.toolkit import DatabaseQueryToolkit
from parrot.datacatalog.models import CatalogAccessDenied, TRUSTED_INTERNAL

@pytest.mark.asyncio
async def test_dbquery_gate() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_direct_call_equals_tool_call() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### FILL IN checklist


- [ ] `packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_dbquery_gate.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 30–32: mixed connections and foreign tables denied; environment connection resolution never accepts caller credentials.

- [ ] test_connection denies unless trusted; trusted calls preserve their original arguments.

- [ ] Keep the existing QueryValidator safety checks and source lifecycle after the catalog gate; test direct and wrapped calls.


## Validation Commands


- `pytest packages/ai-parrot/tests/datacatalog/test_dbquery_gate.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note


Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 693.5s · Tokens: 263707/63474.
Reviewed with no corrections. `tests/datacatalog/test_dbquery_gate.py`: 4 passed.
Merge validation was RED: `tests/tools/databasequery/test_toolkit_ddl_guard.py` (30) and
`test_toolkit_abstracttoolkit_contract.py` (2) fail from default deny and from older expectations
(`validate_database_query`, 4 tools instead of 6) that do not match the pre-change toolkit. TASK-6236 migrates them.
Closed with `close_task.sh`: the task merge was no longer HEAD after the TASK-6222 commits, so `finalize` could not run.
