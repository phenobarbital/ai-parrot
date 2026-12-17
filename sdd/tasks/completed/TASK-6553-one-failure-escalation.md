# TASK-6553: Escalate a standard task to a strong seat after one plain failure

**Feature**: FEAT-1040 — Complexity routing measures what a task edits
**Spec**: `sdd/specs/sdd-complexity-blast-scope.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L
**Depends-on**: TASK-6552
**Assigned-to**: unassigned

---

## Context

Spec §2 "Escalation (G5)" and §3 Module 6. User decision: after ONE plain seat fails, go to a strong seat; never try a second plain seat; warn clearly. Supersedes the FEAT-987 retry rule. Covers AC13–AC16.

---

## Scope

**Ladder**: R7 · reuses `_select_retry_seat` (`engine.py:4619`), `is_strong_seat` (`roster.py:257`) · est. 50 LOC

- Return strong labels from `_eligible_retry_labels` for every classification when `strong_models` is set.
- Add `escalated_from` to `_run_attempt`: it opens admission, stamps the record, and resolves effort as for a complex task.
- In `_run_task_attempts`, send a plain seat's `fidelity_violation` on a standard task to the ladder, and log one warning per escalation.
- Update the two FEAT-987 tests that fix the old rule and add the new tests.

**NOT in scope**: `eligible_seats`, `plan()`, `prepare_native`, native handoff for standard tasks, removing the same-seat repair, `merge_conflict` handling.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Retry labels, admission flag, ladder |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` | MODIFY | Escalation tests; two FEAT-987 tests updated |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` | MODIFY | Repair-then-escalate test |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `333bf9782a`. Use these names verbatim; verify anything else with grep before using it.

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.roster import is_strong_seat  # already imported: engine.py:140
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
async def _eligible_retry_labels(self, ctx, task, *, execution_id=None) -> Optional[Set[str]]  # line 2314
async def _run_attempt(self, ctx, task, seat, *, attempt, job_id, execution_id=None, pool=None, repair_from=None, verdict=None)  # line 3850; returns (record, output, error, manager, branch, path)
async def _select_retry_seat(self, pool, failed_label, tried_seats, *, eligible_labels=None) -> Optional[RosterSeat]  # line 4619
async def _run_task_attempts(self, ctx, task, seat, *, job_id, execution_id=None, pool=None) -> TaskResult  # line 4733
def resolve_seat_effort_with_source(seat, classification, strong_models)  # effort.py:28; uses the strong effort for "complex"/"unknown"
```

### Does NOT Exist
- ~~any standard → strong escalation~~ — created here.
- ~~a retry ladder for native attempts~~ — a native plain failure still goes to the orchestrator.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_task_attempts",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#is_strong_seat"
  ]
}
```

---

## Implementation Notes

- A fidelity violation is the code's failure: never suspend the model for it.
- With no strong MCP seat left, return the original fidelity `TaskResult` unchanged apart from `attempts` and `development_output`; other failures end as today, with code `standard_seat_unavailable`.
- With empty `strong_models`, behaviour is unchanged: unrestricted retries, and a fidelity violation is terminal.
- For `complex`/`unknown` tasks, all strong seats is the same set as before.
- Emit exactly one outcome row per attempt.

---

## Implementation Blueprint

### Steps (in order)
1. Change the retry labels.
2. Add the admission flag — *why*: planning must still be unable to put a standard task on a strong seat.
3. Change the ladder.
4. Update the old tests, then add the new ones.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
# _eligible_retry_labels — REPLACE its last statement `return {s.label for s in eligible_seats(assessment, seats, ...)}`
        # FEAT-1040: one plain failure sends a standard task to a strong seat; never to a second plain one.
        return {s.label for s in seats if is_strong_seat(s, self.roster.complexity)}
```
```python
# _run_attempt — occurrences: 1 — AFTER `        verdict: Optional[str] = None,` (engine.py:3861)
        escalated_from: str = "",
# admission — occurrences: 1 — AFTER `                and assessment.classification == "standard"` (engine.py:3988)
                and not escalated_from
# effort — REPLACE the classification argument of resolve_seat_effort_with_source(...)
                "complex" if escalated_from else (assessment.classification if assessment is not None else None),
# record — REPLACE `record = record.model_copy(update={"assessment_id": assessment_id})`
        record = record.model_copy(update={"assessment_id": assessment_id, "escalated_from": escalated_from})
```
```python
# _run_task_attempts — BEFORE `            if result is not None:` (engine.py:4793, occurrences: 1)
            if (
                result is not None
                and result.outcome == "fidelity_violation"
                and await self._escalates(ctx, task, seat, execution_id=execution_id)
            ):
                fidelity_result, result = result, None
                err = f"fidelity_violation: {fidelity_result.diagnostics}"
# in `if err:`
#   suspension condition: add `and fidelity_result is None`
#   after _select_retry_seat: when retry is None and fidelity_result is not None, emit its outcome and return it
#   before the retry's _run_attempt: log the warning and pass escalated_from=seat.label when escalating
```
```python
    async def _escalates(
        self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *, execution_id: Optional[str] = None
    ) -> bool:
        """Whether a failure of `seat` on `task` escalates: a standard task, on a plain seat, with strong models set."""
        policy = self.roster.complexity
        if not policy.strong_models or is_strong_seat(seat, policy):
            return False
        plan = await self._cached_plan(ctx.feature, ctx.worktree, ctx, execution_id=execution_id)
        assessment = plan.assessments.get(task.task_id)
        return assessment is not None and assessment.classification == "standard"
```
**Why this shape**: `_escalates` is a private helper used by the fidelity branch and by the retry call, so both apply the same rule. Initialise `fidelity_result: Optional[TaskResult] = None` next to `validation_red`.

### FILL IN checklist
- [ ] the two early returns of `_run_attempt` (model identity, pool admission) — also set `escalated_from`.
- [ ] fidelity with no strong seat — emit with `unexpected_file_count`, set `_latest_attempt`, return the original result.
- [ ] first attempt's outcome before the retry — `fidelity_violation` when it is one; add its diagnostics to that record's `error` so a second failure reports both.
- [ ] warning text — `ESCALATED %s: %s failed (%s) -> %s` with task, plain seat, reason and strong seat.
- [ ] docstrings of the three methods — describe the new rule.

---

## Acceptance Criteria

- [ ] AC13 — after one plain failure (dispatch error, timeout, empty delivery, red after the repair, fidelity violation) the next attempt runs on a strong seat, even with another plain seat free.
- [ ] AC14 — `plan()`, `prepare_native` and a non-escalated `_run_attempt` still refuse a strong seat for a standard task.
- [ ] AC15 — the escalated attempt carries `escalated_from`, and one warning names the task, both seats and the reason.
- [ ] AC16 — no strong MCP seat: the original failure is returned; empty `strong_models`: unchanged retries.
- [ ] A complex task's fidelity violation stays terminal.
- [ ] `ruff check` passes on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py -q`

---

## Test Specification

`FakeDispatcher` behaviour `"banned"` gives a fidelity violation; `"fail"` a dispatch error. Use a roster with two plain seats and one strong `codex` seat.

| Test | Asserts |
|---|---|
| `test_standard_failure_escalates_to_strong_seat` | attempt 2 on the strong seat; `escalated_from` set; warning in `caplog`; the second plain seat never dispatched |
| `test_fidelity_violation_escalates_standard_task` | escalates with no `_classify_and_suspend` call; without a strong seat the original `fidelity_violation` is returned |
| `test_complex_fidelity_violation_stays_terminal` | one attempt only |
| `test_red_after_same_seat_repair_escalates` (validation gate module) | seats: plain, same plain, strong |

Update, do not delete:
- `test_retry_labels_standard_excludes_strong_seats` (line 973): labels are now `{"strong"}`; its end-to-end part now merges on `codex`; keep the `None` case. Rename it to match the new rule.
- `test_standard_failure_has_no_native_handoff`: make the only strong seat native, so there is still no handoff and the task fails with its attempt kept.

---

## Agent Instructions

1. Read the spec sections named in Context, then verify the Codebase Contract above.
2. Implement only the files listed. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` in a worktree.
3. Commit the listed files only; never touch `sdd/tasks/` from a coder seat.

---

## Completion Note


- Task: TASK-6553
- Feature: sdd-complexity-blast-scope
- Implementation SHA: 02a5a08c059ee2f5346579c382248009e9f7476b
- Closed at (UTC): 2026-12-17T00:24:30+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
