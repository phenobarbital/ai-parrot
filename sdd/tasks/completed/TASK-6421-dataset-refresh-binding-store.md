# TASK-6421: Implement trusted bindings and fenced Redis control records

---

**Feature**: FEAT-1027 - DatasetManager Background Refresh v1
**Spec**: `sdd/specs/datasetmanager-background-refresh.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6420
**Assigned-to**: unassigned

## Context

Implement M2’s registration and durable control layer. A failed bind must not turn an ordinary entry into a partially bound object.

## Scope

**Ladder**: R7 · reuses source `fetch`, Redis client and computation helpers; stdlib executor; `infer_dtype`; no version publication service (N2) · est. 480 LOC

- Add DatasetRefreshService constructor, bind, unbind and set_policy with the exact spec signatures; create no tasks/processes in constructors.
- Validate binary Redis, namespace/concurrency, exact eligible source types, guards/principal/catalog confinement, fixed SQL/template parameters, filters and deterministic computed definitions before attaching a binding.
- Hash all §2 identity inputs; store generation/config revision/sequence/policy/due/attempt state and current payload separately from legacy cache. Never expose query/credential material in keys or safe status.
- Implement private atomic claim/publish/release/retire primitives with unique tokens and generation/revision/sequence fences. Initial interval registration is due now; joining preserves state and policy overrides.
- Make owner-only policy updates and unbind durable; reject unauthorized session managers, detect identity conflicts, preserve last-good local data if the store fails.

**NOT in scope**: Source execution, process-pool lifecycle and the polling loop land next; this task tests atomic primitives directly without exposing a partial public refresh method.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` | MODIFY | Scoped deliverable described above |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py` | MODIFY | Regression coverage |

## Codebase Contract

Verified on 2026-12-14 at `01d6e5b91b5584d1d01571492304838e1a6400c9`. Existing anchors were recounted against §6; dependency-created anchors are explicitly labeled and must be verified after their producer lands.

### Verified Imports

```python
from __future__ import annotations
import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING
import pandas as pd
import pytest
import hashlib
import json
import uuid
import weakref
import redis.asyncio as aioredis
from parrot.tools.dataset_manager.sources.sql import SQLQuerySource
from parrot.tools.dataset_manager.sources.table import TableSource
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource
from parrot.tools.dataset_manager.sources.authorizing import AuthorizingDataSource
if TYPE_CHECKING:
    from parrot.tools.dataset_manager.tool import DatasetManager, DatasetEntry
```

Standard-library imports are available in the active interpreter. Pydantic, pandas, Arrow, Redis, pytest, aiohttp and APScheduler were import-checked; declarations match spec §7. QuerySource remains optional and must be imported lazily. Imports from new refresh modules are planned exports from this task or its named predecessors, not falsely claimed existing symbols.

### Existing Signatures to Use

- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:693`: `class DatasetManager(AbstractToolkit)`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:231`: `class DatasetEntry()`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_query` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1790`: `def add_query(self, name: str, query_slug: str, description: Optional[str]=None, metadata: Optional[Dict[str, Any]]=None, is_active: bool=True, permanent_filter: Optional[Dict[str, Any]]=None, query_filter: Optional[Dict[str, Any]]=None, computed_columns: Optional[List[Any]]=None, usage_guidance: Optional[Dict[str, List[str]]]=None) -> str`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_sql_source` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1940`: `def add_sql_source(self, name: str, sql: str, driver: str, *, description: Optional[str]=None, dsn: Optional[str]=None, metadata: Optional[Dict[str, Any]]=None, cache_ttl: int=3600, computed_columns: Optional[List[Any]]=None, usage_guidance: Optional[Dict[str, List[str]]]=None) -> str`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_table_source` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1843`: `async def add_table_source(self, name: str, table: str, driver: str, *, description: Optional[str]=None, dsn: Optional[str]=None, credentials: Optional[Dict[str, Any]]=None, metadata: Optional[Dict[str, Any]]=None, cache_ttl: int=3600, strict_schema: bool=True, permanent_filter: Optional[Dict[str, Any]]=None, query_filter: Optional[Dict[str, Any]]=None, allowed_columns: Optional[List[str]]=None, no_cache: bool=False, computed_columns: Optional[List[Any]]=None, usage_guidance: Optional[Dict[str, List[str]]]=None) -> str`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/sql.py#SQLQuerySource.fetch` — `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/sql.py:181`: `async def fetch(self, **params) -> pd.DataFrame`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/table.py#TableSource.fetch` — `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/table.py:686`: `async def fetch(self, sql: Optional[str]=None, **params) -> pd.DataFrame`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py#QuerySlugSource.fetch` — `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:216`: `async def fetch(self, **params) -> pd.DataFrame`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/authorizing.py#AuthorizingDataSource` — `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/authorizing.py:41`: `class AuthorizingDataSource(DataSource)`.

### Does NOT Exist

- DatasetRefreshService, _refresh_binding and fenced Redis primitives are absent on the authoring base; model/CPU definitions are predecessor outputs.
- No new public API or implementation file outside spec §§3/6 is authorized; private helpers remain in their declared owner files.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_query",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_sql_source",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_table_source",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/sql.py#SQLQuerySource.fetch",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/table.py#TableSource.fetch",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py#QuerySlugSource.fetch",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/authorizing.py#AuthorizingDataSource"
  ]
}
```

## Implementation Notes

Consumes candidate/model definitions and serializes refresh.py and test_dataset_refresh.py after TASK-6420.

Use strict type hints, Google-style docstrings and `self.logger`; format touched Python with black (120 columns) and run ruff. No dependency or manifest changes. Keep implementation complete: all blueprint gaps below are planning markers and must be removed from finished code. Follow spec §7 shortcut comments.

Tests use deterministic barriers/clock injection and synthetic sources. Redis publication coverage must use an isolated real backend and test-owned keys; report unavailability explicitly and do not count skipped tests as passing merge evidence. Save logs under `artifacts/logs/FEAT-1027/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the scoped §2/§3 requirements and verify predecessor exports and anchors — because task-time line numbers can move.
2. Apply the declared blocks, preserving existing APIs outside the scope — because callers and authorization boundaries must stay compatible.
3. Complete the bounded branches and regression cases below — because concurrency, failures and empty data must have explicit behavior.
4. Run this task’s validation commands and formatting/lint checks — because the feature-wide contract is cached separately in the index.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` (MODIFY)

```python
# MODIFY after `class DatasetRefreshError(RuntimeError):` supplied by TASK-6418.
# Dependency-created anchor: absent on the authoring base; expected once after predecessor.
# Re-read and count this anchor after the dependency lands before editing.

# Append after the complete models and private candidate helpers from the predecessor.
# Keep DatasetManager/DatasetEntry imports TYPE_CHECKING-only to avoid a cycle.
class DatasetRefreshService:
    """Application-owned refresh service with fenced version publication."""
    def __init__(self, redis: aioredis.Redis, *, namespace: str, max_concurrency: int = 4) -> None:
        """Borrow binary Redis; validate limits and allocate no background work."""
        self.logger = logging.getLogger(__name__)
        # FILL IN: local registry/control state and validation; spec §2 / AC2, AC9.
    async def bind(self, manager: DatasetManager, name: str, config: DatasetRefreshConfig) -> None:
        """Join/register a trusted lazy source, leaving the entry unchanged on failure."""
        # FILL IN: validate, atomically join/create, attach private _refresh_binding
        # with service, identity and weak owner; preserve overrides; AC2, AC9, AC10.
    async def unbind(self, manager: DatasetManager, name: str) -> None:
        """Fence owner attempts and retire shared records before detaching locally."""
        # FILL IN: durable fencing then restore ordinary unloaded entry; AC6, AC10.
    async def set_policy(self, manager: DatasetManager, name: str,
                         policy: DatasetRefreshPolicy) -> DatasetRefreshStatus:
        """Atomically revise owner policy and next due time, fencing older work."""
        # FILL IN: owner check + CAS revision/due update; AC7, AC10.
# FILL IN: private typed records and Lua/CAS helpers for claim/publication/release;
# never unconditional DEL of a lease, never silent recreation during polling.
```

**Why**: Lease ownership, registration generations and policy revisions must be checked together to prevent stale publication and cross-scope reuse.

### `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py` (MODIFY)

```python
# MODIFY after `class TestRefreshCandidates:` supplied by TASK-6420.
# Dependency-created anchor: absent on the authoring base; expected once after predecessor.
# Re-read and count this anchor after the dependency lands before editing.

class TestRefreshBindings:
    """Eligibility and persistent policy ownership."""
    @pytest.mark.asyncio
    async def test_failed_bind_leaves_entry_unchanged(self) -> None:
        """Validation/store errors must not attach partial bindings."""
        # FILL IN: all unsupported types, guards, missing params and outage; AC2, AC8.
    # FILL IN: stable identity joins, scope/revision separation, replaced owner,
    # conflicting refresh filters, runtime override restart and durable unbind.

class TestRefreshFencing:
    """Atomic primitives against test-owned keys on isolated real Redis."""
    @pytest.mark.asyncio
    async def test_expired_owner_cannot_publish_or_release(self) -> None:
        """A stale token must not publish or remove its successor's lease."""
        # FILL IN: deterministic barriers and controlled lease/revision changes; AC7.
    # FILL IN: atomic reader/publication, retired generation, sequence and config CAS.
# FILL IN: file-local Redis fixture with explicit backend availability reporting;
# never add conftest.py or treat skipped Redis coverage as a passing merge gate.
```

**Why**: A unit double cannot prove Redis script atomicity; test keys and fixture cleanup must remain isolated from other tasks.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.
- [ ] `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.

## Acceptance Criteria

- [ ] All source and scope rejection cases leave entries unchanged and schedule nothing.
- [ ] Concurrent claim/publication, expired ownership, policy changes and retired generations are fenced in real Redis.
- [ ] Restart preserves stored policy/due time; owner removal fails honestly during outage.
- [ ] No new dependency/public storage abstraction; all helpers remain private.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py::TestRefreshBindings packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py::TestRefreshFencing -q`

## Test Specification

Use exact lazy source classes with patched fetch methods, never a custom subclass to bypass eligibility. Test template requirements, QuerySlug principal/definition flags, independent tenant/revision identity and safe error redaction. Race Lua scripts using an isolated backend and barriers.

## Agent Instructions

1. Implement in the FEAT-1027 feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Verify dependencies are done in `sdd/tasks/index/datasetmanager-background-refresh.json` and refresh this task’s contract if predecessor anchors moved.
3. Activate the shared main-checkout venv; in a worktree set `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` so tests import the changed code. Never `uv sync` in a worktree.
4. Implement only declared targets, complete the checklist, and store validation logs under `artifacts/logs/FEAT-1027/`.
5. Commit scoped changes and finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD; let finalization own the Completion Note and active-to-completed move.


## Completion Note


- Task: TASK-6421
- Feature: datasetmanager-background-refresh
- Implementation SHA: b961bf35363fec1507ceebfc46153d1388fd0baa
- Closed at (UTC): 2026-12-14T19:26:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 (2 prior kimi-k3 attempts failed validation) · Duration: 1326.1s · Tokens: n/a (kimi-k3 12.1M in / 33.4k out) |
