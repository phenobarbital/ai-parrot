# TASK-6585: ReplPoolRegistry, session leases and PythonREPLTool lease wiring

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6584
**Assigned-to**: unassigned

---

## Context

Spec §2 **B**, §2 **Data Models**, §3 **Module 3** (second half), AC2/AC4/AC5/AC6. Stage B lets compatible agents reuse
workers safely: one registry per application loop owns one logical pool per registered agent generation and hands out
exclusive, revocable session leases keyed by a trusted `ReplSessionKey`. A REPL clone enters its lease on first worker
access and returns it from `aclose()`. This task adds `ReplPoolRegistry` to `registry.py` (created by TASK-6584) and the
tool-side lease wiring in `pythonrepl.py`. Who builds the key (AgentTalk) and who owns the registry (BotManager) are
TASK-6588 and TASK-6587.

---

## Scope

**Ladder**: M3 · R7 · reuses `acquire` at `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:527` and `ReplWorkerBudget` (TASK-6584) · est. ~180 of M3's 290 LOC

- `ReplPoolRegistry` (one per app loop):
  - `register(agent, config)` — serialize by logical agent ID; validate base settings, sandbox policy and safe output
    isolation; clamp shared spares to one (`prewarm_pool_size = min(1, n)`); reject a conflicting live configuration;
    never derive config, executor, credentials or paths from the first user; own one stable executor per registration.
    When per-assignment output isolation cannot be guaranteed, refuse B for that agent (the caller stays on A).
    A private `_is_registered(agent)` read lets the HTTP binder (TASK-6588) leave unregistered agents on A.
  - `lease(key, access_revision)` → async context manager yielding a `WorkerHandle`: per-key turn lock (only turns of the
    same identity serialize), waiter count, recheck generation and authorization after waiting and before use; assign
    under an opaque random pool token per assignment (`secrets.token_hex`) — never the key — as the pool's session id;
    reset a returning worker (`handle.reset()`) before any seed; issue a private output area per assignment and remove it
    on retirement after materialization; on changed access revision, reset failure, ambiguous/unsafe state or crash,
    retire and reap; never move a used worker to another identity or to the spare list; reuse only with demonstrated
    reset safety, otherwise retire at turn end; bound restarts by the existing policy; never replay user code.
  - expiry: record monotonic activity on final return; the idle sweep removes assignments, restart history and unused
    locks (AC5); at most one maintenance task per shared pool.
  - `invalidate(tenant, principal, login)` — fence pending acquisitions first, abort affected operations across
    conversations and agents, destroy their children (revocation keeps the immediate kill).
  - `retire(agent)` — fence and drain a generation without touching its replacement.
  - `shutdown()` — refuse new work, stop refill, retire healthy children, kill late unadopted ones, join tasks and close
    owned executors before dropping entries, also after a partial startup.
  - Lock order: HTTP instance lock → session turn lock → short accounting changes; never await a turn while holding the
    registry lock.
- `PythonREPLTool` wiring (keep registry imports lazy):
  - a private `_repl_lease_provider: Callable[[], AsyncContextManager[WorkerHandle]] | None` (read with `getattr(..., None)`
    — clones bypass `__init__`); TASK-6588 sets it on the clone before first use.
  - `_get_worker_handle()`: with a provider and worker mode, enter the lease ONCE per clone on first handle access into a
    private `AsyncExitStack` (concurrent first operations share one entry); later operations reuse the handle and
    revalidate it. In-process mode ignores the provider.
  - `_worker_session()`: skip the per-operation `pool.release` for a leased (borrowed) handle; keep it until turn exit.
  - `_acquire_worker_pool()`: select the bound pool or create a private one lazily; reject closed owners (TASK-6580).
  - `aclose()`: return the lease (close the lease stack) instead of shutting a pool; mark the lease uncertain — so the
    registry retires the worker — when an execution error or timeout was converted into a tool result during the turn.

**NOT in scope**: building keys / access revisions (TASK-6588); app ownership, logout hook (TASK-6587); metrics
(TASK-6589); lease-aware `end_session` (TASK-6590).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` | MODIFY | `ReplPoolRegistry` |
| `packages/ai-parrot/src/parrot/tools/pythonrepl.py` | MODIFY | Lease provider, turn-scoped borrowed handle, lease return in `aclose` |
| `packages/ai-parrot/tests/repl_worker/test_pool.py` | MODIFY | AC3/AC4/AC5 registry scenarios with real workers |
| `packages/ai-parrot/tests/repl_worker/test_inprocess.py` | MODIFY | In-process selection ignores a lease provider |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.repl_worker.registry import ReplSessionKey, ReplWorkerBudget   # created by TASK-6584
from parrot.tools.repl_worker.pool import WorkerPool, WorkerPoolExhaustedError   # verified: pool.py:102,110
from parrot.tools.repl_worker.handle import WorkerHandle                         # verified: handle.py:175
from parrot.tools.repl_worker.protocol import WorkerConfig                       # verified: protocol.py:837
import secrets, contextlib, asyncio  # stdlib
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/pool.py
class WorkerPool:
    def __init__(self, config=None, output_dir=None, repl_kwargs=None, executor=None, *, clock=time.monotonic)  # :113 (+clock, TASK-6584)
    async def acquire(self, session_id: str) -> WorkerHandle:          # :527
    async def release(self, session_id: str) -> None:                  # :607
    async def retire_session(self, session_id: str) -> Literal[...]    # TASK-6583
    async def shutdown(self) -> None:                                  # :617
# packages/ai-parrot/src/parrot/tools/repl_worker/handle.py
    async def reset(self) -> None:                                     # :1187 (clears known_vars after ACK)
    async def retire(self, *, deadline: float) -> None                 # TASK-6583
    async def kill(self) -> None:                                      # :1212
    def generation(self) -> str: (property)                            # :1048
# packages/ai-parrot/src/parrot/tools/pythonrepl.py
class PythonREPLTool(AbstractTool):                                    # :139
    async def _acquire_worker_pool(self):                              # :928
    async def _get_worker_handle(self):                                # :962
    async def _worker_session(self):                                   # :1042 (releases per operation at :1063-1065)
    async def _execute(self, code: str, debug: bool = False, **kwargs) -> Any:   # :1067
    async def aclose(self) -> None                                     # TASK-6580
# packages/ai-parrot/src/parrot/tools/pythonpandas.py
    async def _get_worker_handle(self):   # :156 — seeds after super(); "Reset must precede seeding" (spec §6)
```

### Does NOT Exist
- ~~`ReplPoolRegistry`~~ — D3 query empty; created here
- ~~`WorkerPool.lease`~~ / ~~`WorkerHandle.lease`~~ — leasing lives only on `ReplPoolRegistry`
- ~~a global/module-level registry singleton~~ — one registry per app loop, owned by BotManager (TASK-6587)
- ~~serializing `ReplSessionKey` into a pool session id, log line or worker message~~ — use the opaque pool token

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/registry.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/pythonrepl.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_pool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_inprocess.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool._acquire_worker_pool",
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool._get_worker_handle",
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool._worker_session",
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool.aclose"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `_acquire_worker_pool`, `_get_worker_handle` and `_worker_session` get return annotations per the spec skeleton:
  `-> WorkerPool` and `-> AsyncIterator[WorkerHandle | InProcessHandle]` (string annotations / TYPE_CHECKING imports to
  keep the lazy-import rule).
- `PythonPandasTool._get_worker_handle()` seeds AFTER `super()` returns — the lease's reset happens inside `super()`, so
  "reset before seed" holds without editing pythonpandas.py; its generation check (TASK-6583) re-seeds a fresh worker.
- Decision `worker-admission`: both scopes reject at the ceiling immediately.

---

## Implementation Blueprint

### Steps (in order)
1. Add `ReplPoolRegistry` with private assignment bookkeeping — *why*: AC2/AC4/AC5.
2. Wire the lease provider into `_get_worker_handle` / `_worker_session` / `aclose` — *why*: "A clone enters the lease
   context on first handle access and exits it from aclose" (spec §3 M3).
3. Tests (AC3–AC5 scenarios against a registry with real workers; in-process ignores leases).

### `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` (MODIFY — append after `_PROCESS_BUDGET`)
```python
class ReplPoolRegistry:
    """Own app-loop pools, stable executors and revocable session assignments."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = asyncio.Lock()          # short accounting changes only — never held across a turn
        self._pools: dict[str, WorkerPool] = {}
        self._configs: dict[str, WorkerConfig] = {}
        self._turn_locks: dict[ReplSessionKey, asyncio.Lock] = {}
        self._assignments: dict[ReplSessionKey, Any] = {}   # FILL IN: private assignment record (token, generation, revision, last_active)
        self._closed = False

    async def register(self, agent: str, config: WorkerConfig) -> None:
        """Register compatible trusted settings once. Reject conflicting live configurations."""
        # FILL IN — bounded by spec §2 B (clamp spares to 1, stable executor, isolation check)

    def _is_registered(self, agent: str) -> bool:
        """Private, lock-free read for the HTTP binder (TASK-6588): an accepted, live registration exists."""
        return not self._closed and agent in self._pools

    def lease(self, key: ReplSessionKey, access_revision: str) -> AsyncContextManager[WorkerHandle]:
        """Serialize one authorized turn, reset safely and retire on invalidation or uncertainty."""
        return self._lease(key, access_revision)

    @contextlib.asynccontextmanager
    async def _lease(self, key: ReplSessionKey, access_revision: str) -> AsyncIterator[WorkerHandle]:
        # FILL IN — bounded by spec §2 Data Models (turn lock, waiter count, recheck, reset before seed, retire on doubt)
        yield  # type: ignore[misc]

    async def invalidate(self, tenant: str, principal: str, login: str) -> None:
        """Fence and cancel all matching turns across conversations and agents, then reap."""
        # FILL IN

    async def retire(self, agent: str) -> None:
        """Drain a fenced generation without affecting its replacement."""
        # FILL IN

    async def shutdown(self) -> None:
        """Close all generations and join tracked retirements, including after partial startup."""
        # FILL IN
```
**Why this shape**: public signatures are the spec §3 M3 skeleton verbatim; everything else is private.

### `packages/ai-parrot/src/parrot/tools/pythonrepl.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '    async def _get_worker_handle(self):' pythonrepl.py) — :962
# Inside _get_worker_handle(), after the in-process branch (:975-976 on the base commit), BEFORE pool acquisition:
        provider = getattr(self, "_repl_lease_provider", None)
        if provider is not None:
            # FILL IN: enter provider() once into a private AsyncExitStack guarded by an asyncio.Lock so concurrent
            #          first operations share one lease; cache and revalidate the handle — bounded by spec §3 M3
            raise NotImplementedError
# occurrences: 1 (verified: grep -Fc '    async def _worker_session(self):' pythonrepl.py) — :1042
# FILL IN: in the finally, skip pool.release() when the handle came from the lease (borrowed until turn exit)
# aclose() (TASK-6580): FILL IN — close the lease stack (signal uncertainty so the registry retires) before the pool branch
```

### Tests
```python
# test_pool.py (anchor :28 report_dir) — add class at module end
class TestReplPoolRegistry:
    async def test_five_identities_consume_replenished_spares_cap_six(self, report_dir): ...   # FILL IN: AC3
    async def test_same_identity_reuses_pid_other_identities_never_do(self, report_dir): ...   # FILL IN: AC4 sums match
    async def test_concurrent_same_identity_turns_never_interleave(self, report_dir): ...      # FILL IN
    async def test_revocation_kills_child_and_blocks_queued(self, report_dir): ...             # FILL IN
    async def test_ttl_expiry_drops_mappings_restarts_and_locks(self, report_dir): ...         # FILL IN: AC5, fake clock
    async def test_shutdown_after_partial_startup(self, report_dir): ...                       # FILL IN
# test_inprocess.py (anchor :171) — add below
async def test_inprocess_ignores_lease_provider(inprocess_tool): ...                           # FILL IN
```

### FILL IN checklist
- [ ] registry bodies (register, _lease, invalidate, retire, shutdown, expiry) — AC2–AC6
- [ ] tool wiring (single lease entry, borrowed handle, lease return + uncertainty) — spec §3 M3
- [ ] seven tests

---

## Acceptance Criteria

- [ ] AC3: five sequential identities consume five independently replenished virgin spares with cap six; six assigned leave no spare; bursts reject immediately.
- [ ] AC4: a PID is reused only for the same safe identity; concurrent same-identity turns never interleave; other tenants/principals/logins never see variables, files or frames; revocation kills and blocks queued operations.
- [ ] AC5: after return + TTL + one sweep, zero idle children, mappings, restart records and unused locks remain.
- [ ] A clone with a provider enters one lease on first use and returns it from `aclose()`; in-process mode ignores it.
- [ ] Existing pool / in-process tests pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_inprocess.py -q`

---

## Test Specification

Two tenants and principals sharing conversation IDs, synthetic frames with different sums under identical names,
fake monotonic time, bounded event barriers (spec §4 Test Data).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6584` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6585 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6585
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: d82989dfc97f3ce506940543e4afcc6e7ea70b19
- Closed at (UTC): 2026-12-19T11:00:46+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 963s · Tokens: 261117 total |
