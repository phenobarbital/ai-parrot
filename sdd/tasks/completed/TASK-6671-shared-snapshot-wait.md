# TASK-6671: Measure actual shared owner waits

**Feature**: FEAT-1057 — Dataset refresh isolation and turn measurements
**Spec**: `sdd/specs/bots-data-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6669
**Assigned-to**: unassigned
**Discovered-from**: `issue:70cc7a962340`

## Context

- TurnPerformanceEvent.performance typed as dict; snapshot_wait_ms and AgentTalk first_chunk_ms gaps

## Scope

Measure actual shared owner waits. TASK-6669 changes _publish_catalog_snapshots, tool.py and test_dataset_refresh_sessions.py. Measure the resulting shared load. Restrict the work to the acceptance cases here. Keep catalog authorization, lazy fallback,
provider APIs and existing event keys unchanged. No external data or live clients.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | PandasAgent._publish_catalog_snapshots |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | DatasetManager._record_catalog_adoption, DatasetManager.seed_public_snapshot |
| `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` | MODIFY | TestTurnDataPhases.test_two_sessions_cold_then_warm |

## Codebase Contract

### Verified Imports

Use current_turn_recorder from parrot.observability.turn and time.perf_counter_ns. Add milliseconds through TurnPerformanceRecorder.add. No new dependencies.

### Existing Signatures to Use

The blocks below quote verified definition lines. Keep their parameter lists unless a change is specified.
Line numbers refer to the planning checkout. Locate repeated anchors within the named class.

### Does NOT Exist

A catalog-row lookup does not measure waiting for another load.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/data.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._publish_catalog_snapshots",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._record_catalog_adoption",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.seed_public_snapshot",
    "sym:packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py#TestTurnDataPhases.test_two_sessions_cold_then_warm"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extend the indicated offline test fixtures to expose the regression.
2. Apply the source changes in the listed order and update all listed callers so the contract stays consistent.
3. Run focused tests and check the diff for changes outside this task.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)

```python
# PandasAgent._publish_catalog_snapshots L955, 1 occurrence(s)
async def _publish_catalog_snapshots(self) -> None:
```

Measure snapshot_wait_ms only around joining an existing live owner task with the active recorder and monotonic elapsed milliseconds. Preserve timeout and cancellation behavior.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

```python
# DatasetManager._record_catalog_adoption L3102, 1 occurrence(s)
def _record_catalog_adoption(self, *, hits: int, misses: int, wait_ms: float) -> None:
# DatasetManager.seed_public_snapshot L3113, 1 occurrence(s)
async def seed_public_snapshot(self, cache: CatalogSnapshotCache) -> Tuple[str, ...]:
```

Remove catalog-row read duration from snapshot_wait_ms and retire the obsolete wait_ms argument. Keep hit and miss counts.

### `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` (MODIFY)

```python
# TestTurnDataPhases.test_two_sessions_cold_then_warm L565, 1 occurrence(s)
async def test_two_sessions_cold_then_warm(self, monkeypatch: pytest.MonkeyPatch) -> None:
```

Drive two sessions against one blocked load. Only the joiner records wait time. A warm row read contributes no shared wait.

### FILL IN checklist

- [ ] Complete each behavior above with typed signatures and documented helpers.
- [ ] Check error, cleanup and disabled paths alongside success.

## Acceptance Criteria

- [ ] Only a real shared-load join contributes snapshot wait time.
- [ ] Hit and miss accounting survives removal of the row read timer.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py -q`

## Test Specification

Use existing fixtures in the declared tests for each acceptance criterion. Control concurrency with events and
clock doubles. Preserve cleanup on failure and cancellation and avoid wall-clock sleeps.

## Completion Note

- Task: TASK-6671
- Feature: bots-data-tech-debt
- Implementation SHA: 0e0ccbae25c5dcf02cee7effd348880964b786f3
- Closed at (UTC): 2026-12-19T23:20:55+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo (after 2 kimi-k3 attempts) · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 3 · Duration: 534s · Tokens: 5000596 in / 35700 out |
