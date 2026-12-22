# TASK-6733: Treat an unstartable test runner as infrastructure, not a red delivery

**Feature**: FEAT-1074 — Restart-safe native recovery and reviewed handoff routing
**Spec**: `sdd/specs/sdd-coder-engine-fixes-8.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6731, TASK-6732
**Assigned-to**: unassigned
**Discovered-from**: `issue:67ce408b3a5f`

## Context

Spec §3 Module 5. In execution fbf785fc a broken runner produced `validation_failed`, triggered a same-seat repair and left two recovery holds, although the delivered code was green. `_consolidate` already treats an unstartable Vitest as a terminal infrastructure failure; pytest needs the same path, plus a check before any seat is launched. TASK-6732 makes the supervisor report the condition.

## Scope

- Refuse `run_chunk` and `prepare_native` with the new code `validation_runner_unavailable` when a requested task declares a pytest command and no pytest launcher starts. Nothing is admitted, no worktree or job is created, no attempt is recorded.
- In `_consolidate`, widen the Vitest-only condition to an `environment_error` of any runner: outcome `failed`, validation evidence kept, no repair, no escalation, no suspension, no red recorded.
- Let the gate run again for the same attempt and HEAD after an `environment_error` verdict. The request id is `gate-<attempt_uid>-<sha>`, so today the supervisor would replay the blocked verdict after the host is repaired.

**NOT in scope**: retry launches inside `_run_task`; releasing holds left by earlier executions; the `unavailable` verdict of an unconfigured gate; changes to `background.py`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Preflight, environment-error path, gate re-run id |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | New error code |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` | MODIFY | Regression coverage |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing imports of each module (`Path`, `Dict`, `List`, `Optional`, `ValidationVerdict` in `engine.py`; `RunnerSummary`, `ValidationVerdict`, `engine_mod` in the test module). No dependencies added.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1716` — `SddCoderEngine._task_tier_gate` (always returns a verdict; a test asserts its source has no `return None`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3979` — `SddCoderEngine._consolidate`; the Vitest condition is at line 4343
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:6948` — `SddCoderEngine.run_chunk`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3154` — `SddCoderEngine.prepare_native`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:202` — `CoderFailure(code, message, **details)`; `code` must be in `models.ERROR_CODES`
- From TASK-6732: `ValidationSupervisor.resolve_pytest_launcher() -> (launcher | None, diagnostic)` (async) and `ValidationSupervisor.declares_pytest(index_path, worktree, task_ids) -> bool`

### Does NOT Exist

- ~~a `rerun` or `force` argument on `ValidationSupervisor.start`~~ — a new request id is the only way to run again
- ~~`TaskOutcome` "environment_error"~~ — the task outcome is `failed`
- ~~`resolve_pytest_launcher` on the test doubles~~ — `FakeSupervisor` has only `start` and `wait_verdict`, and its tests dispatch without an `execution_id`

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
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.__init__",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._task_tier_gate",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._consolidate",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add the error code, because `CoderError` rejects codes outside the closed set.
2. Add the preflight helper and call it from both dispatch entry points.
3. Widen the `_consolidate` condition, then version the gate request id.
4. Add the tests. Re-locate every anchor first: TASK-6729 to TASK-6731 also edit `engine.py`, so line numbers move.

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`

```python
# AFTER — insert below `"validation_scope_invalid",` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:108, occurrences: 1)
        # No pytest launcher starts on this host: refused before any seat is launched (issue:67ce408b3a5f).
        "validation_runner_unavailable",
```

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

```python
# AFTER — insert below `self._validation_handles: Dict[str, Set[str]] = {}` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:782, occurrences: 1)
        # attempt_uid -> gate runs that ended in a runner environment error; versions the next request id.
        self._gate_env_reruns: Dict[str, int] = {}
```

```python
# BEFORE — new method, insert above `async def _task_tier_gate(` (occurrences: 1)
    async def _require_validation_runner(
        self, ctx: _FeatureCtx, task_ids: List[str], execution_id: Optional[str]
    ) -> None:
        """Refuse dispatch when the tasks declare pytest commands and no pytest launcher starts.

        Raises:
            CoderFailure: ``validation_runner_unavailable``, before any seat, worktree or job is touched.
        """
        supervisor = self._validation_supervisor
        if supervisor is None or execution_id is None:
            return
        # FILL IN: call declares_pytest in a thread with Path(ctx.index_path), Path(ctx.worktree), task_ids; a
        # ValueError (malformed index) is logged and returns, because the gate reports it — bounded by AC-2
        # FILL IN: await resolve_pytest_launcher(); on None raise CoderFailure("validation_runner_unavailable", ...)
        # whose message carries the diagnostic and says to repair the runner on the host and dispatch again — AC-1

    @staticmethod
    def _runner_environment_error(verdict: ValidationVerdict) -> bool:
        """Return whether a runner could not start, which says nothing about the delivered code."""
        return any(runner.status == "environment_error" for runner in verdict.runners)
```

```python
# AFTER — in `run_chunk`, insert below the single-line call
# `await self._admit_contract(ctx, [(tid, first[tid].task_file) for tid in task_ids], execution_id=execution_id)`
# (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:7018, occurrences: 1)
        await self._require_validation_runner(ctx, task_ids, execution_id)
```

```python
# AFTER — in `prepare_native`. The line `assessment_id = assessment.assessment_id` occurs 2 times, so anchor on:
#         assessment = await self._assessment_for(ctx, planned, planned.task_file, execution_id=execution_id)
#         assessment_id = assessment.assessment_id
#
#         seat = next(seat for seat in self.roster.seats if seat.label == planned.seat_label)
        await self._require_validation_runner(ctx, [task_id], execution_id)
```

```python
# REPLACE — in `_consolidate`, the `vitest_environment_error = any(...)` assignment (occurrences: 1) and its use
            # A timed_out verdict keeps its repair path even when a runner also failed to start.
            if verdict.status == "blocked" and self._runner_environment_error(verdict):
```

```python
# REPLACE — in `_task_tier_gate`, extend the `request_id = f"gate-...` assignment (occurrences: 1)
        rerun = self._gate_env_reruns.get(attempt_uid, 0)
        if rerun:
            request_id = f"{request_id}-r{rerun}"
# and REPLACE `return await self._validation_supervisor.wait_verdict(execution_id, registration.handle, wait_s)`
# (occurrences: 1): bind the verdict, then
            # FILL IN: on _runner_environment_error(verdict) store rerun + 1, otherwise pop attempt_uid; return the
            # verdict — bounded by AC-4 and by the no-unbounded-growth rule of _forget_task_state
```

**Why**: the preflight runs after contract admission so contract errors keep their precedence, and before seat selection so nothing has to be released. The `blocked` guard stays because `timed_out` has precedence in `build_verdict`.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py`

Insert before `async def test_vitest_environment_error_does_not_override_timeout(git_sandbox_feature):` (occurrences: 1). Model the pytest case on `test_vitest_environment_error_is_terminal_infrastructure_failure`.

### FILL IN checklist

- [ ] `_require_validation_runner` body
- [ ] Re-run bookkeeping in `_task_tier_gate`
- [ ] Tests for AC-1 to AC-5

## Acceptance Criteria

- [ ] AC-1: with no working launcher and a task that declares pytest, `run_chunk` and `prepare_native` raise `validation_runner_unavailable` with the launcher diagnostic; no job, sub-worktree, reservation or attempt exists afterwards.
- [ ] AC-2: tasks that declare no pytest command, and calls without an `execution_id`, are not refused.
- [ ] AC-3: a blocked pytest `environment_error` verdict after delivery gives outcome `failed` with one attempt, one dispatch, the validation evidence, a kept worktree, and no repair, escalation or suspension.
- [ ] AC-4: after AC-3, merging the same attempt again with a repaired runner starts a new gate run under a different request id and merges the delivery without another dispatch.
- [ ] AC-5: a genuine red, a `timed_out` verdict and an `unavailable` gate behave as before; the existing Vitest tests pass unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_task_tier_end_to_end.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_mcp.py -q`

## Completion Note

- Task: TASK-6733
- Feature: sdd-coder-engine-fixes-8
- Implementation SHA: c087d3846c143f828fb3a3ab00bae446297a84eb
- Closed at (UTC): 2026-12-21T23:57:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 555s · Tokens: n/a |

### Review fixes (feature review)
- 0981d3ad96: rerun counter kept; gate double in test_review_checks_merge.py completed. Feedback coder-feedback:7e0eaed872a11b10eed372f2.
