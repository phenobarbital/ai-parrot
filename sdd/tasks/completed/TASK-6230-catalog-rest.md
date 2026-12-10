# TASK-6230: REST catalog administration and refresh routes

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6221, TASK-6228, TASK-6229

**Assigned-to**: unassigned


## Context


Implement spec module(s) M9 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `MetricDefinitionsHandler` — verified: `packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py:29`; `metric_definitions_set` — verified: `packages/ai-parrot-server/src/parrot/server/migrations/providers.py:26`; route registration — verified: `packages/ai-parrot-server/src/parrot/manager/manager.py:2783`. Does NOT Exist `DataCatalogHandler` (query: `grep -rn "datacatalog" packages/ai-parrot-server/src`) · est. ~260 LOC — M9: REST handler and migration

Implement the three routes and GET/POST/PUT/DELETE dispatch using BaseView, the app-injected store and RequestScope. Use the shared PBAC evaluator when available; resolve read visibility per request. Before modifying or deleting, authorize the stored row tenant as well as a replacement body tenant to prevent moving a foreign row into scope.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: REST catalog administration and refresh routes: TASK-6221: consume packages/ai-parrot/src/parrot/datacatalog/catalog.py; TASK-6228: consume packages/ai-parrot/src/parrot/datacatalog/refresh.py; TASK-6229: serialize writes to packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py.

**External prerequisite — blocking**: FEAT-989 must be merged into this implementation checkout before this task starts. Verify `RequestScope.tenants` and its tenant-set tests. `external_dependencies` is informational; the executor must perform this check explicitly and stop if absent. Do not invent a local TASK dependency or implement FEAT-989 here.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot-server/src/parrot/handlers/datacatalog.py` | CREATE | Scoped module deliverable |

| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py` | MODIFY | Acceptance tests |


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
from datetime import datetime, timezone
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from typing import Any
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from aiohttp import web
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from navigator.views import BaseView
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from navigator_auth.decorators import is_authenticated, user_session
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from pydantic import ValidationError
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.handlers.scope import RequestScope, get_scope_resolver
```
verified current source `packages/ai-parrot-server/src/parrot/handlers/scope.py`

```python
from parrot.datacatalog.caller import CallerScope, PbacClearanceResolver
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/caller.py`; available after its producer dependency

```python
from parrot.datacatalog.catalog import DataCatalog
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/catalog.py`; available after its producer dependency

```python
from parrot.datacatalog.models import CatalogEntry
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency

```python
from parrot.datacatalog.pg import PgCatalogStore
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/pg.py`; available after its producer dependency

```python
from parrot.datacatalog.refresh import refresh_metadata
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/refresh.py`; available after its producer dependency

```python
from parrot.datacatalog.store import CatalogStore, CatalogVersionConflict
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/store.py`; available after its producer dependency

```python
from parrot.handlers.datacatalog import DataCatalogHandler
```
declared feature output `packages/ai-parrot-server/src/parrot/handlers/datacatalog.py`; available after its producer dependency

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


- `packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py:29` — `class MetricDefinitionsHandler(BaseView)`; symbol `sym:packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py#MetricDefinitionsHandler`.

- `packages/ai-parrot-server/src/parrot/handlers/scope.py:40` — `class RequestScope()`; symbol `sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#RequestScope`.

- `packages/ai-parrot-server/src/parrot/handlers/scope.py:145` — `def get_scope_resolver(app: Any) -> ScopeResolver`; symbol `sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#get_scope_resolver`.

- `packages/ai-parrot/src/parrot/auth/pbac.py:69` — `def setup_pbac(app: web.Application, policy_dir: str='policies', cache_ttl: int=30, default_effect: Optional[object]=None) -> 'tuple[Optional[PDP], Optional[PolicyEvaluator], Optional[Guardian]]'`; symbol `sym:packages/ai-parrot/src/parrot/auth/pbac.py#setup_pbac`.

- `packages/ai-parrot-server/src/parrot/manager/manager.py:174` — `class AgentNotFoundError(ParrotError)`; symbol `sym:packages/ai-parrot-server/src/parrot/manager/manager.py#AgentNotFoundError`.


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
      "path": "packages/ai-parrot-server/src/parrot/handlers/datacatalog.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/manager/manager.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py#MetricDefinitionsHandler",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#RequestScope",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#get_scope_resolver",
    "sym:packages/ai-parrot/src/parrot/auth/pbac.py#setup_pbac",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#AgentNotFoundError"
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


### `packages/ai-parrot-server/src/parrot/handlers/datacatalog.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Administrative and caller-visible REST catalog endpoints."""
from __future__ import annotations
import logging
from datetime import datetime, timezone
from typing import Any
from aiohttp import web
from navigator.views import BaseView
from navigator_auth.decorators import is_authenticated, user_session
from pydantic import ValidationError
from parrot.handlers.scope import RequestScope, get_scope_resolver
from parrot.datacatalog.caller import CallerScope, PbacClearanceResolver
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import CatalogEntry
from parrot.datacatalog.pg import PgCatalogStore
from parrot.datacatalog.refresh import refresh_metadata
from parrot.datacatalog.store import CatalogStore, CatalogVersionConflict

@is_authenticated()
@user_session()
class DataCatalogHandler(BaseView):
    """CRUD and refresh with scope checks on both existing and proposed namespaces."""
    def post_init(self, *args: Any, **kwargs: Any) -> None:
        """Initialize the handler audit logger."""
        self.logger = logging.getLogger(__name__)

    async def get(self) -> web.Response:
        """List or return one visible entry; hidden entry ids are 404."""
        # FILL IN: authenticated scope, catalog resolution, narrowing filters and admin inactive rows.
        raise NotImplementedError
    async def post(self) -> web.Response:
        """Create a validated entry or refresh the path entry without partial writes."""
        # FILL IN: ordered M9 gates, scoped refresh, CAS save and sanitized audit.
        raise NotImplementedError
    async def put(self) -> web.Response:
        """Validate and conditionally replace an entry the caller may administer."""
        # FILL IN: existing/body namespace checks and 409 version conflict.
        raise NotImplementedError
    async def delete(self) -> web.Response:
        """Delete an authorized existing row and return 204."""
        # FILL IN: auth, namespace gates, 404 semantics and audit without payload.
        raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### `packages/ai-parrot-server/src/parrot/manager/manager.py` (MODIFY)


- `packages/ai-parrot-server/src/parrot/manager/manager.py:2785`; occurrences: 1; exact anchor:
```text
        router.add_view("/api/v1/metrics/{metric_id}", MetricDefinitionsHandler)
```

```python
from parrot.handlers.datacatalog import DataCatalogHandler
# ADD beside the metrics routes in the same router setup method:
router.add_view("/api/v1/datacatalog", DataCatalogHandler)
router.add_view("/api/v1/datacatalog/{entry_id}/refresh", DataCatalogHandler)
router.add_view("/api/v1/datacatalog/{entry_id}", DataCatalogHandler)
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py` (MODIFY)


File does not exist in the baseline; it is created by TASK-6229. Do not CREATE it again. After that dependency lands, verify this declared anchor (expected occurrence: 1) before appending:
```text
async def test_migration_set_baseline() -> None:
```

```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL
# APPEND cases and local fixtures; preserve all previous tests.
@pytest.mark.asyncio
async def test_datacatalog_handler_crud() -> None:
    """Verify this task scope and acceptance matrix using real catalog boundaries."""
    # FILL IN: scope-specific cases, recording I/O fakes, negative assertions and concurrency.
    raise NotImplementedError
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### FILL IN checklist


- [ ] `packages/ai-parrot-server/src/parrot/handlers/datacatalog.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-server/src/parrot/manager/manager.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 36–43: enforce 401/403/422/409/404/204 and global-write superuser rules; never echo secret input in validation errors.

- [ ] Refresh failure leaves metadata, refreshed_at and version untouched; successful refresh uses version-checked save.

- [ ] Read query filters only narrow; administrators see inactive rows of their tenants; logs contain identity and record identifiers only.

- [ ] FEAT-989 must be merged: verify RequestScope.tenants exists before implementation; do not add it here.


## Validation Commands


- `pytest packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6230
- Feature: data-catalog
- Implementation SHA: 38b72a9b4cfb88d24b1c4a59c4a765c52a7fe7b2
- Closed at (UTC): 2026-12-08T05:02:58+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 639.1s · Tokens: 233619/55634 · ledger issue:d78b65f1c336 (spec-level, critical) · remaining merge-tier failures are querysource and linked-surface tests owned by TASK-6234/6235/6237 |
