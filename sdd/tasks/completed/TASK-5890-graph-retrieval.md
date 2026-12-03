# TASK-5890: Recuperación autorizada de tablas y caminos de join

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5884, TASK-5887
**Assigned-to**: unassigned

## Context

Implement the approved spec revision 0.2, module(s) M5. This task is a bounded implementation deliverable, not permission to redesign the spec.
Baseline verified: `77c3b1cfe5fb1a699d6c40bdde2b7ebebe1c1306`. No live Navigator connection or real LLM request was made while authoring.

## Scope

**Ladder**: R7 · reuses SchemaPlaneService.search `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:319`; gap N5 · est. 220 LOC (M5 total; shared module estimate, not repeated scope).
Original module row: | M5 Retrieval | R7 | SchemaPlaneService.search `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:319`; gap N5 | G2/G3, AC10 | Retrieval filtrado y caminos ambiguos | 220 |

- Materialize a bounded coherent snapshot, then filter tables/columns/evidence/support before ranking or generating any explanation.
- Reuse FTS semantics and RapidFuzz for names/categories/descriptions; traverse eligible key relations up to max_hops, including nonlexical bridge tables.
- Return one connection/generation/revision. Ambiguous connection/path returns needs_clarification with no hidden names; never merge partitions.
- Filter describe payload keys, relations, comments and evidence as well as columns. Use-only fields expose structure but no values.
- For a partly hidden community or sampled-description support, replace privileged prose with deterministic visible support; record truncation and stable ordering.

**NOT in scope**: any file/public API/dependency outside the table and spec; production migration/live exploration; unrelated refactoring. Earlier model declarations and legacy non-graph consumers remain intact.

**Parallelism**: `true`. TASK-5884: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py; TASK-5887: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py, packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` | CREATE | Permission filtering and bounded bridge/path discovery. |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` | CREATE | Hidden support, ambiguous partition, bridge and budget tests. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
from __future__ import annotations
from rapidfuzz import fuzz
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.schema.graph_models import GraphLimits, RetrievalRequest, GraphAccess, GraphContext, TableNode
import pytest
from parrot.knowledge.wiki.schema.graph_retrieval import GraphRetriever
```

Import evidence: core Pydantic `packages/ai-parrot/pyproject.toml:54`, RapidFuzz `:70`, SQLGlot `:192`, asyncdb `:137`, graph/SQLite `:206–209`; semantic SQLGlot range `packages/ai-parrot-semantic/pyproject.toml:12`. Pytest is the existing repository test runner. Standard-library imports require no package addition. Imports of files created by this feature are planned outputs: use only this task or its dependency providers, and reverify after they land.

### Existing Signatures to Use

`packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:48` — `sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore`
```python
class SchemaStore(SQLiteWikiStore):
```
`packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:319` — `sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py#SchemaPlaneService.search`
```python
    async def search(self, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
```

### Does NOT Exist

- **N5 (M5)**: `rg -n 'class GraphRetriever' packages/ai-parrot/src/parrot` → sin coincidencias (exit 1). FTS/recorridos existen; falta filtrado de permisos, bridges, partición de conexión y aclaración por ambigüedad. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.

New graph APIs are absent at the baseline. Imports supplied by preceding tasks must be reverified after those tasks land; never substitute a similarly named historical toolkit or assume graph support already exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py#SchemaPlaneService.search"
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

1. Materialize a bounded coherent snapshot, then filter tables/columns/evidence/support before ranking or generating any explanation. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
2. Reuse FTS semantics and RapidFuzz for names/categories/descriptions; traverse eligible key relations up to max_hops, including nonlexical bridge tables. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
3. Return one connection/generation/revision. Ambiguous connection/path returns needs_clarification with no hidden names; never merge partitions. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
4. Filter describe payload keys, relations, comments and evidence as well as columns. Use-only fields expose structure but no values. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
5. For a partly hidden community or sampled-description support, replace privileged prose with deterministic visible support; record truncation and stable ordering. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` (CREATE)

```python
"""AC10/AC14 implementation boundary."""
from __future__ import annotations
from rapidfuzz import fuzz
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.schema.graph_models import GraphLimits, RetrievalRequest, GraphAccess, GraphContext, TableNode
class GraphRetriever:
    """Filtrar antes de ranking/contexto y preservar un snapshot consistente."""
    def __init__(self, store: SchemaStore, limits: GraphLimits) -> None:
        """Usar store existente; no mantener otro catálogo autoritativo."""
        # FILL IN: implement this contract and failure paths — AC10/AC14.
        raise NotImplementedError
    async def retrieve(self, request: RetrievalRequest, access: GraphAccess) -> GraphContext:
        """Devolver contexto de una conexión o needs_clarification sin revelar objetos ocultos."""
        # FILL IN: implement this contract and failure paths — AC10/AC14.
        raise NotImplementedError
    async def describe(self, table_id: str, access: GraphAccess) -> TableNode:
        """Validar identidad y filtrar columnas/anotaciones; desconocido y prohibido no filtran detalles."""
        # FILL IN: implement this contract and failure paths — AC10/AC14.
        raise NotImplementedError
# shortcut: materialize only snapshots bounded by configured max_tables/max_columns.
```

**Why this shape**: Permission filtering and bounded bridge/path discovery. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` (CREATE)

```python
"""Behavioral acceptance tests for the declared FEAT-938 slice."""
from __future__ import annotations
import pytest
from parrot.knowledge.wiki.schema.graph_retrieval import GraphRetriever
async def test_nonlexical_bridge_is_retrieved() -> None:
    """Domain question includes connecting tables even without a text-name match."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_hidden_support_never_leaks() -> None:
    """Hidden table/column/community/sample support is absent from context and clarification."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_ambiguous_connection_and_paths() -> None:
    """Two plausible connections or joins request clarification without mixed context."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_budget_and_order() -> None:
    """Caps/hops/truncation and deterministic ties survive reload."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
```

**Why this shape**: Hidden support, ambiguous partition, bridge and budget tests. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.

## Acceptance Criteria

- [ ] Materialize a bounded coherent snapshot, then filter tables/columns/evidence/support before ranking or generating any explanation.
- [ ] Reuse FTS semantics and RapidFuzz for names/categories/descriptions; traverse eligible key relations up to max_hops, including nonlexical bridge tables.
- [ ] Return one connection/generation/revision. Ambiguous connection/path returns needs_clarification with no hidden names; never merge partitions.
- [ ] Filter describe payload keys, relations, comments and evidence as well as columns. Use-only fields expose structure but no values.
- [ ] For a partly hidden community or sampled-description support, replace privileged prose with deterministic visible support; record truncation and stable ordering.
- [ ] Every listed validation command passes; private helpers and error paths have meaningful behavioral coverage.
- [ ] No unfinished placeholders; black/ruff checks for touched Python files pass; no new undeclared public symbol/path/dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py -q`

## Test Specification

The test file blueprints above identify behavioral cases, not implementation-mirroring assertions. Use isolated temporary state and deterministic transport/client doubles. Do not weaken existing regression expectations to make the new implementation pass. Production-path connector cases must exercise the actual adapters.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-5890`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note


- Task: TASK-5890
- Feature: graph-databasetoolkit
- Implementation SHA: b436cda42bdbb80389254b12babd1164737910a4
- Closed at (UTC): 2026-12-03T16:19:12+00:00
- Fix commits: b436cda42bdbb80389254b12babd1164737910a4

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 762.128s · Tokens: n/a |
