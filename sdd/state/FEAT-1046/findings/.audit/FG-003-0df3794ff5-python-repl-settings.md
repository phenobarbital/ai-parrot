---
id: FG-003
query_id: Q042
type: git_log
intent: "Inspect 0df3794ff5 (settings to cut startup memory): which REPL settings it adds."
executed_at: 2026-12-18T22:31:39Z
duration_ms: 569
parent_id: null
depth: 0
---

# FG-003 — 0df3794ff5: PYTHON_REPL_* settings and default_worker_config()

## Summary

`0df3794ff5` (2026-12-17, Jesus Lara) changes 11 files, +426/-23. For the REPL it adds three settings to `parrot/conf.py`: `PYTHON_REPL_MAX_WORKERS` (int, default 0 = auto from CPU count), `PYTHON_REPL_PREWARM_WORKERS` (int, default 2) and `PYTHON_REPL_IDLE_TTL_SECONDS` (int, default 1800). They are read in one place, the new `default_worker_config()` in `pythonrepl.py`, which `PythonREPLTool.__init__` calls only when `worker_config is None`. The settings do not exist at tag 3.0.2, so `PYTHON_REPL_PREWARM_WORKERS=0` in an env file has no effect on a 3.0.2 image. The other settings in the commit (`PARROT_INJECTION_DETECTION_ENABLED`, `PARROT_INJECTION_ONNX_MODEL`, `PARROT_INJECTION_ONNX_DIR`, `SKILL_EMBEDDING_MODEL`) are unrelated to the REPL.

## Citations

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

- `default_worker_config()` imports `parrot.conf` lazily at call time; the values are module constants read once at `parrot.conf` import (`config.getint`), so the effective value is fixed per process.
- The settings are bypassed when a caller passes an explicit `worker_config`. Docstrings in `PythonREPLTool.__init__` cite FEAT-380 Module 1 / Module 5 as the origin of the dedicated executor and worker config.
- The executor auto-size is `_effective_ceiling(cfg) + cfg.prewarm_pool_size`; a redesign that shares a pool across clones changes what this sum means.
- The commit's own wording ("Every chat session owns a pool", "per session") documents the model the proposal wants to replace; `docs/config.md` will need the same update.
- Line numbers come from hunk headers, not from a re-read of the files.
- [cross-lane: type=read, intent=check whether create_session_clone or any agent passes an explicit worker_config that bypasses PYTHON_REPL_* (pythonpandas.py, bots/data.py)]
- [cross-lane: type=read, intent=read packages/ai-parrot/tests/unit/test_startup_memory_settings.py for the REPL setting assertions]
