# TASK-7020: Keep an assigned missing-owner obligation open in `converge`

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:9b4ba35bfcb8`

## Context

`check_convergence` replays the `acceptance_rounds` history of a per-spec index. An event stays in
`open_failures` only when its outcome is `failed` or when it names an `original_task_id`. An `assigned`
event of a **missing-owner** obligation (`original_task_id` null: the criterion had no owner and a task
was assigned to it) is therefore dropped at once: as soon as some task covers the criterion the row
closes on the ordinary rules, possibly as `unevidenced`, which is only a warning. The FEAT-1093 spec says
an obligation stays open until its latest event is a passed recheck. Spec Module 11.

The consumer of `open_failures` already knows how to close such an event: it is recovered when every task
in `event.task_ids` is evidenced and has no failure (`converge.py`, loop `for event in open_failures.values()`).

## Scope

**Ladder**: R6 · reuses `open_failures` (`converge.py:653`) · est. 2 LOC

- Every history event whose outcome is not `passed` stays in `open_failures`.

**NOT in scope**: the recovery rule, `_HistoryEvent`, `acceptance_actions.py`, the FEAT-1093 spec text.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/converge.py` | MODIFY | one condition in the history replay |
| `packages/ai-parrot/tests/sdd/test_converge.py` | MODIFY | regression test |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new import.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/converge.py:585` — `def check_convergence(feature: str, worktree: Path, verification: HostVerification) -> ConvergenceReport:`; the replay (lines 650-670):
  ```python
  open_failures: dict[str, _HistoryEvent] = {}
  for raw in history:
      event = _HistoryEvent.model_validate(raw)
      action = _action(feature, event.criterion, event.original_task_id, event.check_id)
      ...
      if event.outcome == "passed":
          open_failures.pop(action.obligation_key, None)
      elif event.outcome == "failed" or event.original_task_id is not None:
          open_failures[action.obligation_key] = event
  ```
- `converge.py:152` — `class _HistoryEvent(_Input)`: `event: str`, `round: int`, `report_id: str`, `index_sha: str`, `evidence_sha: str`, `obligation_key: str`, `criterion: str`, `original_task_id: str | None`, `check_id: str | None`, `task_ids: list[str]`, `attempt_fingerprint: str | None`, `outcome: str | None`, `followup_report_id: str | None` (strict: unknown keys are rejected).
- Recovery of an open event with `original_task_id is None` (already implemented): `recovered = bool(event.task_ids) and all(evaluated[t].evidenced and not evaluated[t].failures for t in event.task_ids)`; when not recovered the obligation is proposed again and the row state becomes `failed`.
- Tests (`packages/ai-parrot/tests/sdd/test_converge.py`): `_setup(root, *, uncovered=False) -> (index, payload)` (line 46; criteria AC1 owned by both `TASKS`, AC2 by `TASKS[0]`), `_run(task, head, **facts)` (line 104), `_write`, `_commit`, `_digest`, constants `FEATURE`, `INDEX`, `TASKS`; model test `test_fresh_recovery` (line 241) shows the shape of a history event and how the index is re-committed and `payload` updated.

### Does NOT Exist

- `_HistoryEvent.is_open()` / `_HistoryEvent.closed` — there is no helper; the replay decides.
- An event outcome `assigned` — `assigned` is the value of `event.event`; its `outcome` is `None`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/converge.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_converge.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/converge.py#check_convergence",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/converge.py#_HistoryEvent"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/sdd/scripts/converge.py`

```python
# anchor: `            elif event.outcome == "failed" or event.original_task_id is not None:`
# (verified: converge.py:669, occurrences: 1). Replace that line with:
            else:
                # Every event that is not a passed recheck keeps its obligation open, an assigned
                # missing-owner obligation included: it closes when its tasks are evidenced or rechecked.
```

(The next line, `open_failures[action.obligation_key] = event`, stays.)

**Why**: the later loop already closes an open missing-owner event when all of its `task_ids` are evidenced
without failures, so no second rule is needed.

### MODIFY `packages/ai-parrot/tests/sdd/test_converge.py`

Add after `test_fresh_recovery`:

```python
def test_assigned_missing_owner_stays_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FEAT-1107 AC15: an assigned missing-owner obligation closes on evidence, not on mere coverage."""
    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(tmp_path / "reports"))
    index, payload = _setup(tmp_path)
    obligation = _digest([FEATURE, "AC1", None, None])
    event = {
        "event": "assigned",
        "round": 1,
        "report_id": "1" * 64,
        "index_sha": payload["index_sha"],
        "evidence_sha": "2" * 64,
        "obligation_key": obligation,
        "criterion": "AC1",
        "original_task_id": None,
        "check_id": None,
        "task_ids": [TASKS[1]],
        "attempt_fingerprint": None,
        "outcome": None,
        "followup_report_id": None,
    }
    index["acceptance_rounds"] = [event]
    _write(tmp_path, INDEX, json.dumps(index))
    head = _commit(tmp_path, "Record assigned missing-owner obligation")
    payload.update(head_sha=head, index_sha=_digest(index))
    for verdict in payload["tasks"]:
        verdict["commits"] = [head]  # FILL IN: keep whatever `_setup` requires; see the checklist

    open_report = check_convergence(FEATURE, tmp_path, HostVerification.model_validate(payload))
    assert obligation in {action.obligation_key for action in open_report.actions}
    assert open_report.exit_code == 1

    payload["tasks"][1]["runs"] = [_run(TASKS[1], head)]
    closed = check_convergence(FEATURE, tmp_path, HostVerification.model_validate(payload))
    assert obligation not in {action.obligation_key for action in closed.actions}
```

### Steps (in order)

1. Add the test; run it — the first assertion must fail before the fix (that is the defect).
2. Apply the one-line change; run the Validation Commands.

### FILL IN checklist

- [ ] Whether `payload["tasks"][*]["commits"]` must be changed after the second commit: follow
  `test_fresh_recovery`, which does **not** touch `commits`; delete the loop if the report then answers
  exit code 2 — bounded by AC15.
- [ ] If `_HistoryEvent` rejects the event (exit code 2) because an `assigned` event requires other values
  (for example a non-null `attempt_fingerprint`), read the validators of `_HistoryEvent` and of
  `acceptance_actions.py` and use the values a real `assigned` event carries — bounded by AC15: the event
  must be `assigned`, with `original_task_id` null.

## Acceptance Criteria

Covers: AC15

- [ ] An `assigned` event with `original_task_id` null keeps its obligation among the proposed actions while a task it names is not evidenced.
- [ ] The obligation is no longer proposed once every named task is evidenced without failures.
- [ ] Existing `test_converge.py` tests pass unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_converge.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_assigned_missing_owner_stays_open` | `test_converge.py` | open before evidence, closed after |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the two listed files.

## Completion Note

*(filled at close)*
