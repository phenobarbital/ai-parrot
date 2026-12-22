---
type: feature
base_branch: dev
feature_id: FEAT-1078
projects: [ai-parrot-server]
tags: [scheduler, ledger-fix]
docs:
  policy: none
---

# Scheduler database reliability

**Feature ID**: FEAT-1078
**Status**: approved

## 1. Objective

Repair scheduler-owned PostgreSQL access and keep APScheduler state and diagnostics consistent on database failures.

## 2. Codebase Contract

SchedulerManager in `packages/ai-parrot-server/src/parrot/scheduler/base.py` owns the lifecycle and database CRUD paths. Existing injected pools implement acquire(). asyncdb exports AsyncPool, whose pg backend implements connect(), acquire() and close(). Preserve the public SchedulerManager entry points and current database schema.

## 3. Module Breakdown

### Create an owned PostgreSQL pool for scheduler fallback

Ledger `issue:1e0c01b50971`. Use asyncdb.AsyncPool with the selected DSN and await connect() before publishing the pool. Reuse the same initialization path for lazy acquisition and headless startup. Ensure simultaneous callers share a usable pool, and that connection failure permits a retry. Preserve injected pools and app agentdb precedence and close only manager-owned pools at shutdown.

### Compensate failed schedule creation and propagate loader timeouts

Ledger `issue:4f2cdca6d6f0`. Track whether add_job succeeded before removing its default-store entry during rollback. Attempt both job and row cleanup on a failed next-run write and preserve the original failure. Use the acquired driver's public underlying connection for direct asyncpg fetch/execute in the loader after verifying its interface. Propagate cancellation and timeouts at both SQL sites, including through the per-record handler. Preserve owner filtering, parameterized next-run updates, and existing handling of ordinary bad records.

### Emit one manager warning per skipped database schedule

Ledger `issue:db891c2439e4`. For database definitions, emit resolver details at DEBUG for unknown kinds, resolver exceptions, and missing targets. Keep the existing TargetMissingError and the outer skip warning. Preserve other backends’ diagnostics and existing failure accounting. Exercise the normal fire path with a counting log capture scoped to the manager.

## 4. Test Specification

### Validation Contract

tests:
- packages/ai-parrot-server/tests/scheduler/test_base_lifecycle.py
- packages/ai-parrot-server/tests/scheduler/test_base_crud.py
- packages/ai-parrot-server/tests/scheduler/test_load_schedules.py
- packages/ai-parrot-server/tests/scheduler/test_base_fire.py
markers: none

## 5. Acceptance Criteria

- Both construction paths support acquire(). Tests cover startup, lazy initialization, failed connection retry and owned versus borrowed shutdown.
- A failed next-run write leaves neither the created job nor its row. If add_job itself fails, cleanup does not remove a preexisting job. Cancellation and timeout at either loader SQL operation reach the caller.
- Each database target-miss case produces one manager WARNING and retains the skip reason without incrementing failures. Non-database diagnostics retain their existing severity.

## 6. Worktree Strategy

Implement the three tasks sequentially in the scheduler-base-fixes feature worktree based on dev. Each task modifies the same scheduler module.
