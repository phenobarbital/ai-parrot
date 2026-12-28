---
id: F023
query_id: Q002
type: wiki_page
intent: "Read the original WorkerPool lifecycle task (prewarm, TTL, ceiling, orphan reaping) for the design contract in force."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FW-002]
parent_id: null
depth: 1
---

# F023 — TASK-1942: the WorkerPool design contract in force

## Summary

WorkerPool API is `acquire(session_id) -> WorkerHandle`, `release(session_id)`, `shutdown()`; one worker per `session_id`, sessions exist only inside the pool as caller-provided strings. Defaults: `prewarm_pool_size=2`, `idle_ttl_seconds=1800`, `max_workers=0` -> `max(4, cpu_count)` capped at 16, with the ceiling counted over sessions plus prewarmed spares. At the ceiling `acquire` raises `WorkerPoolExhaustedError` immediately; queueing was explicitly rejected, which the proposal's "rechazar o esperar con plazo acotado" (and AC3 "la espera termina dentro del plazo") would change. Maintenance and top-up tasks start lazily and fire-and-forget from `_ensure_started()` inside the first `acquire()`, which is where the turn context gets captured and why prewarm never helps the first caller.

## Citations

- wiki_page: `file:sdd/tasks/completed/TASK-1942-repl-worker-pool-lifecycle.md` (score 1.00)
  path: `sdd/tasks/completed/TASK-1942-repl-worker-pool-lifecycle.md`
  lines: 35-52
  excerpt: |
    - **Session mapping**: one worker per `session_id` (G7). `acquire` returns
      the session's live worker, or binds a prewarmed one, or spawns lazily.
    - **Ceiling**: effective max = `max_workers` if > 0 else
      `max(4, os.cpu_count())`, capped at 16. At the ceiling, `acquire` **raises
      immediately** with a clear, catchable error (define
      `WorkerPoolExhaustedError` in the package) — never queues indefinitely.
    - **Idle TTL**: workers idle longer than `idle_ttl_seconds` (default 1800)
      are killed and unmapped; a later `acquire` for that session spawns fresh
      (namespace intentionally gone — the session went idle).

- path: `sdd/tasks/completed/TASK-1942-repl-worker-pool-lifecycle.md`
  lines: 103-110
  excerpt: |
    - ~~A session registry / session concept in `PythonREPLTool`~~ — sessions
      exist only here, keyed by the `session_id` string the caller provides.
    - ~~Queueing at the ceiling~~ — explicitly rejected in brainstorm: reject
      immediately with a clear error.

- path: `sdd/tasks/completed/TASK-1942-repl-worker-pool-lifecycle.md`
  lines: 118-124
  excerpt: |
    - Async-first: eviction/top-up via a background `asyncio.Task` owned by the
      pool; make `shutdown()` cancel it deterministically (no orphan tasks in
      tests).
    - Prewarmed workers are **not** bound to any session until claimed — their
      bootstrap must not depend on session state.
    - TTL clock = time since last completed operation on that worker; store the
      timestamp on release/completion, not on acquire.

- path: `sdd/tasks/completed/TASK-1942-repl-worker-pool-lifecycle.md`
  lines: 215-230
  symbol: `WorkerPool._ensure_started`, `_maintenance_loop`, `_top_up_prewarmed`
  excerpt: |
    - `pool.py`: `WorkerPool` + `WorkerPoolExhaustedError`. Session mapping
      (`session_id -> WorkerHandle`), a background `_maintenance_loop()` task
      (TTL sweep, interval `min(5, max(1, idle_ttl_seconds/10))`) and a
      background `_top_up_prewarmed()` task both started lazily and
      non-blockingly from `_ensure_started()` (called at the top of `acquire()`)
      — deliberately fire-and-forget so the FIRST caller into the pool is never
      made to wait for prewarming; later callers benefit once the background
      task has had time to run. Ceiling (`max_workers` or
      `min(max(4, cpu_count()), 16)`) is checked against **sessions +
      prewarmed spares combined** (total live worker processes), raising

## Notes

- Orphan reaping: `PR_SET_PDEATHSIG(SIGKILL)` set child-side in `worker.main()` (Linux only) plus the `shutdown()` sweep as portable backstop; this protects against a dead parent, not against pools that are never shut down in a live parent (the proposal's problem).
- Crash restart is transparent on the next `acquire()`; the proposal's "limitar reinicios" has a precedent only as a FEAT-500 restart-loop warning (visibility, not a cap).
- The pool already accepts multiple session ids, so stage B ("worker exclusivo por sesión") reuses the existing mapping; what does not exist is a lease/lock spanning a turn, or a pool shared by several tool instances.
- [cross-lane: type=read, intent=verify in pool.py whether release() or operation completion stamps the TTL clock and whether shutdown() awaits the cancelled maintenance/top-up tasks]
[citation-check: stale] sdd/tasks/completed/TASK-1942-repl-worker-pool-lifecycle.md:103-110 — excerpt only partially matches the cited range (excerpt not found (2/4)); treat the quote as paraphrase, path and range exist
[citation-check: stale] sdd/tasks/completed/TASK-1942-repl-worker-pool-lifecycle.md:118-124 — excerpt only partially matches the cited range (excerpt not found (4/7)); treat the quote as paraphrase, path and range exist
