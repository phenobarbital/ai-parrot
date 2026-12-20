# TASK-6668: Expose refresh status and document adoption limits

**Feature**: FEAT-1057 — Dataset refresh isolation and turn measurements
**Spec**: `sdd/specs/bots-data-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:b1e8a602ca7b`
**Discovered-from**: `issue:8580a5b2654c`

## Context

- Dataset refresh: tool.py and data.py depend on private members of refresh service/tool
- Dataset refresh: spec Known Shortcuts for M4/M5 lack '# shortcut:' comments

## Scope

Expose refresh status and document adoption limits. Owns refresh service, initial tool.py and data.py edits and scheduler comments. Restrict the work to the acceptance cases here. Keep catalog authorization, lazy fallback,
provider APIs and existing event keys unchanged. No external data or live clients.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` | MODIFY | DatasetRefreshService._local_control, DatasetRefreshService._overlay, DatasetRefreshService._binding_status |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | DatasetEntry._refresh_local_status, DatasetManager._refresh_status, DatasetManager._bound_entries |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | PandasAgent._plan_refresh_frames, PandasAgent._start_refresh_operation |
| `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py` | MODIFY | DatasetRefreshScheduler.refresh_due |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py` | MODIFY | _Harness.__init__, TestRefreshSnapshotScopes.test_nested_scope_reuses_pin_and_unscoped_reads_adopt |

## Codebase Contract

### Verified Imports

Use DatasetRefreshStatus and DatasetRefreshService from parrot.tools.dataset_manager.refresh. Keep the existing binding ownership checks. No new dependencies.

### Existing Signatures to Use

The blocks below quote verified definition lines. Keep their parameter lists unless a change is specified.
Line numbers refer to the planning checkout. Locate repeated anchors within the named class.

### Does NOT Exist

No public equivalent of the local overlay operation exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/data.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py#DatasetRefreshService._local_control",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py#DatasetRefreshService._overlay",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py#DatasetRefreshService._binding_status",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._refresh_local_status",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._refresh_status",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._bound_entries",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._plan_refresh_frames",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._start_refresh_operation",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py#DatasetRefreshScheduler.refresh_due",
    "sym:packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py#_Harness.__init__",
    "sym:packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py#TestRefreshSnapshotScopes.test_nested_scope_reuses_pin_and_unscoped_reads_adopt"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extend the indicated offline test fixtures to expose the regression.
2. Apply the source changes in the listed order and update all listed callers so the contract stays consistent.
3. Run focused tests and check the diff for changes outside this task.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` (MODIFY)

```python
# DatasetRefreshService._local_control L1314, 1 occurrence(s)
def _local_control(self, binding: _RefreshBinding) -> dict[str, str]:
# DatasetRefreshService._overlay L1325, 1 occurrence(s)
def _overlay(self, identity: str, status: DatasetRefreshStatus) -> DatasetRefreshStatus:
# DatasetRefreshService._binding_status L1342, 1 occurrence(s)
async def _binding_status(self, binding: _RefreshBinding) -> DatasetRefreshStatus:
```

Add public local_snapshot_status(binding, snapshot) -> DatasetRefreshStatus and async binding_status(binding) -> DatasetRefreshStatus. Keep local age/version overlay in the service and delegate remote reads to _binding_status.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

```python
# DatasetEntry._refresh_local_status L377, 1 occurrence(s)
def _refresh_local_status(self) -> Optional[DatasetRefreshStatus]:
# DatasetManager._refresh_status L1042, 1 occurrence(s)
async def _refresh_status(self, entry: DatasetEntry) -> Optional[DatasetRefreshStatus]:
# DatasetManager._bound_entries L1106, 1 occurrence(s)
def _bound_entries(self) -> List[Tuple[str, DatasetEntry, Any]]:
```

Use service status methods with the existing error fallbacks. Expose a read-only bound-entry iterator for the agent, preserving internal callers and avoiding toolkit registration.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)

```python
# PandasAgent._plan_refresh_frames L1294, 1 occurrence(s)
def _plan_refresh_frames(
# PandasAgent._start_refresh_operation L1401, 1 occurrence(s)
def _start_refresh_operation(self) -> Optional[_AgentRefreshOperation]:
```

Use the public iterator in both sites. Add # shortcut: explaining that overlapping standalone operations retain active versions until idle.

### `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py` (MODIFY)

```python
# DatasetRefreshScheduler.refresh_due L102, 1 occurrence(s)
async def refresh_due(self) -> None:
```

Add # shortcut: beside the schedule explaining five-second process-local polling plus queue delay. Preserve cadence.

### `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py` (MODIFY)

```python
# _Harness.__init__ L68, 1 occurrence(s)
def __init__(self) -> None:
# TestRefreshSnapshotScopes.test_nested_scope_reuses_pin_and_unscoped_reads_adopt L173, 1 occurrence(s)
async def test_nested_scope_reuses_pin_and_unscoped_reads_adopt(self) -> None:
```

Extend the harness to assert public status access, pinned local versions, remote errors and overlap without exposing private state to callers.

### FILL IN checklist

- [ ] Complete each behavior above with typed signatures and documented helpers.
- [ ] Check error, cleanup and disabled paths alongside success.

## Acceptance Criteria

- [ ] Pinned status keeps local age and version while remote failures preserve the fallback.
- [ ] No cross-module private refresh calls remain in these sites. Both FEAT-1027 shortcuts are identified.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py -q`

## Test Specification

Use existing fixtures in the declared tests for each acceptance criterion. Control concurrency with events and
clock doubles. Preserve cleanup on failure and cancellation and avoid wall-clock sleeps.

## Completion Note

- Task: TASK-6668
- Feature: bots-data-tech-debt
- Implementation SHA: 897a7d232a6308a4c2b098726f05f3a27189335d
- Closed at (UTC): 2026-12-19T22:36:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 365s · Tokens: 3419431 in / 11122 out |
