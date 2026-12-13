# TASK-5887: Publicación SQLite atómica y bloqueo de escrituras legacy

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5883
**Assigned-to**: unassigned

## Context

Implement the approved spec revision 0.2, module(s) M2. This task is a bounded implementation deliverable, not permission to redesign the spec.
Baseline verified: `77c3b1cfe5fb1a699d6c40bdde2b7ebebe1c1306`. No live Navigator connection or real LLM request was made while authoring.

## Scope

**Ladder**: R7 · reuses SchemaStore `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:48`, `_write` `packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1893`; gap N2 · est. 350 LOC (M2 total; shared module estimate, not repeated scope).
Original module row: | M2 SQLite publication | R7 | SchemaStore `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:48`, `_write` `packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1893`; gap N2 | G1, AC3–AC5 | Transacciones de snapshots/CAS y proyecciones | 350 |

- Add graph_connections/tables/relations/categories/communities/meta in the same schema.db; version this extension separately from global user_version.
- Use one _write transaction for revision CAS, validated payloads, wiki/column/edge/FTS projections and alias mapping. Reject stale CAS without rebasing.
- Read every part of a snapshot in one explicit read transaction; _read alone does not pin a multi-query snapshot.
- Check graph_managed_origin within every legacy write transaction, not only before sync/put_table/ingest_ddl. Guard the incremental path that currently calls upsert_pages/upsert_columns/add_edges separately.
- Preserve human annotations and facts from failed/incomplete scans; the graph service decides removals. Keep legacy IDs only where representable and mapping is unique.

**NOT in scope**: any file/public API/dependency outside the table and spec; production migration/live exploration; unrelated refactoring. Earlier model declarations and legacy non-graph consumers remain intact.

**Parallelism**: `true`. TASK-5883: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py` | MODIFY | Extend the existing schema.db store with coherent graph revisions. |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py` | MODIFY | Protect legacy writers while preserving signatures. |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py` | CREATE | CAS, rollback, snapshot coherence and writer races. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
from __future__ import annotations
from parrot.knowledge.wiki.schema.graph_models import GraphSnapshot, RefreshReport, GraphError
import pytest
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.schema.graph_models import GraphSnapshot, GraphError
from parrot.knowledge.wiki.store import SQLiteWikiStore
```

Import evidence: core Pydantic `packages/ai-parrot/pyproject.toml:54`, RapidFuzz `:70`, SQLGlot `:192`, asyncdb `:137`, graph/SQLite `:206–209`; semantic SQLGlot range `packages/ai-parrot-semantic/pyproject.toml:12`. Pytest is the existing repository test runner. Standard-library imports require no package addition. Imports of files created by this feature are planned outputs: use only this task or its dependency providers, and reverify after they land.

### Existing Signatures to Use

`packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:48` — `sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore`
```python
class SchemaStore(SQLiteWikiStore):
```
`packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:195` — `sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore.replace_schema_slice`
```python
    async def replace_schema_slice(
        self,
        origin: str,
        pages: list[WikiPageRecord],
        columns: list[ColumnRecord],
        edges: list[tuple[str, str, str, str]],
    ) -> dict[str, Any]:
```
`packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:226` — `sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore.fold_ddl_table`
```python
    async def fold_ddl_table(
        self,
        page: WikiPageRecord,
        columns: list[ColumnRecord],
        edges: list[tuple[str, str, str, str]],
        *,
        changed_only: bool = False,
    ) -> Literal["created", "updated", "unchanged"]:
```
`packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:90` — `sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py#SchemaPlaneService.sync`
```python
    async def sync(
        self,
        origin: str,
        *,
        tables: Optional[list[str]] = None,
        changed_only: bool = False,
        dsn_resolver: Optional[Callable[[str], str]] = None,
        toolkit: Any = None,
    ) -> SyncReport:
```
`packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:381` — `sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py#SchemaPlaneService.put_table`
```python
    async def put_table(self, origin: str, dialect: str, metadata: TableMetadata) -> None:
```
`packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1893` — `sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#SQLiteWikiStore._write`
```python
    async def _write(self, operation: str) -> AsyncIterator[aiosqlite.Connection]:
```

### Does NOT Exist

- **N2 (M2)**: `rg -n '(publish_graph|read_graph|expected_revision)' packages/ai-parrot/src/parrot/knowledge/wiki/schema` → sin coincidencias (exit 1). SQLite y _write se reutilizan; falta publicación CAS del dominio con proyecciones/anotaciones atómicas. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.

New graph APIs are absent at the baseline. Imports supplied by preceding tasks must be reverified after those tasks land; never substitute a similarly named historical toolkit or assume graph support already exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore.replace_schema_slice",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore.fold_ddl_table",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py#SchemaPlaneService.sync",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py#SchemaPlaneService.put_table",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#SQLiteWikiStore._write"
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

1. Add graph_connections/tables/relations/categories/communities/meta in the same schema.db; version this extension separately from global user_version. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
2. Use one _write transaction for revision CAS, validated payloads, wiki/column/edge/FTS projections and alias mapping. Reject stale CAS without rebasing. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
3. Read every part of a snapshot in one explicit read transaction; _read alone does not pin a multi-query snapshot. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
4. Check graph_managed_origin within every legacy write transaction, not only before sync/put_table/ingest_ddl. Guard the incremental path that currently calls upsert_pages/upsert_columns/add_edges separately. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
5. Preserve human annotations and facts from failed/incomplete scans; the graph service decides removals. Keep legacy IDs only where representable and mapping is unique. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py` (MODIFY)

```python
# occurrences: 1 (grep -F -x -c verified at 77c3b1cfe5fb)
# MODIFY at `class SchemaStore(SQLiteWikiStore):` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:48)
# occurrences: 1 (grep -F -x -c verified at 77c3b1cfe5fb)
# MODIFY at `    async def replace_schema_slice(` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:195)
# occurrences: 1 (grep -F -x -c verified at 77c3b1cfe5fb)
# MODIFY at `    async def fold_ddl_table(` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:226)
"""AC3–AC5 implementation boundary."""
from __future__ import annotations
from parrot.knowledge.wiki.schema.graph_models import GraphSnapshot, RefreshReport, GraphError
class SchemaStore(SQLiteWikiStore):  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:48
    """Mantener API existente y añadir autoridad de grafo dentro de schema.db."""
    async def initialize_graph(self) -> None:
        """Migración explícita de DDL graph_meta; nunca modificar un store read-only."""
        # FILL IN: implement this contract and failure paths — AC3–AC5.
        raise NotImplementedError
    async def read_graph(self, connection_id: str) -> GraphSnapshot:
        """Leer una revisión en una transacción; graph_not_built si no existe."""
        # FILL IN: implement this contract and failure paths — AC3–AC5.
        raise NotImplementedError
    async def publish_graph(self, snapshot: GraphSnapshot, *, expected_revision: int) -> RefreshReport:
        """CAS + hechos/anotaciones/proyecciones atómicas; revision_conflict revierte todo."""
        # FILL IN: implement this contract and failure paths — AC3–AC5.
        raise NotImplementedError
    async def assert_legacy_write_allowed(self, origin: str) -> None:
        """Rechazar graph_managed_origin antes de sync/put_table/ingest_ddl antiguos."""
        # FILL IN: implement this contract and failure paths — AC3–AC5.
        raise NotImplementedError
# Existing imports and methods remain; merge this class fragment, never replace the file.
```

**Why this shape**: Extend the existing schema.db store with coherent graph revisions. Merge at the verified/planned attachment points; never replace unrelated contents.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py` (MODIFY)

```python
# occurrences: 1 (grep -F -x -c verified at 77c3b1cfe5fb)
# MODIFY at `    async def sync(` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:90)
# occurrences: 1 (grep -F -x -c verified at 77c3b1cfe5fb)
# MODIFY at `    async def ingest_ddl(` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:148)
# occurrences: 1 (grep -F -x -c verified at 77c3b1cfe5fb)
# MODIFY at `    async def put_table(self, origin: str, dialect: str, metadata: TableMetadata) -> None:` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:381)
# Existing signatures remain at sync, ingest_ddl and put_table.
# FILL IN: call self._store.assert_legacy_write_allowed(origin) for early rejection.
# FILL IN: route their writes through guarded SchemaStore transaction helpers;
# preserve unmigrated legacy behavior and block migration/write races (AC5).
```

**Why this shape**: Protect legacy writers while preserving signatures. Merge at the verified/planned attachment points; never replace unrelated contents.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py` (CREATE)

```python
"""Behavioral acceptance tests for the declared FEAT-938 slice."""
from __future__ import annotations
import pytest
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.schema.graph_models import GraphSnapshot, GraphError
async def test_publication_is_atomic() -> None:
    """Failure/cancellation rolls back revision, facts, annotations and projections."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_cas_rejects_stale_writer() -> None:
    """Two refreshes cannot publish over one another silently."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_reader_pins_revision() -> None:
    """Interleaved writes never mix tables/relations from two revisions."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_legacy_write_race_denies() -> None:
    """All legacy paths reject a migrated origin inside their write transaction."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
```

**Why this shape**: CAS, rollback, snapshot coherence and writer races. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.

## Acceptance Criteria

- [ ] Add graph_connections/tables/relations/categories/communities/meta in the same schema.db; version this extension separately from global user_version.
- [ ] Use one _write transaction for revision CAS, validated payloads, wiki/column/edge/FTS projections and alias mapping. Reject stale CAS without rebasing.
- [ ] Read every part of a snapshot in one explicit read transaction; _read alone does not pin a multi-query snapshot.
- [ ] Check graph_managed_origin within every legacy write transaction, not only before sync/put_table/ingest_ddl. Guard the incremental path that currently calls upsert_pages/upsert_columns/add_edges separately.
- [ ] Preserve human annotations and facts from failed/incomplete scans; the graph service decides removals. Keep legacy IDs only where representable and mapping is unique.
- [ ] Every listed validation command passes; private helpers and error paths have meaningful behavioral coverage.
- [ ] No unfinished placeholders; black/ruff checks for touched Python files pass; no new undeclared public symbol/path/dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py packages/ai-parrot/tests/knowledge/wiki/schema/test_store.py packages/ai-parrot/tests/knowledge/wiki/schema/test_service.py -q`

## Test Specification

The test file blueprints above identify behavioral cases, not implementation-mirroring assertions. Use isolated temporary state and deterministic transport/client doubles. Do not weaken existing regression expectations to make the new implementation pass. Production-path connector cases must exercise the actual adapters.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-5887`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note


- Task: TASK-5887
- Feature: graph-databasetoolkit
- Implementation SHA: 09907cc3b6ead8c8a0b81146f5455ec7f32fabfe
- Closed at (UTC): 2026-12-03T15:51:05+00:00
- Fix commits: 09907cc3b6ead8c8a0b81146f5455ec7f32fabfe

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 681.268s · Tokens: n/a |
