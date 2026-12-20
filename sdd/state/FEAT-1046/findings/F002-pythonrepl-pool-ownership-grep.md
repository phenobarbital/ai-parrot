---
id: F002
query_id: Q011, Q012, Q023, Q042
type: grep
intent: "Locate pool acquisition, ownership and close paths in the REPL tool."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-002, FC-003, FC-014, FG-003]
parent_id: null
depth: 1
---

# F002 — pythonrepl.py: pool creation/ownership matches and absence of any close path

## Summary

(FC-002) 35 matches. `PythonREPLTool.__init__` builds a dedicated `ThreadPoolExecutor` (`_repl_executor`, line 328) and sets `_worker_pool = None` (347); `_acquire_worker_pool()` (928) lazily builds the instance's private `WorkerPool` with that executor (947-959); `_worker_session()` releases via `pool.release()` (1063-1065). The alternation `async def (close|aclose|cleanup|shutdown)` matched NOTHING. Follow-up grep `shutdown|def close|__del__|cleanup|aclose` over pythonrepl.py + pythonpandas.py also returned zero matches, and a cross-package grep (`_worker_pool\b|_repl_executor|pool\.shutdown\(` under packages/ai-parrot/src, ai-parrot-server/src, ai-parrot-tools/src, excluding repl_worker/) found no production caller of `WorkerPool.shutdown()` for a REPL tool and no shutdown of `_repl_executor`.

(FC-003) `default_worker_config()` (112-136) builds a `WorkerConfig` from `parrot.conf` (`PYTHON_REPL_MAX_WORKERS`, `PYTHON_REPL_PREWARM_WORKERS`, `PYTHON_REPL_IDLE_TTL_SECONDS`) and is used only when the tool is constructed without `worker_config`. `__init__` sizes `_repl_executor` as `_effective_ceiling(cfg) + cfg.prewarm_pool_size` threads and assigns a per-instance `_session_id = pythonrepl-<uuid4>`; 'this tool instance IS the session'. `_acquire_worker_pool()` creates the private pool on first use and only ever serves that one session id. `_get_worker_handle()` implements reset as kill + re-acquire; `_worker_session()` pairs every operation with `pool.release()` in `finally`, reading `self._worker_pool` without creating it. No method closes the pool or the executor.

(FC-014) The grep (non-test, non-md files; 200 lines returned, cap 200 - CAP HIT, so absence claims below are weaker and need a spec-time probe) shows these `PYTHON_REPL_*` names: PYTHON_REPL_EXECUTION_MODE, PYTHON_REPL_IDLE_TTL_SECONDS, PYTHON_REPL_MAX_WORKERS, PYTHON_REPL_PREWARM_WORKERS. The three pool settings are module-level constants in `parrot/conf.py` (438-440) with fallbacks max=0 (auto), prewarm=2, idle TTL=1800 s, consumed by `default_worker_config()` (pythonrepl.py:128-135). `WorkerConfig` defaults mirror them (protocol.py:864-866). `PYTHON_REPL_EXECUTION_MODE` is read in `resolve_execution_mode` (pythonrepl.py:103). `PYTHON_REPL_POOL_SCOPE` does not appear in the results: it is new. The data agent forwards `python_repl_executor_max_workers` to the tool (data.py:1324).

(FG-003) `0df3794ff5` (2026-12-17, Jesus Lara) changes 11 files, +426/-23. For the REPL it adds three settings to `parrot/conf.py`: `PYTHON_REPL_MAX_WORKERS` (int, default 0 = auto from CPU count), `PYTHON_REPL_PREWARM_WORKERS` (int, default 2) and `PYTHON_REPL_IDLE_TTL_SECONDS` (int, default 1800). They are read in one place, the new `default_worker_config()` in `pythonrepl.py`, which `PythonREPLTool.__init__` calls only when `worker_config is None`. The settings do not exist at tag 3.0.2, so `PYTHON_REPL_PREWARM_WORKERS=0` in an env file has no effect on a 3.0.2 image. The other settings in the commit (`PARROT_INJECTION_DETECTION_ENABLED`, `PARROT_INJECTION_ONNX_MODEL`, `PARROT_INJECTION_ONNX_DIR`, `SKILL_EMBEDDING_MODEL`) are unrelated to the REPL.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 328
  symbol: `PythonREPLTool.__init__ (_repl_executor)`
  excerpt: |
            self._repl_executor = ThreadPoolExecutor(

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 347
  symbol: `PythonREPLTool.__init__ (_worker_pool)`
  excerpt: |
            self._worker_pool = None

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 928
  symbol: `PythonREPLTool._acquire_worker_pool`
  excerpt: |
        async def _acquire_worker_pool(self):

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 947
  symbol: `PythonREPLTool._acquire_worker_pool (WorkerPool construction)`
  excerpt: |
                self._worker_pool = WorkerPool(

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 958
  symbol: `PythonREPLTool._acquire_worker_pool (executor pass-through)`
  excerpt: |
                    executor=self._repl_executor,

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 1063
  symbol: `PythonREPLTool._worker_session`
  excerpt: |
                pool = self._worker_pool

- path: `packages/ai-parrot-server/src/parrot/services/agent_service.py`
  lines: 105
  symbol: `AgentService._worker_pool (unrelated WorkerPool)`
  excerpt: |
            self._worker_pool = WorkerPool(max_workers=self.config.max_workers)

- path: `packages/ai-parrot-server/src/parrot/services/agent_service.py`
  lines: 176
  symbol: `AgentService shutdown of its own pool`
  excerpt: |
                await self._worker_pool.shutdown(

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 128-136
  symbol: `default_worker_config`
  excerpt: |
        if conf.PYTHON_REPL_MAX_WORKERS < 0 or conf.PYTHON_REPL_PREWARM_WORKERS < 0:
            raise ValueError("PYTHON_REPL_MAX_WORKERS and PYTHON_REPL_PREWARM_WORKERS must be 0 or greater")
        if conf.PYTHON_REPL_IDLE_TTL_SECONDS <= 0:
            raise ValueError("PYTHON_REPL_IDLE_TTL_SECONDS must be positive")
        return WorkerConfig(
            max_workers=conf.PYTHON_REPL_MAX_WORKERS,
            prewarm_pool_size=conf.PYTHON_REPL_PREWARM_WORKERS,
            idle_ttl_seconds=conf.PYTHON_REPL_IDLE_TTL_SECONDS,
        )

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 319-327
  symbol: `PythonREPLTool.__init__ (executor sizing)`
  excerpt: |
            if worker_config is None:
                worker_config = default_worker_config()
            if executor_max_workers is None:
                # Lazy imports: avoid import cycles with the repl_worker package.
                from parrot.tools.repl_worker import WorkerPool
    
                executor_max_workers = (
                    WorkerPool._effective_ceiling(worker_config) + worker_config.prewarm_pool_size
                )

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 345-348
  symbol: `PythonREPLTool.__init__ (session identity)`
  excerpt: |
            self._session_id = f"pythonrepl-{uuid.uuid4().hex}"
            self._worker_config = worker_config
            self._worker_pool = None
            self._pending_worker_reset = False

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 944-950
  symbol: `PythonREPLTool._acquire_worker_pool`
  excerpt: |
            if self._worker_pool is None:
                from parrot.tools.repl_worker import WorkerPool
    
                self._worker_pool = WorkerPool(
                    config=self._worker_config,
                    output_dir=str(self.output_dir),
                    repl_kwargs=self._worker_repl_kwargs,

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 977-985
  symbol: `PythonREPLTool._get_worker_handle`
  excerpt: |
            pool = await self._acquire_worker_pool()
            if self._pending_worker_reset:
                self._pending_worker_reset = False
                stale = await pool.acquire(self._session_id)
                await stale.kill()
                # WorkerPool.acquire() below sees the now-dead handle and
                # transparently spawns a fresh one (its own crash-restart path,
                # TASK-1942) — the namespace is intentionally cleared.
            return await pool.acquire(self._session_id)

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 1059-1065
  symbol: `PythonREPLTool._worker_session`
  excerpt: |
            handle = await self._get_worker_handle()
            try:
                yield handle
            finally:
                pool = self._worker_pool
                if pool is not None:
                    await pool.release(self._session_id)

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 1037-1038
  symbol: `PythonREPLTool._get_inprocess_handle`
  excerpt: |
                handle = InProcessHandle(self, executor=self._repl_executor, deadline_ms=config.deadline_ms)
                self._inprocess_handle = handle

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 438
  symbol: `PYTHON_REPL_MAX_WORKERS`
  excerpt: |
    PYTHON_REPL_MAX_WORKERS = config.getint("PYTHON_REPL_MAX_WORKERS", fallback=0)  # 0 = auto

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 439
  symbol: `PYTHON_REPL_PREWARM_WORKERS`
  excerpt: |
    PYTHON_REPL_PREWARM_WORKERS = config.getint("PYTHON_REPL_PREWARM_WORKERS", fallback=2)

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 440
  symbol: `PYTHON_REPL_IDLE_TTL_SECONDS`
  excerpt: |
    PYTHON_REPL_IDLE_TTL_SECONDS = config.getint("PYTHON_REPL_IDLE_TTL_SECONDS", fallback=1800)

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 435-437
  symbol: `parrot.conf REPL block (comment)`
  excerpt: |
    # Python REPL worker processes. Every chat session owns a pool, so these are
    # PER SESSION: one bound worker plus the prewarmed spares, ~240 MB each.
    # Spares only speed up the restart after a crash or a timeout kill.

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 103
  symbol: `resolve_execution_mode`
  excerpt: |
        raw = explicit if explicit is not None else config.get("PYTHON_REPL_EXECUTION_MODE", fallback="worker")

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 134
  symbol: `default_worker_config`
  excerpt: |
            prewarm_pool_size=conf.PYTHON_REPL_PREWARM_WORKERS,

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py`
  lines: 864
  symbol: `WorkerConfig.max_workers`
  excerpt: |
        max_workers: int = 0  # 0 -> max(4, cpu_count), cap 16

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py`
  lines: 865
  symbol: `WorkerConfig.idle_ttl_seconds`
  excerpt: |
        idle_ttl_seconds: int = 1800  # 30 min

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py`
  lines: 866
  symbol: `WorkerConfig.prewarm_pool_size`
  excerpt: |
        prewarm_pool_size: int = 2

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 1324
  symbol: `data agent REPL tool construction (executor_max_workers)`
  excerpt: |
                executor_max_workers=self._python_repl_executor_max_workers,

- sha: `0df3794ff53c693e0250b4332067c38102b3af10` | 2026-12-17 | Jesus Lara | feat(conf): settings to cut the startup memory of an agent server
  files: `docs/config.md` (+13), `packages/ai-parrot/src/parrot/bots/guardrails/builtin/prompt_injection.py` (+125 net), `packages/ai-parrot/src/parrot/bots/guardrails/registry.py`, `packages/ai-parrot/src/parrot/conf.py` (+25), `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py`, `packages/ai-parrot/src/parrot/skills/store.py`, `packages/ai-parrot/src/parrot/tools/pythonrepl.py` (+42 net), `packages/ai-parrot/tests/conftest.py`, `packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py`, `packages/ai-parrot/tests/unit/test_skill_tenant_store.py`, `packages/ai-parrot/tests/unit/test_startup_memory_settings.py` (+199, new)
  message body (REPL line): "PYTHON_REPL_MAX_WORKERS, PYTHON_REPL_PREWARM_WORKERS and PYTHON_REPL_IDLE_TTL_SECONDS configure the per-session REPL pools."

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: ~435-440 (hunk @@ +413,31)
  symbol: `PYTHON_REPL_MAX_WORKERS`, `PYTHON_REPL_PREWARM_WORKERS`, `PYTHON_REPL_IDLE_TTL_SECONDS`
  excerpt: |
    +# Python REPL worker processes. Every chat session owns a pool, so these are
    +# PER SESSION: one bound worker plus the prewarmed spares, ~240 MB each.
    +# Spares only speed up the restart after a crash or a timeout kill.
    +PYTHON_REPL_MAX_WORKERS = config.getint("PYTHON_REPL_MAX_WORKERS", fallback=0)  # 0 = auto
    +PYTHON_REPL_PREWARM_WORKERS = config.getint("PYTHON_REPL_PREWARM_WORKERS", fallback=2)
    +PYTHON_REPL_IDLE_TTL_SECONDS = config.getint("PYTHON_REPL_IDLE_TTL_SECONDS", fallback=1800)

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: ~112-136 (hunk @@ +109,33)
  symbol: `default_worker_config`
  excerpt: |
    +    if conf.PYTHON_REPL_MAX_WORKERS < 0 or conf.PYTHON_REPL_PREWARM_WORKERS < 0:
    +        raise ValueError("PYTHON_REPL_MAX_WORKERS and PYTHON_REPL_PREWARM_WORKERS must be 0 or greater")
    +    if conf.PYTHON_REPL_IDLE_TTL_SECONDS <= 0:
    +        raise ValueError("PYTHON_REPL_IDLE_TTL_SECONDS must be positive")
    +    return WorkerConfig(
    +        max_workers=conf.PYTHON_REPL_MAX_WORKERS,
    +        prewarm_pool_size=conf.PYTHON_REPL_PREWARM_WORKERS,
    +        idle_ttl_seconds=conf.PYTHON_REPL_IDLE_TTL_SECONDS,
    +    )

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: ~319-327 (hunk @@ +316,14)
  symbol: `PythonREPLTool.__init__`
  excerpt: |
    +        if worker_config is None:
    +            worker_config = default_worker_config()
             if executor_max_workers is None:
                 from parrot.tools.repl_worker import WorkerPool
    -            _cfg = worker_config or WorkerConfig()
                 executor_max_workers = (
    -                WorkerPool._effective_ceiling(_cfg) + _cfg.prewarm_pool_size
    +                WorkerPool._effective_ceiling(worker_config) + worker_config.prewarm_pool_size

- path: `docs/config.md`
  lines: ~281-285 (hunk @@ +271,19)
  symbol: section "Python REPL Workers"
  excerpt: |
    +Every chat session owns its pool, so these limits are per session. Each worker takes about 240 MB.
    +- **`PYTHON_REPL_MAX_WORKERS`**: Worker ceiling of a pool; `0` derives it from the CPU count (default: `0`)
    +- **`PYTHON_REPL_PREWARM_WORKERS`**: Spare workers of a pool, used only to restart after a crash or a timeout (default: `2`)
    +- **`PYTHON_REPL_IDLE_TTL_SECONDS`**: Idle time before the worker of a session, and the spares of a pool left without sessions, are stopped (default: `1800`)

## Notes

- Absence is the finding: today nothing in production code ever stops a REPL tool's pool - `WorkerPool.shutdown()` is called from tests only. Idle-TTL eviction removes processes, never the maintenance task.
- `packages/ai-parrot-server/src/parrot/services/agent_service.py` uses a `WorkerPool(max_workers=...)` with `.submit` / `.active_count` / `.available_slots` - an API the repl_worker `WorkerPool` does not have, so it appears to be a different class with the same name (its import was not read). A new registry/class name should avoid the collision.
- The follow-up greps are depth-1 follow-ups folded into this digest (no query id of their own).
- Stage A.1 'lectura de la configuracion de prewarm' already exists here (`default_worker_config`) and in `parrot.conf` (FC-014); what is missing is the per-clone override to zero spares (the clone reuses the source's `_worker_config` object, FC-005).
- `_worker_session()`'s `finally` already shows the 'consult the existing reference without creating resources' pattern the proposal asks of the new close (`pool = self._worker_pool; if pool is not None`).
- `execution_mode='inprocess'` uses `InProcessHandle` on `_repl_executor` and never creates a pool - a tool-level close must be a no-op (or executor-only) there.
- Lines 138-311 and 366-925 of the file were not read.
- The settings are process-global: there is no per-agent override through configuration today. The proposal's 'permitir ajustes por agente' / 'ningun agente recibe la configuracion privada de otro' needs either a `worker_config` passed per tool (the constructor already accepts one, pythonrepl.py:319) or new per-agent keys. Whether the data agent's `__init__` exposes a `worker_config` argument was not read (data.py:581-660).
- The conf.py comment (435-437) documents the per-session cost model: 'Every chat session owns a pool ... one bound worker plus the prewarmed spares, ~240 MB each' - the source measured ~175 MiB per spare in the pod.
- The prewarm fallback is still 2 in this checkout; the source's 'el checkout local usa cero' depends on the environment value (`env/prod/.env`), not on a code default.
- With `PYTHON_REPL_MAX_WORKERS=6` the current pool counts sessions + spares against the ceiling (FC-001), which matches the source's '6 por pool, incluida la reserva'.
- [cross-lane: type=git_log, intent=confirm 0df3794ff5 is the commit that added the three PYTHON_REPL_* conf keys and default_worker_config, and that tag 3.0.2 lacks them]
- `default_worker_config()` imports `parrot.conf` lazily at call time; the values are module constants read once at `parrot.conf` import (`config.getint`), so the effective value is fixed per process.
- The settings are bypassed when a caller passes an explicit `worker_config`. Docstrings in `PythonREPLTool.__init__` cite FEAT-380 Module 1 / Module 5 as the origin of the dedicated executor and worker config.
- The executor auto-size is `_effective_ceiling(cfg) + cfg.prewarm_pool_size`; a redesign that shares a pool across clones changes what this sum means.
- The commit's own wording ("Every chat session owns a pool", "per session") documents the model the proposal wants to replace; `docs/config.md` will need the same update.
- Line numbers come from hunk headers, not from a re-read of the files.
- [cross-lane: type=read, intent=check whether create_session_clone or any agent passes an explicit worker_config that bypasses PYTHON_REPL_* (pythonpandas.py, bots/data.py)]
- [cross-lane: type=read, intent=read packages/ai-parrot/tests/unit/test_startup_memory_settings.py for the REPL setting assertions]
