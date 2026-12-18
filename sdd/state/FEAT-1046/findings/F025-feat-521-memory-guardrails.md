---
id: F025
query_id: Q004
type: wiki_query
intent: "Find the FEAT-521 idle/busy detection + memory guardrails spec and what it already guarantees."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FW-004]
parent_id: null
depth: 0
---

# F025 — FEAT-521 and FEAT-500: guarantees the new lifecycle must respect

## Summary

FEAT-521 added a host-side `ProcessObserver` per `WorkerHandle` (asyncio loop started in `start()`), two-stage deadline (SIGINT then SIGKILL) and pool-level host protection: no spawn or prewarm when available memory is below `host_memory_reserve_bytes` (2 GiB), spares evicted first under pressure, bound sessions never. FEAT-500 made readiness explicit (a spare is prewarmed only after `ReadyResponse`) and made every non-`exec` timeout, including `reset`, non-lethal. The proposal's rule "eliminar reservas primero" and "reponer solo si hay capacidad y memoria" restate FEAT-521 G5; its "si falla la limpieza, destruir el proceso" must be added explicitly because a `reset` timeout today leaves the worker alive.

## Citations

- wiki_page: `file:sdd/tasks/index/repl-worker-idle-detection-memory-guardrails.json` (score 1.00); `mem-5bc41334710e` (score 0.99)
  path: `sdd/tasks/index/repl-worker-idle-detection-memory-guardrails.json`

- wiki_page: `file:sdd/specs/repl-worker-idle-detection-memory-guardrails.spec.md` (follow-up page)
  path: `sdd/specs/repl-worker-idle-detection-memory-guardrails.spec.md`
  lines: 158-163
  excerpt: |
    Pool level: `_top_up_prewarmed()` and the spawn branch of `acquire()`
    check `psutil.virtual_memory().available >= host_memory_reserve_bytes`
    (default 2 GiB). Below it, prewarm is skipped (DEBUG log) and `acquire()`
    raises `WorkerPoolExhaustedError` with a memory-pressure message instead
    of spawning. `_maintenance_loop()` additionally kills prewarmed spares
    under pressure (spares first, sessions never) and logs the aggregate RSS

- path: `sdd/specs/repl-worker-idle-detection-memory-guardrails.spec.md`
  lines: 88-92 (start line verified, range approximate)
  excerpt: |
    - Unsolicited worker→host frames on the control pipe (a "heartbeat"
      frame). The pipe is strictly request/response ordered (spec §7 of
      FEAT-500, "drain before write"); observation is host-side only so no
      protocol reordering is possible. A separate status pipe is deferred.

- wiki_page: `file:sdd/specs/bug-workerpool-repl.spec.md` (follow-up page)
  path: `sdd/specs/bug-workerpool-repl.spec.md`
  lines: 57-65 (start line verified, range approximate)
  excerpt: |
    - **G1 — Readiness is explicit.** A worker is only considered *ready*
      after it has finished bootstrapping and said so; no request is ever
      written to a worker that has not signalled readiness, and a spare is
      only counted as *prewarmed* once ready.
    - **G2 — Only the `execute()` deadline kills** (U2, resolved). Timeouts on
      every other request type (`get_var`, `set_var`, `list_vars`,
      `snapshot`, `reset`, `inject_dataframe`, `ping`) are **non-lethal**: the
      caller gets a *messaged* error, the worker stays alive and the session
      namespace is preserved.

- wiki_page: `sym:packages/ai-parrot/src/parrot/tools/repl_worker/observer.py#ProcessObserver.memory_pressure` (score 0.87)
  path: `packages/ai-parrot/src/parrot/tools/repl_worker/observer.py`

- wiki_page: `file:wiki/tools/repl-worker-sandbox.md`
  path: `wiki/tools/repl-worker-sandbox.md`
  lines: 419-427
  excerpt: |
    - Below the reserve, prewarm top-up silently skips (DEBUG log) and
      `acquire()` raises `WorkerPoolExhaustedError` naming the pressure — but
      **only when it would spawn**. An existing live session and consuming an
      already-booted prewarmed spare are never blocked (neither one spawns
      anything new).
    - The maintenance sweep additionally **evicts prewarmed spares** (never
      bound sessions) while under pressure, and logs the pool's aggregate RSS
      (`WorkerPool.memory_summary()`) at INFO every sweep whenever any worker
      is over its own soft limit.

## Notes

- Existing observability to extend: `WorkerPool.memory_summary()` -> `{"workers", "rss_total", "host_available"}`; restart-loop warning (FEAT-500 G5, `_record_restart()`); per-handle verdicts `booting|settled|computing|stalled|unavailable`.
- Each `WorkerHandle` owns two long-lived asyncio tasks (`_drain_stdio()`, `ProcessObserver.run()`): these are among the "tareas residuales" that stage A must create with a clean context and cancel on close.
- An idle worker over the hard RSS limit is already killed and restarted on the next `acquire()` as a crash restart (spec line 154); stage B must decide whether a session worker killed for memory is re-leased or the turn fails.
- FEAT-521 non-goal: no guardrails for `execution_mode="inprocess"`; a shared per-agent pool design should state how the in-process hatch behaves under `PYTHON_REPL_POOL_SCOPE=agent`.
- Host memory reserve already caps available memory by cgroup v2 `memory.max - memory.current`, which is the per-pod budget primitive the proposal asks for (per process, not per agent).
