# TASK-5881: Identidades canónicas y configuración del host

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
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

**Parallelism**: `true`. Independent baseline work; no newly created symbol/file is consumed.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` | CREATE | Declared M1 contracts; this task adds only its named model layer. |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py` | CREATE | Behavioral tests for this model layer; preserve previous tests. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
from __future__ import annotations
import base64
import json
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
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
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py",
      "action": "CREATE"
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

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` (CREATE)

```python
"""Physical identities and host-only configuration for the graph catalog."""
from __future__ import annotations
import base64
import json
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
class TableRef(BaseModel):
    """Exact physical identity; never a DSN or SQL string."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    connection_id: str
    driver: Literal["pg", "bigquery"]
    database: str
    schema_name: str
    table: str
class ColumnRef(BaseModel):
    """Column path components preserve quoted dots and case."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    table: TableRef
    path: tuple[str, ...]
class ConnectionSpec(BaseModel):
    """Host configuration references environment names, never secret values."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    connection_id: str
    driver: Literal["pg", "bigquery"]
    database: str
    schemas: tuple[str, ...]
    credentials_env: str
    generation: int
    billing_project: str | None = None
    location: str | None = None
class GraphLimits(BaseModel):
    """Explicit positive budgets; BigQuery additionally requires max_bytes_billed."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    max_tables: int = Field(gt=0)
    max_columns_per_table: int = Field(gt=0)
    max_candidates_per_table: int = Field(gt=0)
    max_context_tables: int = Field(gt=0)
    max_hops: int = Field(gt=0)
    max_context_chars: int = Field(gt=0)
    max_rows: int = Field(gt=0)
    max_result_bytes: int = Field(gt=0)
    timeout_seconds: int = Field(gt=0)
    max_concurrency: int = Field(gt=0)
    max_llm_calls: int = Field(gt=0)
    max_llm_output_tokens: int = Field(gt=0)
    max_bytes_billed: int | None = Field(default=None, gt=0)
class GraphError(Exception):
    """Stable sanitized domain error; do not retain raw driver secrets."""
    def __init__(self, code: str, message: str, *, details: dict[str, str] | None = None) -> None:
        """Keep stable sanitized error attributes without driver payloads."""
        self.code = code
        self.message = message
        self.details = dict(details or {})
        super().__init__(message)
def encode_table_id(ref: TableRef) -> str:
    """Encode canonical compact UTF-8 JSON tuple as table:v2:base64url without padding."""
    # FILL IN: canonical codec and identity validation — AC2.
    raise NotImplementedError
def decode_table_id(value: str) -> TableRef:
    """Reject noncanonical or malformed input with invalid_identity."""
    # FILL IN: decode plus exact re-encode comparison — AC2.
    raise NotImplementedError
def encode_column_id(ref: ColumnRef) -> str:
    """Encode structured table and path; never split physical names on dots."""
    # FILL IN: independent canonical path encoding — AC2.
    raise NotImplementedError
```

**Why this shape**: Declared M1 contracts; this task adds only its named model layer. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py` (CREATE)

```python
"""Behavioral acceptance tests for the declared FEAT-938 slice."""
from __future__ import annotations
import pytest
from parrot.knowledge.wiki.schema import graph_models as models
def test_identity_roundtrip() -> None:
    """Quoted dots/case and BigQuery project survive exact canonical round-trip."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
def test_connections_do_not_collide() -> None:
    """Same table/schema on two connections never shares identity."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
def test_configuration_denies_unbounded_limits() -> None:
    """Missing/zero/negative limits and invalid engine config fail before I/O."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
```

**Why this shape**: Behavioral tests for this model layer; preserve previous tests. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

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

1. Work in the feature worktree provisioned by `$sdd-start TASK-5881`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note

- Implementation commit: 76c5a99b84 (merged by eeccafb4a2); files are exactly the two declared.
- Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 292.062s · Tokens: n/a
- Review: zero fixes (coder-review:141251c6d907b59a981d9a7b). Merge-tier validation completed green.
- Closed with `scripts/sdd/close_task.sh`, NOT `parrot sdd task finalize`: the worker recorded this
  review after committing the TASK-5886 fix (0cd0b301ce), so the review head was not an ancestor of
  this task's own implementation commit and finalize rejected it (orchestrator ordering mistake).
