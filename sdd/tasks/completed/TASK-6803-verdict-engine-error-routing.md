# TASK-6803: Engine-Error Classification for Unreadable or Oversized Validation Verdicts

**Feature**: FEAT-1084 — Multi-Page Validation Verdict Reads and Engine-Error Classification
**Spec**: `sdd/specs/fixgroup-5c4a2828388c.spec.md`
**Discovered-from**: `issue:e72c6ce822a4`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6802
**Assigned-to**: unassigned

---

## Context

Implements Module 2 of `sdd/specs/fixgroup-5c4a2828388c.spec.md` (FEAT-1084). Previously, when `ValidationSupervisor.wait_verdict` raised `RuntimeError`, `SddCoderEngine._task_tier_gate` caught generic `Exception` and returned `status="unavailable"`, which `_consolidate` treated as `outcome="validation_failed"` (red tests), triggering same-seat repair and burning coder retries. With `TASK-6802` raising `VerdictArtifactReadError`, this task routes verdict-artifact read/ceiling failures as a blocked engine infrastructure error distinct from red tests, without counting as a seat failure, suspending the seat, or consuming a coder retry.

---

## Scope

**Ladder**: R6 · reuses `SddCoderEngine._task_tier_gate` (`engine.py:2138`), `_runner_environment_error` (`engine.py:2134`), `_consolidate` (`engine.py:5335`), `RunnerSummary` (`datatypes.py:192`) · est. 35 LOC

- Import `VerdictArtifactReadError` from `parrot.flows.dev_loop.sdd_coder.background` and `RunnerSummary` from `parrot.flows.dev_loop.test_scope.datatypes` in `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`.
- Add `@staticmethod def _is_gate_engine_error(verdict: ValidationVerdict) -> bool` and `@staticmethod def _gate_engine_error(note: str) -> ValidationVerdict` on `SddCoderEngine`:
  - `_gate_engine_error(note)` returns a `ValidationVerdict` with `schema=VERDICT_SCHEMA`, `status="blocked"`, `tier="task"`, `runners=(RunnerSummary(runner="engine", suite="verdict-artifact", tests=0, passed=0, failed=0, errors=0, skipped=0, cached=0, duration_s=0.0, exit_code=1, status="engine_error"),)`, `failures=()`, `notes=(note,)`.
  - `_is_gate_engine_error(verdict)` returns `any(runner.status == "engine_error" for runner in verdict.runners)`.
- In `SddCoderEngine._task_tier_gate`, catch `VerdictArtifactReadError` explicitly before `except Exception`, log the exception, increment `self._gate_env_reruns[attempt_uid] = rerun + 1`, and return `self._gate_engine_error(f"{type(exc).__name__}: {exc}")`.
- In `SddCoderEngine._consolidate`, route `verdict.status == "blocked" and (self._runner_environment_error(verdict) or self._is_gate_engine_error(verdict))` through the terminal infrastructure-error `TaskResult(outcome="failed", ...)` return path (preserving worktree/branch and `validation`, never calling `_record_validation_red`).
- Add integration tests in `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` proving that `VerdictArtifactReadError` (both above-ceiling and unreadable artifact) produces `outcome="failed"` (not `"validation_failed"`), `validation.status == "blocked"`, `runners[0].status == "engine_error"`, 1 attempt (no repair/retry), empty `attempt.error` (not counted as a seat failure), no `_classify_and_suspend` call, preserved attempt worktree, and clean `engine.merge()` rerun under `-r1` once readable.

**NOT in scope**:
- Modifying `background.py`, `evidence.py`, or `verdict.py` (`background.py` is owned by `TASK-6802`).
- Changing the existing `status="unavailable"` behavior for missing supervisor or missing `execution_id`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Catch `VerdictArtifactReadError` in `_task_tier_gate` and route blocked engine errors in `_consolidate` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` | MODIFY | Add tests verifying engine-error classification, no retry/suspension/seat-failure, and `-r1` merge recovery |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.test_scope.datatypes import AttemptContext, RunnerSummary, ValidationVerdict  # verified: engine.py:107, datatypes.py:192
from parrot.flows.dev_loop.sdd_coder.background import VerdictArtifactReadError  # created by TASK-6802 in background.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
class SddCoderEngine:
    @staticmethod
    def _runner_environment_error(verdict: ValidationVerdict) -> bool: ...  # line 2134
    async def _task_tier_gate(
        self, ctx: _FeatureCtx, task: PlannedTask, *, path: str, branch: str,
        diff_base: str, attempt_uid: str, execution_id: Optional[str],
    ) -> ValidationVerdict: ...  # line 2138 (wait_verdict call at line 2199)
    @staticmethod
    def _gate_unavailable(note: str) -> ValidationVerdict: ...  # line 2236
    # _consolidate blocked check at line 5335:
    # if verdict.status == "blocked" and self._runner_environment_error(verdict):
```

### Does NOT Exist
- ~~`SddCoderEngine._gate_engine_error`~~ — does not exist yet (this task creates it)
- ~~`SddCoderEngine._is_gate_engine_error`~~ — does not exist yet (this task creates it)
- ~~`TaskOutcome == "engine_error"`~~ — not in `TaskOutcome` Literal (`models.py:36-47`); use existing `outcome="failed"` + `validation.status == "blocked"` + `runner.status == "engine_error"`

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
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._runner_environment_error",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._task_tier_gate",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._consolidate"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Follow the exact terminal blocked-error pattern tested by `test_pytest_environment_error_is_terminal_then_same_attempt_can_rerun` (`test_engine_validation_gate.py:619-653`).
- Do NOT alter `test_no_supervisor_fails_closed`, `test_attempt_without_execution_fails_closed`, or `test_gate_unavailable_never_suspends` (`status="unavailable"` remains for missing supervisor / missing `execution_id`).
- Ensure `_task_tier_gate` never returns `None` (`test_gate_never_returns_none` inspects its source).

### References in Codebase
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2134-2240` — `_runner_environment_error`, `_task_tier_gate`, `_gate_unavailable`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5320-5360` — `_consolidate` verdict routing
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:600-696` — blocked runner environment error tests

---

## Implementation Blueprint

### Steps (in order)
1. Update imports in `engine.py` (`RunnerSummary`, `VerdictArtifactReadError`) — *why*: construct the blocked engine-error `RunnerSummary` and catch the typed exception from `TASK-6802`.
2. Add `_is_gate_engine_error` and `_gate_engine_error` on `SddCoderEngine` — *why*: represent verdict-artifact read/ceiling errors explicitly in `ValidationVerdict`.
3. Catch `VerdictArtifactReadError` in `_task_tier_gate` and route `_is_gate_engine_error` in `_consolidate` — *why*: report an engine error distinct from red tests without seat failure, seat suspension, or coder retry.
4. Add regression tests in `test_engine_validation_gate.py` — *why*: verify all non-retry, non-suspension, seat-attribution, and recovery invariants end-to-end.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
# occurrences: 1 (verified: engine.py:107)
# REPLACE `from parrot.flows.dev_loop.test_scope.datatypes import AttemptContext, ValidationVerdict`
from parrot.flows.dev_loop.test_scope.datatypes import AttemptContext, RunnerSummary, ValidationVerdict
```

```python
# occurrences: 1 (verified: engine.py:149)
# ADD `VerdictArtifactReadError,` inside `from parrot.flows.dev_loop.sdd_coder.background import (`
```

```python
# occurrences: 1 (verified: engine.py:2134)
# AFTER `_runner_environment_error`
    @staticmethod
    def _is_gate_engine_error(verdict: ValidationVerdict) -> bool:
        """Return whether a blocked verdict reflects an engine artifact/gate error rather than red tests."""
        return any(runner.status == "engine_error" for runner in verdict.runners)

    @staticmethod
    def _gate_engine_error(note: str) -> ValidationVerdict:
        """Build a blocked task-tier verdict for an internal engine error (e.g., verdict artifact read failure)."""
        # FILL IN: return ValidationVerdict with status="blocked", tier="task",
        # runners=(RunnerSummary(runner="engine", suite="verdict-artifact", ... status="engine_error"),),
        # failures=(), notes=(note,)
        raise NotImplementedError
```

```python
# occurrences: 1 (verified: engine.py:2199)
# IN `_task_tier_gate`, add `except VerdictArtifactReadError as exc:` between `except asyncio.TimeoutError` and `except Exception`:
# FILL IN: log exception, increment `self._gate_env_reruns[attempt_uid] = rerun + 1`,
# and return `self._gate_engine_error(f"{type(exc).__name__}: {exc}")`.
```

```python
# occurrences: 1 (verified: engine.py:5335)
# REPLACE `if verdict.status == "blocked" and self._runner_environment_error(verdict):`
            if verdict.status == "blocked" and (
                self._runner_environment_error(verdict) or self._is_gate_engine_error(verdict)
            ):
```
**Why this shape**: Reuses the exact blocked infrastructure-failure exit in `_consolidate` so `_run_task` returns immediately without same-seat repair, retry, or `_classify_and_suspend`, while distinguishing `engine_error` from runner `environment_error` and preserving `status="unavailable"` for unbound gates.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` (MODIFY)
```python
# occurrences: 1 (verified: test_engine_validation_gate.py:916)
# AFTER `test_noteless_failure_less_verdict_diagnostics_show_runner_summaries`
# FILL IN: add supervisor subclass raising `VerdictArtifactReadError` on first gate call and passing on second,
# and tests verifying:
# - task.outcome == "failed" (not "validation_failed")
# - task.validation.status == "blocked" and task.validation.runners[0].status == "engine_error"
# - len(task.attempts) == 1, len(_calls(builder)) == 1, task.attempts[0].error == ""
# - no `_classify_and_suspend` call
# - attempt worktree preserved on disk
# - `engine.merge(...)` re-runs under `-r1` and merges when the verdict is readable
```
**Why**: Proves every requirement in `issue:e72c6ce822a4` for engine-error attribution and retry/suspension immunity.

### FILL IN checklist
- [ ] `engine.py::SddCoderEngine._gate_engine_error` — construct blocked engine-error `ValidationVerdict`; bounded by AC 5
- [ ] `engine.py::SddCoderEngine._task_tier_gate` — catch `VerdictArtifactReadError`, bump `_gate_env_reruns`, return `_gate_engine_error`; bounded by AC 5
- [ ] `engine.py::SddCoderEngine._consolidate` — route `_is_gate_engine_error` through terminal `outcome="failed"` return; bounded by AC 5
- [ ] `test_engine_validation_gate.py` — integration test for ceiling/unreadable verdict error + `-r1` merge recovery; bounded by AC 5, 6

---

## Acceptance Criteria

- [ ] `VerdictArtifactReadError` from `wait_verdict` yields `outcome="failed"` (not `"validation_failed"`), `validation.status == "blocked"`, and `runners[0].status == "engine_error"`.
- [ ] A verdict-read engine error does not count as a seat failure (`attempt.error == ""`), does not call `_classify_and_suspend`, and does not trigger same-seat repair or any coder retry (`len(attempts) == 1`).
- [ ] Attempt worktree is preserved and `engine.merge()` retries validation under `-r1`.
- [ ] Existing `test_engine_validation_gate.py` suite passes with zero regressions and `ruff check` is clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug fixgroup-5c4a2828388c --feature-id FEAT-1084`).
2. Confirm `TASK-6802` is `"done"` in `sdd/tasks/index/fixgroup-5c4a2828388c.json` before starting.
3. Verify the Codebase Contract against live files before editing.
4. Implement according to the blueprint, run the Validation Commands and `ruff check`, commit only declared files, and close the task via `parrot sdd task close TASK-6803 fixgroup-5c4a2828388c verified`.

---

## Completion Note


- Task: TASK-6803
- Feature: fixgroup-5c4a2828388c
- Implementation SHA: 0eb84465a0b2b39cd923932b15b348d12500765b
- Closed at (UTC): 2026-12-23T16:38:05+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| reuse | Follows the existing blocked environment_error routing in engine.py; no new dependency |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 121.1s · Tokens: 609375/6138 |
