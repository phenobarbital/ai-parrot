# TASK-6227: DatasetManager catalog configuration and replay adapter

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6221

**Assigned-to**: unassigned


## Context


Implement spec module(s) M8 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `DatasetManager.replay_datasources` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2444`; `_register_context_datasources` — verified: `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:556` · est. ~70 LOC — M8: DatasetManager adapter

Add the runtime catalog argument, declarative grant field, and load_catalog. Resolve descriptors on the session-owned manager only. Reject expose_admin_tools with a catalog and hide load_catalog from generated LLM tools. Import CatalogGrant after the existing DatasourceSpec alias in config.py; models.py already defines CatalogGrant before importing that alias.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Existing tests may go red (expected — do NOT edit them)**: default deny breaks pre-existing tests that build a gated
toolkit without `data_catalog`; TASK-6234 to TASK-6237 migrate them. Edit ONLY the files listed under "Files to Create /
Modify": editing any other file rejects the whole delivery. Run only the listed Validation Commands.

**Parallelism**: DatasetManager catalog configuration and replay adapter: TASK-6221: consume packages/ai-parrot/src/parrot/datacatalog/catalog.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` | CREATE | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from parrot.datacatalog.caller import CallerScope, current_caller
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/caller.py`; available after its producer dependency

```python
from parrot.datacatalog.catalog import DataCatalog
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/catalog.py`; available after its producer dependency

```python
from parrot.datacatalog.models import CatalogGrant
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
from parrot.tools.dataset_manager.tool import DatasetManager
```
verified current source `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`

```python
from parrot.datacatalog.caller import CallerScope
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/caller.py`; available after its producer dependency


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2444` — `async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]`; symbol `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.replay_datasources`.

- `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:118` — `DatasourceSpec = Annotated[`; symbol `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#DatasourceSpec`.

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:157` — `class DatasetInfo(BaseModel)`; symbol `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetInfo`.

- `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:17` — `class _DatasourceBase(BaseModel)`; symbol `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#_DatasourceBase`.

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:691` — `class DatasetManager(AbstractToolkit)`; symbol `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager`.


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
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/config.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.replay_datasources",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#DatasourceSpec",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetInfo",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#_DatasourceBase",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager"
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


### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)


- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:774`; occurrences: 1; exact anchor:
```text
        contexts: Optional[Dict[str, List[Any]]] = None,
```
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2444`; occurrences: 1; exact anchor:
```text
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:
```

```python
from parrot.datacatalog.caller import CallerScope, current_caller
from parrot.datacatalog.catalog import DataCatalog
# Extend __init__ with data_catalog: Any = None before **kwargs; normalize the grant.
# Reject catalog + expose_admin_tools and exclude load_catalog from generated LLM tool names.
# ADD inside DatasetManager immediately BEFORE replay_datasources (leave replay unchanged):
async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:
    """Replay this session owner's resolved descriptors and return registered names."""
    # FILL IN: no catalog -> []; resolve caller/default and await replay_datasources(view.datasources()).
    raise NotImplementedError
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py` (MODIFY)


- `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:145`; occurrences: 1; exact anchor:
```text
    contexts: dict[str, list[DatasourceSpec]] = Field(default_factory=dict)
```

```python
# INSERT after DatasourceSpec is fully defined and before DatasetManagerConfig:
from parrot.datacatalog.models import CatalogGrant  # noqa: E402
# ADD inside DatasetManagerConfig after contexts; preserve all validators:
data_catalog: CatalogGrant | None = None
# FILL IN: bidirectional fresh-process import tests; do not loosen extra="forbid".
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.tools.dataset_manager.tool import DatasetManager
from parrot.datacatalog.caller import CallerScope

@pytest.mark.asyncio
async def test_load_catalog_registers_view() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### FILL IN checklist


- [ ] `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 3, 33–35: no catalog returns []; public-only anonymous view; replay returns exactly registered names.

- [ ] Do not change replay_datasources; preserve all existing context validation.

- [ ] Test importing config before models and models before config in fresh subprocesses; no circular import or incomplete Pydantic schema.


## Validation Commands


- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note


Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 312.4s · Tokens: 161691/27981.
Reviewed with no corrections. `tests/datacatalog/test_dataset_manager_catalog.py`: 9 passed.
The combined TASK-6223/6227 merge validation was RED only on default-deny failures in querysource, database toolkit and
linked-surface tests, which TASK-6234 to TASK-6237 migrate.
Closed with `close_task.sh`: the task merge was no longer HEAD after the TASK-6223 commits, so `finalize` could not run.
