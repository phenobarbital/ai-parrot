# TASK-5891: Build explícito, refresh y ejecución SQL gobernada

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5888, TASK-5889, TASK-5890, TASK-5886
**Assigned-to**: unassigned

## Context

Implement the approved spec revision 0.2, module(s) M7. This task is a bounded implementation deliverable, not permission to redesign the spec.
Baseline verified: `77c3b1cfe5fb1a699d6c40bdde2b7ebebe1c1306`. No live Navigator connection or real LLM request was made while authoring.

## Scope

**Ladder**: R7 · reuses SchemaPlaneService `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:46`; gap N7 · est. 400 LOC (M7 total; shared module estimate, not repeated scope).
Original module row: | M7 Build and runtime | R7 | SchemaPlaneService `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:46`; gap N7 | G1/G3, AC4/AC11–AC17 | Coordinación, política, parámetros y presupuestos | 400 |

- Build and refresh explicitly: validate driver/LLM payloads, combine scans with previous facts, remove only completely enumerated absences, preserve failed objects and human provenance, publish CAS once.
- Refresh unchanged content neither increments revision nor calls LLM. No implicit build, retry repair or sampling; sample requires host opt-in and project+sample grants.
- Resolve GraphAccess from access_provider on every tool, just before execution and before releasing data. Missing identity, stale generation/revision/policy, unknown usage or revoked grants deny.
- Parse exactly the supported SELECT subset with mandatory SQLGlot; qualify schema and bind typed named parameters. Enforce output lineage separately from internal uses; safely expand stars only to project-authorized columns.
- Require each physical join/correlated relation to match eligible ordered pairs. Deny UDF, unknown function/type/cast/operator, federated/view/nested sources, DML/DDL/UNION/EXPLAIN and arbitrary commands.
- Keep original QueryRequest; validate reports are informational. execute repeats all checks and delegates live pre/postflight to adapters; never delivers data on drift/freshness failure.
- Enforce bounded per-connection capacity with no unlimited queue. Unknown remote jobs retain their slot until reconciliation; cancellation of one request never affects another.

**NOT in scope**: any file/public API/dependency outside the table and spec; production migration/live exploration; unrelated refactoring. Earlier model declarations and legacy non-graph consumers remain intact.

**Parallelism**: `true`. TASK-5888: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py; TASK-5889: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py; TASK-5890: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py; TASK-5886: consume packages/ai-parrot/src/parrot/security/sql_analysis.py, packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` | CREATE | Host-only build/manual refresh orchestration. |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py` | CREATE | Mandatory authorization, AST/lineage and execution gateway. |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` | CREATE | Build failures and adversarial runtime boundary tests. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
from __future__ import annotations
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, GraphLimits, SamplePolicy, GraphAccess, RefreshReport
from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher
from parrot.knowledge.wiki.schema.graph_adapters import PgGraphAdapter, BigQueryGraphAdapter
from collections.abc import Awaitable, Callable
from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, GraphLimits, GraphAccess, RetrievalRequest, GraphContext, TableNode, QueryRequest, ValidationReport, ExecutionResult
from parrot.knowledge.wiki.schema.graph_retrieval import GraphRetriever
from parrot.security.sql_analysis import analyze_sql, SqlAnalysisError
import pytest
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime
from parrot.knowledge.wiki.schema.graph_service import DatabaseGraphService
```

Import evidence: core Pydantic `packages/ai-parrot/pyproject.toml:54`, RapidFuzz `:70`, SQLGlot `:192`, asyncdb `:137`, graph/SQLite `:206–209`; semantic SQLGlot range `packages/ai-parrot-semantic/pyproject.toml:12`. Pytest is the existing repository test runner. Standard-library imports require no package addition. Imports of files created by this feature are planned outputs: use only this task or its dependency providers, and reverify after they land.

### Existing Signatures to Use

`packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:46` — `sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py#SchemaPlaneService`
```python
class SchemaPlaneService:
```
`packages/ai-parrot/src/parrot/auth/dataplane_guard.py:45` — `sym:packages/ai-parrot/src/parrot/auth/dataplane_guard.py#DataPlanePolicyGuard`
```python
class DataPlanePolicyGuard:
```

### Does NOT Exist

- **N7 (M7)**: `rg -n 'class (DatabaseGraphService|GraphQueryRuntime)' packages/ai-parrot/src/parrot` → sin coincidencias (exit 1). Servicio/cache y guard existentes no coordinan build manual, revision/generation, joins evidenciados y ejecución acotada. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.

New graph APIs are absent at the baseline. Imports supplied by preceding tasks must be reverified after those tasks land; never substitute a similarly named historical toolkit or assume graph support already exists.

### Verified dependency behaviour after review fixes (binding; verify in source)

- Adapters (`schema/graph_adapters.py`): `execute(request, expected)` accepts one `SELECT` with `:name` placeholders matching the declared parameters exactly and schema-qualified base tables present in `expected`. Function and column authorization MUST happen upstream. Request, snapshot and connection generations and the request revision must match. Unresolved remote jobs raise `GraphError("cancel_unconfirmed")` and return no data; `close()` raises the same while one is unresolved. Keep ONE adapter instance per connection so capacity holds. A targeted `scan` returns `complete_schemas=()`: it never proves deletion.
- Retrieval (`schema/graph_retrieval.py`): returned `structural_hash` and community IDs are derived from the caller's visible view. Freshness checks MUST use the stored snapshot, never a retrieved view. `retrieve`/`describe` may raise `catalog_limit_exceeded`.
- Storage (`schema/store.py`): `read_graph` raises `graph_not_built` when no snapshot exists, including a revision-0 migrated placeholder; the first live publish then uses `expected_revision=0`.
- Enrichment (`schema/graph_enrichment.py`): `enrich(candidate, previous, samples=...)` returns the candidate's revision and generation; unfinished tables are `enrichment_pending`.
- SQL analysis (`parrot/security/sql_analysis.py`): whole-row references and correlated subqueries are denied (`unresolved_lineage`); keep that fail-closed behaviour.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py#SchemaPlaneService",
    "sym:packages/ai-parrot/src/parrot/auth/dataplane_guard.py#DataPlanePolicyGuard"
  ]
}
```

## Implementation Notes

- Async I/O, Google-style docstrings and type hints. Use private helpers for implementation details; do not invent a public registry, base class or tool.
- No provider SDK LLM calls, no modification of clients/base.py, no regex fallback for SQL authorization. Errors/logs must not include secrets or sampled/query values.
- Model validation and tests are part of each slice. Blueprint gaps are planning notation only: final code must contain no FILL IN/NotImplementedError stubs.
- In a worktree activate the shared main-checkout venv and set PYTHONPATH to changed package src roots; never uv sync the shared environment. Save validation logs in artifacts/logs/.
- Existing regression test files listed by commands are read-only unless explicitly in this task table. New test files are declared outputs, not available during planning.

## Implementation Blueprint

### Steps (in order)

1. Build and refresh explicitly: validate driver/LLM payloads, combine scans with previous facts, remove only completely enumerated absences, preserve failed objects and human provenance, publish CAS once. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
2. Refresh unchanged content neither increments revision nor calls LLM. No implicit build, retry repair or sampling; sample requires host opt-in and project+sample grants. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
3. Resolve GraphAccess from access_provider on every tool, just before execution and before releasing data. Missing identity, stale generation/revision/policy, unknown usage or revoked grants deny. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
4. Parse exactly the supported SELECT subset with mandatory SQLGlot; qualify schema and bind typed named parameters. Enforce output lineage separately from internal uses; safely expand stars only to project-authorized columns. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
5. Require each physical join/correlated relation to match eligible ordered pairs. Deny UDF, unknown function/type/cast/operator, federated/view/nested sources, DML/DDL/UNION/EXPLAIN and arbitrary commands. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
6. Keep original QueryRequest; validate reports are informational. execute repeats all checks and delegates live pre/postflight to adapters; never delivers data on drift/freshness failure. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
7. Enforce bounded per-connection capacity with no unlimited queue. Unknown remote jobs retain their slot until reconciliation; cancellation of one request never affects another. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` (CREATE)

```python
"""AC4/AC5/AC17 implementation boundary."""
from __future__ import annotations
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, GraphLimits, SamplePolicy, GraphAccess, RefreshReport
from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher
from parrot.knowledge.wiki.schema.graph_adapters import PgGraphAdapter, BigQueryGraphAdapter
class DatabaseGraphService:
    """Administración host-only; no se registra como AbstractToolkit."""
    def __init__(self, store: SchemaStore, connections: tuple[ConnectionSpec, ...], limits: GraphLimits, enricher: GraphEnricher) -> None:
        """Conexiones únicas, referencias de entorno y límites obligatorios."""
        # FILL IN: implement this contract and failure paths — AC4/AC5/AC17.
        raise NotImplementedError
    async def build(self, connection_id: str, *, sample_policy: SamplePolicy, access: GraphAccess) -> RefreshReport:
        """Build explícito; presupuestos, completitud, mínimos permisos y CAS atómico."""
        # FILL IN: implement this contract and failure paths — AC4/AC5/AC17.
        raise NotImplementedError
    async def refresh(self, connection_id: str, *, table_ids: tuple[str, ...] = (), sample_policy: SamplePolicy, access: GraphAccess) -> RefreshReport:
        """Refresh manual incremental; sin borrados por fallos parciales ni muestras implícitas."""
        # FILL IN: implement this contract and failure paths — AC4/AC5/AC17.
        raise NotImplementedError
    async def close(self) -> None:
        """Liberar adaptadores propios sin detener conexiones de otros servicios."""
        # FILL IN: implement this contract and failure paths — AC4/AC5/AC17.
        raise NotImplementedError
```

**Why this shape**: Host-only build/manual refresh orchestration. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py` (CREATE)

```python
"""AC11–AC17 implementation boundary."""
from __future__ import annotations
from collections.abc import Awaitable, Callable
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, GraphLimits, GraphAccess, RetrievalRequest, GraphContext, TableNode, QueryRequest, ValidationReport, ExecutionResult
from parrot.knowledge.wiki.schema.graph_retrieval import GraphRetriever
from parrot.knowledge.wiki.schema.graph_adapters import PgGraphAdapter, BigQueryGraphAdapter
from parrot.security.sql_analysis import analyze_sql, SqlAnalysisError
class GraphQueryRuntime:
    """Frontera única de retrieval/validación/ejecución para el agente."""
    def __init__(self, store: SchemaStore, connections: tuple[ConnectionSpec, ...], limits: GraphLimits, access_provider: Callable[[], Awaitable[GraphAccess]]) -> None:
        """No aceptar contextos anónimos ni políticas provenientes del LLM."""
        # FILL IN: implement this contract and failure paths — AC11–AC17.
        raise NotImplementedError
    async def context(self, request: RetrievalRequest) -> GraphContext:
        """Reautorizar y recuperar snapshot filtrado; no reconstruir al primer uso."""
        # FILL IN: implement this contract and failure paths — AC11–AC17.
        raise NotImplementedError
    async def describe(self, table_id: str) -> TableNode:
        """Reautorizar estructura; sin datos de muestra."""
        # FILL IN: implement this contract and failure paths — AC11–AC17.
        raise NotImplementedError
    async def validate(self, request: QueryRequest) -> ValidationReport:
        """AST, dominio, joins, usos/salidas, funciones y parámetros; no ejecuta SQL de usuario."""
        # FILL IN: implement this contract and failure paths — AC11–AC17.
        raise NotImplementedError
    async def execute(self, request: QueryRequest) -> ExecutionResult:
        """Repetir todas las comprobaciones; frescura viva y presupuesto antes de datos; sin retry ciego."""
        # FILL IN: implement this contract and failure paths — AC11–AC17.
        raise NotImplementedError
    async def close(self) -> None:
        """Cerrar recursos; pending jobs mantienen evidencia saneada de cancelación."""
        # FILL IN: implement this contract and failure paths — AC11–AC17.
        raise NotImplementedError
# shortcut: execute scalar base tables only; deny unsupported lineage rather than bypass it.
```

**Why this shape**: Mandatory authorization, AST/lineage and execution gateway. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` (CREATE)

```python
"""Behavioral acceptance tests for the declared FEAT-938 slice."""
from __future__ import annotations
import pytest
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime
from parrot.knowledge.wiki.schema.graph_service import DatabaseGraphService
async def test_refresh_partial_failure_and_idempotence() -> None:
    """Failed scans preserve facts; identical refresh leaves revision and LLM calls unchanged."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_no_sampling_without_explicit_grants() -> None:
    """Default build/retry never reads rows; explicit sampling requires project and sample."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_ast_and_lineage_attacks_deny() -> None:
    """CTE/window/CAST/command/UDF/cross-db/unknown-use attacks cannot reach execution."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_reauthorization_and_schema_drift() -> None:
    """Policy/generation/revision/physical drift fails before send or discards output."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_each_join_needs_evidence() -> None:
    """Category-only/composite-partial/ambiguous joins and correlated bypasses deny."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_capacity_and_unknown_job() -> None:
    """No unlimited queue; uncertain cancellation retains capacity until reconciled."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
```

**Why this shape**: Build failures and adversarial runtime boundary tests. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.

## Acceptance Criteria

- [ ] Build and refresh explicitly: validate driver/LLM payloads, combine scans with previous facts, remove only completely enumerated absences, preserve failed objects and human provenance, publish CAS once.
- [ ] Refresh unchanged content neither increments revision nor calls LLM. No implicit build, retry repair or sampling; sample requires host opt-in and project+sample grants.
- [ ] Resolve GraphAccess from access_provider on every tool, just before execution and before releasing data. Missing identity, stale generation/revision/policy, unknown usage or revoked grants deny.
- [ ] Parse exactly the supported SELECT subset with mandatory SQLGlot; qualify schema and bind typed named parameters. Enforce output lineage separately from internal uses; safely expand stars only to project-authorized columns.
- [ ] Require each physical join/correlated relation to match eligible ordered pairs. Deny UDF, unknown function/type/cast/operator, federated/view/nested sources, DML/DDL/UNION/EXPLAIN and arbitrary commands.
- [ ] Keep original QueryRequest; validate reports are informational. execute repeats all checks and delegates live pre/postflight to adapters; never delivers data on drift/freshness failure.
- [ ] Enforce bounded per-connection capacity with no unlimited queue. Unknown remote jobs retain their slot until reconciliation; cancellation of one request never affects another.
- [ ] Every listed validation command passes; private helpers and error paths have meaningful behavioral coverage.
- [ ] No unfinished placeholders; black/ruff checks for touched Python files pass; no new undeclared public symbol/path/dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py -q`

## Test Specification

The test file blueprints above identify behavioral cases, not implementation-mirroring assertions. Use isolated temporary state and deterministic transport/client doubles. Do not weaken existing regression expectations to make the new implementation pass. Production-path connector cases must exercise the actual adapters.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-5891`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note


- Task: TASK-5891
- Feature: graph-databasetoolkit
- Implementation SHA: f143557cb109831cd009c7466b07bcb160a8ca8d
- Closed at (UTC): 2026-12-03T16:47:54+00:00
- Fix commits: f143557cb109831cd009c7466b07bcb160a8ca8d

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 893.965s · Tokens: n/a |
