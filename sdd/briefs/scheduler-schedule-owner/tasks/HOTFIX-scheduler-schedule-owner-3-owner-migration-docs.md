# HOTFIX-scheduler-schedule-owner-3: Ship the owner migration and document the rollout

**Feature**: scheduler-schedule-owner — a scheduler must not run, fail or disable another application's schedules
**Spec**: `sdd/briefs/scheduler-schedule-owner.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (1-2h)
**Depends-on**: HOTFIX-scheduler-schedule-owner-2
**Assigned-to**: unassigned

---

## Context

Applying the column before every server is upgraded stops the old servers from loading any db schedule (brief, Research
findings). The migration therefore ships with an explicit rollout order.

## Scope

1. Create `packages/ai-parrot-server/src/parrot/server/migrations/sql/scheduler/002_owner.sql`: `ALTER TABLE navigator.service_scheduler ADD COLUMN IF NOT EXISTS owner VARCHAR;` and
   `CREATE INDEX IF NOT EXISTS idx_service_scheduler_owner ON navigator.service_scheduler(owner);`. Nullable, no default,
   **no backfill**. Start with a comment that states the precondition: every server reading the table must already
   tolerate undeclared columns.
2. Create `packages/ai-parrot-server/src/parrot/server/migrations/sql/scheduler/002_owner.check.sql`: one read-only `SELECT` that is true when the column exists as a nullable
   `character varying` and the index exists.
3. Update the migration tests for the second scheduler file.
4. `wiki/flows/scheduler/multi-worker.md`:
   - add `SCHEDULER_OWNER` to the settings table;
   - correct the `SCHEDULER_MAX_CONSECUTIVE_FAILURES` row: `target_missing` counts only for `redis` and `code`; a `db`
     fire with a missing target is skipped, not counted;
   - add a section "Several applications sharing the table": the ownership rules, the limit for NULL-owner rows, and the
     brief's four rollout steps in order, with the warnings about migrating or backfilling too early.
5. `wiki/deployment/database-migrations.md`: next to the set table, warn that `scheduler` `002_owner` must wait for the
   rollout, and that `upgrade --all` applies it too. Link to the section above.

**NOT in scope**: changing `001_baseline`, declaring `owner` on the model, running the migration on any database, navapi.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/server/migrations/sql/scheduler/002_owner.sql` | CREATE | Column and index |
| `packages/ai-parrot-server/src/parrot/server/migrations/sql/scheduler/002_owner.check.sql` | CREATE | Postcondition |
| `packages/ai-parrot-server/tests/migrations/test_packaging.py` | MODIFY | Total count and expected wheel files |
| `packages/ai-parrot-server/tests/migrations/test_runtime_baselines.py` | MODIFY | The scheduler set now has two files |
| `wiki/flows/scheduler/multi-worker.md` | MODIFY | Setting, semantics, rollout |
| `wiki/deployment/database-migrations.md` | MODIFY | Rollout warning |

## Codebase Contract (Anti-Hallucination)

### Verified anchors (origin/dev @ 03c8723fcd, 2026-12-22)

- `packages/ai-parrot-server/src/parrot/server/migrations/sql/scheduler/` holds only `001_baseline.sql` and `001_baseline.check.sql`.
- Style reference: `packages/ai-parrot/src/parrot/migrations/sql/bots/006_allow_custom_llm.sql` and its `.check.sql`. Server
  sets use literal `navigator.` names, not `{schema}` placeholders.
- `test_packaging.py` — `test_all_migration_files_load` asserts `total_migrations == 12`;
  `test_server_wheel_contains_sql_files` lists the expected files.
- `test_runtime_baselines.py` — `test_complete_server_inventory_loads_body_check_pairs` asserts `len(migrations) == 1`
  for five sets, `scheduler` included.
- `wiki/flows/scheduler/multi-worker.md:58` — the `SCHEDULER_MAX_CONSECUTIVE_FAILURES` row.
- `wiki/deployment/database-migrations.md:29` — the `scheduler` row of the set table.

### Does NOT Exist

- No `002_*` file in any server set. Migration bodies must not contain `BEGIN`/`COMMIT`.

## Acceptance Criteria

- [ ] **AC-1**: `load_migrations(providers.scheduler_set())` returns `001_baseline.sql` then `002_owner.sql`, each with a check.
- [ ] **AC-2**: The other server sets are still asserted to have exactly one migration.
- [ ] **AC-3**: The body is idempotent, adds no default and updates no row; the check contains no DDL.
- [ ] **AC-4**: The wiki states the rollout order and that migrating early stops un-upgraded servers from loading db schedules.
- [ ] **AC-5**: The wiki no longer says a `db` `target_missing` counts toward auto-disable.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/migrations/test_runtime_baselines.py packages/ai-parrot-server/tests/migrations/test_packaging.py -q`

## Test Specification

- `test_runtime_baselines.py`: expect the exact filename list per set; add `test_scheduler_owner_migration_is_additive` (AC-3).
- `test_packaging.py`: total 13 and the two new paths.

## Agent Instructions

1. Work in this worktree only; verify every anchor above before editing (line numbers may have moved).
2. Run `ruff check` and `black -l 120` on the Python files you changed, then the validation commands.
3. Commit only the listed files: `feat(scheduler-schedule-owner): HOTFIX-scheduler-schedule-owner-3 — owner migration and rollout docs`.

## Completion Note

Added `002_owner.sql` and its read-only check, updated both migration tests, and documented the setting, ownership rules
and four-step rollout in the two wiki pages.

Validation: merge tier 23 passed, including both wheel tests (skipped in the coder's sandbox). No review corrections.
The SQL has not been run against any database.

Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: 102420 total
