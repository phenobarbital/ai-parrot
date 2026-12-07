# TASK-5886: Lineage físico compartido y compatibilidad semántica

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5885
**Assigned-to**: unassigned

## Context

Implement the approved spec revision 0.2, module(s) M6. This task is a bounded implementation deliverable, not permission to redesign the spec.
Baseline verified: `77c3b1cfe5fb1a699d6c40bdde2b7ebebe1c1306`. No live Navigator connection or real LLM request was made while authoring.

## Scope

**Ladder**: R7 · reuses lineage `packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py:130`, masking `packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py:30`; gap N6 · est. 250 LOC (M6 total; shared module estimate, not repeated scope).
Original module row: | M6 SQL primitives | R7 | lineage `packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py:130`, masking `packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py:30`; gap N6 | G3, AC13–AC15 | Extracción mínima + salida física y adaptadores | 250 |

- Extract existing scoped resolution; keep core independent of semantic policy/error/model imports.
- Treat output dependencies separately from clause uses: CAST/CASE/windows/CTEs/scalar subqueries exposing a use-only identifier require projection rights at runtime.
- Deny multiple statements and unresolved lineage; preserve literal identifiers with dots and duplicate-output-name ambiguity instead of dictionary overwrite.
- Keep semantic wrapper signatures, masking mutation/node identities and access errors unchanged; qualify once, never rewrite a trusted AST in the wrapper.

**NOT in scope**: any file/public API/dependency outside the table and spec; production migration/live exploration; unrelated refactoring. Earlier model declarations and legacy non-graph consumers remain intact.

**Parallelism**: `true`. TASK-5885: consume packages/ai-parrot/pyproject.toml, uv.lock

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/security/sql_analysis.py` | CREATE | Shared qualified usage and root-output lineage. |
| `packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py` | MODIFY | Delegate physical resolution; preserve ColumnUse and errors. |
| `packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py` | MODIFY | Delegate output dependency analysis; preserve masks and node identity. |
| `packages/ai-parrot/tests/security/test_sql_analysis.py` | CREATE | Adversarial lineage tests; no weakening existing semantic tests. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
from __future__ import annotations
from typing import Any
from pydantic import BaseModel, ConfigDict
from sqlglot import exp, parse
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope
from parrot.security.sql_analysis import SqlAnalysisError, resolve_qualified_uses
from parrot.security.sql_analysis import SqlAnalysisError, resolve_output_dependencies
import pytest
from parrot.security.sql_analysis import analyze_sql, SqlAnalysisError
from parrot.semantic.loader import PhysicalSchema
from parrot.semantic.governance.lineage import ColumnUse
from parrot.semantic.errors import SemanticAccessError
```

Import evidence: core Pydantic `packages/ai-parrot/pyproject.toml:54`, RapidFuzz `:70`, SQLGlot `:192`, asyncdb `:137`, graph/SQLite `:206–209`; semantic SQLGlot range `packages/ai-parrot-semantic/pyproject.toml:12`. Pytest is the existing repository test runner. Standard-library imports require no package addition. Imports of files created by this feature are planned outputs: use only this task or its dependency providers, and reverify after they land.

### Existing Signatures to Use

`packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py:130` — `sym:packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py#resolve_column_uses`
```python
def resolve_column_uses(tree: exp.Expression, schema: PhysicalSchema) -> list[ColumnUse]:
```
`packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py:16` — `sym:packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py#ColumnUse`
```python
class ColumnUse(BaseModel):
```
`packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py:85` — `sym:packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py#apply_masks`
```python
def apply_masks(
    tree: exp.Expression,
    uses: list[ColumnUse],
    policy: ModelPolicy,
    roles: frozenset[str],
    dialect: str,
) -> tuple[exp.Expression, tuple[str, ...], set[int]]:
```
`packages/ai-parrot-semantic/src/parrot/semantic/loader.py:28` — `sym:packages/ai-parrot-semantic/src/parrot/semantic/loader.py#PhysicalSchema`
```python
class PhysicalSchema(BaseModel):
```
`packages/ai-parrot-semantic/src/parrot/semantic/errors.py:31` — `sym:packages/ai-parrot-semantic/src/parrot/semantic/errors.py#SemanticAccessError`
```python
class SemanticAccessError(SemanticError):
```

### Does NOT Exist

- **N6 (M6)**: `rg -n '(resolve_output_dependencies|resolve_qualified_uses|class SqlAnalysis)' packages/ai-parrot/src/parrot/security` → sin coincidencias (exit 1). SQLGlot y semantic resuelven piezas; falta contrato físico compartido core sin dependencia circular ni split ambiguo. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.

New graph APIs are absent at the baseline. Imports supplied by preceding tasks must be reverified after those tasks land; never substitute a similarly named historical toolkit or assume graph support already exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/security/sql_analysis.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/security/test_sql_analysis.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py#resolve_column_uses",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py#ColumnUse",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py#apply_masks",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/loader.py#PhysicalSchema",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/errors.py#SemanticAccessError"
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

1. Extract existing scoped resolution; keep core independent of semantic policy/error/model imports. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
2. Treat output dependencies separately from clause uses: CAST/CASE/windows/CTEs/scalar subqueries exposing a use-only identifier require projection rights at runtime. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
3. Deny multiple statements and unresolved lineage; preserve literal identifiers with dots and duplicate-output-name ambiguity instead of dictionary overwrite. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
4. Keep semantic wrapper signatures, masking mutation/node identities and access errors unchanged; qualify once, never rewrite a trusted AST in the wrapper. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.

### `packages/ai-parrot/src/parrot/security/sql_analysis.py` (CREATE)

```python
"""AC13–AC15 implementation boundary."""
from __future__ import annotations
from typing import Any
from pydantic import BaseModel, ConfigDict
from sqlglot import exp, parse
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope
class SqlAnalysisError(ValueError):
    """Código estable de análisis; adaptadores traducen a errores de su dominio."""
    def __init__(self, code: str, message: str) -> None:
        """Sin SQL/valores sensibles en el mensaje."""
        # FILL IN: implement this contract and failure paths — AC13–AC15.
        raise NotImplementedError
class PhysicalColumnUse(BaseModel):
    """Referencia física por componentes, nunca nombres concatenados ambiguos."""
    table_parts: tuple[str, ...]
    column_path: tuple[str, ...]
    context: str
class SqlAnalysis(BaseModel):
    """AST calificado y lineage físico; AST interno no serializable para el LLM."""
    tree: Any
    uses: tuple[PhysicalColumnUse, ...]
    outputs: dict[str, tuple[PhysicalColumnUse, ...]]
def analyze_sql(sql: str, *, dialect: str, schema: dict[str, Any]) -> SqlAnalysis:
    """Una sentencia, schema explícito, aliases/CTEs/subqueries; unresolved_lineage deniega."""
    # FILL IN: implement this contract and failure paths — AC13–AC15.
    raise NotImplementedError
def resolve_qualified_uses(tree: exp.Expression, *, schema: dict[str, Any]) -> tuple[PhysicalColumnUse, ...]:
    """Resolver un AST ya calificado sin reescribir nodos de masking/RLS."""
    # FILL IN: implement this contract and failure paths — AC13–AC15.
    raise NotImplementedError
def resolve_output_dependencies(tree: exp.Expression, *, schema: dict[str, Any]) -> dict[str, tuple[PhysicalColumnUse, ...]]:
    """Columnas que alimentan cada salida final, incluidas expresiones/ventanas/subqueries."""
    # FILL IN: implement this contract and failure paths — AC13–AC15.
    raise NotImplementedError
```

**Why this shape**: Shared qualified usage and root-output lineage. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### `packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py` (MODIFY)

```python
# occurrences: 1 (grep -F -x -c verified at 77c3b1cfe5fb)
# MODIFY at `def resolve_column_uses(tree: exp.Expression, schema: PhysicalSchema) -> list[ColumnUse]:` (verified: packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py:130)
from parrot.security.sql_analysis import SqlAnalysisError, resolve_qualified_uses
# Existing PhysicalSchema, ColumnUse and SemanticAccessError imports remain.
def resolve_column_uses(tree: exp.Expression, schema: PhysicalSchema) -> list[ColumnUse]:
    """Delegate physical uses and translate errors without changing the semantic API."""
    # FILL IN: convert schema using its verified sqlglot_schema(), map structured references
    # into historical ColumnUse, and translate SqlAnalysisError to SemanticAccessError.
    raise NotImplementedError
# Keep private resolvers needed by callers until both wrappers are adapted in this task.
```

**Why this shape**: Delegate physical resolution; preserve ColumnUse and errors. Merge at the verified/planned attachment points; never replace unrelated contents.

### `packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py` (MODIFY)

```python
# occurrences: 1 (grep -F -x -c verified at 77c3b1cfe5fb)
# MODIFY at `def _projection_lineage(` (verified: packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py:30)
from parrot.security.sql_analysis import SqlAnalysisError, resolve_output_dependencies
# MODIFY _projection_lineage / its caller using root-output dependencies.
# FILL IN: preserve apply_masks(tree, uses, policy, roles, dialect) return type,
# mask strictness, in-place AST identity and SemanticAccessError translation.
# Do not leave an import of a removed _resolve_column implementation.
```

**Why this shape**: Delegate output dependency analysis; preserve masks and node identity. Merge at the verified/planned attachment points; never replace unrelated contents.

### `packages/ai-parrot/tests/security/test_sql_analysis.py` (CREATE)

```python
"""Behavioral acceptance tests for the declared FEAT-938 slice."""
from __future__ import annotations
import pytest
from parrot.security.sql_analysis import analyze_sql, SqlAnalysisError
def test_output_dependency_through_nested_scopes() -> None:
    """CAST/CASE/window/CTE/subquery lineage reaches physical columns."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
def test_internal_use_is_not_output() -> None:
    """An internal CTE join ID is not a final projected dependency."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
def test_unresolved_and_ambiguous_lineage_denies() -> None:
    """Unknown identifiers, duplicate output labels, and unsupported scopes fail closed."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
def test_quoted_identifier_components() -> None:
    """Quoted dots/case remain structured physical components."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
```

**Why this shape**: Adversarial lineage tests; no weakening existing semantic tests. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/security/sql_analysis.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot/tests/security/test_sql_analysis.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.

## Acceptance Criteria

- [ ] Extract existing scoped resolution; keep core independent of semantic policy/error/model imports.
- [ ] Treat output dependencies separately from clause uses: CAST/CASE/windows/CTEs/scalar subqueries exposing a use-only identifier require projection rights at runtime.
- [ ] Deny multiple statements and unresolved lineage; preserve literal identifiers with dots and duplicate-output-name ambiguity instead of dictionary overwrite.
- [ ] Keep semantic wrapper signatures, masking mutation/node identities and access errors unchanged; qualify once, never rewrite a trusted AST in the wrapper.
- [ ] Every listed validation command passes; private helpers and error paths have meaningful behavioral coverage.
- [ ] No unfinished placeholders; black/ruff checks for touched Python files pass; no new undeclared public symbol/path/dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/security/test_sql_analysis.py packages/ai-parrot-semantic/tests/test_lineage.py packages/ai-parrot-semantic/tests/test_masking.py packages/ai-parrot-semantic/tests/test_positive_guard.py -q`

## Test Specification

The test file blueprints above identify behavioral cases, not implementation-mirroring assertions. Use isolated temporary state and deterministic transport/client doubles. Do not weaken existing regression expectations to make the new implementation pass. Production-path connector cases must exercise the actual adapters.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-5886`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note


- Task: TASK-5886
- Feature: graph-databasetoolkit
- Implementation SHA: 0cd0b301ce0e4f30f7a7bc6b0ec2ed498bbf9504
- Closed at (UTC): 2026-12-03T15:14:12+00:00
- Fix commits: 0cd0b301ce0e4f30f7a7bc6b0ec2ed498bbf9504

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 479.504s · Tokens: n/a |
