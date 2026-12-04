# TASK-5888: Adaptadores PostgreSQL y BigQuery con límites efectivos

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5884, TASK-5885
**Assigned-to**: unassigned

## Context

Implement the approved spec revision 0.2, module(s) M3. This task is a bounded implementation deliverable, not permission to redesign the spec.
Baseline verified: `77c3b1cfe5fb1a699d6c40bdde2b7ebebe1c1306`. No live Navigator connection or real LLM request was made while authoring.

## Scope

**Ladder**: R7 · reuses pg boundary `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py:356`, GoogleClient `packages/ai-parrot/src/parrot/interfaces/google.py:898`; gap N3 · est. 650 LOC (M3 total; shared module estimate, not repeated scope).
Original module row: | M3 Engine adapters | R7 | pg boundary `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py:356`, GoogleClient `packages/ai-parrot/src/parrot/interfaces/google.py:898`; gap N3 | G1/G3, AC6/AC11/AC12 | Enumeración completa y ejecución acotada | 650 |

- Compose PostgresToolkit privately and reuse its raw asyncpg connection boundary/catalog hooks; never expose or invoke legacy execution/search-as-enumeration.
- Enumerate all configured schemas/datasets with pagination and facet completeness, ordered composite keys, real unknown/failed status and hard catalog caps. Preserve integer/bigint compatibility for downstream inference.
- Execute pg in one READ COMMITTED READ ONLY session with ordered ACCESS SHARE locks, safe search_path, server timeouts, parameter binding, pre/post catalog hashes and bounded cursor/bytes.
- Use lazy GoogleClient BigQuery v2: dry-run, preflight/recheck, jobs.insert with NAMED parameters, maximumBytesBilled/jobTimeoutMs/location, bounded polling and results, postflight.
- On uncertain submit reconcile the same jobId; cancellation is best effort, unknown state releases no data and keeps capacity until reconciled. Never promise atomic BQ DDL isolation.
- sample disabled performs zero row reads; enabled reads only explicit project+sample columns with row/byte limits. close is idempotent and only owns its resources.
- Use temporary pg schemas and a readonly query role from GRAPH_DATABASE_TEST_PG_DSN; local absence skips only real-pg cases, CI must run them without skips. HTTP doubles return raw protocol payloads rather than fabricated metadata.

**NOT in scope**: any file/public API/dependency outside the table and spec; production migration/live exploration; unrelated refactoring. Earlier model declarations and legacy non-graph consumers remain intact.

**Parallelism**: `true`. TASK-5884: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py; TASK-5885: consume packages/ai-parrot/pyproject.toml, uv.lock

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` | CREATE | Two concrete async adapters; no public registry/base class. |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py` | CREATE | Production-path metadata and transport contracts. |
| `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py` | CREATE | Isolated real PostgreSQL and simulated BigQuery protocol tests. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

`from parrot.interfaces.google import GoogleClient` is verified at `packages/ai-parrot/src/parrot/interfaces/google.py:404`; keep this import lazy inside the BigQuery boundary.

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
from __future__ import annotations
from typing import Any
from parrot.bots.database.toolkits.postgres import PostgresToolkit
from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, GraphLimits, TableRef, CatalogScan, QueryRequest, GraphSnapshot, ExecutionResult, SamplePolicy, GraphAccess, GraphError
import pytest
from parrot.knowledge.wiki.schema.graph_adapters import PgGraphAdapter, BigQueryGraphAdapter
import os
```

Import evidence: core Pydantic `packages/ai-parrot/pyproject.toml:54`, RapidFuzz `:70`, SQLGlot `:192`, asyncdb `:137`, graph/SQLite `:206–209`; semantic SQLGlot range `packages/ai-parrot-semantic/pyproject.toml:12`. Pytest is the existing repository test runner. Standard-library imports require no package addition. Imports of files created by this feature are planned outputs: use only this task or its dependency providers, and reverify after they land.

### Existing Signatures to Use

`packages/ai-parrot/src/parrot/bots/database/toolkits/base.py:356` — `sym:packages/ai-parrot/src/parrot/bots/database/toolkits/base.py#DatabaseToolkit._acquire_asyncdb_connection`
```python
    async def _acquire_asyncdb_connection(self) -> AsyncIterator[Any]:
```
`packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py:291` — `sym:packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py#PostgresToolkit._get_foreign_keys_query`
```python
    def _get_foreign_keys_query(self, schema: str, table: str) -> tuple[str, tuple]:
```
`packages/ai-parrot/src/parrot/interfaces/google.py:898` — `sym:packages/ai-parrot/src/parrot/interfaces/google.py#GoogleClient.execute_api_call`
```python
    async def execute_api_call(
        self, service_name: str, api_name: str, method_chain: str, version: str = None, **kwargs
    ) -> Any:
```
`packages/ai-parrot/src/parrot/interfaces/google.py:1248` — `sym:packages/ai-parrot/src/parrot/interfaces/google.py#GoogleClient.close`
```python
    async def close(self) -> None:
```

### Does NOT Exist

- **N3 (M3)**: `rg -n 'class (PgGraphAdapter|BigQueryGraphAdapter)' packages/ai-parrot/src/parrot` → sin coincidencias (exit 1). Transportes pg/GoogleClient existen; no cubren conjuntamente completitud, facetas, huellas y budgets. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.

New graph APIs are absent at the baseline. Imports supplied by preceding tasks must be reverified after those tasks land; never substitute a similarly named historical toolkit or assume graph support already exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/database/toolkits/base.py#DatabaseToolkit._acquire_asyncdb_connection",
    "sym:packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py#PostgresToolkit._get_foreign_keys_query",
    "sym:packages/ai-parrot/src/parrot/interfaces/google.py#GoogleClient.execute_api_call",
    "sym:packages/ai-parrot/src/parrot/interfaces/google.py#GoogleClient.close"
  ]
}
```

## Implementation Notes

- Async I/O, Google-style docstrings and type hints. Use private helpers for implementation details; do not invent a public registry, base class or tool.
- No provider SDK LLM calls, no modification of clients/base.py, no regex fallback for SQL authorization. Errors/logs must not include secrets or sampled/query values.
- Model validation and tests are part of each slice. Blueprint gaps are planning notation only: final code must contain no FILL IN/NotImplementedError stubs.
- In a worktree activate the shared main-checkout venv and set PYTHONPATH to changed package src roots; never uv sync the shared environment. Save validation logs in artifacts/logs/.
- Existing regression test files listed by commands are read-only unless explicitly in this task table. New test files are declared outputs, not available during planning.

Do not run DDL against Navigator or a shared database: only test-owned disposable schemas/roles. Existing public adapter signatures are trusted host internals; the LLM never receives these objects. The execution request arriving here has already been governed by M7, but freshness and engine budgets are enforced here again.

## Implementation Blueprint

### Steps (in order)

1. Compose PostgresToolkit privately and reuse its raw asyncpg connection boundary/catalog hooks; never expose or invoke legacy execution/search-as-enumeration. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
2. Enumerate all configured schemas/datasets with pagination and facet completeness, ordered composite keys, real unknown/failed status and hard catalog caps. Preserve integer/bigint compatibility for downstream inference. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
3. Execute pg in one READ COMMITTED READ ONLY session with ordered ACCESS SHARE locks, safe search_path, server timeouts, parameter binding, pre/post catalog hashes and bounded cursor/bytes. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
4. Use lazy GoogleClient BigQuery v2: dry-run, preflight/recheck, jobs.insert with NAMED parameters, maximumBytesBilled/jobTimeoutMs/location, bounded polling and results, postflight. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
5. On uncertain submit reconcile the same jobId; cancellation is best effort, unknown state releases no data and keeps capacity until reconciled. Never promise atomic BQ DDL isolation. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
6. sample disabled performs zero row reads; enabled reads only explicit project+sample columns with row/byte limits. close is idempotent and only owns its resources. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
7. Use temporary pg schemas and a readonly query role from GRAPH_DATABASE_TEST_PG_DSN; local absence skips only real-pg cases, CI must run them without skips. HTTP doubles return raw protocol payloads rather than fabricated metadata. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` (CREATE)

```python
"""AC6/AC11/AC12/AC17 implementation boundary."""
from __future__ import annotations
from typing import Any
from parrot.bots.database.toolkits.postgres import PostgresToolkit
from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, GraphLimits, TableRef, CatalogScan, QueryRequest, GraphSnapshot, ExecutionResult, SamplePolicy, GraphAccess, GraphError
class PgGraphAdapter:
    """Componer PostgresToolkit privadamente; jamás exponer sus tools."""
    def __init__(self, connection: ConnectionSpec, limits: GraphLimits) -> None:
        """Configurar sin I/O; credenciales se resuelven desde credentials_env."""
        # FILL IN: implement this contract and failure paths — AC6/AC11/AC12/AC17.
        raise NotImplementedError
    async def scan(self, targets: tuple[TableRef, ...] | None = None) -> CatalogScan:
        """Paginar catálogo completo con estados por faceta; no search_schema/limit=20."""
        # FILL IN: implement this contract and failure paths — AC6/AC11/AC12/AC17.
        raise NotImplementedError
    async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:
        """SQL ya gobernado; readonly+misma sesión+locks+huellas antes/después; límites efectivos."""
        # FILL IN: implement this contract and failure paths — AC6/AC11/AC12/AC17.
        raise NotImplementedError
    async def sample(self, snapshot: GraphSnapshot, policy: SamplePolicy, access: GraphAccess) -> dict[str, list[dict[str, Any]]]:
        """Sin I/O de filas si disabled; grants sample/project y bytes antes de valores al LLM."""
        # FILL IN: implement this contract and failure paths — AC6/AC11/AC12/AC17.
        raise NotImplementedError
    async def close(self) -> None:
        """Cerrar recursos y cancelar trabajo propio de forma acotada."""
        # FILL IN: implement this contract and failure paths — AC6/AC11/AC12/AC17.
        raise NotImplementedError
class BigQueryGraphAdapter:
    """Mismas cuatro firmas async y constructor que PgGraphAdapter; transporte GoogleClient v2."""
    def __init__(self, connection: ConnectionSpec, limits: GraphLimits) -> None:
        """Exigir billing_project/location/max_bytes_billed; lazy import del extra bigquery."""
        # FILL IN: implement this contract and failure paths — AC6/AC11/AC12/AC17.
        raise NotImplementedError
    async def scan(self, targets: tuple[TableRef, ...] | None = None) -> CatalogScan:
        """Paginar todos los datasets; tables.get conserva constraints, fields y etag."""
        # FILL IN: implement this contract and failure paths — AC6/AC11/AC12/AC17.
        raise NotImplementedError
    async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:
        """Dry-run/jobs.insert/getQueryResults/cancel; detectar drift, sin garantía DDL atómica."""
        # FILL IN: implement this contract and failure paths — AC6/AC11/AC12/AC17.
        raise NotImplementedError
    async def sample(self, snapshot: GraphSnapshot, policy: SamplePolicy, access: GraphAccess) -> dict[str, list[dict[str, Any]]]:
        """Lectura parametrizada autorizada y acotada; sin SELECT * ni muestras persistidas."""
        # FILL IN: implement this contract and failure paths — AC6/AC11/AC12/AC17.
        raise NotImplementedError
    async def close(self) -> None:
        """Cerrar GoogleClient; cancelar/reconciliar jobs propios sin falsear cancelación."""
        # FILL IN: implement this contract and failure paths — AC6/AC11/AC12/AC17.
        raise NotImplementedError
# shortcut: execute only scalar base tables; inventory other objects and deny execution.
# Import GoogleClient inside the BigQuery boundary to preserve optional-extra loading.
```

**Why this shape**: Two concrete async adapters; no public registry/base class. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py` (CREATE)

```python
"""Behavioral acceptance tests for the declared FEAT-938 slice."""
from __future__ import annotations
import pytest
from parrot.knowledge.wiki.schema.graph_adapters import PgGraphAdapter, BigQueryGraphAdapter
async def test_complete_catalog_and_facets() -> None:
    """More than 20 tables, multiple datasets, composite FK and failed catalog permissions remain distinct."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_pg_same_session_and_bounds() -> None:
    """Locks/preflight/query/postflight use one session; row/byte/time limits are effective."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_bigquery_job_contract() -> None:
    """Exact body carries budget/params/location; uncertain submit never duplicates a job."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_disabled_sampling_and_cancellation() -> None:
    """Disabled sampling reads no rows; unknown cancellation is honest and bounded."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
```

**Why this shape**: Production-path metadata and transport contracts. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py` (CREATE)

```python
"""Behavioral acceptance tests for the declared FEAT-938 slice."""
from __future__ import annotations
import pytest
import os
from parrot.knowledge.wiki.schema.graph_adapters import PgGraphAdapter, BigQueryGraphAdapter
async def test_postgres_real_catalog_and_readonly_execution() -> None:
    """Provision isolated fixture role/schema only; query via production adapter, not describe_table override."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_postgres_drift_interleavings() -> None:
    """DDL before/around execution either blocks send or discards data at postflight."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_bigquery_paginated_transport_and_cancel() -> None:
    """Simulated raw API replies exercise production pagination, etags and job reconciliation."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
```

**Why this shape**: Isolated real PostgreSQL and simulated BigQuery protocol tests. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.

## Acceptance Criteria

- [ ] Compose PostgresToolkit privately and reuse its raw asyncpg connection boundary/catalog hooks; never expose or invoke legacy execution/search-as-enumeration.
- [ ] Enumerate all configured schemas/datasets with pagination and facet completeness, ordered composite keys, real unknown/failed status and hard catalog caps. Preserve integer/bigint compatibility for downstream inference.
- [ ] Execute pg in one READ COMMITTED READ ONLY session with ordered ACCESS SHARE locks, safe search_path, server timeouts, parameter binding, pre/post catalog hashes and bounded cursor/bytes.
- [ ] Use lazy GoogleClient BigQuery v2: dry-run, preflight/recheck, jobs.insert with NAMED parameters, maximumBytesBilled/jobTimeoutMs/location, bounded polling and results, postflight.
- [ ] On uncertain submit reconcile the same jobId; cancellation is best effort, unknown state releases no data and keeps capacity until reconciled. Never promise atomic BQ DDL isolation.
- [ ] sample disabled performs zero row reads; enabled reads only explicit project+sample columns with row/byte limits. close is idempotent and only owns its resources.
- [ ] Use temporary pg schemas and a readonly query role from GRAPH_DATABASE_TEST_PG_DSN; local absence skips only real-pg cases, CI must run them without skips. HTTP doubles return raw protocol payloads rather than fabricated metadata.
- [ ] Every listed validation command passes; private helpers and error paths have meaningful behavioral coverage.
- [ ] No unfinished placeholders; black/ruff checks for touched Python files pass; no new undeclared public symbol/path/dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py -q`

## Test Specification

The test file blueprints above identify behavioral cases, not implementation-mirroring assertions. Use isolated temporary state and deterministic transport/client doubles. Do not weaken existing regression expectations to make the new implementation pass. Production-path connector cases must exercise the actual adapters.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-5888`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note


- Task: TASK-5888
- Feature: graph-databasetoolkit
- Implementation SHA: 99b1f845a0e6dba640b6abbd4d35d9821c1d419c
- Closed at (UTC): 2026-12-03T16:19:09+00:00
- Fix commits: 99b1f845a0e6dba640b6abbd4d35d9821c1d419c

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 612.517s · Tokens: n/a |
