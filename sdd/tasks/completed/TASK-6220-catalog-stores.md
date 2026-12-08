# TASK-6220: Catalog protocol and in-memory/Postgres stores

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6218

**Assigned-to**: unassigned


## Context


Implement spec module(s) M3 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `MetricStore` shape — verified: `packages/ai-parrot/src/parrot/metrics/store.py:11`; `PgMetricDefinitionStore` idiom — verified: `packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py:143`; `default_dsn` — verified: `packages/ai-parrot/src/parrot/conf.py:72`. Does NOT Exist `CatalogStore`, `navigator.data_catalog` (query: `grep -rn "data_catalog" packages/*/src`) · est. ~200 LOC — M3: catalog stores

Implement CatalogStore, CatalogVersionConflict and both stores; match the spec DDL and parameterized AsyncDB idiom. Use atomic expected_version predicates and deep copies in memory so callers cannot mutate stored records.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: Catalog protocol and in-memory/Postgres stores: TASK-6218: consume packages/ai-parrot/src/parrot/datacatalog/models.py, packages/ai-parrot/src/parrot/datacatalog/__init__.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot/src/parrot/datacatalog/store.py` | CREATE | Scoped module deliverable |

| `packages/ai-parrot/src/parrot/datacatalog/pg.py` | CREATE | Scoped module deliverable |

| `packages/ai-parrot/tests/datacatalog/test_store.py` | CREATE | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from __future__ import annotations
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from collections.abc import Iterable
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from typing import Protocol, runtime_checkable
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from uuid import uuid4
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from .models import CatalogEntry, CatalogGrant
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency

```python
import logging
```
standard library / installed project dependency

```python
from typing import Any
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from asyncdb import AsyncDB
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.conf import default_dsn
```
verified current source `packages/ai-parrot/src/parrot/conf.py`

```python
from .store import CatalogVersionConflict
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/store.py`; available after its producer dependency

```python
import pytest
```
standard library / installed project dependency

```python
from unittest.mock import AsyncMock, MagicMock
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.datacatalog.store import CatalogVersionConflict, InMemoryCatalogStore
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/store.py`; available after its producer dependency

```python
from parrot.datacatalog.pg import PgCatalogStore
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/pg.py`; available after its producer dependency


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/metrics/store.py:11` — `class MetricStore(Protocol)`; symbol `sym:packages/ai-parrot/src/parrot/metrics/store.py#MetricStore`.

- `packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py:143` — `class PgMetricDefinitionStore()`; symbol `sym:packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py#PgMetricDefinitionStore`.

- `packages/ai-parrot/src/parrot/conf.py:76` — `default_dsn = None`; symbol `sym:packages/ai-parrot/src/parrot/conf.py#default_dsn`.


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
      "path": "packages/ai-parrot/src/parrot/datacatalog/store.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/datacatalog/pg.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_store.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/metrics/store.py#MetricStore",
    "sym:packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py#PgMetricDefinitionStore",
    "sym:packages/ai-parrot/src/parrot/conf.py#default_dsn"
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


### `packages/ai-parrot/src/parrot/datacatalog/store.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Async catalog persistence contracts and an isolated in-memory implementation."""
from __future__ import annotations
from collections.abc import Iterable
from typing import Protocol, runtime_checkable
from uuid import uuid4
from .models import CatalogEntry, CatalogGrant

class CatalogVersionConflict(ValueError):
    """A conditional update observed a different stored version."""

@runtime_checkable
class CatalogStore(Protocol):
    async def get(self, entry_id: str) -> CatalogEntry | None:
        """Return one row or None."""
        ...
    async def list(self, *, tenants: Iterable[str] | None, grant: CatalogGrant | None = None,
                   include_inactive: bool = False) -> list[CatalogEntry]:
        """Return globals plus selected tenants, optionally all tenants."""
        ...
    async def save(self, entry: CatalogEntry, *, expected_version: int | None = None) -> CatalogEntry:
        """Insert or version-check and increment an update."""
        ...
    async def delete(self, entry_id: str) -> bool:
        """Delete an existing row and report whether it existed."""
        ...

class InMemoryCatalogStore:
    """Copy-on-read/write store with the same uniqueness and version rules as Pg."""
    def __init__(self) -> None:
        self._entries: dict[str, CatalogEntry] = {}
    async def get(self, entry_id: str) -> CatalogEntry | None:
        """Return an independent copy of the stored row."""
        # FILL IN: copy-or-None.
        raise NotImplementedError
    async def list(self, *, tenants: Iterable[str] | None, grant: CatalogGrant | None = None,
                   include_inactive: bool = False) -> list[CatalogEntry]:
        """Apply namespace, grant and active filters without clearance decisions."""
        # FILL IN: M3 filters; copy returned entries.
        raise NotImplementedError
    async def save(self, entry: CatalogEntry, *, expected_version: int | None = None) -> CatalogEntry:
        """Enforce uniqueness and atomic version semantics in memory."""
        # FILL IN: UUID insert, uniqueness, version check, independent returned copy.
        raise NotImplementedError
    async def delete(self, entry_id: str) -> bool:
        """Delete exactly the requested entry."""
        return self._entries.pop(entry_id, None) is not None
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### `packages/ai-parrot/src/parrot/datacatalog/pg.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Postgres catalog store with bound values and per-operation async connections."""
from __future__ import annotations
import logging
from collections.abc import Iterable
from typing import Any
from asyncdb import AsyncDB
from parrot.conf import default_dsn
from .models import CatalogEntry, CatalogGrant
from .store import CatalogVersionConflict

class PgCatalogStore:
    """Persist catalog rows in navigator.data_catalog."""
    def __init__(self, dsn: str | None = None) -> None:
        self.dsn = dsn or default_dsn
        self.logger = logging.getLogger(__name__)
        self._schema_ensured = False

    async def ensure_schema(self) -> None:
        """Install the exact idempotent DDL in spec section 2."""
        # FILL IN: fresh AsyncDB connection; preserve real errors; mark ready only on success.
        raise NotImplementedError

    async def get(self, entry_id: str) -> CatalogEntry | None:
        """Fetch one row using a bound UUID, returning a validated model."""
        # FILL IN: schema readiness, fresh connection, row conversion.
        raise NotImplementedError

    async def list(self, *, tenants: Iterable[str] | None, grant: CatalogGrant | None = None,
                   include_inactive: bool = False) -> list[CatalogEntry]:
        """Select globals and allowed namespaces with bound ANY predicates."""
        # FILL IN: fixed field-to-column mapping, independent value parameters; no clearance.
        raise NotImplementedError

    async def save(self, entry: CatalogEntry, *, expected_version: int | None = None) -> CatalogEntry:
        """Insert or atomically update a row, incrementing its version."""
        # FILL IN: conditional UPDATE RETURNING, conflict classification, native JSONB mappings.
        raise NotImplementedError

    async def delete(self, entry_id: str) -> bool:
        """Delete with RETURNING and report row existence."""
        # FILL IN: fresh connection, one bound entry_id.
        raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### `packages/ai-parrot/tests/datacatalog/test_store.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.store import CatalogVersionConflict, InMemoryCatalogStore
from parrot.datacatalog.pg import PgCatalogStore

@pytest.mark.asyncio
async def test_store_contract() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### FILL IN checklist


- [ ] `packages/ai-parrot/src/parrot/datacatalog/store.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/src/parrot/datacatalog/pg.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_store.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 8–9: tenant/name and global-name uniqueness, CRUD, grant filters, inactive filtering and versions agree across backends.

- [ ] Use fresh async connections per operation; JSONB receives native mappings, never JSON strings.

- [ ] Run Pg behavioral tests against a recording async connection fake, asserting bound values and conflict results; no live DB needed.


## Validation Commands


- `pytest packages/ai-parrot/tests/datacatalog/test_store.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note


- Implementation SHA: e781f48b44acff81daa82fa00f5b4ae23f737b23 (merged in 8ae9e2f85a)
- Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 384.2s · Tokens: 149687/38884
- Review: coder-review:25df54c22b4cc171fa6cb4f5, no corrections. Merge-tier validation 6d481c49:W2:merge completed.
- Closed with close_task.sh, not `task finalize`: the review was recorded after the TASK-6219 fix commit, so its head is not an ancestor of this task's commit.
- No live Postgres was exercised for PgCatalogStore.
