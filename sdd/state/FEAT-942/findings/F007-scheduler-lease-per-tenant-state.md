---
id: F007
query_id: Q024
type: read
intent: "DreamScheduler: lease, watermark, idempotency, per-tenant scheduling."
executed_at: 2026-12-03T02:07:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FC-008]
---

# F007 — DreamScheduler: one flock lease per agent, state per tenant, hard-wired to DreamCycleRunner and the brain

## Summary

Source claim CONFIRMED with limits. `DreamScheduler` runs one lease-guarded loop per agent and visits every
tenant scope (`tenants/<tenant_id>/dream_state.json`). The lease is a non-blocking `fcntl.flock` on
`<brain_root>/dream.lock` — single-host only. The scheduler is NOT a generic runner host: it takes a
`RunnerFactory = Callable[[str], DreamCycleRunner]` keyed by tenant, a `BrainRegistry`, and one optional
`drain` callback (already used for forgotten-page removal). It is created only by `BrainService`, which is
built only when `enable_brain` is true. Consequences: (1) intention expiry and schema induction are
per-USER jobs, while the loop iterates tenants of the brain registry; (2) an agent with user memory but no
brain has no scheduler at all; (3) the `drain` hook is the only existing extension point. Reusing "the lease
of DreamScheduler" means either generalising the scheduler or reusing only `SchedulerLease`.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/dream/scheduler.py`
  lines: 27-62
  symbol: `DreamScheduler.__init__`
  excerpt: |
    RunnerFactory = Callable[[str], DreamCycleRunner]
    def __init__(self, runner_factory: RunnerFactory, registry: BrainRegistry, lease: SchedulerLease,
                 interval_hours: float = 24.0, config: DreamConfig | None = None,
                 drain: Callable[[], Awaitable[Any]] | None = None) -> None:

- path: `packages/ai-parrot/src/parrot/memory/dream/scheduler.py`
  lines: 198-207
  symbol: `DreamScheduler._visit_due_scopes`
  excerpt: |
    for tenant_id in self._registry.known_tenants():
        state = self._state_for(tenant_id)
        if state.next_due is None:
            state.next_due = now + timedelta(hours=self._interval_hours)
        elif state.next_due <= now:
            await self._run_scope(tenant_id)

- path: `packages/ai-parrot/src/parrot/memory/dream/scheduler.py`
  lines: 209-263
  symbol: `DreamScheduler._run_scope`
  excerpt: |
    runner = self._runner_factory(tenant_id)
    report = await runner.run_cycle(state)
    if report.aborted:
        state.next_due = reschedule_now + timedelta(hours=self._interval_hours / self._config.failure_backoff_divisor)

- path: `packages/ai-parrot/src/parrot/memory/dream/scheduler.py`
  lines: 176-187
  symbol: `DreamScheduler._run_drain`
  excerpt: |
    async with self._cycle_lock:
        # Checked inside the lock: stop() may have released the lease while this call waited for it.
        if not self._lease.held:
            return
        await self._drain()

- path: `packages/ai-parrot/src/parrot/memory/dream/lease.py`
  lines: 16-70
  symbol: `SchedulerLease`
  excerpt: |
    """Non-blocking exclusive flock on a lock file. Single-host only."""
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

- path: `packages/ai-parrot/src/parrot/memory/dream/service.py`
  lines: 83-170
  symbol: `BrainService`
  excerpt: |
    def scheduler(self) -> DreamScheduler:
    def _make_runner(self, tenant_id: str) -> DreamCycleRunner:
    async def start(self) -> None:
    async def run_now(self, tenant_id: str | None = None) -> list[DreamCycleReport]:

- path: `packages/ai-parrot/src/parrot/memory/dream/scope.py`
  lines: 39-87
  symbol: `BrainRegistry`
  excerpt: |
    def scope_dir(brain_root: Path, tenant_id: str) -> Path:
    class BrainRegistry:
        def get(self, tenant_id: str) -> BrainStore:
        def known_tenants(self) -> list[str]:

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py`
  lines: 342-345
  symbol: `AgentMemoryMixin._configure_brain`
  excerpt: |
    """Attach and start the injected or lazily available sibling brain service."""
    if not config.enable_brain:
        return

## Notes

Default interval is 24 h; there is no per-tenant/day LLM budget counter anywhere in `DreamState`.
`fcntl` makes the lease POSIX/single-host — a multi-host deployment would run intention expiry on each host
unless expiry is made idempotent in SQL (it should be: `UPDATE ... WHERE status IN (...) AND expires_at < ?`).
An alternative with no scheduler dependency: evaluate expiry lazily at `prepare_memory` time.
