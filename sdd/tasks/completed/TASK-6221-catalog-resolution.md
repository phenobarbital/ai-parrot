# TASK-6221: Per-caller catalog resolution and SQL authorization

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6218, TASK-6219, TASK-6220

**Assigned-to**: unassigned


## Context


Implement spec module(s) M4 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `physical_tables` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py:69`; `inject_rls_sql` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/rls.py:72`. Does NOT Exist `DataCatalog`, `CatalogView` (same query as M1) · est. ~220 LOC — M4: resolver and view

Implement DataCatalog and immutable CatalogView, cache rows only, and apply grant/tenant/shadow/clearance decisions per call. Implement from_config, slug membership, connection-scoped tables, authorize_sql and datasource materialization. Use a separate unfiltered query-slug lookup solely for is_catalogued_slug; never expose its rows.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: Per-caller catalog resolution and SQL authorization: TASK-6218: consume packages/ai-parrot/src/parrot/datacatalog/models.py, packages/ai-parrot/src/parrot/datacatalog/__init__.py; TASK-6219: consume packages/ai-parrot/src/parrot/datacatalog/caller.py; TASK-6220: consume packages/ai-parrot/src/parrot/datacatalog/store.py, packages/ai-parrot/src/parrot/datacatalog/pg.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | CREATE | Scoped module deliverable |

| `packages/ai-parrot/tests/datacatalog/test_catalog.py` | CREATE | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from __future__ import annotations
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
import logging
```
standard library / installed project dependency

```python
import os
```
standard library / installed project dependency

```python
import time
```
standard library / installed project dependency

```python
from dataclasses import dataclass, field
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from pydantic import BaseModel
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.tools.dataset_manager.sources.resolver import physical_tables, ReadOnlyViolation
```
verified current source `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py`

```python
from parrot.tools.dataset_manager.sources.rls import inject_rls_sql
```
verified current source `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/rls.py`

```python
from parrot.auth.rls_registry import RlsPredicate
```
verified current source `packages/ai-parrot/src/parrot/auth/rls_registry.py`

```python
from .caller import CallerScope, ClearanceResolver
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/caller.py`; available after its producer dependency

```python
from .models import CatalogAccessDenied, CatalogEntry, CatalogGrant, Confidentiality, ResolvedEntry
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency

```python
from .pg import PgCatalogStore
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/pg.py`; available after its producer dependency

```python
from .store import CatalogStore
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
from parrot.datacatalog.catalog import DataCatalog, CatalogView
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/catalog.py`; available after its producer dependency

```python
from parrot.datacatalog.caller import CallerScope
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/caller.py`; available after its producer dependency

```python
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency

```python
from parrot.datacatalog.store import InMemoryCatalogStore
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/store.py`; available after its producer dependency


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py:69` — `def physical_tables(sql: str, dialect: str) -> set[str]`; symbol `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py#physical_tables`.

- `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py:39` — `class ReadOnlyViolation(Exception)`; symbol `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py#ReadOnlyViolation`.

- `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/rls.py:72` — `def inject_rls_sql(sql: str, dialect: str, predicates: 'list[RlsPredicate]') -> tuple[str, dict[str, list[str]]]`; symbol `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/rls.py#inject_rls_sql`.

- `packages/ai-parrot/src/parrot/auth/rls_registry.py:70` — `class RlsPredicate(BaseModel)`; symbol `sym:packages/ai-parrot/src/parrot/auth/rls_registry.py#RlsPredicate`.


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
      "path": "packages/ai-parrot/src/parrot/datacatalog/catalog.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_catalog.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py#physical_tables",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py#ReadOnlyViolation",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/rls.py#inject_rls_sql",
    "sym:packages/ai-parrot/src/parrot/auth/rls_registry.py#RlsPredicate"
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


### `packages/ai-parrot/src/parrot/datacatalog/catalog.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Resolve catalog rows into immutable per-caller capabilities."""
from __future__ import annotations
import logging
import os
import time
from dataclasses import dataclass, field
from pydantic import BaseModel
from parrot.tools.dataset_manager.sources.resolver import physical_tables, ReadOnlyViolation
from parrot.tools.dataset_manager.sources.rls import inject_rls_sql
from parrot.auth.rls_registry import RlsPredicate
from .caller import CallerScope, ClearanceResolver
from .models import CatalogAccessDenied, CatalogEntry, CatalogGrant, Confidentiality, ResolvedEntry
from .pg import PgCatalogStore
from .store import CatalogStore

class DataCatalog:
    """Cache source rows, never caller visibility or a resolved view."""
    def __init__(self, store: CatalogStore, *, grant: CatalogGrant | None = None,
                 clearance: ClearanceResolver | None = None, ttl: float = 30.0,
                 authenticated_clearance: Confidentiality = Confidentiality.INTERNAL) -> None:
        # FILL IN: store immutable config, cache state and environment defaults from M4.
        self.logger = logging.getLogger(__name__)

    @classmethod
    def from_config(cls, value: DataCatalog | CatalogGrant | dict | None) -> DataCatalog | None:
        """Normalize a declarative grant; reject the sentinel here."""
        # FILL IN: preserve instance and None; validate grant mappings before creating Pg store.
        raise NotImplementedError

    async def resolve(self, caller: CallerScope) -> CatalogView:
        """Intersect grant, tenant, shadowing, active status and per-call clearance."""
        # FILL IN: M4 truth table, canonical hashable cache key, unfiltered slug-key query.
        raise NotImplementedError

    def invalidate(self) -> None:
        """Drop row caches after a local mutation."""
        # FILL IN: clear all row and slug-key caches.
        raise NotImplementedError

@dataclass(frozen=True)
class CatalogView:
    """Capabilities for one resolved call; hidden slug keys are never serialized."""
    entries: tuple[ResolvedEntry, ...]
    _catalogued_slugs: frozenset[tuple[str | None, str]] = field(default_factory=frozenset, repr=False)

    def slug(self, slug: str, *, source_tenant: str | None) -> list[ResolvedEntry]:
        """Return only visible query_slug descriptors in the requested source store."""
        # FILL IN: compare payload.slug and entry.source_tenant.
        raise NotImplementedError
    def is_catalogued_slug(self, slug: str, *, source_tenant: str | None) -> bool:
        """Check private global slug membership for migration refusal only."""
        return (source_tenant, slug) in self._catalogued_slugs
    def tables(self, *, driver: str, connection_env: str | None) -> dict[str, list[ResolvedEntry]]:
        """Group visible table descriptors by normalized schema.table and connection."""
        # FILL IN: normalize driver aliases without conflating connections.
        raise NotImplementedError
    def authorize_sql(self, sql: str, *, driver: str, dialect: str,
                      connection_env: str | None) -> str:
        """Authorize all physical tables and force safe tenant predicates before execution."""
        # FILL IN: fail closed on invalid/ambiguous SQL; never post-filter aggregate leakage.
        # inject_rls_sql wraps a SELECT; reject shapes it cannot safely tenant-isolate.
        raise NotImplementedError
    def datasources(self) -> list[BaseModel]:
        """Copy visible descriptors, resolve env DSNs and add tenant/provenance metadata."""
        # FILL IN: M4 resolution, unset-variable warning, deep copies and deterministic order.
        raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### `packages/ai-parrot/tests/datacatalog/test_catalog.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.catalog import DataCatalog, CatalogView
from parrot.datacatalog.caller import CallerScope
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality
from parrot.datacatalog.store import InMemoryCatalogStore

@pytest.mark.asyncio
async def test_view_grant_tenant_clearance_intersection() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_view_tenant_shadows_global() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_view_exposed_names() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_view_active_tenant_from_grant() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_authorize_sql() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_datasources_resolve_env_and_filter() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_catalog_cache_is_not_per_caller() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_clearance_without_resolver() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### FILL IN checklist


- [ ] `packages/ai-parrot/src/parrot/datacatalog/catalog.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_catalog.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 5–6, 10–15: reproduce the complete per-tenant shadowing and naming matrix, including empty effective tenant sets.

- [ ] No resolver: authenticated clearance defaults INTERNAL, anonymous PUBLIC; configured failing resolver PUBLIC.

- [ ] SQL rejects parse failures, empty extraction, three-part names, wrong connections, and unauthorized tables before I/O.

- [ ] Tenant predicates cannot be bypassed by nested queries, joins, projections or aggregates; deny unsupported shapes safely.

- [ ] Datasource copies resolve environment values at use time, preserve provenance and never mutate cached payloads.


## Validation Commands


- `pytest packages/ai-parrot/tests/datacatalog/test_catalog.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6221
- Feature: data-catalog
- Implementation SHA: 245e934c095d032119e8baed9ff2b0161f1e889e
- Closed at (UTC): 2026-12-08T02:55:59+00:00
- Fix commits: 245e934c095d032119e8baed9ff2b0161f1e889e

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 510.9s · Tokens: n/a · feedback coder-feedback:64042a70fae7e7cac09bf20d (SQL gate bypasses fixed in 245e934c09; test_catalog 25 passed) |
