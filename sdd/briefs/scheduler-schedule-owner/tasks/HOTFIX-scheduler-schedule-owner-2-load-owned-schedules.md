# HOTFIX-scheduler-schedule-owner-2: Load only the schedules this server owns

**Feature**: scheduler-schedule-owner — a scheduler must not run, fail or disable another application's schedules
**Spec**: `sdd/briefs/scheduler-schedule-owner.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (3-4h)
**Depends-on**: HOTFIX-scheduler-schedule-owner-1
**Assigned-to**: unassigned

---

## Context

The table gains an `owner` column in task 3. This code must work both **before** the column exists and after it is
added (brief, Decisions 1 and 5-7).

## Scope

1. Create `packages/ai-parrot-server/src/parrot/scheduler/ownership.py` with typed, documented helpers:
   - `def scheduler_owner() -> str | None` — `SCHEDULER_OWNER` from navconfig, stripped; empty means `None`.
   - `def is_owned(row_owner: str | None, owner: str | None) -> bool` — `True` when `row_owner` is empty/`None` or equals `owner`.
   - `async def owner_column_exists(conn: Any) -> bool` — checks `information_schema.columns` for `navigator.service_scheduler.owner`.
   - `async def read_owner(conn: Any, schedule_id: uuid.UUID) -> str | None` — `None` when the column does not exist.
   - `async def stamp_owner(conn: Any, schedule_id: uuid.UUID, owner: str | None) -> bool` — parameterized `UPDATE`; a no-op
     returning `False` when `owner` is empty or the column does not exist; raises `RuntimeError` on a database error.
   Import `nav_config` as `base.py` does. All values go through query parameters.
2. In `packages/ai-parrot-server/src/parrot/scheduler/models.py`: make `ServiceSchedule` construction drop undeclared keys, so `SELECT *` rows keep loading when
   the table has newer columns. Log dropped keys other than `owner` once per key at WARNING, so a typo in a caller stays
   visible. Verified approach: wrap `ServiceSchedule.__init__` **after** the class is created. **Do not declare
   `owner` as a model field.** Explain why in the class docstring.
3. In `packages/ai-parrot-server/src/parrot/scheduler/base.py`:
   - `__init__`: `self._owner = scheduler_owner()`.
   - `load_schedules_from_db`: for each record, if `not is_owned(record.get("owner"), self._owner)`, remove any local
     `default` job with that id (suppress `JobLookupError`) and continue: no job, no `next_run` write. After the loop log
     one INFO line with the number of foreign rows skipped, when there are any.
   - `add_schedule` (`db` backend): after `row.save()`, on the same connection, `stamp_owner(conn, row id, self._owner)`.
     If it raises, delete the row and raise, as the jobstore failure path does.
   - `update_schedule` (`db` backend): read the row's owner; for a foreign row persist the change but do **not** add a
     local job.
4. Tests (see Test Specification).

**NOT in scope**: the SQL migration and docs (task 3), `redis`/`code` backends, hiding foreign rows from
`list_schedules`/`list_jobs`, HTTP handlers, `_FAILURE_SQL`, navapi.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/scheduler/ownership.py` | CREATE | Owner setting, predicate and SQL helpers |
| `packages/ai-parrot-server/src/parrot/scheduler/models.py` | MODIFY | Tolerate undeclared columns |
| `packages/ai-parrot-server/src/parrot/scheduler/base.py` | MODIFY | Filter on load, stamp on create, guard on update |
| `packages/ai-parrot-server/tests/scheduler/test_ownership.py` | CREATE | Helper and manager ownership tests |
| `packages/ai-parrot-server/tests/scheduler/test_load_schedules.py` | MODIFY | Loader filtering |
| `packages/ai-parrot-server/tests/scheduler/test_models.py` | MODIFY | Undeclared columns |
| `packages/ai-parrot-server/tests/scheduler/test_base_parity.py` | MODIFY | Only if its fake pool/connection needs the new query surface |

## Codebase Contract (Anti-Hallucination)

### Verified anchors (origin/dev @ 03c8723fcd, 2026-12-22)

- `base.py:38` — `from navconfig import config as nav_config`; `SchedulerManager.__init__` reads `SCHEDULER_MAX_CONSECUTIVE_FAILURES` with it at line 279.
- `base.py:439` — `add_schedule`; `await row.save()` at line 524, inside `async with await pool.acquire() as conn`.
- `base.py:652` — `update_schedule`; the `db` branch re-adds the job at line 725, `if enabled:`.
- `base.py:768` — `load_schedules_from_db`; `for record in rows:` at 779, `ServiceSchedule(**record)` at 781.
- `models.py:21` — `class ServiceSchedule(Model)`, `Meta.strict = True`, 29 declared columns.
- asyncdb `pg` driver: `await conn.query(sql, *args)` returns `[rows, error]`; **zero rows** give
  `[None, "Data was not found"]`, which is not a failure. `await conn.execute(sql, *args)` returns `(result, error)`.
- asyncdb `Model.get` drops unknown columns; `Model.all`/`Model.filter` build `cls(**row)` from `SELECT *`.
- `test_load_schedules.py` — helpers `_record(schedule_id)`, `_FakeConn` (`query`, `execute`), `_Pool`, fixture `loader_manager`.
- `test_base_parity.py` replaces `base.ServiceSchedule` with `_ServiceSchedule` and uses its own `_Acquire`/`_Pool`.

### Does NOT Exist

- No `owner` column in any database yet, no `SCHEDULER_OWNER` setting, no `parrot.scheduler.ownership` module.
- `tenant` is a different, reserved column: do not reuse it as the owner.

## Acceptance Criteria

- [ ] **AC-1**: `ServiceSchedule(**record, owner="x")` succeeds, `owner` is not in its columns, and two instances keep their own values.
- [ ] **AC-2**: With records that have no `owner` key (unmigrated table), loading behaves exactly as today, with or without `SCHEDULER_OWNER`.
- [ ] **AC-3**: With `SCHEDULER_OWNER=ai-parrot`, rows owned by `ai-parrot` and by nobody load; a `navapi` row gets no job and no `next_run` update.
- [ ] **AC-4**: With no `SCHEDULER_OWNER`, only NULL-owner rows load.
- [ ] **AC-5**: `add_schedule` stamps the owner when the setting and column exist, and succeeds without stamping when either is missing.
- [ ] **AC-6**: Enabling a foreign row with `update_schedule` persists it and adds no local job.
- [ ] **AC-7**: Reloading after a row became foreign removes its local job.
- [ ] **AC-8**: Existing scheduler tests pass; only fakes may be extended, not assertions weakened.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/scheduler/test_ownership.py packages/ai-parrot-server/tests/scheduler/test_load_schedules.py packages/ai-parrot-server/tests/scheduler/test_models.py packages/ai-parrot-server/tests/scheduler/test_base_parity.py packages/ai-parrot-server/tests/scheduler/test_base_crud.py packages/ai-parrot-server/tests/scheduler/test_base_fire.py packages/ai-parrot-server/tests/scheduler/test_manager_sanitization.py -q`

## Test Specification

- `test_ownership.py`: parametrized `is_owned`; `scheduler_owner` unset/blank/set; `stamp_owner` and `read_owner` with
  and without the column (fake connection); AC-5 and AC-6 on a manager.
- `test_load_schedules.py`: AC-2, AC-3, AC-4, AC-7.
- `test_models.py`: AC-1, plus the single warning for an undeclared key other than `owner`.

## Agent Instructions

1. Work in this worktree only; verify every anchor above before editing (line numbers may have moved).
2. Run `ruff check` and `black -l 120` on the Python files you changed, then the validation commands.
3. Commit only the listed files: `fix(scheduler-schedule-owner): HOTFIX-scheduler-schedule-owner-2 — load only owned schedules`.

## Completion Note

New `parrot/scheduler/ownership.py`; `ServiceSchedule` drops undeclared columns; the loader skips and unschedules foreign
rows; `add_schedule` stamps the owner; `update_schedule` adds no local job for a foreign row.

Validation: merge tier 95 passed, 42 passed after the review fix (unchanged targets cached).
Review fix 305731a372: the row rollback after a failed stamp now covers any exception, not only `RuntimeError`
(feedback `coder-feedback:330504b174680b628bab6367`).

Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 445s · Tokens: n/a
