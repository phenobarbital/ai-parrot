---
id: FEAT-1046
title: REPL worker pool lifecycle — deterministic per-turn close, then one pool per agent with session-exclusive workers
slug: repl-worker-pool-lifecycle-redesign
type: feature
mode: enrichment
status: review
source:
  kind: file
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-18
  summary_oneline: REPL pools — per-turn close (A), then per-agent pool with session-exclusive worker and one prewarmed spare (B)
overall_confidence: medium
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [repl-worker, worker-pool, pandas-agent, memory, session-isolation, lifecycle]
research_state: sdd/state/FEAT-1046/
created: 2026-12-18
updated: 2026-12-18
---

# FEAT-1046 — REPL worker pool lifecycle: deterministic per-turn close, then one pool per agent

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `file: navigator-agent-server/sdd/proposals/repl-worker-pool-lifecycle.proposal.md` (consumer repository, branch `verizon-analyst`)
> **Audit**: [`sdd/state/FEAT-1046/`](../state/FEAT-1046/)

---

## 0. Origin

The request is a finished two-stage proposal written in the consumer repository
(navigator-agent-server) after profiling VerizonAnalyst on ai-parrot 3.0.2. It is preserved
in full at `sdd/state/FEAT-1046/source.md`; its relative links (pod report, memory profile,
48 + 21 JSONL samples, profiler and benchmark scripts) resolve against that repository,
not this one. Its opening decision, verbatim:

> **Cerrar ahora los pools privados al terminar su turno. Introducir después un pool acotado por agente lógico y proceso servidor, con un worker exclusivo por sesión que use el REPL y una sola reserva limpia por pool.** Activar la segunda etapa en VerizonAnalyst cuando supere las pruebas de aislamiento, memoria y concurrencia. Mantener el modo privado corregido como vía de reversión.
> 
> El objetivo es que el número de procesos, tareas y referencias a datos dependa de las sesiones vigentes y de límites explícitos. Hoy crece con el historial de consultas. La corrección pertenece a ai-parrot y ai-parrot-server. [VerizonAnalyst](../../agents/verizon_analyst.py) será el primer consumidor. Se conserva el aislamiento en proceso hijo, la caché autorizada del catálogo y el contrato público de ejecución del REPL.

The requester's summary of the document: stage A is the immediate correction (deterministic
close of private pools, no residual tasks, DataFrame references released); stage B is the
redesign (one pool per agent and server process, one prewarmed spare, one exclusive worker per
active session). It carries the evidence tables, the ai-parrot components to change, the full
lifecycle, an initial configuration, observability, seven acceptance criteria (AC1–AC7), rollout
and rollback. The requester reports nine links validated and the figures checked against 69
recorded samples.

**Initial signals** (extracted, not interpreted):
- Verbs: "cerrar", "introducir", "registrar", "desvincular" — a fix (A) followed by a redesign (B)
- Named entities: `_bind_session_datasets`, `_catalog_snapshot_operation`, `create_session_clone`, `_acquire_worker_pool`, `WorkerPool`, `handle.py`, `transport.py`, `PYTHON_REPL_PREWARM_WORKERS`, `PYTHON_REPL_POOL_SCOPE` (new)
- Components / labels: ai-parrot, ai-parrot-server; first consumer VerizonAnalyst
- Acceptance criteria provided: yes — 7

---

## 1. Synthesis Summary

Every PandasAgent request creates a REPL clone in `_bind_session_datasets`, and the clone lazily
builds a private `WorkerPool` in `PythonREPLTool._acquire_worker_pool`; nothing ever shuts that
pool down, because the tool has no close hook and `turn_scope` is a synchronous `ExitStack`.
Stage A adds that close on both creation paths (the handler and the direct-call branch of
`_catalog_snapshot_operation`), gives clones a copied config with zero spares, unbinds the
DatasetManager hooks that still point at the discarded clone, and creates the pool's and handle's
long-lived tasks with a clean context. Stage B replaces per-turn pools with one app-owned pool per
agent and server process, leasing a session-exclusive worker for the whole REPL turn and keeping at
most one prewarmed spare, behind a new `PYTHON_REPL_POOL_SCOPE` selector with per-agent overrides.
The research confirms every intervention point the source names and finds that part of stage A
(idle-spare eviction and the `PYTHON_REPL_*` settings) is already on `dev`, unreleased. Both stages
go into one spec, stage A tasks first; the recommendation is `/sdd-spec FEAT-1046`.

---

## 2. Codebase Findings

> All entries in this section are grounded in the research findings persisted
> at `sdd/state/FEAT-1046/findings/`. Each cites the finding ID(s) that justify
> its inclusion. **No fabricated paths or symbols.**

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `packages/ai-parrot-server/src/parrot/handlers/agent.py` | `_bind_session_datasets` | 1582-1667 | per-request binding: creates the REPL clone on a sync ExitStack (turn_scope) and wires DatasetManager callbacks to it; nothing closes the clone's pool | F005, F006, F026 |
| 2 | `packages/ai-parrot-server/src/parrot/handlers/agent.py` | `post (turn_scope.close)` | 2754-3046 | single turn_scope created at 2754 and closed at 3046; covers JSON, inline-awaited stream and HITL resume — the one place a turn-end async close hooks in | F005, F006 |
| 3 | `packages/ai-parrot/src/parrot/bots/data.py` | `_catalog_snapshot_operation` | 938-972 | direct-call path: creates a clone only when no session manager is bound; its finally releases snapshots but not the clone's pool | F007, F008 |
| 4 | `packages/ai-parrot/src/parrot/tools/pythonpandas.py` | `PythonPandasTool.create_session_clone` | 250-345 | clone factory: fresh _session_id and _worker_pool=None, shares _repl_executor and the same _worker_config object by reference | F003, F004, F024 |
| 5 | `packages/ai-parrot/src/parrot/tools/pythonrepl.py` | `PythonREPLTool._acquire_worker_pool` | 928-959 | lazy creation of the instance-private WorkerPool; no close/aclose/cleanup exists on the tool and _repl_executor is never shut down | F002 |
| 6 | `packages/ai-parrot/src/parrot/tools/pythonrepl.py` | `default_worker_config` | 112-136 | builds WorkerConfig from PYTHON_REPL_MAX_WORKERS / PREWARM_WORKERS / IDLE_TTL_SECONDS (added by 0df3794ff5, absent in 3.0.2) | F002, F019 |
| 7 | `packages/ai-parrot/src/parrot/tools/pythonrepl.py` | `PythonREPLTool._worker_session` | 1059-1065 | per-operation acquire/release pairing; the place a turn-long lease replaces per-operation release in agent scope | F002 |
| 8 | `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` | `WorkerPool._ensure_started` | 226-238 | lazy start inside the first acquire(); maintenance and top-up tasks created without context=, inheriting the request context | F001, F023 |
| 9 | `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` | `WorkerPool.acquire (ceiling)` | 542-605 | session->worker mapping, immediate WorkerPoolExhaustedError at the ceiling, spawn awaited under the pool lock, top-up after every acquire | F001, F023 |
| 10 | `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` | `WorkerPool.release` | 613-615 | stamps _last_active/_last_used; no lease count, so TTL cannot distinguish an active borrow from an idle session | F001 |
| 11 | `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` | `WorkerPool._evict_idle` | 376-388 | TTL sweep for session workers and (since ccbd738fda) idle spares; kills processes only, never the maintenance task | F001 |
| 12 | `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` | `WorkerPool.shutdown (kill all)` | 634-656 | idempotent teardown without deadline or closing state; acquire() after shutdown restarts the pool | F001 |
| 13 | `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` | `WorkerHandle.start (Popen + fd handover)` | 324-384 | spawn: pipes, Popen, four background tasks created in the caller's context; fds not closed if Popen raises (hypothesis) | F009, F001 |
| 14 | `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` | `WorkerHandle.kill (process + tasks)` | 1229-1270 | SIGKILL + wait, cancels handle tasks, closes pipes and owned executors | F009, F016 |
| 15 | `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` | `WorkerHandle.reset` | 1187-1190 | in-worker namespace reset (same PID) — the primitive stage B uses for a new turn of the same session | F009, F029 |
| 16 | `packages/ai-parrot/src/parrot/tools/repl_worker/transport.py` | `encode_dataframe (shm create + fill)` | 153-167 | host-owned SharedMemory block per DataFrame; unlink issued by WorkerHandle.inject_dataframe in a shielded finally | F010 |
| 17 | `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py` | `WorkerConfig (limits + lifecycle)` | 860-899 | Pydantic config (max_workers, idle_ttl_seconds, prewarm_pool_size, memory guardrails); no scope, wait-timeout, drain-deadline or global-budget field | F011, F002 |
| 18 | `packages/ai-parrot/src/parrot/conf.py` | `PYTHON_REPL_PREWARM_WORKERS` | 438-440 | process-global REPL settings (fallbacks: max 0=auto, prewarm 2, TTL 1800 s); PYTHON_REPL_POOL_SCOPE does not exist | F002 |
| 19 | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | `set_repl_locals_getter` | 1337-1349 | single-slot strong references (on_change, repl_locals_getter) that keep the last discarded clone alive; no clear-if-current API | F015, F006 |
| 20 | `packages/ai-parrot-server/src/parrot/manager/manager.py` | `_cleanup_all_bots` | 2083-2127 | app on_cleanup chain running each bot.cleanup() under BOT_CLEANUP_TIMEOUT — the lifecycle a per-agent pool registry attaches to | F014, F028 |
| 21 | `packages/ai-parrot-server/src/parrot/manager/manager.py` | `invalidate_user_bot` | 1542-1549 | closest existing per-session invalidation primitive; no logout/expiry hook exists in ai-parrot-server | F014 |
| 22 | `packages/ai-parrot/tests/repl_worker/test_pool.py` | `worker_config fixture` | 37-52 | real-subprocess pool tests with real sleeps; no controlled clock, no task-count or context assertions | F013, F012 |
| 23 | `wiki/tools/repl-worker-sandbox.md` | — | 60-71 | operator doc stating "one worker per tool instance" and "no automatic in-process fallback"; must be updated by the feature | F027, F022 |

### 2.2 Constraints Discovered

- Stage A.1 is already on dev but not in 3.0.2: idle-spare eviction (ccbd738fda) and the PYTHON_REPL_* settings + default_worker_config (0df3794ff5); between 3.0.2 and origin/dev only pythonrepl.py and repl_worker/pool.py differ on the REPL side.
  *Implication*: A.1 reduces to a release plus the per-clone zero-prewarm override; PYTHON_REPL_PREWARM_WORKERS=0 has no effect on a 3.0.2 image.
  *Evidence*: F001, F002, F019

- A clone shares the source tool's _worker_config object and _repl_executor by reference.
  *Implication*: Zero spares for clones requires a copied WorkerConfig; a turn-end close must never shut the borrowed executor down.
  *Evidence*: F004, F003

- No production code ever calls WorkerPool.shutdown() for a REPL tool, and the tool has no close hook; the maintenance task therefore outlives every per-turn pool.
  *Implication*: The tool-level async close is net-new API; tests currently shut pools down by hand through _worker_pool.
  *Evidence*: F002, F001, F024

- turn_scope is a synchronous contextlib.ExitStack closed in a nested finally of post(); HITL resume and inline-awaited streaming already share it.
  *Implication*: One async-aware close point covers all three response shapes, but it runs under cancellation too and needs shielding plus a deadline; mocked tools in test_agent_uploads.py must tolerate the awaited close.
  *Evidence*: F005, F006, F026

- _catalog_snapshot_operation already skips the clone when a session manager is bound (outer owner respected); only its direct-call branch owns a clone and lacks a close.
  *Implication*: The shared turn manager only has to add the close to the else-branch; the asynccontextmanager finally can await it.
  *Evidence*: F008, F007

- The session DatasetManager holds strong references to the last clone through the on_change lambda (which also captures the handler) and clone.snapshot; DatasetManager exposes setters only.
  *Implication*: Stage A.4 needs a small clear-if-current API or a retained callable for identity comparison.
  *Evidence*: F006, F015

- TASK-1942/FEAT-380 fixed immediate rejection at the ceiling (queueing explicitly rejected) and one pool per tool instance; FEAT-380 G8 forbids silent in-process fallback.
  *Implication*: Immediate rejection at the ceiling is kept (U3); the shared per-agent pool is the one deliberate contract change to record in the spec; the no-fallback rule stays.
  *Evidence*: F023, F029, F027

- FEAT-500 made every non-exec timeout non-lethal, including reset; FEAT-521 evicts spares first under memory pressure and refuses to spawn below the 2 GiB host reserve.
  *Implication*: "Destroy the worker if reset fails" must be implemented explicitly; spare-first eviction and memory-gated replenishment already exist.
  *Evidence*: F025, F011

- WorkerHandle.reset() is an in-worker namespace reset, while the tool-level reset path kills and re-acquires; reset does not clear modules, files, threads or native state.
  *Implication*: Same-PID reuse across turns of one session is feasible through the handle; isolation between sessions must rely on never re-leasing a used worker.
  *Evidence*: F009, F002, F029

- The ceiling counts sessions + ready spares only; a booting spare is re-checked after boot and retiring workers are not counted; acquire() awaits the spawn inside the pool lock.
  *Implication*: The proposal's budget accounting (starting and retiring processes, slot reserved before spawn, no global lock during I/O) is new pool logic.
  *Evidence*: F001

- BotManager runs bot.cleanup() under BOT_CLEANUP_TIMEOUT (20 s) and cancels on timeout; temporary per-user bot instances are not in _bots; no server-side logout/session-expiry hook exists in ai-parrot-server.
  *Implication*: The registry needs its own forced-kill path within the cleanup budget, a lease model for temporary instances, and idle TTL as the de-facto session-end signal unless a hook is added.
  *Evidence*: F014, F028

- repl_worker has no metrics; the only surfaces are memory_summary(), restart_count() and logs, and the ready log reports worker-side bootstrap_ms.
  *Implication*: All section-C observability is net-new, including parent-side spawn-to-ready timing.
  *Evidence*: F001

- Pool tests use real subprocesses and real sleeps; no injectable clock exists and no handler test drives post() through streaming/cancellation while asserting REPL resources.
  *Implication*: AC1/AC5 require new test infrastructure (clock seam, task/weakref assertions, handler-level lifecycle tests).
  *Evidence*: F013, F017, F012

- A different class named WorkerPool exists in ai-parrot-server services/agent_service.py.
  *Implication*: Name the new registry/lease types to avoid the collision.
  *Evidence*: F002, F005

### 2.3 Recent History (Relevant)

| Commit | When | Author | Message | Touched files |
|--------|------|--------|---------|---------------|
| `0df3794ff5` | 2026-12-17 | Jesus Lara | feat(conf): settings to cut the startup memory of an agent server | `conf.py`, `tools/pythonrepl.py` (`default_worker_config`), `docs/config.md`, new `tests/unit/test_startup_memory_settings.py` |
| `ccbd738fda` | 2026-12-17 | Jesus Lara | fix(repl-worker): evict the prewarmed spares of an idle pool | `tools/repl_worker/pool.py`, `tests/repl_worker/test_pool.py` |
| `5afc5acd70` | 2026-12-16 | Jesus Lara | feat(shared-catalog-dataset-snapshots): TASK-6524 — bind scoped agents and pin direct and streamed operations | `bots/data.py` (direct-call clone) |
| `dce2ce32cc` | 2026-12-04 | Jesus Lara | fix(agenttalk-dataset-context-profiles): request-local session REPL and fail-closed dataset policy | `tools/pythonpandas.py` |
| `bb16d6210e` | 2026-12-04 | Jesus Lara | fix(agenttalk-dataset-context-profiles): isolate dataset contexts in tools, REPL, PBAC and sessions | `handlers/agent.py` (`_bind_session_datasets` introduced) |
| `cda8a07e6f` | 2026-11-11 | Jesus | fix(repl-executor-default-size): auto-size PythonREPLTool executor | `tools/pythonrepl.py` |
| `8ac4b79e33` | 2026-09-03 | Jesus Lara | feat(repl-worker-idle-detection-memory-guardrails): TASK-2779 — host memory reserve and pressure eviction in WorkerPool | `tools/repl_worker/pool.py` |

Between tag 3.0.2 (`08cf528d9d`) and `origin/dev`, the only REPL files that differ under
`parrot/tools/` are `pythonrepl.py` and `repl_worker/pool.py`; `pythonpandas.py`, `handle.py`,
`transport.py` and `protocol.py` are identical (F019). `bots/data.py` and `handlers/agent.py`
were not diffed against 3.0.2. The request-local clone dates from 2026-12-04, which is why
production shows one clone and one private pool per request (F020). *Evidence*: F001, F002, F018–F021.

### 2.4 Deltas against the source document

Where the code or a decision taken here differs from what the source states:

- **Stage A.1 is already implemented on `dev`**, not in 3.0.2: idle-spare eviction and the reading of the prewarm setting. What remains is the release and the per-clone zero-prewarm override. The code fallback for `PYTHON_REPL_PREWARM_WORKERS` is still 2. (F001, F002, F019)
- **Resume paths need no separate registration**: the HITL-resume branch already binds through the same `turn_scope`. (F005, F006)
- **`_catalog_snapshot_operation` already respects an outer owner**: it creates a clone only when no session manager is bound. (F008)
- **No waiting at the ceiling** (decision U3): the source's "rechazar o esperar con plazo acotado" becomes immediate rejection, and its AC3 clause "la espera termina dentro del plazo configurado" must be rewritten accordingly. (F023)
- **`acquire()` awaits the spawn inside the pool lock** and the ceiling counts neither booting spares nor retiring workers, so the source's budget rules are new pool logic, not a tightening of existing accounting. (F001)
- **A `reset` timeout is non-lethal today** (FEAT-500), so "destroy the worker if cleanup fails" is new behaviour. (F025)
- **No session-end signal exists in ai-parrot-server**; logout and expiry live in navigator-auth / navigator-session. (F014)

---

## 3. Probable Scope

One spec, two ordered stages (decision U1). Stage A must be releasable on its own and stays as
the rollback mode (`PYTHON_REPL_POOL_SCOPE=turn`).

### What's New

- **Idempotent async close on PythonREPLTool (shuts down an owned, already-created pool; never creates one; leaves a borrowed executor alone; no-op for inprocess mode).** *If not built*: A.2/AC1: per-turn pools, their maintenance task and workers keep accumulating with query history.
- **Turn-scoped async owner shared by the handler path and the direct-call path (async-aware turn scope with shielded, deadline-bounded close and forced-kill escalation).** *If not built*: A.2–A.3: cleanup is skipped or cancelled on error, timeout, stream abandon and client disconnect.
- **Per-clone WorkerConfig copy with prewarm_pool_size=0 in turn scope.** *If not built*: A.1: every private clone still boots two spares (~350 MiB per REPL turn) that are never used.
- **DatasetManager clear-if-current for on_change / repl_locals_getter.** *If not built*: A.4/AC1: the session manager keeps the discarded clone, its snapshots and DataFrames alive until the next turn.
- **Clean-context creation for the six long-lived task sites (2 in pool.py, 4 in handle.py).** *If not built*: A.5/AC5: maintenance/observer tasks pin the request, clone and DatasetManager of the turn that started them.
- **App-lifecycle-owned pool registry: one pool per logical agent and server process, serialized creation, leases for temporary per-user instances, closing state, drain with deadline.** *If not built*: B/AC2: process and task counts stay proportional to turns; no single owner can drain pools on reload or shutdown.
- **Session-exclusive worker lease spanning the REPL turn, keyed by a server-resolved identity (agent, tenant, user, authorized session), with reset + re-seed between turns and destroy-on-doubt.** *If not built*: B/AC4: no safe reuse across turns of a session; either cold start every turn or risk cross-identity state.
- **Budget accounting in the pool: starting and retiring workers counted, slot reserved before spawn and returned on every error path, session priority over a spare for the last slot, per-process global budget (rejection at the ceiling stays immediate).** *If not built*: B/AC3, AC6: bursts exceed the limit or lose slots on failed spawns; several agents multiply the pod limit.
- **PYTHON_REPL_POOL_SCOPE (turn | agent) as the global default, with per-agent overrides through agent class attributes / constructor kwargs (scope, max workers, idle TTL, prewarm) and effective values plus provenance logged at startup.** *If not built*: C: no canary/rollback switch; a Verizon-specific value would change every agent in the process.
- **Pool observability: per-agent counters for pools, tasks, workers by state, leases, waits, cold starts, spare hits, reuse, close reasons, restarts, and parent-side timings.** *If not built*: C/AC7: the staging soak and the alerts (limit exceeded, ownerless children, private resources outliving cleanup) cannot be evaluated.
- **Test seams: injectable monotonic clock for the pool, task/weakref assertions, handler-level stream/cancel lifecycle tests.** *If not built*: AC1, AC5, AC6 call for controlled-clock unit tests and handler tests that have no precedent in the suite.
- **HTTP session-end hook (logout / expiry / permission revocation) calling registry invalidation; all other channels rely on idle TTL.** *If not built*: B/AC5: an HTTP session's worker survives logout until the TTL sweep; revocation cannot stop its operations.

### What Changes

- **`packages/ai-parrot-server/src/parrot/handlers/agent.py`**::`_bind_session_datasets` — register the clone close on an async-aware turn scope; keep the on_change callable for identity-checked unbinding  *Evidence*: F005, F006
- **`packages/ai-parrot/src/parrot/bots/data.py`**::`_catalog_snapshot_operation` — close the clone owned by the direct-call branch in the existing finally; reuse the same turn owner  *Evidence*: F008
- **`packages/ai-parrot/src/parrot/tools/pythonpandas.py`**::`PythonPandasTool.create_session_clone` — copy WorkerConfig (prewarm 0 in turn scope); separate clone identity from stable session identity; borrow a pool in agent scope  *Evidence*: F004
- **`packages/ai-parrot/src/parrot/tools/pythonrepl.py`**::`PythonREPLTool._acquire_worker_pool` — explicit owned-vs-borrowed pool acquisition, lazy creation kept; add the async close  *Evidence*: F002
- **`packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`**::`WorkerPool._ensure_started` — clean-context tasks; eager start outside request context in agent scope; closing state; lease-aware TTL; budget accounting (ceiling still rejects immediately)  *Evidence*: F001
- **`packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`**::`WorkerHandle.start (Popen + fd handover)` — clean-context tasks; verify fd cleanup on spawn failure; destroy on failed reset  *Evidence*: F009
- **`packages/ai-parrot/src/parrot/tools/repl_worker/transport.py`**::`encode_dataframe (shm create + fill)` — verify (and fix if confirmed) the shm block lost when the caller is cancelled during encode  *Evidence*: F010
- **`packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py`**::`WorkerConfig (limits + lifecycle)` — new field for the drain/close deadline; per-agent overrides arrive as a WorkerConfig built from agent attributes  *Evidence*: F011
- **`packages/ai-parrot/src/parrot/conf.py`**::`PYTHON_REPL_PREWARM_WORKERS` — add PYTHON_REPL_POOL_SCOPE; update the "every chat session owns a pool" comment  *Evidence*: F002
- **`packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`**::`set_repl_locals_getter` — add clear-if-current for both hook slots  *Evidence*: F015
- **`packages/ai-parrot-server/src/parrot/manager/manager.py`**::`_cleanup_all_bots` — own/drain the pool registry in the app lifecycle; lease path for temporary instances; session invalidation entry point  *Evidence*: F014, F028
- **`wiki/tools/repl-worker-sandbox.md`** — document the ownership model, scope selector and the three conf keys  *Evidence*: F027

### What's Untouched (Non-Goals)

- Child-process isolation, the static sanitizer gate and the public REPL execution contract (FEAT-380 G5–G8)
- The authorized catalog snapshot cache
- FEAT-521 memory guardrails (host reserve, spare-first pressure eviction, observer verdicts) — reused, not redesigned
- execution_mode="inprocess" behaviour (close is a no-op there)
- Fargate resizing (source non-goal)
- Deferred: Graceful (SIGTERM/exit-request) worker retirement — Every retirement is already SIGKILL + wait and the source only asks for escalation to forced termination; build it if workers gain state that must be flushed.
- Deferred: Namespace persistence or worker affinity across replicas — The source excludes it and accepts a cold start per process; build it only if cross-replica latency becomes a requirement.
- Deferred: Bounded wait (queue) at the worker ceiling — Decided against in U3: immediate rejection stays. Reconsider if the staging soak (AC7) shows rejections under bursts that a short wait would absorb.
- Deferred: Session-end hooks for non-HTTP channels (Telegram, Slack, Teams, voice) — U2 limits hooks to HTTP in this feature; build per channel when a channel exposes a session-end event and TTL proves too slow.

### Patterns to Follow

- FEAT-114 cleanup chain: BotManager on_cleanup -> bot.cleanup() bounded by BOT_CLEANUP_TIMEOUT, idempotent, exception-isolated  *Evidence*: F028, F014
- "Read the existing reference, never create" close idiom already used by _worker_session finally  *Evidence*: F002
- Shielded finally for resource release (inject_dataframe shm unlink)  *Evidence*: F010
- Monkeypatched pool_module._effective_host_available_bytes for memory-pressure tests; real-subprocess fixtures in test_pool.py  *Evidence*: F013
- Lease/TTL sweep that skips entries with active leases (Studio cache)  *Evidence*: F014

### Integration Risks

- **Detached SSE stream may outlive post(): turn_scope would close before the last REPL consumer**: worker killed mid-stream or leak if the close is skipped; needs a code read of _handle_stream_response past the detach event before the spec fixes the close point  *Evidence*: F006
- **Awaited close inside a nested finally runs under cancellation and inside BOT_CLEANUP_TIMEOUT**: a cancelled or timed-out drain leaves children alive; requires shield + deadline + forced kill and its own budget  *Evidence*: F006, F014
- **Shared _repl_executor is sized for one pool (ceiling + prewarm threads)**: agent scope changes what that sum means; undersized executor starves blocking pipe readers  *Evidence*: F002, F004, F021
- **Session identity: the pool keys on a caller-supplied string and the handler already holds a per-agent HTTP request lock**: a client-supplied session id alone would cross tenants; the turn lock must be reconciled with the existing request lock  *Evidence*: F023, F026
- **Clone/manager binding was reworked three times in the two weeks before 3.0.2**: stage B touches the same isolation code; the tests from those commits are the regression net  *Evidence*: F021, F020
- **Consumer list and absence of PYTHON_REPL_POOL_SCOPE come from capped greps**: another create_session_clone consumer could be missed; re-probe scoped to packages/*/src at spec time  *Evidence*: F005, F002
- **The HTTP session-end event lives in navigator-auth / navigator-session, outside this repo**: the hook chosen in U2 needs a spec-time probe of those packages for a logout/expiry signal; if none is exposed, HTTP falls back to TTL plus the explicit invalidation entry point  *Evidence*: F014

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | No close path exists for a REPL tool's pool: no tool-level close and no production caller of WorkerPool.shutdown(). | F002, F024 | high | Zero-match greps over both tool files plus a cross-package grep; a test shuts pools down by hand. |
| C2 | Each request (and each direct call without a bound manager) creates a clone that lazily owns a private pool. | F006, F008, F004 | high | Read of both creation sites and of create_session_clone. |
| C3 | Pool and handle tasks are created without an explicit context, so the maintenance task keeps the starting turn's contextvars alive until shutdown(). | F001 | medium | create_task sites read directly; the retention itself is inferred from asyncio semantics and matches the source's measurement, not reproduced here. |
| C4 | Idle-spare eviction and the PYTHON_REPL_* settings are on dev and absent from 3.0.2. | F001, F002, F019 | high | Commit diffs and the 3.0.2..origin/dev stat. |
| C5 | A clone shares _worker_config by reference, so zero prewarm per clone needs a config copy. | F004 | high | Direct read of the clone body. |
| C6 | One close point at turn_scope.close() covers JSON, stream and HITL-resume responses. | F005, F006 | medium | Call sites and the inline-awaited stream were read; the detached-SSE path past line 3790 was not. |
| C7 | The DatasetManager retains the discarded clone through two strongly-held hook slots with no clear API. | F006, F015 | medium | Handler wiring read directly; "no clear method" rests on a grep of dataset_manager/tool.py, not a read. |
| C8 | The pool has no closing state, no lease count and no wait queue; acquire() after shutdown() restarts it. | F001, F023 | high | pool.py read in full; matches the TASK-1942 contract. |
| C9 | Same-PID reuse across turns is supported by WorkerHandle.reset(); a reset timeout does not kill the worker today. | F009, F025, F029 | medium | reset() read; non-lethal timeout comes from the FEAT-500 spec, and FEAT-380 text is ambiguous about reset semantics. |
| C10 | The BotManager cleanup chain is the right owner for a per-agent registry and no server-side session-end hook exists in ai-parrot-server. | F014, F028 | medium | Hook registration read; the session-end absence comes from a capped grep and wiki silence. |
| C11 | repl_worker has no metrics today. | F001 | high | Zero-match grep over the package; pool.py read in full. |
| C12 | fds leak if Popen raises, and a shm block is orphaned if the caller is cancelled during encode. | F009, F010 | low | Hypotheses from partial reads; neither was reproduced. |
| C13 | create_session_clone has exactly two production consumers (handler and data bot) and PYTHON_REPL_POOL_SCOPE does not exist. | F005, F002 | medium | Both greps hit their output caps. |
| C14 | The source's numbers (≈340 MiB per REPL turn in 3.0.2, 2.07 s spare boot, 7.84 ms same-PID turns) hold. | — | low | Measured in navigator-agent-server; not re-run here. Code facts (prewarm 2, lazy start, no shutdown) are consistent with them. |

Distribution: **6** high, **6** medium, **2** low.

The two low claims do not carry the conclusion: C12 is a pair of leak hypotheses to reproduce
under AC6, and C14 records that the source's measurements were taken in the consumer repository
and were not re-run here. Overall confidence is medium because the scope of stage B rests on
medium claims (C3, C6, C9, C10).

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **How should stages A and B be delivered: one feature with A tasks first, two separate specs, or A as a hotfix onto main for a 3.0.x patch?** — *Resolved*: One spec, stage A tasks first (single feature, single branch).
  *Resolves claims*: C4
- [x] **What represents session end for the registry in v1: idle TTL plus an explicit invalidation API only, or a logout/expiry hook from navigator-auth/navigator-session wired in this feature?** — *Resolved*: Per channel: HTTP through a session-end hook; every other channel through idle TTL.
  *Resolves claims*: C10
- [x] **At the ceiling in agent scope, do we accept the contract change from immediate rejection (TASK-1942) to a bounded wait?** — *Resolved*: No — keep the immediate WorkerPoolExhaustedError at the ceiling in both scopes (TASK-1942 contract stays).
  *Resolves claims*: C8
- [x] **Where do per-agent pool settings (scope, max workers, TTL, prewarm) come from, given today's keys are process-global?** — *Resolved*: Agent attributes: class attributes / constructor kwargs that override the global conf.
  *Resolves claims*: C13

### Unresolved (defer to spec / implementation)

These are answerable by reading code, not by the requester; `/sdd-spec` should run them as probes:

- [ ] **Can a detached SSE stream outlive `post()`?** `_handle_stream_response` was not read past `agent.py:3790`; the answer fixes where the turn-end close runs. — *Owner*: spec
  *Blocks claims*: C6
- [ ] **Which navigator-auth / navigator-session event does the HTTP session-end hook subscribe to?** If none is exposed, HTTP falls back to TTL plus the explicit invalidation entry point. — *Owner*: spec
  *Blocks claims*: C10
- [ ] **Is the consumer list complete?** Re-run the `create_session_clone` and `PYTHON_REPL_` greps scoped to `packages/*/src` without output caps. — *Owner*: spec
  *Blocks claims*: C13
- [ ] **Where does a temporary per-user agent instance borrow and return its lease?** Read `AbstractBot.cleanup` and the scoped-bot lifecycle (`BotManager._scoped`). — *Owner*: spec
  *Blocks claims*: C10
- [ ] **Do the two leak hypotheses reproduce?** fds when `Popen` raises; shm block when the caller is cancelled during `encode_dataframe`. — *Owner*: implementation (AC6)
  *Blocks claims*: C12

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-1046`** — *Rationale*: the architectural fork (per-turn vs per-agent pool) is already
decided and measured by the source, every intervention point is localized (C1, C2, C4, C5, C8), and
the four requester decisions are taken; what remains are spec-time probes.

### Alternatives

- **`/sdd-brainstorm FEAT-1046`** — if the per-agent registry design (ownership in core vs BotManager, lease model for temporary instances) should be explored as options before committing to one.
- **`/sdd-task FEAT-1046`** — not suitable: the change spans two packages and a new lifecycle owner.
- **Manual review** — not needed: research was not truncated.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-1046/state.json` |
| Source (raw) | `sdd/state/FEAT-1046/source.md` |
| Research plan | `sdd/state/FEAT-1046/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-1046/findings/F001-*.md` … `F029-*.md` |
| Lane originals | `sdd/state/FEAT-1046/findings/.audit/` (36 files: FC, FG, FW) |
| Synthesis (JSON) | `sdd/state/FEAT-1046/synthesis.json` |

**Budget consumed**:
- Files read: 21 / 40
- Grep calls: 23 / 25
- Git calls: 10 / 10
- Wall time: 594 s / 300 s
- Truncated: **no** (all 35 queries executed)

**Deviations from the procedure**, recorded in `state.json` → `errors`:
- The codebase lane ran 593 s against a 255 s lane limit. It finished all 22 queries, so its findings were kept instead of re-running the lane sequentially.
- Three greps hit their output caps (Q019, Q023, Q027); claims resting on them are graded medium (C10, C13).
- The citation probe ran as a deterministic script over 219 citations (216 verified, 3 document quotes that only partially match their cited range and are tagged `[citation-check: stale]` in F023 and F027), not through `sdd-contract-probe` agents.
- The research ran id-less under `sdd/state/.intake/`; FEAT-1046 was reserved through `parrot sdd ids reserve` before rendering.
- The optional expert consult (§4e) was not run.

**Mode determination**: `auto` → resolved to `enrichment` (the source is a designed change; its stage A is fix-shaped but arrives with the cause already established).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Jesus Lara + Claude Code (research lanes: 3 general-purpose subagents) |
