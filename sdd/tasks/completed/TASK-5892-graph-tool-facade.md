# TASK-5892: Cinco herramientas de grafo con esquema cerrado

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5891
**Assigned-to**: unassigned

## Context

Implement the approved spec revision 0.2, module(s) M8. This task is a bounded implementation deliverable, not permission to redesign the spec.
Baseline verified: `77c3b1cfe5fb1a699d6c40bdde2b7ebebe1c1306`. No live Navigator connection or real LLM request was made while authoring.

## Scope

**Ladder**: R7 · reuses AbstractToolkit `packages/ai-parrot/src/parrot/tools/toolkit.py:225`, DatabaseAgent.configure `packages/ai-parrot/src/parrot/bots/database/agent.py:198`; gap N8 · est. 180 LOC (M8 total; shared module estimate, not repeated scope).
Original module row: | M8 Tools and agent | R7 | AbstractToolkit `packages/ai-parrot/src/parrot/tools/toolkit.py:225`, DatabaseAgent.configure `packages/ai-parrot/src/parrot/bots/database/agent.py:198`; gap N8 | G3/G4, AC16/AC18 | Fachada de cinco tools y modo grafo | 180 |

- Implement only search_tables/describe_table/plan_join/validate_query/execute_query with the exact spec signatures and fixed graphdb prefix plus underscore separator.
- Compose runtime; never inherit SQLToolkit. Map requests to runtime methods without accepting identity, credentials or larger budgets.
- Preserve docstrings and Pydantic request/response types so generated tools have the promised schemas.
- Use private lifecycle ownership for close; actual get_tools output is exactly the five names, with no admin/sample/build/refresh/CRUD helpers.

**NOT in scope**: any file/public API/dependency outside the table and spec; production migration/live exploration; unrelated refactoring. Earlier model declarations and legacy non-graph consumers remain intact.

**Parallelism**: `true`. TASK-5891: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py, packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/graph_database.py` | CREATE | Concrete toolkit composes the governed runtime. |
| `packages/ai-parrot-tools/tests/test_graph_database.py` | CREATE | Validate actual generated names/JSON schemas and bypass absence. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
from __future__ import annotations
from typing import Any
from parrot.tools.toolkit import AbstractToolkit
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime
from parrot.knowledge.wiki.schema.graph_models import GraphContext, TableNode, QueryRequest, ValidationReport, ExecutionResult, RetrievalRequest
import pytest
from parrot_tools.graph_database import GraphDatabaseToolkit
```

Import evidence: core Pydantic `packages/ai-parrot/pyproject.toml:54`, RapidFuzz `:70`, SQLGlot `:192`, asyncdb `:137`, graph/SQLite `:206–209`; semantic SQLGlot range `packages/ai-parrot-semantic/pyproject.toml:12`. Pytest is the existing repository test runner. Standard-library imports require no package addition. Imports of files created by this feature are planned outputs: use only this task or its dependency providers, and reverify after they land.

### Existing Signatures to Use

`packages/ai-parrot/src/parrot/tools/toolkit.py:225` — `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit`
```python
class AbstractToolkit(ServerManagedToolkit, ABC):  # noqa: B024 -- deliberately has no required abstract methods; see below.
```
`packages/ai-parrot/src/parrot/tools/toolkit.py:575` — `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._generate_tools`
```python
    def _generate_tools(self) -> None:
```

### Does NOT Exist

- **N8 (M8)**: `rg -n '(GraphDatabaseToolkit|graphdb_execute_query|graph_runtime)' packages/ai-parrot/src/parrot/bots/database packages/ai-parrot-tools/src/parrot_tools` → sin coincidencias (exit 1). AbstractToolkit y agente se reutilizan; ninguna configuración crea las cinco tools ni desactiva todas las rutas legacy en ese modo. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.

New graph APIs are absent at the baseline. Imports supplied by preceding tasks must be reverified after those tasks land; never substitute a similarly named historical toolkit or assume graph support already exists.

### Verified runtime behaviour after TASK-5891 review fixes (binding; verify in source)

- Accepted SQL: one `SELECT` over schema-qualified scalar base tables; non-recursive CTEs, derived tables in FROM/JOIN, scalar subqueries only in the root projection. No predicate or ORDER BY subqueries, set operations, USING, NATURAL, comma/cross joins, LATERAL, UNNEST or set-returning functions. Only INNER/LEFT joins with ON backed by an eligible relation. Parameters are `:name` only and must match the declared list.
- `allowed_functions` uses engine-rendered names (`current_timestamp`, not `now`, on PostgreSQL). Arrays, enum/user-defined, json/jsonb, interval and inet columns are denied.
- `normalized_sql` is in the connection dialect and keeps `:name`; invalid reports echo the request revision and generation.
- `build`/`refresh` require a subject, policy revision and the connection in `access.connection_ids` (`access_denied`). `context`/`describe` call `access_provider` twice and raise `stale_context` on change. Closed runtimes raise `adapter_closed`.
- Error codes: access_denied, sampling_denied, stale_context, schema_changed, unsupported_sql, unsupported_source, unresolved_lineage, invalid_parameter, function_denied, usage_denied, projection_denied, join_unverified, capacity_exceeded, execution_timeout, cancel_unconfirmed, adapter_closed, plus adapter codes.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/graph_database.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_graph_database.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._generate_tools"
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

1. Implement only search_tables/describe_table/plan_join/validate_query/execute_query with the exact spec signatures and fixed graphdb prefix plus underscore separator. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
2. Compose runtime; never inherit SQLToolkit. Map requests to runtime methods without accepting identity, credentials or larger budgets. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
3. Preserve docstrings and Pydantic request/response types so generated tools have the promised schemas. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
4. Use private lifecycle ownership for close; actual get_tools output is exactly the five names, with no admin/sample/build/refresh/CRUD helpers. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.

### `packages/ai-parrot-tools/src/parrot_tools/graph_database.py` (CREATE)

```python
"""AC16/AC17 implementation boundary."""
from __future__ import annotations
from typing import Any
from parrot.tools.toolkit import AbstractToolkit
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime
from parrot.knowledge.wiki.schema.graph_models import GraphContext, TableNode, QueryRequest, ValidationReport, ExecutionResult, RetrievalRequest
class GraphDatabaseToolkit(AbstractToolkit):
    """Composición de runtime; no hereda SQLToolkit ni sus rutas alternativas."""
    tool_prefix: str = "graphdb"
    def __init__(self, runtime: GraphQueryRuntime, **kwargs: Any) -> None:
        """Runtime del host; prefijo/separador finales fijos y lista de tools comprobada."""
        # FILL IN: implement this contract and failure paths — AC16/AC17.
        raise NotImplementedError
    async def search_tables(self, question: str, connection_id: str | None = None) -> GraphContext:
        """Buscar tablas/categorías y bridges autorizados; aclarar conexión ambigua."""
        # FILL IN: implement this contract and failure paths — AC16/AC17.
        raise NotImplementedError
    async def describe_table(self, table_id: str) -> TableNode:
        """Describir columnas visibles y permisos de uso, sin muestrear filas."""
        # FILL IN: implement this contract and failure paths — AC16/AC17.
        raise NotImplementedError
    async def plan_join(self, connection_id: str, table_ids: list[str], question: str = "") -> GraphContext:
        """Obtener caminos con evidencia; ambiguos no se presentan como ejecutables."""
        # FILL IN: implement this contract and failure paths — AC16/AC17.
        raise NotImplementedError
    async def validate_query(self, request: QueryRequest) -> ValidationReport:
        """Validar SQL sin ejecutarlo; el informe no habilita ejecución posterior."""
        # FILL IN: implement this contract and failure paths — AC16/AC17.
        raise NotImplementedError
    async def execute_query(self, request: QueryRequest) -> ExecutionResult:
        """Revalidar y ejecutar lectura acotada; nunca aceptar política/límites del usuario."""
        # FILL IN: implement this contract and failure paths — AC16/AC17.
        raise NotImplementedError
```

**Why this shape**: Concrete toolkit composes the governed runtime. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### `packages/ai-parrot-tools/tests/test_graph_database.py` (CREATE)

```python
"""Behavioral acceptance tests for the declared FEAT-938 slice."""
from __future__ import annotations
import pytest
from parrot_tools.graph_database import GraphDatabaseToolkit
async def test_exact_registered_tool_set() -> None:
    """Actual registration contains exactly the five final graphdb names."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_generated_schemas_exclude_host_authority() -> None:
    """No subject, credentials, policy, limit override or lifecycle method is callable."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_direct_execute_revalidates() -> None:
    """Even raw SQL reaches runtime execution and cannot reuse validation as a capability."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
```

**Why this shape**: Validate actual generated names/JSON schemas and bypass absence. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot-tools/src/parrot_tools/graph_database.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot-tools/tests/test_graph_database.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.

## Acceptance Criteria

- [ ] Implement only search_tables/describe_table/plan_join/validate_query/execute_query with the exact spec signatures and fixed graphdb prefix plus underscore separator.
- [ ] Compose runtime; never inherit SQLToolkit. Map requests to runtime methods without accepting identity, credentials or larger budgets.
- [ ] Preserve docstrings and Pydantic request/response types so generated tools have the promised schemas.
- [ ] Use private lifecycle ownership for close; actual get_tools output is exactly the five names, with no admin/sample/build/refresh/CRUD helpers.
- [ ] Every listed validation command passes; private helpers and error paths have meaningful behavioral coverage.
- [ ] No unfinished placeholders; black/ruff checks for touched Python files pass; no new undeclared public symbol/path/dependency.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_graph_database.py -q`

## Test Specification

The test file blueprints above identify behavioral cases, not implementation-mirroring assertions. Use isolated temporary state and deterministic transport/client doubles. Do not weaken existing regression expectations to make the new implementation pass. Production-path connector cases must exercise the actual adapters.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-5892`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note


- Task: TASK-5892
- Feature: graph-databasetoolkit
- Implementation SHA: cea2f9803004b928fa60cf13d1166c7197198925
- Closed at (UTC): 2026-12-03T16:54:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 283.981s · Tokens: n/a |
