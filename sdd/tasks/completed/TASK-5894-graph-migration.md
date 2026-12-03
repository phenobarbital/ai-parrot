# TASK-5894: Migración única del catálogo con backup y mapping explícito

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5887
**Assigned-to**: unassigned

## Context

Implement the approved spec revision 0.2, module(s) M9. This task is a bounded implementation deliverable, not permission to redesign the spec.
Baseline verified: `77c3b1cfe5fb1a699d6c40bdde2b7ebebe1c1306`. No live Navigator connection or real LLM request was made while authoring.

## Scope

**Ladder**: R7 · reuses Ejemplo pg `packages/ai-parrot/examples/database/postgres_agent.py:65`; gap N9 · est. 200 LOC (M9 total; shared module estimate, not repeated scope).
Original module row: | M9 Migration and Navigator | R7 | Ejemplo pg `packages/ai-parrot/examples/database/postgres_agent.py:65`; gap N9 | G4, AC19–AC21 | Migración host-only y agente demo | 200 |

- Validate unique explicit origin→ConnectionSpec mappings and a new backup destination before mutation; credentials remain environment references.
- Create a consistent SQLite backup through the existing async connection boundary, not a raw copy of a live WAL database.
- Migrate identity/reference metadata and graph-managed markers transactionally; retain human annotations, drop legacy samples, mark incomplete facts rebuild_required.
- Never create an executable graph generation until explicit live build. A rerun with the original completed migration is idempotent; an unrelated existing backup fails without mutation.
- Test only temporary local stores; do not migrate any real catalog in this task.

**NOT in scope**: any file/public API/dependency outside the table and spec; production migration/live exploration; unrelated refactoring. Earlier model declarations and legacy non-graph consumers remain intact.

**Parallelism**: `true`. TASK-5887: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py, packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_migration.py` | CREATE | Host-only one-shot schema graph migration. |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_migration.py` | CREATE | Atomic/consistent backup, mapping, idempotency and provenance. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
from __future__ import annotations
from pathlib import Path
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, MigrationReport, GraphError
import pytest
from parrot.knowledge.wiki.schema.graph_migration import migrate_schema_graph
```

Import evidence: core Pydantic `packages/ai-parrot/pyproject.toml:54`, RapidFuzz `:70`, SQLGlot `:192`, asyncdb `:137`, graph/SQLite `:206–209`; semantic SQLGlot range `packages/ai-parrot-semantic/pyproject.toml:12`. Pytest is the existing repository test runner. Standard-library imports require no package addition. Imports of files created by this feature are planned outputs: use only this task or its dependency providers, and reverify after they land.

### Existing Signatures to Use

`packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:48` — `sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore`
```python
class SchemaStore(SQLiteWikiStore):
```
`packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1893` — `sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#SQLiteWikiStore._write`
```python
    async def _write(self, operation: str) -> AsyncIterator[aiosqlite.Connection]:
```

### Does NOT Exist

- **N9 (M9)**: `rg -n '(migrate_schema_graph|mso_jobs|modules_groups)' packages/ai-parrot/examples/database packages/ai-parrot/tests/knowledge/wiki/schema packages/ai-parrot/tests/integration/knowledge/wiki` → sin coincidencias (exit 1). Backup SQLite existe en plataforma; falta mapping/migración de identidad y escenario Navigator verificable. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.

New graph APIs are absent at the baseline. Imports supplied by preceding tasks must be reverified after those tasks land; never substitute a similarly named historical toolkit or assume graph support already exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_migration.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_migration.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore",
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

1. Validate unique explicit origin→ConnectionSpec mappings and a new backup destination before mutation; credentials remain environment references. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
2. Create a consistent SQLite backup through the existing async connection boundary, not a raw copy of a live WAL database. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
3. Migrate identity/reference metadata and graph-managed markers transactionally; retain human annotations, drop legacy samples, mark incomplete facts rebuild_required. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
4. Never create an executable graph generation until explicit live build. A rerun with the original completed migration is idempotent; an unrelated existing backup fails without mutation. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
5. Test only temporary local stores; do not migrate any real catalog in this task. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_migration.py` (CREATE)

```python
"""AC19 implementation boundary."""
from __future__ import annotations
from pathlib import Path
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, MigrationReport, GraphError
async def migrate_schema_graph(store: SchemaStore, mapping: dict[str, ConnectionSpec], *, backup_path: Path) -> MigrationReport:
    """Backup SQLite consistente a ruta nueva, mapeo origin→conexión inequívoco, migración transaccional e idempotente."""
    # FILL IN: implement this contract and failure paths — AC19.
    raise NotImplementedError
```

**Why this shape**: Host-only one-shot schema graph migration. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_migration.py` (CREATE)

```python
"""Behavioral acceptance tests for the declared FEAT-938 slice."""
from __future__ import annotations
import pytest
from parrot.knowledge.wiki.schema.graph_migration import migrate_schema_graph
async def test_mapping_and_backup_preconditions() -> None:
    """Missing/ambiguous mapping or unrelated existing backup leaves bytes/state unchanged."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_consistent_backup_and_atomic_migration() -> None:
    """Concurrent WAL activity/failure cannot leave mixed old/new references."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_restart_provenance_and_rebuild() -> None:
    """Restart preserves humans, removes samples and requires build before execution."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
```

**Why this shape**: Atomic/consistent backup, mapping, idempotency and provenance. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_migration.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_migration.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.

## Acceptance Criteria

- [ ] Validate unique explicit origin→ConnectionSpec mappings and a new backup destination before mutation; credentials remain environment references.
- [ ] Create a consistent SQLite backup through the existing async connection boundary, not a raw copy of a live WAL database.
- [ ] Migrate identity/reference metadata and graph-managed markers transactionally; retain human annotations, drop legacy samples, mark incomplete facts rebuild_required.
- [ ] Never create an executable graph generation until explicit live build. A rerun with the original completed migration is idempotent; an unrelated existing backup fails without mutation.
- [ ] Test only temporary local stores; do not migrate any real catalog in this task.
- [ ] Every listed validation command passes; private helpers and error paths have meaningful behavioral coverage.
- [ ] No unfinished placeholders; black/ruff checks for touched Python files pass; no new undeclared public symbol/path/dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_migration.py -q`

## Test Specification

The test file blueprints above identify behavioral cases, not implementation-mirroring assertions. Use isolated temporary state and deterministic transport/client doubles. Do not weaken existing regression expectations to make the new implementation pass. Production-path connector cases must exercise the actual adapters.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-5894`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note


- Task: TASK-5894
- Feature: graph-databasetoolkit
- Implementation SHA: 054333ba86ef1814f5c817dd4018c986392bf3ac
- Closed at (UTC): 2026-12-03T16:19:14+00:00
- Fix commits: 054333ba86ef1814f5c817dd4018c986392bf3ac

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 796.193s · Tokens: n/a |
