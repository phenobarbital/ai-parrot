---
id: FC-014
query_id: Q023
type: grep
intent: "Find REPL configuration keys and where they are read (prewarm, max workers, idle TTL, scope)."
executed_at: 2026-12-18T22:40:18Z
duration_ms: 210
parent_id: null
depth: 0
---

# FC-014 — REPL configuration keys and where they are read

## Summary

The grep (non-test, non-md files; 200 lines returned, cap 200 - CAP HIT, so absence claims below are weaker and need a spec-time probe) shows these `PYTHON_REPL_*` names: PYTHON_REPL_EXECUTION_MODE, PYTHON_REPL_IDLE_TTL_SECONDS, PYTHON_REPL_MAX_WORKERS, PYTHON_REPL_PREWARM_WORKERS. The three pool settings are module-level constants in `parrot/conf.py` (438-440) with fallbacks max=0 (auto), prewarm=2, idle TTL=1800 s, consumed by `default_worker_config()` (pythonrepl.py:128-135). `WorkerConfig` defaults mirror them (protocol.py:864-866). `PYTHON_REPL_EXECUTION_MODE` is read in `resolve_execution_mode` (pythonrepl.py:103). `PYTHON_REPL_POOL_SCOPE` does not appear in the results: it is new. The data agent forwards `python_repl_executor_max_workers` to the tool (data.py:1324).

## Citations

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

## Notes

- The settings are process-global: there is no per-agent override through configuration today. The proposal's 'permitir ajustes por agente' / 'ningun agente recibe la configuracion privada de otro' needs either a `worker_config` passed per tool (the constructor already accepts one, pythonrepl.py:319) or new per-agent keys. Whether the data agent's `__init__` exposes a `worker_config` argument was not read (data.py:581-660).
- The conf.py comment (435-437) documents the per-session cost model: 'Every chat session owns a pool ... one bound worker plus the prewarmed spares, ~240 MB each' - the source measured ~175 MiB per spare in the pod.
- The prewarm fallback is still 2 in this checkout; the source's 'el checkout local usa cero' depends on the environment value (`env/prod/.env`), not on a code default.
- With `PYTHON_REPL_MAX_WORKERS=6` the current pool counts sessions + spares against the ceiling (FC-001), which matches the source's '6 por pool, incluida la reserva'.
- [cross-lane: type=git_log, intent=confirm 0df3794ff5 is the commit that added the three PYTHON_REPL_* conf keys and default_worker_config, and that tag 3.0.2 lacks them]
