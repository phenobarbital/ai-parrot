---
id: F011
query_id: Q024
type: read
intent: "Read WorkerConfig (fields, defaults, env resolution)."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-015]
parent_id: null
depth: 1
---

# F011 — WorkerConfig fields and defaults (protocol.py)

## Summary

`WorkerConfig` is a Pydantic model (uses `Field` and a `model_validator`; `WorkerHandle.start()` serialises it with `model_dump_json()`). Lifecycle fields: `max_workers=0` (auto: max(4, cpu_count), cap 16), `idle_ttl_seconds=1800`, `prewarm_pool_size=2`, `deadline_ms=60000`, `bootstrap_timeout_ms=30000`, `namespace_timeout_ms=30000`. Memory guardrails: `memory_soft_limit_bytes=4 GiB`, `memory_hard_limit_bytes=8 GiB`, `host_memory_reserve_bytes=2 GiB` (cgroup-aware in pool.py). There is no field for pool scope, borrow/acquire wait timeout, drain deadline, or a global per-process budget. Region read: 845-912.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py`
  lines: 860-866
  symbol: `WorkerConfig (limits + lifecycle)`
  excerpt: |
        rlimit_as_bytes: int = 12 * 1024**3
        rlimit_cpu_seconds: int = 300
        rlimit_nofile: int = 256
        deadline_ms: int = 60_000
        max_workers: int = 0  # 0 -> max(4, cpu_count), cap 16
        idle_ttl_seconds: int = 1800  # 30 min
        prewarm_pool_size: int = 2

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py`
  lines: 872-873
  symbol: `WorkerConfig (FEAT-500 timeouts)`
  excerpt: |
        bootstrap_timeout_ms: int = Field(default=30_000, gt=0)
        namespace_timeout_ms: int = Field(default=30_000, gt=0)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py`
  lines: 883-890
  symbol: `WorkerConfig (observer / interrupt)`
  excerpt: |
        observer_poll_ms: int = Field(default=500, gt=0)
        #: CPU flat for this long (ms) while a request is in-flight -> "stalled".
        stall_window_ms: int = Field(default=5_000, gt=0)
        #: 0 = never fail bootstrap early on a "stalled" verdict.
        bootstrap_stall_ms: int = Field(default=0, ge=0)
    
        #: Whether `execute()` sends SIGINT before SIGKILL on deadline expiry.
        interrupt_before_kill: bool = True

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py`
  lines: 895-899
  symbol: `WorkerConfig (memory guardrails)`
  excerpt: |
        memory_soft_limit_bytes: int = Field(default=4 * 1024**3, ge=0)
        memory_hard_limit_bytes: int = Field(default=8 * 1024**3, ge=0)
        #: Host `psutil.virtual_memory().available` reserve below which the
        #: pool refuses to spawn/prewarm new workers.
        host_memory_reserve_bytes: int = Field(default=2 * 1024**3, ge=0)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 95-99
  symbol: `_effective_host_available_bytes`
  excerpt: |
        available = psutil.virtual_memory().available
        cgroup_available = _cgroup_v2_available_bytes()
        if cgroup_available is not None:
            available = min(available, cgroup_available)
        return available

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 327-334
  symbol: `WorkerHandle.start (config as argv JSON)`
  excerpt: |
            argv = [
                sys.executable,
                "-m",
                "parrot.tools.repl_worker.worker",
                self._config.model_dump_json(),
                str(to_worker_r),
                str(from_worker_w),
            ]

## Notes

- The whole config crosses to the child as argv JSON (handle.py:327-334): the proposal's 'el pool y su executor solo reciben configuracion estable, sin credenciales' must also hold for anything added to `WorkerConfig` and to `repl_kwargs` (`setup_code`).
- The default `host_memory_reserve_bytes` of 2 GiB already blocks spawning/prewarming under pressure and evicts spares first (FC-001) - a base for 'eliminar reservas primero'.
- The class header/docstring start (before line 845) was not read.
