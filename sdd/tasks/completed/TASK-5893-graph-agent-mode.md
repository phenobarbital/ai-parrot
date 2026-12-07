# TASK-5893: Integración exclusiva del modo grafo en DatabaseAgent

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5892
**Assigned-to**: unassigned

## Context

Implement the approved spec revision 0.2, module(s) M8. This task is a bounded implementation deliverable, not permission to redesign the spec.
Baseline verified: `77c3b1cfe5fb1a699d6c40bdde2b7ebebe1c1306`. No live Navigator connection or real LLM request was made while authoring.

## Scope

**Ladder**: R7 · reuses AbstractToolkit `packages/ai-parrot/src/parrot/tools/toolkit.py:225`, DatabaseAgent.configure `packages/ai-parrot/src/parrot/bots/database/agent.py:198`; gap N8 · est. 180 LOC (M8 total; shared module estimate, not repeated scope).
Original module row: | M8 Tools and agent | R7 | AbstractToolkit `packages/ai-parrot/src/parrot/tools/toolkit.py:225`, DatabaseAgent.configure `packages/ai-parrot/src/parrot/bots/database/agent.py:198`; gap N8 | G3/G4, AC16/AC18 | Fachada de cinco tools y modo grafo | 180 |

- Add keyword-only graph_runtime as specified; reject combination with legacy toolkits/schema_plane before opening resources.
- In graph mode avoid constructing legacy cache/router/retry/CRUD paths; lazily import the new facade and register its five tools only.
- Delegate ask to the existing parent agent reasoning path, preserving identity handling and existing signature. user_role/context text never grants authorization.
- Keep invoke/conversation/ask_stream on the governed ask path, configure idempotent and cleanup ownership single/idempotent. Nonmigrated legacy sessions retain their behavior.

**NOT in scope**: any file/public API/dependency outside the table and spec; production migration/live exploration; unrelated refactoring. Earlier model declarations and legacy non-graph consumers remain intact.

**Parallelism**: `true`. TASK-5892: consume packages/ai-parrot-tools/src/parrot_tools/graph_database.py

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/database/agent.py` | MODIFY | Add graph_runtime mode preserving existing public signatures. |
| `packages/ai-parrot/tests/bots/database/test_graph_agent.py` | CREATE | Configure/ask/invoke/stream/cleanup without legacy bypass. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
from __future__ import annotations
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime
import pytest
from parrot.bots.database import DatabaseAgent
from typing import Any, Dict, List, Optional, Union
from parrot.bots.agent import BasicAgent
from parrot.bots.database.toolkits.base import DatabaseToolkit
from parrot.bots.database.models import UserRole, OutputComponent
from parrot.stores.abstract import AbstractStore
from parrot.bots.database.retries import QueryRetryConfig
from parrot.models import AIMessage
from parrot.models.outputs import OutputMode
from parrot_tools.graph_database import GraphDatabaseToolkit
```

Import evidence: core Pydantic `packages/ai-parrot/pyproject.toml:54`, RapidFuzz `:70`, SQLGlot `:192`, asyncdb `:137`, graph/SQLite `:206–209`; semantic SQLGlot range `packages/ai-parrot-semantic/pyproject.toml:12`. Pytest is the existing repository test runner. Standard-library imports require no package addition. Imports of files created by this feature are planned outputs: use only this task or its dependency providers, and reverify after they land.

### Existing Signatures to Use

`packages/ai-parrot/src/parrot/bots/database/agent.py:107` — `sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent`
```python
class DatabaseAgent(BasicAgent):
```
`packages/ai-parrot/src/parrot/bots/database/agent.py:198` — `sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent.configure`
```python
    async def configure(self, app: Any = None) -> None:
```
`packages/ai-parrot/src/parrot/bots/database/agent.py:413` — `sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent.ask`
```python
    async def ask(
        self,
        question: str,
        user_role: Optional[UserRole] = None,
        database: Optional[str] = None,
        context: Optional[str] = None,
        output_components: Optional[Union[str, OutputComponent]] = None,
        output_format: Optional[Any] = None,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        structured_output: Optional[Any] = None,
        output_mode: Optional[OutputMode] = None,
        **kwargs: Any,
    ) -> AIMessage:
```
`packages/ai-parrot/src/parrot/bots/database/agent.py:341` — `sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent.cleanup`
```python
    async def cleanup(self) -> None:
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
      "path": "packages/ai-parrot/src/parrot/bots/database/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/database/test_graph_agent.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent",
    "sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent.configure",
    "sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent.ask",
    "sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent.cleanup"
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

1. Add keyword-only graph_runtime as specified; reject combination with legacy toolkits/schema_plane before opening resources. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
2. In graph mode avoid constructing legacy cache/router/retry/CRUD paths; lazily import the new facade and register its five tools only. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
3. Delegate ask to the existing parent agent reasoning path, preserving identity handling and existing signature. user_role/context text never grants authorization. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
4. Keep invoke/conversation/ask_stream on the governed ask path, configure idempotent and cleanup ownership single/idempotent. Nonmigrated legacy sessions retain their behavior. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.

### `packages/ai-parrot/src/parrot/bots/database/agent.py` (MODIFY)

```python
# occurrences: 1 (grep -F -x -c verified at 77c3b1cfe5fb)
# MODIFY at `class DatabaseAgent(BasicAgent):` (verified: packages/ai-parrot/src/parrot/bots/database/agent.py:107)
"""AC16/AC18 implementation boundary."""
from __future__ import annotations
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime
# Import GraphDatabaseToolkit lazily inside graph configure, not at core module load.
class DatabaseAgent(BasicAgent):
    """graph_runtime: GraphQueryRuntime | None = None, excluyente con toolkits/schema_plane legacy."""
    def __init__(self, name: str = "DatabaseAgent", toolkits: Optional[List[DatabaseToolkit]] = None, default_user_role: UserRole = UserRole.DATA_ANALYST, vector_store: Optional[AbstractStore] = None, redis_url: Optional[str] = None, retry_config: Optional[QueryRetryConfig] = None, cache_ttl_by_completeness: Optional[Dict[int, int]] = None, *, schema_plane: Any = None, graph_runtime: GraphQueryRuntime | None = None, **kwargs: Any) -> None:
        """Agregar solo graph_runtime al contrato existente; rechazar combinación con toolkits/schema_plane."""
        # FILL IN: implement this contract and failure paths — AC16/AC18.
        raise NotImplementedError
        # verified: packages/ai-parrot/src/parrot/bots/database/agent.py:129
    async def configure(self, app: Any = None) -> None:
        """En modo grafo registrar solo cinco tools y prompt de grafo; no iniciar router legacy."""
        # FILL IN: implement this contract and failure paths — AC16/AC18.
        raise NotImplementedError
        # verified: packages/ai-parrot/src/parrot/bots/database/agent.py:198
    async def cleanup(self) -> None:
        """Cerrar runtime y delegar cleanup del padre exactamente una vez."""
        # FILL IN: implement this contract and failure paths — AC16/AC18.
        raise NotImplementedError
        # verified: packages/ai-parrot/src/parrot/bots/database/agent.py:341
    async def ask(self, question: str, user_role: Optional[UserRole] = None, database: Optional[str] = None, context: Optional[str] = None, output_components: Optional[Union[str, OutputComponent]] = None, output_format: Optional[Any] = None, session_id: Optional[str] = None, user_id: Optional[str] = None, structured_output: Optional[Any] = None, output_mode: Optional[OutputMode] = None, **kwargs: Any) -> AIMessage:
        """Preservar firma; modo grafo delega al padre sin router/retry legacy ni permisos del prompt."""
        # FILL IN: implement this contract and failure paths — AC16/AC18.
        raise NotImplementedError
        # verified: packages/ai-parrot/src/parrot/bots/database/agent.py:413
# Merge this fragment into the existing class; preserve non-graph branches.
```

**Why this shape**: Add graph_runtime mode preserving existing public signatures. Merge at the verified/planned attachment points; never replace unrelated contents.

### `packages/ai-parrot/tests/bots/database/test_graph_agent.py` (CREATE)

```python
"""Behavioral acceptance tests for the declared FEAT-938 slice."""
from __future__ import annotations
import pytest
from parrot.bots.database import DatabaseAgent
async def test_graph_mode_rejects_legacy_mix() -> None:
    """A graph runtime and legacy toolkit/schema_plane cannot coexist."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_configure_exact_tools_and_ask_routes() -> None:
    """Configure twice, then ask/invoke/conversation/stream: only governed tools run."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_cleanup_owns_runtime_once() -> None:
    """Setup failure/cancellation/cleanup never leak or double-close resources."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
```

**Why this shape**: Configure/ask/invoke/stream/cleanup without legacy bypass. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/bots/database/agent.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot/tests/bots/database/test_graph_agent.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.

## Acceptance Criteria

- [ ] Add keyword-only graph_runtime as specified; reject combination with legacy toolkits/schema_plane before opening resources.
- [ ] In graph mode avoid constructing legacy cache/router/retry/CRUD paths; lazily import the new facade and register its five tools only.
- [ ] Delegate ask to the existing parent agent reasoning path, preserving identity handling and existing signature. user_role/context text never grants authorization.
- [ ] Keep invoke/conversation/ask_stream on the governed ask path, configure idempotent and cleanup ownership single/idempotent. Nonmigrated legacy sessions retain their behavior.
- [ ] Every listed validation command passes; private helpers and error paths have meaningful behavioral coverage.
- [ ] No unfinished placeholders; black/ruff checks for touched Python files pass; no new undeclared public symbol/path/dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/database/test_graph_agent.py -q`

## Test Specification

The test file blueprints above identify behavioral cases, not implementation-mirroring assertions. Use isolated temporary state and deterministic transport/client doubles. Do not weaken existing regression expectations to make the new implementation pass. Production-path connector cases must exercise the actual adapters.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-5893`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note


- Task: TASK-5893
- Feature: graph-databasetoolkit
- Implementation SHA: c8ed009e2819c81aa3b1cb62cd761bb76d1b57b9
- Closed at (UTC): 2026-12-03T17:28:13+00:00
- Fix commits: c8ed009e2819c81aa3b1cb62cd761bb76d1b57b9

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 859s · Tokens: n/a |
