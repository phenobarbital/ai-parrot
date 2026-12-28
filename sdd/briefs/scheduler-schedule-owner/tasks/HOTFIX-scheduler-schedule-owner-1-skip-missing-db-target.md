# HOTFIX-scheduler-schedule-owner-1: Skip a missing target on db schedules without counting it

**Feature**: scheduler-schedule-owner — a scheduler must not run, fail or disable another application's schedules
**Spec**: `sdd/briefs/scheduler-schedule-owner.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (1-2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

A `db` row may belong to another application. A target that this process cannot resolve must not mutate the shared row
(brief, Decisions 2 and 8).

## Scope

1. In `packages/ai-parrot-server/src/parrot/scheduler/base.py`, `_execute_with_failure`, `except TargetMissingError` branch: when `definition.backend == "db"`:
   - scheduled fire: log one WARNING naming the schedule id and the target, saying it was skipped and not counted, and
     `return jobs.SKIPPED`;
   - `fire.run_now`: log the same WARNING and re-raise;
   - in both cases do not call `stamp_failure` or `_disable_after_threshold`.
   `redis` and `code` definitions keep the current path unchanged. Update the docstring.
2. In `job_success`: move the `result is jobs.SKIPPED` check before the `if context is None` check, after the context
   lookups, so contexts are still popped. A skipped fire has no context and today logs a misleading
   "no execution context" warning.
3. Tests (see Test Specification).

**NOT in scope**: `runstate.py` SQL, resolvers, ownership, docs (task 3), the FEAT-644 spec text.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/scheduler/base.py` | MODIFY | Skip branch; `job_success` ordering |
| `packages/ai-parrot-server/tests/scheduler/test_base_fire.py` | MODIFY | Replace the pinned db behaviour; add cases |
| `packages/ai-parrot-server/tests/scheduler/test_listeners.py` | MODIFY | SKIPPED without a context |

## Codebase Contract (Anti-Hallucination)

### Verified anchors (origin/dev @ 03c8723fcd, 2026-12-22)

- `base.py:1012` — `async def _execute_with_failure(`; keyword-only `success_callback`; `status = "target_missing"` at line 1020.
- `base.py:949` / `base.py:953` — `if context is None:` / `if result is jobs.SKIPPED:` in `job_success`.
- `base.py:1039` — `_run_db_schedule` returns the result of `_execute_with_failure`.
- `jobs.SKIPPED` — sentinel already imported through `from . import jobs`.
- `FireContext` (`models.py`) has `fire_id`, `scheduled_at` and `run_now: bool = False`.
- `test_base_fire.py:60` — `test_target_missing_raises_not_skipped`; helper `definition(schedule_id, *, backend="code", metadata=None)`; the fixture `manager` stores all run state in `_memory_state`.
- `test_listeners.py` — `test_job_success_ignores_skipped` must stay green unchanged.

### Does NOT Exist

- No `owner` on `JobDefinition` or `ServiceSchedule`; no "skipped" run-state status. Do not add either.

## Acceptance Criteria

- [ ] **AC-1**: A scheduled `db` fire with an unresolvable target returns `jobs.SKIPPED` and does not raise.
- [ ] **AC-2**: Repeating it more times than `_max_failures` never calls `stamp_failure`, `_disable_after_threshold` or `_alert_disabled`.
- [ ] **AC-3**: AC-1 also holds when the resolver raises, and when `target_kind` has no resolver.
- [ ] **AC-4**: With `run_now=True`, `TargetMissingError` propagates and nothing is stamped.
- [ ] **AC-5**: A `redis` definition with a missing target still raises and is stamped `target_missing`.
- [ ] **AC-6**: A `db` schedule whose method raises is still stamped `error` and counted.
- [ ] **AC-7**: `job_success` returns `True` with no warning for a SKIPPED result without a context.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/scheduler/test_base_fire.py packages/ai-parrot-server/tests/scheduler/test_listeners.py packages/ai-parrot-server/tests/scheduler/test_fire_recheck.py packages/ai-parrot-server/tests/scheduler/test_run_now.py -q`

## Test Specification

- `test_base_fire.py`: replace `test_target_missing_raises_not_skipped` with
  `test_db_target_missing_is_skipped_and_not_counted` (AC-1, AC-2); add
  `test_db_resolver_failure_is_skipped_and_not_counted` (AC-3), `test_db_run_now_target_missing_raises_uncounted`
  (AC-4), `test_redis_target_missing_still_counts` (AC-5) and `test_db_execution_error_still_counts` (AC-6).
- `test_listeners.py`: `test_job_success_skipped_without_context_is_silent` (AC-7, with `caplog`).

## Agent Instructions

1. Work in this worktree only; verify every anchor above before editing (line numbers may have moved).
2. Run `ruff check` and `black -l 120` on the Python files you changed, then the validation commands.
3. Commit only the listed files: `fix(scheduler-schedule-owner): HOTFIX-scheduler-schedule-owner-1 — skip missing db targets without counting`.

## Completion Note

A missing target on a `db` schedule now logs a "not counted" WARNING and returns `jobs.SKIPPED` (run-now re-raises);
nothing is stamped or disabled. `redis` and `code` are unchanged. `job_success` checks SKIPPED before the missing-context
warning. `_execute_job` still logs its own earlier resolver/missing-target warnings.

Validation: merge tier 42 passed. Review: diff checked against the task, no corrections, lint pass clean.

Reuse Assessment: existing `jobs.SKIPPED` sentinel and `FireContext.run_now`; no new code paths duplicated.
Decision: R6, single-site edit per behaviour.
Close: not verified against a live database or deployment; stolen Redis fires remain until task 2 and backfill.

Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: 84515 total
