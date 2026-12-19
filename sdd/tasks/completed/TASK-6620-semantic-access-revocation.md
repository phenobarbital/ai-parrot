# TASK-6620: Exercise declared access and revocation end to end

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6611, TASK-6615, TASK-6616, TASK-6617, TASK-6618
**Assigned-to**: unassigned

## Context

Separate unit suites cannot demonstrate end-to-end authorization or invalidate worker copies. Extend existing tests and both wiki pages. Keep the public test nodes below stable for the required E2E plan.

## Scope

**Ladder**: M6 Verification and docs | R7 | DuckDB fixture test, verified: `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:83`. Gap N6, search `test_semantic_catalog_access` | Goal 5, AC6–7 | Integrated regressions and two page updates | 0

Keep both node names stable and collect them with pytest.mark.asyncio. Use a controlled barrier, never wall-clock sleeps. Include a successful isolated aggregate and a denied shared-table aggregate. Verify audit identity and forced predicates against captured driver calls.

**NOT in scope**: Production changes or documentation edits. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py` | MODIFY | Exercise declared access and revocation end to end |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from pathlib import Path
import pytest
from parrot.semantic.toolkit import SemanticLayerToolkit
from parrot.tools.dataset_manager.tool import DatasetManager
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:83` — test_e2e_semantic_dataset_fetch — `async def test_e2e_semantic_dataset_fetch(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:`
- `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:52` — _prepare — `def _prepare(models_dir: Path, warehouse: Path, monkeypatch: pytest.MonkeyPatch) -> None:`
- `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:63` — _toolkit — `def _toolkit( models_dir: Path, warehouse: Path, monkeypatch: pytest.MonkeyPatch, *, guard: _EvaluatorGuard | None = None, ) -> SemanticLayerToolkit:`
- `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:40` — _context — `def _context(user_id: str, program: str, roles: frozenset[str] = frozenset({"analyst"})) -> PermissionContext:`
- `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:75` — _manager — `def _manager(toolkit: SemanticLayerToolkit, **kwargs) -> DatasetManager:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4646` — DatasetManager.fetch_dataset — `async def fetch_dataset( self, name: str, sql: Optional[str] = None, conditions: Optional[Dict[str, Any]] = None, force_refresh: bool = False, ) -> Dict[str, Any]:`
- `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:210` — SemanticLayerToolkit.reload — `def reload(self) -> None:`
- `packages/ai-parrot/src/parrot/tools/pythonpandas.py:990` — PythonPandasTool._execute — `async def _execute(self, code: str, debug: bool = False, **kwargs) -> Any:`

### Does NOT Exist

N6 | `rg -n 'test_semantic_catalog_access' packages -g '*.py'` and `rg -n 'test_semantic_catalog_revocation' packages -g '*.py'` | Combined deterministic scenarios (baseline before dependency changes). Verify prerequisite outputs before using new names.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py#test_e2e_semantic_dataset_fetch",
    "sym:packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py#_prepare",
    "sym:packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py#_toolkit",
    "sym:packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py#_context",
    "sym:packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py#_manager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.fetch_dataset",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py#SemanticLayerToolkit.reload",
    "sym:packages/ai-parrot/src/parrot/tools/pythonpandas.py#PythonPandasTool._execute"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes bound _run_governed from TASK-6611 (toolkit.py). Consumes guarded fetch_dataset from TASK-6615 (tool.py). Consumes server session reconciliation from TASK-6616 (user_objects.py). Consumes direct mirror scope from TASK-6617 (data.py). Consumes worker reset behavior from TASK-6618 (pythonpandas.py).

### Key Constraints

Follow §3 M6 and AC7. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. Use temporary DuckDB databases, an in-memory catalog, a deterministic evaluator and two subjects. Exercise the exact access node through file and inline declarations in direct and server modes with snapshot policy on and off.
2. Use an async barrier for the revocation node. Copy a worker variable, revoke while a result is pending, then verify both aliases and delayed results are unavailable. Exercise reset failure with a double and isolation with a real private worker.
3. Assert exact regional rows, audit SQL equality, masks, truncation, no retained handle, no hidden names, zero calls for denied joins and unsafe shared aggregates, and no effect on the second user.

### `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc 'async def test_e2e_semantic_dataset_fetch(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:' packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py)
# Attachment context: `async def test_e2e_semantic_dataset_fetch(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:` (verified: packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:83)
# test_e2e_semantic_dataset_fetch _prepare _toolkit _context _manager — preserve unrelated members. Use the exact method sites in the contract.
# Proposed pytest nodes, verified fixture site: packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:83
@pytest.mark.asyncio
async def test_semantic_catalog_access(models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise declaration through materialization, including a denied dependency and slug isolation."""

@pytest.mark.asyncio
async def test_semantic_catalog_revocation(models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Race revocation against fetch and worker reads. Assert no stale output or cross-subject eviction."""
# FILL IN: Use an async barrier for the revocation node. Copy a worker variable, revoke while a result is pending, then verify both aliases and delayed results are unavailable. Exercise reset failure with a double and isolation with a real private worker. [AC7]
```

**Why**: The release gate consumes these exact nodes for semantic-catalog-access and semantic-catalog-revocation.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] The release gate consumes these exact nodes for semantic-catalog-access and semantic-catalog-revocation.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC7. Both deterministic scenarios pass, the validation contract is green and both wiki pages document publication, denial and rollback.

- [ ] The release gate consumes these exact nodes for semantic-catalog-access and semantic-catalog-revocation.
- [ ] Assert exact regional rows, audit SQL equality, masks, truncation, no retained handle, no hidden names, zero calls for denied joins and unsafe shared aggregates, and no effect on the second user.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py -q`

## Test Specification

Separate unit suites cannot demonstrate end-to-end authorization or invalidate worker copies. Run deterministic fixtures locally. Verify denial and success paths without external services.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6620
- Feature: semantic-data-access-integration
- Implementation SHA: 6bca02c90a1c25deae130a9b90ee19129067ee60
- Closed at (UTC): 2026-12-19T09:27:23+00:00
- Fix commits: 6bca02c90a1c25deae130a9b90ee19129067ee60

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:bba535ef4d86785a0d34fe76 |
| review | Both nodes rewritten around catalog declarations; 11 tests in the file pass. Note: a subject with several programs has several tenants and needs a grant that pins one; a tenant_key table is always denied to a semantic binding. Ledger issue:d1cfabe8459b. |
| seat_summary | Seat: minimax · Backend: nova · Model: minimax.minimax-m2.5 · Attempts: 1 (plus one rejected at admission) · Duration: 141.334s · Tokens: 807389 in / 11040 out · written by sdd-worker with owner approval |
## Blocked (worker note, execution 90488c88-fa53-4c04-9bf8-2ed817b3ebd3)

Attempt 563c558a45894ab3926caf03321c2d23 (minimax) is reviewed with decision `redispatch`; its
candidate is transferred and verified but cannot be dispatched: the engine routes it to a strong seat
and then rejects that seat with `standard_seat_unavailable`. The candidate tests the programmatic
`add_semantic` path instead of a catalog declaration, so it needs a rewrite. Candidate:
`artifacts/logs/sdd-coder-usage/recovery/563c558a45894ab3926caf03321c2d23/candidate-dfadfcefa9472cd8`
(in the main checkout). Waiting for an owner decision.

Resolved: the owner approved sdd-worker finishing the task from this candidate (see the Completion Note).
