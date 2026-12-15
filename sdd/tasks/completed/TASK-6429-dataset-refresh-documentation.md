# TASK-6429: Documentation — wiki/tools/dataset-background-refresh.md

---

**Feature**: FEAT-1027 - DatasetManager Background Refresh v1
**Spec**: `sdd/specs/datasetmanager-background-refresh.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6418, TASK-6419, TASK-6421, TASK-6422, TASK-6423, TASK-6424, TASK-6425, TASK-6426, TASK-6427, TASK-6428
**Assigned-to**: unassigned

## Context

Fulfill docs.policy=required with exactly the page named by the spec and the repository techwiki template; document the final implemented API and operational restrictions.

## Scope

**Ladder**: R7 · reuses verified toolkit/scheduler APIs; no refresh guide (N6) · est. 0 runtime LOC

- Create the page from sdd/templates/techwiki-page.md, including Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas and Related.
- Provide executable lazy SQL/table/slug registration and binary Redis service binding examples; credentials come only from environment/existing host configuration.
- Show aiohttp install after scheduler.setup, headless lifecycle, manual forced refresh, owner policy updates, metadata and explicit unbind then remove.
- Explain exact cadence/freshness thresholds versus cache TTL/upstream age, pinned/latest versions, expiry, failure retention, schema families/empty results, JSON/array casts and source_revision changes.
- Document trusted subject-independent scopes, unsupported descriptors/materialized/custom sources, QuerySource bypass, restart overrides, concurrency/memory bounds and local versus durable removal.

**NOT in scope**: No runtime/test/index/sidebar/generated API edits, new examples files, credentials or new refresh interfaces. Runtime docstrings are owned by their implementation tasks.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/dataset-background-refresh.md` | CREATE | Scoped deliverable described above |

## Codebase Contract

Verified on 2026-12-14 at `01d6e5b91b5584d1d01571492304838e1a6400c9`. Existing anchors were recounted against §6; dependency-created anchors are explicitly labeled and must be verified after their producer lands.

### Verified Imports

```python
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.dataset_manager.refresh import DatasetRefreshConfig, DatasetRefreshPolicy, DatasetRefreshRecipe, DatasetRefreshService
from parrot.scheduler.dataset_refresh import DatasetRefreshScheduler
from parrot.scheduler.base import SchedulerManager
import redis.asyncio as aioredis
import os
from aiohttp import web
```

Standard-library imports are available in the active interpreter. Pydantic, pandas, Arrow, Redis, pytest, aiohttp and APScheduler were import-checked; declarations match spec §7. QuerySource remains optional and must be imported lazily. Imports from new refresh modules are planned exports from this task or its named predecessors, not falsely claimed existing symbols.

### Existing Signatures to Use

- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_query` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1790`: `def add_query(self, name: str, query_slug: str, description: Optional[str]=None, metadata: Optional[Dict[str, Any]]=None, is_active: bool=True, permanent_filter: Optional[Dict[str, Any]]=None, query_filter: Optional[Dict[str, Any]]=None, computed_columns: Optional[List[Any]]=None, usage_guidance: Optional[Dict[str, List[str]]]=None) -> str`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_sql_source` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1940`: `def add_sql_source(self, name: str, sql: str, driver: str, *, description: Optional[str]=None, dsn: Optional[str]=None, metadata: Optional[Dict[str, Any]]=None, cache_ttl: int=3600, computed_columns: Optional[List[Any]]=None, usage_guidance: Optional[Dict[str, List[str]]]=None) -> str`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_table_source` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1843`: `async def add_table_source(self, name: str, table: str, driver: str, *, description: Optional[str]=None, dsn: Optional[str]=None, credentials: Optional[Dict[str, Any]]=None, metadata: Optional[Dict[str, Any]]=None, cache_ttl: int=3600, strict_schema: bool=True, permanent_filter: Optional[Dict[str, Any]]=None, query_filter: Optional[Dict[str, Any]]=None, allowed_columns: Optional[List[str]]=None, no_cache: bool=False, computed_columns: Optional[List[Any]]=None, usage_guidance: Optional[Dict[str, List[str]]]=None) -> str`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.fetch_dataset` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3787`: `async def fetch_dataset(self, name: str, sql: Optional[str]=None, conditions: Optional[Dict[str, Any]]=None, force_refresh: bool=False) -> Dict[str, Any]`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_metadata` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3437`: `async def get_metadata(self, name: str, include_eda: bool=False, include_samples: bool=True, include_column_stats: bool=False, include_metrics_guide: bool=False, column: Optional[str]=None) -> Dict[str, Any]`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.remove` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2685`: `def remove(self, name: str) -> str`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.setup` — `packages/ai-parrot-server/src/parrot/scheduler/base.py:1398`: `def setup(self, app: web.Application) -> web.Application`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.start_headless` — `packages/ai-parrot-server/src/parrot/scheduler/base.py:1317`: `async def start_headless(self, *, dsn: Optional[str]=None, use_redis: bool=False, register_listeners: bool=True, coordination: Optional[str]=None) -> None`.
- `sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.stop_headless` — `packages/ai-parrot-server/src/parrot/scheduler/base.py:1359`: `async def stop_headless(self, *, wait: bool=True) -> None`.

### Does NOT Exist

- wiki/tools/dataset-background-refresh.md does not exist on the authoring base; refresh APIs are dependency outputs, not existing imports.
- No new public API or implementation file outside spec §§3/6 is authorized; private helpers remain in their declared owner files.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/tools/dataset-background-refresh.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_query",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_sql_source",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_table_source",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.fetch_dataset",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_metadata",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.remove",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.setup",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.start_headless",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.stop_headless"
  ]
}
```

## Implementation Notes

Documents model contracts from TASK-6418, scheduler APIs from TASK-6419, service bind/policy from TASK-6421, execution from TASK-6422, toolkit APIs from TASK-6423, snapshot scope from TASK-6424, ask behavior from TASK-6425, ask_stream from TASK-6426, REST clone behavior from TASK-6427 and adapter install from TASK-6428. Each dependency supplies the documented contract/behavior; this is the final task.

Use strict type hints, Google-style docstrings and `self.logger`; format touched Python with black (120 columns) and run ruff. No dependency or manifest changes. Keep implementation complete: all blueprint gaps below are planning markers and must be removed from finished code. Follow spec §7 shortcut comments.

Tests use deterministic barriers/clock injection and synthetic sources. Redis publication coverage must use an isolated real backend and test-owned keys; report unavailability explicitly and do not count skipped tests as passing merge evidence. Save logs under `artifacts/logs/FEAT-1027/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the scoped §2/§3 requirements and verify predecessor exports and anchors — because task-time line numbers can move.
2. Apply the declared blocks, preserving existing APIs outside the scope — because callers and authorization boundaries must stay compatible.
3. Complete the bounded branches and regression cases below — because concurrency, failures and empty data must have explicit behavior.
4. Run this task’s validation commands and formatting/lint checks — because the feature-wide contract is cached separately in the index.

### `wiki/tools/dataset-background-refresh.md` (CREATE)

```markdown
---
title: Dataset background refresh
summary: Register trusted sources and publish complete versions with stable analysis snapshots.
---

# Dataset background refresh

## Purpose

<!-- FILL IN: opt-in manual/interval materialization and retained last-good snapshots. -->

## Public API

- [Refresh configuration, status and service](ref:parrot.tools.dataset_manager.refresh)
- [DatasetRefreshScheduler](ref:parrot.scheduler.dataset_refresh)

## Configuration & Parameters

<!-- FILL IN: exact defaults/ranges, scope/revision contract and environment configuration. -->

## Usage Examples

<!-- FILL IN: executable async lazy registration + bind; aiohttp after scheduler.setup;
headless start/stop; fetch_dataset(force_refresh=True), set_policy, get_metadata,
refresh_snapshot_scope and durable unbind before local remove. -->

## Gotchas

<!-- FILL IN: all spec §10 limitations, actual age and stale/expired behavior,
schema/empty results, casts, shared-frame memory sizing and overlapping streams. -->

## Related

<!-- FILL IN: verified relative wiki links and commit-pinned external repository links. -->
```

**Why**: The required page documents supported Python-host lifecycle rather than promising deferred descriptor, UI or administrative tool capabilities.

### FILL IN checklist

- [ ] `wiki/tools/dataset-background-refresh.md`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.

## Acceptance Criteria

- [ ] Exactly the required wiki page exists and uses valid ref: module links and the template structure.
- [ ] Examples match the final implemented signatures and contain no literal credentials.
- [ ] All §10 behavior/restrictions are covered, including headless/aiohttp ownership and honest expired data.
- [ ] parrot sdd techwiki check passes for this spec.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/datasetmanager-background-refresh.spec.md --root .`

## Test Specification

Validate techwiki module references and page structure, then review the examples against the dependency implementations. Do not call production sources or an LLM.

## Agent Instructions

1. Implement in the FEAT-1027 feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Verify dependencies are done in `sdd/tasks/index/datasetmanager-background-refresh.json` and refresh this task’s contract if predecessor anchors moved.
3. Activate the shared main-checkout venv; in a worktree set `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` so tests import the changed code. Never `uv sync` in a worktree.
4. Implement only declared targets, complete the checklist, and store validation logs under `artifacts/logs/FEAT-1027/`.
5. Commit scoped changes and finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD; let finalization own the Completion Note and active-to-completed move.


## Completion Note


- Task: TASK-6429
- Feature: datasetmanager-background-refresh
- Implementation SHA: f7e206d4a4dccb89b3273027a9945e66dd1d5e9f
- Closed at (UTC): 2026-12-15T01:29:16+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 3m · Tokens: n/a |
