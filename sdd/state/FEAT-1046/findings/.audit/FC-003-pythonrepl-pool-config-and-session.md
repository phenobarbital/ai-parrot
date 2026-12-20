---
id: FC-003
query_id: Q012
type: read
intent: "Read the regions of pythonrepl.py that Q011 surfaces (pool creation, config, close)."
executed_at: 2026-12-18T22:40:18Z
duration_ms: 420
parent_id: FC-002
depth: 1
---

# FC-003 — pythonrepl.py: default_worker_config, executor sizing, _acquire_worker_pool, _worker_session

## Summary

`default_worker_config()` (112-136) builds a `WorkerConfig` from `parrot.conf` (`PYTHON_REPL_MAX_WORKERS`, `PYTHON_REPL_PREWARM_WORKERS`, `PYTHON_REPL_IDLE_TTL_SECONDS`) and is used only when the tool is constructed without `worker_config`. `__init__` sizes `_repl_executor` as `_effective_ceiling(cfg) + cfg.prewarm_pool_size` threads and assigns a per-instance `_session_id = pythonrepl-<uuid4>`; 'this tool instance IS the session'. `_acquire_worker_pool()` creates the private pool on first use and only ever serves that one session id. `_get_worker_handle()` implements reset as kill + re-acquire; `_worker_session()` pairs every operation with `pool.release()` in `finally`, reading `self._worker_pool` without creating it. No method closes the pool or the executor.

## Citations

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

## Notes

- Stage A.1 'lectura de la configuracion de prewarm' already exists here (`default_worker_config`) and in `parrot.conf` (FC-014); what is missing is the per-clone override to zero spares (the clone reuses the source's `_worker_config` object, FC-005).
- `_worker_session()`'s `finally` already shows the 'consult the existing reference without creating resources' pattern the proposal asks of the new close (`pool = self._worker_pool; if pool is not None`).
- `execution_mode='inprocess'` uses `InProcessHandle` on `_repl_executor` and never creates a pool - a tool-level close must be a no-op (or executor-only) there.
- Lines 138-311 and 366-925 of the file were not read.
