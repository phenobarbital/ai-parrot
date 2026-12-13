# TASK-5882: Hechos físicos, evidencia y parámetros tipados

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-5881
**Assigned-to**: unassigned

## Context

Implement the approved spec revision 0.2, module(s) M1. This task is a bounded implementation deliverable, not permission to redesign the spec.
Baseline verified: `77c3b1cfe5fb1a699d6c40bdde2b7ebebe1c1306`. No live Navigator connection or real LLM request was made while authoring.

## Scope

**Ladder**: R7 · reuses Pydantic core `packages/ai-parrot/pyproject.toml:54`; SchemaSourceConfig `packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py:12`; gap N1 · est. 300 LOC (M1 total; shared module estimate, not repeated scope).
Original module row: | M1 Contracts | R7 | Pydantic core `packages/ai-parrot/pyproject.toml:54`; SchemaSourceConfig `packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py:12`; gap N1 | G1–G4, AC1–AC3 | Modelos y codec de identidad | 300 |

- Implement only the classes/functions in this blueprint; preserve all declarations from earlier model tasks.
- Use extra=forbid and frozen Pydantic models; validate nested identity/reference invariants and return independent copies.
- Use canonical components rather than dotted-name parsing; reject unknown configuration instead of inventing permissive defaults.

**NOT in scope**: any file/public API/dependency outside the table and spec; production migration/live exploration; unrelated refactoring. Earlier model declarations and legacy non-graph consumers remain intact.

**Parallelism**: `true`. TASK-5881: serialize writes to packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py, packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py; Same declared models/test files are extended; preserve preceding contracts and serialize the writers.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` | MODIFY | Declared M1 contracts; this task adds only its named model layer. |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py` | MODIFY | Behavioral tests for this model layer; preserve previous tests. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
from datetime import date, datetime
from decimal import Decimal
from __future__ import annotations
import pytest
from parrot.knowledge.wiki.schema import graph_models as models
```

Import evidence: core Pydantic `packages/ai-parrot/pyproject.toml:54`, RapidFuzz `:70`, SQLGlot `:192`, asyncdb `:137`, graph/SQLite `:206–209`; semantic SQLGlot range `packages/ai-parrot-semantic/pyproject.toml:12`. Pytest is the existing repository test runner. Standard-library imports require no package addition. Imports of files created by this feature are planned outputs: use only this task or its dependency providers, and reverify after they land.

### Existing Signatures to Use

`packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py:12` — `sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py#SchemaSourceConfig`
```python
class SchemaSourceConfig(BaseModel):
```

### Does NOT Exist

- **N1 (M1)**: `rg -n 'class (TableRef|ConnectionSpec|GraphSnapshot)\b' packages/ai-parrot/src/parrot/knowledge/wiki/schema` → sin coincidencias (exit 1). Modelos existentes no tienen identidad completa ni revisiones; stdlib/Pydantic validan, no definen el dominio. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.

New graph APIs are absent at the baseline. Imports supplied by preceding tasks must be reverified after those tasks land; never substitute a similarly named historical toolkit or assume graph support already exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py#SchemaSourceConfig"
  ]
}
```

## Implementation Notes

- Async I/O, Google-style docstrings and type hints. Use private helpers for implementation details; do not invent a public registry, base class or tool.
- No provider SDK LLM calls, no modification of clients/base.py, no regex fallback for SQL authorization. Errors/logs must not include secrets or sampled/query values.
- Model validation and tests are part of each slice. Blueprint gaps are planning notation only: final code must contain no FILL IN/NotImplementedError stubs.
- In a worktree activate the shared main-checkout venv and set PYTHONPATH to changed package src roots; never uv sync the shared environment. Save validation logs in artifacts/logs/.
- Existing regression test files listed by commands are read-only unless explicitly in this task table. New test files are declared outputs, not available during planning.

Blueprint field spellings specialize the models already declared in spec §2; no additional public type is introduced. Add private Pydantic validators only where the listed invariants require them. For model modifiers, insert declarations before encode_table_id and merge imports; keep the prior file complete. Test additions go before test_identity_roundtrip, preserving it.

## Implementation Blueprint

### Steps (in order)

1. Implement only the classes/functions in this blueprint; preserve all declarations from earlier model tasks. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
2. Use extra=forbid and frozen Pydantic models; validate nested identity/reference invariants and return independent copies. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
3. Use canonical components rather than dotted-name parsing; reject unknown configuration instead of inventing permissive defaults. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` (MODIFY)

```python
# DEPENDENCY-PRODUCED anchor: `def encode_table_id(ref: TableRef) -> str:`
# Producer: TASK-5881; expected occurrences after dependency lands: 1.
# Currently absent because this file is CREATE in the approved spec, not baseline drift.
# Re-run grep -F -x -c after dependencies land; stop if not exactly 1.
# Insert new declarations/tests BEFORE this preserved anchor; merge imports at top.
from datetime import date, datetime
from decimal import Decimal
class FacetStatus(BaseModel):
    """Known empty is distinct from unsupported or failed metadata."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Literal["verified", "unsupported", "failed"]
    reason: str | None = None
class ColumnFact(BaseModel):
    """Physical catalog facts; values are never sampled implicitly."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    ref: ColumnRef
    data_type: str
    nullable: bool
    ordinal: int
    comment: str | None = None
    default: str | None = None
class Evidence(BaseModel):
    """Record provenance and support references, never sampled values."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["catalog", "name", "type", "constraint", "comment", "llm", "human", "sample"]
    source_refs: tuple[str, ...]
    detail: str
    model: str | None = None
    prompt_digest: str | None = None
class RelationRecord(BaseModel):
    """Preserve ordered composite pairs and distinguish evidence from permission."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    relation_id: str
    source: TableRef
    target: TableRef
    kind: Literal["declared-key", "inferred-key", "same-category"]
    column_pairs: tuple[tuple[ColumnRef, ColumnRef], ...]
    confidence: float = Field(ge=0, le=1)
    evidence: tuple[Evidence, ...]
    state: Literal["eligible", "ambiguous", "rejected", "stale"]
    cardinality: Literal["one-to-one", "many-to-one", "many-to-many", "unknown"]
    enforced: bool | None = None
class TableNode(BaseModel):
    """Immutable physical metadata plus derived descriptions; no raw samples."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    ref: TableRef
    node_id: str
    object_kind: str
    columns: tuple[ColumnFact, ...]
    primary_keys: tuple[ColumnRef, ...]
    unique_keys: tuple[tuple[ColumnRef, ...], ...]
    facets: dict[str, FacetStatus]
    structural_hash: str
    comment: str | None
    description: str
    category_ids: tuple[str, ...]
    enrichment_state: str
class QueryParameter(BaseModel):
    """Validate exact declared type and typed null; never text interpolation."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str
    type: Literal["string", "int64", "float64", "bool", "date", "timestamp", "numeric"]
    value: str | int | float | bool | date | datetime | Decimal | None
```

**Why this shape**: Declared M1 contracts; this task adds only its named model layer. Merge at the verified/planned attachment points; never replace unrelated contents.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py` (MODIFY)

```python
# DEPENDENCY-PRODUCED anchor: `def test_identity_roundtrip() -> None:`
# Producer: TASK-5881; expected occurrences after dependency lands: 1.
# Currently absent because this file is CREATE in the approved spec, not baseline drift.
# Re-run grep -F -x -c after dependencies land; stop if not exactly 1.
# Insert new declarations/tests BEFORE this preserved anchor; merge imports at top.
"""Behavioral acceptance tests for the declared FEAT-938 slice."""
from __future__ import annotations
import pytest
from parrot.knowledge.wiki.schema import graph_models as models
def test_facet_failure_is_not_empty() -> None:
    """Permission failure remains failed, not a verified empty constraint set."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
def test_composite_relation_is_ordered() -> None:
    """Composite pairs preserve their order and physical partition."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
def test_parameter_types_are_exact() -> None:
    """bool is not int64; dates/decimal/typed null validate without interpolation."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
```

**Why this shape**: Behavioral tests for this model layer; preserve previous tests. Merge at the verified/planned attachment points; never replace unrelated contents.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.

## Acceptance Criteria

- [ ] Implement only the classes/functions in this blueprint; preserve all declarations from earlier model tasks.
- [ ] Use extra=forbid and frozen Pydantic models; validate nested identity/reference invariants and return independent copies.
- [ ] Use canonical components rather than dotted-name parsing; reject unknown configuration instead of inventing permissive defaults.
- [ ] Every listed validation command passes; private helpers and error paths have meaningful behavioral coverage.
- [ ] No unfinished placeholders; black/ruff checks for touched Python files pass; no new undeclared public symbol/path/dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py -q`

## Test Specification

The test file blueprints above identify behavioral cases, not implementation-mirroring assertions. Use isolated temporary state and deterministic transport/client doubles. Do not weaken existing regression expectations to make the new implementation pass. Production-path connector cases must exercise the actual adapters.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-5882`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note


- Task: TASK-5882
- Feature: graph-databasetoolkit
- Implementation SHA: f0bee11ff0f30b8ff83e06aac67b287818761aad
- Closed at (UTC): 2026-12-03T15:21:37+00:00
- Fix commits: f0bee11ff0f30b8ff83e06aac67b287818761aad

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 271.133s · Tokens: n/a |
