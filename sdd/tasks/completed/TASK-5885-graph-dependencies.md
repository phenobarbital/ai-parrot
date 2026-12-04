# TASK-5885: Dependencias SQLGlot y transporte BigQuery

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement the approved spec revision 0.2, module(s) M3, M6. This task is a bounded implementation deliverable, not permission to redesign the spec.
Baseline verified: `77c3b1cfe5fb1a699d6c40bdde2b7ebebe1c1306`. No live Navigator connection or real LLM request was made while authoring.

## Scope

**Ladder**: R7 · reuses pg boundary `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py:356`, GoogleClient `packages/ai-parrot/src/parrot/interfaces/google.py:898`; gap N3 · est. 650 LOC (M3 total; shared module estimate, not repeated scope).
Original module row: | M3 Engine adapters | R7 | pg boundary `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py:356`, GoogleClient `packages/ai-parrot/src/parrot/interfaces/google.py:898`; gap N3 | G1/G3, AC6/AC11/AC12 | Enumeración completa y ejecución acotada | 650 |
**Ladder**: R7 · reuses lineage `packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py:130`, masking `packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py:30`; gap N6 · est. 250 LOC (M6 total; shared module estimate, not repeated scope).
Original module row: | M6 SQL primitives | R7 | lineage `packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py:130`, masking `packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py:30`; gap N6 | G3, AC13–AC15 | Extracción mínima + salida física y adaptadores | 250 |

- Change core sqlglot to >=30.1,<31, matching semantic, and add aiogoogle>=5.17,<6 to the existing bigquery extra.
- Regenerate lock with uv lock only when resolution changes; preserve unrelated resolutions and never uv sync the shared worktree environment.
- Keep the change manifest-only; inspect dependency metadata and run existing SQLGlot guard regression without changing tests.

**NOT in scope**: any file/public API/dependency outside the table and spec; production migration/live exploration; unrelated refactoring. Earlier model declarations and legacy non-graph consumers remain intact.

**Parallelism**: `false`. Exclusive: dependency resolution/lockfile mutation affects the shared environment; only this task owns both manifests for M3/M6.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/pyproject.toml` | MODIFY | Align existing SQLGlot range and expose already-declared aiogoogle in bigquery extra. |
| `uv.lock` | MODIFY | Resolver-owned change only if necessary; never hand edit. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
```

Import evidence: core Pydantic `packages/ai-parrot/pyproject.toml:54`, RapidFuzz `:70`, SQLGlot `:192`, asyncdb `:137`, graph/SQLite `:206–209`; semantic SQLGlot range `packages/ai-parrot-semantic/pyproject.toml:12`. Pytest is the existing repository test runner. Standard-library imports require no package addition. Imports of files created by this feature are planned outputs: use only this task or its dependency providers, and reverify after they land.

### Existing Signatures to Use

No existing Python callable is modified by this task; the file anchors/templates/manifests in the blueprint are its verified contract.

### Does NOT Exist

- **N3 (M3)**: `rg -n 'class (PgGraphAdapter|BigQueryGraphAdapter)' packages/ai-parrot/src/parrot` → sin coincidencias (exit 1). Transportes pg/GoogleClient existen; no cubren conjuntamente completitud, facetas, huellas y budgets. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.
- **N6 (M6)**: `rg -n '(resolve_output_dependencies|resolve_qualified_uses|class SqlAnalysis)' packages/ai-parrot/src/parrot/security` → sin coincidencias (exit 1). SQLGlot y semantic resuelven piezas; falta contrato físico compartido core sin dependencia circular ni split ambiguo. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.

New graph APIs are absent at the baseline. Imports supplied by preceding tasks must be reverified after those tasks land; never substitute a similarly named historical toolkit or assume graph support already exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "uv.lock",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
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

1. Change core sqlglot to >=30.1,<31, matching semantic, and add aiogoogle>=5.17,<6 to the existing bigquery extra. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
2. Regenerate lock with uv lock only when resolution changes; preserve unrelated resolutions and never uv sync the shared worktree environment. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
3. Keep the change manifest-only; inspect dependency metadata and run existing SQLGlot guard regression without changing tests. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.

### `packages/ai-parrot/pyproject.toml` (MODIFY)

```text
# occurrences: 1 (grep -F -x -c verified at 77c3b1cfe5fb)
# MODIFY at `bigquery = [` (verified: packages/ai-parrot/pyproject.toml:246)
# occurrences: 1 (grep -F -x -c verified at 77c3b1cfe5fb)
# MODIFY at `    "sqlglot>=20.0",` (verified: packages/ai-parrot/pyproject.toml:192)
# REPLACE the existing sqlglot entry; preserve neighboring dependencies.
"sqlglot>=30.1,<31",
# ADD inside the existing bigquery array, retaining google-cloud-bigquery.
"aiogoogle>=5.17,<6",
```

**Why this shape**: Align existing SQLGlot range and expose already-declared aiogoogle in bigquery extra. Merge at the verified/planned attachment points; never replace unrelated contents.

### `uv.lock` (MODIFY)

```text
# occurrences: 1 (grep -F -x -c verified at 77c3b1cfe5fb)
# MODIFY at `version = 1` (verified: uv.lock:1)
# Resolver-owned artifact anchored at version = 1.
# FILL IN: run uv lock in the task environment only if the manifest change requires it.
# Verify the diff is limited to the declared SQLGlot/aiogoogle dependency closure.
```

**Why this shape**: Resolver-owned change only if necessary; never hand edit. Merge at the verified/planned attachment points; never replace unrelated contents.

### FILL IN checklist

- [ ] `packages/ai-parrot/pyproject.toml` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `uv.lock` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.

## Acceptance Criteria

- [ ] Change core sqlglot to >=30.1,<31, matching semantic, and add aiogoogle>=5.17,<6 to the existing bigquery extra.
- [ ] Regenerate lock with uv lock only when resolution changes; preserve unrelated resolutions and never uv sync the shared worktree environment.
- [ ] Keep the change manifest-only; inspect dependency metadata and run existing SQLGlot guard regression without changing tests.
- [ ] Every listed validation command passes; private helpers and error paths have meaningful behavioral coverage.
- [ ] No unfinished placeholders; black/ruff checks for touched Python files pass; no new undeclared public symbol/path/dependency.

## Validation Commands

- `pytest packages/ai-parrot-semantic/tests/test_positive_guard.py -q`

## Test Specification

The test file blueprints above identify behavioral cases, not implementation-mirroring assertions. Use isolated temporary state and deterministic transport/client doubles. Do not weaken existing regression expectations to make the new implementation pass. Production-path connector cases must exercise the actual adapters.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-5885`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note


- Task: TASK-5885
- Feature: graph-databasetoolkit
- Implementation SHA: f39fd9c8eb1646a3d228efd2bc9e6c5406ee8476
- Closed at (UTC): 2026-12-03T15:01:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| outstanding | uv.lock NOT regenerated: pypi.org is denied by the sandbox allowlist. Run `uv lock` on the host before /sdd-done. Tracked as issue:c6753acd2e91. |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 281.857s · Tokens: n/a |
