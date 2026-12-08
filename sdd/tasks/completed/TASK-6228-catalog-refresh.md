# TASK-6228: Metadata refresh through existing datasource adapters

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6221

**Assigned-to**: unassigned


## Context


Implement spec module(s) M10 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `DataSource.prefetch_schema` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py:54`; `replay_datasources` (as M8) · est. ~50 LOC — M10: metadata refresh

Build a single resolved descriptor using CatalogView.datasources; replay into a private DatasetManager. Use get_dataset_entry(name).source.prefetch_schema() as the verified schema accessor, never fetch_dataset. Require tenant for global templates; propagate failures as ValueError so the REST caller does not save partial metadata.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Existing tests may go red (expected — do NOT edit them)**: default deny breaks pre-existing tests that build a gated
toolkit without `data_catalog`; TASK-6234 to TASK-6237 migrate them. Edit ONLY the files listed under "Files to Create /
Modify": editing any other file rejects the whole delivery. Run only the listed Validation Commands.

**Parallelism**: Metadata refresh through existing datasource adapters: TASK-6221: consume packages/ai-parrot/src/parrot/datacatalog/catalog.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot/src/parrot/datacatalog/refresh.py` | CREATE | Scoped module deliverable |

| `packages/ai-parrot/tests/datacatalog/test_refresh.py` | CREATE | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from __future__ import annotations
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from typing import Any
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.tools.dataset_manager.tool import DatasetManager
```
verified current source `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`

```python
from .catalog import CatalogView
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/catalog.py`; available after its producer dependency

```python
from .models import CatalogEntry, ResolvedEntry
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
from parrot.datacatalog.refresh import refresh_metadata
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/refresh.py`; available after its producer dependency


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2731` — `def get_dataset_entry(self, name: str) -> Optional[DatasetEntry]`; symbol `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_dataset_entry`.

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:229` — `class DatasetEntry()`; symbol `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry`.

- `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py:54` — `async def prefetch_schema(self) -> Dict[str, str]`; symbol `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py#DataSource.prefetch_schema`.

- `packages/ai-parrot/src/parrot/tools/toolkit.py:427` — `async def cleanup(self) -> None`; symbol `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.cleanup`.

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
      "path": "packages/ai-parrot/src/parrot/datacatalog/refresh.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_refresh.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_dataset_entry",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py#DataSource.prefetch_schema",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.cleanup",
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


### `packages/ai-parrot/src/parrot/datacatalog/refresh.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Metadata-only catalog refresh through existing datasource adapters."""
from __future__ import annotations
from typing import Any
from parrot.tools.dataset_manager.tool import DatasetManager
from .catalog import CatalogView
from .models import CatalogEntry, ResolvedEntry

async def refresh_metadata(entry: CatalogEntry, *, tenant: str | None = None) -> dict[str, Any]:
    """Read source schema in a private manager; fail without persisting partial results."""
    if entry.tenant_key and tenant is None:
        raise ValueError("A tenant is required to refresh a global template")
    resolved = ResolvedEntry(entry=entry, tenant=entry.tenant or tenant, exposed_name=entry.name)
    descriptors = CatalogView(entries=(resolved,)).datasources()
    if not descriptors:
        raise ValueError("The catalog source could not be resolved")
    manager = DatasetManager()
    try:
        names = await manager.replay_datasources(descriptors)
        if not names:
            raise ValueError("The catalog source did not register")
        registered = manager.get_dataset_entry(names[0])
        if registered is None or registered.source is None:
            raise ValueError("The catalog source is unavailable")
        columns = await registered.source.prefetch_schema()
        # FILL IN: sanitized source identity, kind and column mapping; no rows or credentials.
        raise NotImplementedError
    finally:
        # FILL IN: use the existing async toolkit cleanup lifecycle for the private manager.
        await manager.cleanup()
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### `packages/ai-parrot/tests/datacatalog/test_refresh.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.refresh import refresh_metadata

@pytest.mark.asyncio
async def test_refresh_metadata() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### FILL IN checklist


- [ ] `packages/ai-parrot/src/parrot/datacatalog/refresh.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_refresh.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 43: return columns/kind/source only, never rows, DSNs or credentials.

- [ ] Unset connection, skipped replay and missing registered source fail explicitly; release private manager resources.

- [ ] Source label comes from non-secret descriptor identity, not arbitrary source.describe() strings.


## Validation Commands


- `pytest packages/ai-parrot/tests/datacatalog/test_refresh.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6228
- Feature: data-catalog
- Implementation SHA: b40a77ebfa2624b980536e2d6e771cdc38329596
- Closed at (UTC): 2026-12-08T04:44:51+00:00
- Fix commits: b40a77ebfa2624b980536e2d6e771cdc38329596

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 271.5s · feedback coder-feedback:fd90928fc8ed141593f7a0e2 · remaining merge-tier failures are querysource and linked-surface tests owned by TASK-6234/6235/6237 |
