---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [repl-worker, worker-pool, pandas-agent, memory, session-isolation, lifecycle]
docs:
  policy: required
  pages: [wiki/tools/repl-worker-sandbox.md]
---

# Feature Specification: REPL worker pool lifecycle and session isolation

**Feature ID**: FEAT-1046
**Date**: 2026-12-19
**Author**: Jesus Lara with Codex
**Status**: approved
**Target version**: next dev release

[Proposal](../proposals/repl-worker-pool-lifecycle-redesign.proposal.md) · [Consumer measurements and AC1–AC7](../state/FEAT-1046/source.md)

## 1. Motivation & Business Requirements

### Problem Statement

A PandasAgent turn can create a private pool without ever shutting it down. The VerizonAnalyst
3.0.2 profile reported 48 live spares after 24 turns and about 340 MiB of extra child PSS per
REPL turn in synthetic runs. Even when idle eviction removed every child, three maintenance
tasks retained three managers and frames after three turns. These consumer observations have
not been repeated here. Measure before profiler teardown.

### Goals

1. Close private resources at the last consumer on every exit. Ship A independently and retain it for rollback.
2. Bound child and task counts by live sessions and explicit budgets. B opts compatible agents into safe reuse.
3. Preserve sandbox execution, dataset permissions and the authorized catalog cache. Make ownership,
   capacity, latency and resource recovery measurable in both modes.
4. Retire healthy workers gracefully on normal cleanup or explicit system request. Let an
   authorized LLM request retirement of its own worker without losing pending results.

### Non-Goals (explicitly out of scope)

Keep the public execution API, static sanitizer, existing memory guards and explicit in-process mode.
No Fargate resizing, consumer repository edits or catalog cache removal.
- Deferred: Namespace persistence or worker affinity across replicas — The source excludes it and accepts a cold start per process; build it only if cross-replica latency becomes a requirement.
- Deferred: Bounded wait (queue) at the worker ceiling — Decided against in U3: immediate rejection stays. Reconsider if the staging soak (AC7) shows rejections under bursts that a short wait would absorb.
- Deferred: Session-end hooks for non-HTTP channels (Telegram, Slack, Teams, voice) — U2 limits hooks to HTTP in this feature; build per channel when a channel exposes a session-end event and TTL proves too slow.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:a7e6f0151ff0686950342ad0732cbe8b85729a0c0c4cfc45578cc237b8eaa59a evaluation_digest=sha256:ff7521f1763d3ed871f6df7ff9cedb5f1a172a4a47e72c201f84efffc1f099e1 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One spec, stage A tasks first (single feature, single branch). A is a release checkpoint.
B is opt-in. Neither changes how callers execute code or retrieve results.

### Component Diagram

```text
AgentTalk continuation (locked) or direct catalog operation
  └─ async turn stack → fresh Pandas clone → first worker operation
       ├─ A / untrusted identity → private pool → shutdown at turn end
       └─ B → registry session lease → reset + authorized seed → return or retire
BotManager app lifecycle → registry → logical agent pool → handles
                                      ↓
                             process slot accounting
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| AgentTalk | Turn owner | Keep the instance lock through materialization, stream completion or abandonment and cleanup. Background acknowledgments leave ownership with the continuation. HITL resume binds a fresh turn. |
| PandasAgent | Direct owner | Register cleanup immediately after clone creation, including setup failure. Borrow an outer binding. Preserve step-local context resets on streamed calls. |
| DatasetManager | Borrower | Store the exact installed callback and bound getter objects. Compare and clear independently, even after partial binding. Preserve newer bindings. |
| PythonPandasTool | Per-turn state | Keep fresh clone ID, locals and permissions. Copy effective config with zero private spares even if the original config is implicit. Never mutate the source. |
| WorkerPool and WorkerHandle | Child lifecycle | One terminal shutdown, supervised startup and IPC, no automatic host execution or replay on failure. |
| BotManager | App owner | Bind at both app setup paths, register stable agents at startup and on registration. Scoped bots borrow their base registration. |

**A.** Use `AsyncExitStack` in both owners. Enter the clone's async context before installing
redirects and callbacks. Unwind in reverse after the last result read. Close stream iterators
explicitly on early exit. Restore ContextVars in the task that set them. Clear hooks and discard
clone-only frames, locals, results and snapshot references without clearing shared containers.
Only the root tool shuts down its own executor at bot cleanup. Pool close never acquires resources.
Use a retained, shielded cleanup task with a monotonic deadline. On final timeout force kill and reap,
observe late results and surface cleanup failures without masking the original exception or
cancellation. Signal overdue cleanup even if OS exit is pending. Give every maintenance, refill,
stdio, observer, readiness and stall task and its completion callbacks a separate empty
`contextvars.Context()`. Avoid request captures in closures.

#### Graceful retirement (A and B)

Use the existing control-pipe EOF as the cooperative exit request. No new protocol frame.
Apply it to healthy private close, idle eviction, explicit retirement, drained reload, agent
removal and shutdown. A returns no private workers. B retains healthy unmarked assignments
at turn end. Ordinary end-of-session cleanup may drain. Revocation, hard memory breaches,
compromised or uncertain children and lethal execution deadlines retain immediate kill
and reap. A forced stop always preempts a graceful stop.

1. Fence new operations on the target generation atomically. Coalesce concurrent retirement,
   TTL and shutdown into one supervised cleanup per handle. Drain admitted work and IPC,
   including pending result reads. Never wait for a caller's own lease inside that lease.
2. Once idle, close only the parent's command writer. Keep reply and stdio readers alive
   through exit. On POSIX send `SIGTERM` if the child has not exited by 80% of the original
   `drain_timeout_seconds` budget. Use the platform termination primitive elsewhere.
   At the absolute deadline invoke the existing forced kill path. If work is still active
   at escalation, skip EOF and terminate without racing the writer. Use one monotonic budget
   across drain, EOF and signals, shared by children draining concurrently on pool shutdown.
3. Use bounded process waits on the lifecycle executor. Keep the kill path available during
   waits. Reap even after cancellation, then join tasks and close pipes and owned executors
   once. Hold the capacity slot until confirmed exit. On overdue reap keep supervision and
   report failure. Never report success on a signal alone. Intentional exit is not a crash.

**B.** One registry per application loop in the server process, with a process-wide slot counter
shared across registries and private worker pools. Serialize registration by stable logical agent
ID. Keep one current generation with validated base settings, sandbox policy and safe output
isolation. Never derive pool configuration, executor, credentials or paths from the first user.
An incompatible scoped instance, an untrusted identity, impersonation, or unavailable filesystem
isolation selects A before execution. Issue a private output area per assignment and remove it
on retirement after result materialization. A shared writable sandbox directory disqualifies reuse.

Agent attributes: class attributes / constructor kwargs that override the global conf.
Resolve explicit kwarg, then class attribute, then global by presence. Log effective values and
source at startup. Reject unknown scope, negative counts and nonpositive TTL or deadline.
`repl_pool_scope`, `repl_max_workers`, `repl_idle_ttl_seconds`, `repl_prewarm_workers` correspond
to `PYTHON_REPL_POOL_SCOPE` (new, default `turn`), `PYTHON_REPL_MAX_WORKERS`,
`PYTHON_REPL_IDLE_TTL_SECONDS`, `PYTHON_REPL_PREWARM_WORKERS`. Retain the existing standalone
defaults. Clamp shared spares to one and private turn spares to zero. Use the existing global
max resolved through the auto ceiling as the process cap, independent of agent overrides.
Validate its aggregate effect before rollout.

### Data Models

- Extend host `WorkerConfig` with positive `drain_timeout_seconds: float = 10.0`. Keep scope
  and identity outside the worker protocol. No wire changes.
- Registry key `ReplSessionKey` is a frozen Pydantic value of logical agent, tenant, authenticated
  principal, trusted login identity and authorized conversation. Use an opaque random internal
  pool token per assignment. Keep access scope/version separately for revalidation.
- Count starting, virgin, assigned (leased or idle) and retiring slots until confirmed exit.
  Reserve both caps atomically before spawn. Use short critical sections with no I/O. Prefer
  demand over speculative refill, consume a ready spare once, and let demand claim an unpublished
  refill reservation before spawn. Once starting it counts against capacity.
  No — keep the immediate WorkerPoolExhaustedError at the ceiling in both scopes (TASK-1942 contract stays).
  No capacity queue. Only turns of the same identity serialize. No worker for a no-REPL turn.
- Register one optional virgin spare ahead of traffic in a clean context. Refill single-flight
  after consumption when memory and slots permit. Never refill from idle sweep. Under pressure
  evict spares first, then eligible idle sessions. Protect active leases from normal eviction.
- Lock order is HTTP instance, session turn, then short accounting changes. Never await a turn
  while holding the registry lock. Count waiters, recheck generation and authorization after
  waiting and before use. Acquire lazily once per clone, including concurrent first operations.
  Reset a returning worker before any seed, clear sent-name and handle tracking, then inject
  only currently permitted values. Keep variables through all operations of this turn.
  On changed access, reset failure, ambiguous state, unsafe residual module/native/thread/file
  state or crash, retire and reap. Never move a used worker to another identity or the spare list.
  Require demonstrated reset safety for reuse. Otherwise retire at turn end. Bound restarts by
  existing policy and never replay user code.
- Record monotonic activity on final return. Expiry removes assignments, restart history and
  unused locks. Invalidation fences pending acquisitions first, aborts affected operations and
  destroys their children. On successful reload drain the old generation, preserving in-flight
  work up to the deadline. Failed reload leaves it serving. Synchronous removal fences immediately
  and tracks an async drain. Shutdown refuses new work, stops refill, retires healthy children,
  kills late unadopted children, joins tasks and closes owned executors before dropping entries.

### New Public Interfaces

System callers use `WorkerPool.retire_session(session_id)` with an internal assignment token.
An idle target retires immediately. For an active turn mark its generation for retirement
on release and return `scheduled`. Reject new borrowers of that generation. The current turn
may finish its existing work and host materialization. At release, detach the mapping under
lock, retire outside the lock and remove stale bookkeeping. A queued authorized turn must
resolve a fresh assignment. A delayed cleanup must never detach a replacement.

`PythonREPLTool.end_session()` targets only the current tool's existing worker. It keeps
the tool, logical login and catalog usable. After retirement, clear worker-local seed and
namespace tracking. The next REPL turn starts with a fresh process or virgin spare and
revalidates data. Closing an unused tool must never trigger acquisition.

In B, opt in with `PandasAgent.enable_repl_retirement_tool` (class attribute or constructor
kwarg, default false). Offer `end_repl_session()` in either scope only alongside an authorized
worker-mode REPL. The tool takes no arguments. Resolve the request-bound clone at invocation
and check the live turn and its permissions. Never fall back to the shared base tool.
Reject unknown input including PID, agent, session and signal. Return `{"status": "scheduled"}`
for a bound worker and `{"status": "no_worker"}` for an authorized unused clone. Duplicate
requests are idempotent. Reject unbound, stale or unauthorized calls without disclosing worker
state. Block new model execution on that clone after scheduling, but allow host result reads.
Retirement occurs after materialization even on stream abandonment. Automatic cleanup remains
mandatory when the model never calls the tool.

Per channel: HTTP through a session-end hook; every other channel through idle TTL.
Register aiohttp middleware before app freeze for the named `api_logout` route. Capture the
authenticated session before storage forgets it and invalidate all matching assignments on
successful logout. Expose the same manager invalidation call to expiry and revocation producers.
Schedule known trusted expiry deadlines and cancel on renewed expiry. When storage expiry is
silent, use explicit invalidation plus idle TTL and revalidate on access. Reject reuse on missing
or stale authorization. Invalidation is process-local. Deployments without delivery to all owners
must keep A wherever immediate cross-process revocation is required.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1 | R7 | `shutdown` at `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:617`, `AsyncExitStack`. D1 `rg 'class ReplTurn\|def _clear_repl_hooks' packages/*/src` | G1 AC1 | Clone and stack ownership | 115 |
| M2 | R7 | `kill` at `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py:1212`, shield. D2 `rg 'def _reap_late_spawn' packages/*/src` | G1 AC6 | Supervised resource transfer and drain | 110 |
| M3 | R7 | `acquire` at `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:527`. D3 `rg 'class ReplWorkerBudget\|class ReplPoolRegistry' packages/*/src` | G2 AC2–6 | Registry, leases and slot accounting | 290 |
| M4 | R7 | `_cleanup_all_bots` at `packages/ai-parrot-server/src/parrot/manager/manager.py:2075`. D4 `rg 'def invalidate_repl_session\|def _repl_session_end' packages/*/src` | G2–3 AC2,4,5,7 | Ownership wiring, configuration and instrumentation | 180 |
| M5 | R7 | EOF at `packages/ai-parrot/src/parrot/tools/repl_worker/worker.py:381` and existing kill path. D5 `rg -e 'class EndReplSessionTool' -e 'def retire_session\(' -e 'def end_repl_session' packages/*/src` | G4 AC8–9 | Session retirement and optional tool | 120 |

**Totals**: reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 5 · deferred 3 · est. new LOC 815 (production only)

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | M1 signatures, LIFO stack and identity checks, propagate original errors | — |
| M2 | no | Existing kill path and deadline | Verify cancellation races with real processes |
| M3 | no | M3 signatures and immediate exhaustion | Review atomicity and security invariants |
| M4 | no | M4 settings, session hook and bounded dimensions | Validate host-specific authorization and event delivery |
| M5 | no | EOF, timed escalation, current-clone-only tool | Exercise races with forced cleanup and post-tool reads |

### Module 1: A — clone ownership

Modify pythonrepl.py, pythonpandas.py, dataset_manager/tool.py, bots/data.py and handlers/agent.py.
Depends on M2 for bounded teardown. Keep the existing clone factory signature. Use `ReplTurn`
as the async context shared by both owners. During B attach a lease provider before first use.

```python
# PythonREPLTool, verified: packages/ai-parrot/src/parrot/tools/pythonrepl.py:139
async def aclose(self) -> None:
    """Close an existing owned pool once or return a lease. Preserve borrowed executors and in-process behavior."""

# pythonpandas.py, verified: packages/ai-parrot/src/parrot/tools/pythonpandas.py:250
class ReplTurn:
    """Own only the clone created here and its exact hook references."""
    def __init__(self, tool: PythonPandasTool, manager: DatasetManager | None) -> None:
        """Capture the source and authorized manager without acquiring a worker."""
    async def __aenter__(self) -> PythonPandasTool:
        """Create an isolated clone and clean up partial setup on failure."""
    async def __aexit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None) -> None:
        """Detach owned hooks, await close and preserve cancellation and errors."""

# DatasetManager, verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1337
def _clear_repl_hooks(self, callback: Callable[[], None], getter: Callable[[], Awaitable[dict[str, Any]]]) -> None:
    """Clear only identical slot values. Never expose this helper as a tool."""

# AgentTalk, verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:1582
async def _bind_session_datasets(self, agent: AbstractBot, request_session: Any, dataset_context: str | None,
                                 turn_scope: AsyncExitStack, *, evict_tables: bool = True) -> None:
    """Enter the clone owner before wiring authorized data, also on resume."""
```


### Module 2: A — process and IPC cleanup

Modify repl_worker/{handle,pool,protocol}.py. No module dependencies. Track executor submissions
through completion even if their waiter is cancelled. Close raw pipe ends on each failed handoff,
including partial pipe creation. Retain the spawn result until adopted or killed. Shield encoding,
claim the result exactly once and unlink from the host on abandoned encode, request construction
failure, send failure or acknowledgment. The encoder already handles fill errors. Exercise both
suspected gaps before changing their paths. Join cleanup before executor shutdown.

```python
# WorkerHandle, verified: packages/ai-parrot/src/parrot/tools/repl_worker/handle.py:321
async def start(self) -> None:
    """Track pipe ownership and reap late children on cancellation or bootstrap failure."""
# verified: packages/ai-parrot/src/parrot/tools/repl_worker/handle.py:1062
async def inject_dataframe(self, name: str, df: Any, *, strict: bool = False,
                           envelope: TransportEnvelope | None = None, max_bytes: int | None = None) -> None:
    """Preserve transport checks, unlink owned segments exactly once and propagate errors."""
# WorkerPool, verified: packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:617
async def shutdown(self) -> None:
    """Fence admission, retire healthy workers via EOF, escalate on deadline and join cleanup once."""
# WorkerConfig, verified: packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py:837
drain_timeout_seconds: float = Field(default=10.0, gt=0, description="Total budget through final kill escalation.")
```

### Module 3: B — session lease and budget

Depends on M1 and M2. Add repl_worker/registry.py. Modify pool.py and pythonrepl.py.
Inject a monotonic clock for accounting. Keep registry imports lazy on the tool side.
A clone enters the lease context on first handle access and exits it from `aclose`.
Revalidate on each operation. Mark uncertain leases for retirement even when an execution
error was converted to a tool result. Skip operation-level release for borrowed handles.

```python
class ReplSessionKey(BaseModel, frozen=True):
    """Validated nonempty server identity. Never serialize into telemetry or worker messages."""
    agent: str
    tenant: str
    principal: str
    login: str
    conversation: str

class ReplWorkerBudget:
    """Process-local nonblocking admission. Retiring workers retain their slots."""
    def reserve(self, limit: int) -> None:
        """Reserve atomically or raise WorkerPoolExhaustedError immediately."""
    def release(self) -> None:
        """Return one reservation after confirmed exit or failed creation."""

class ReplPoolRegistry:
    """Own app-loop pools, stable executors and revocable session assignments."""
    async def register(self, agent: str, config: WorkerConfig) -> None:
        """Register compatible trusted settings once. Reject conflicting live configurations."""
    def lease(self, key: ReplSessionKey, access_revision: str) -> AsyncContextManager[WorkerHandle]:
        """Serialize one authorized turn, reset safely and retire on invalidation or uncertainty."""
    async def invalidate(self, tenant: str, principal: str, login: str) -> None:
        """Fence and cancel all matching turns across conversations and agents, then reap."""
    async def retire(self, agent: str) -> None:
        """Drain a fenced generation without affecting its replacement."""
    async def shutdown(self) -> None:
        """Close all generations and join tracked retirements, including after partial startup."""

# PythonREPLTool, verified: packages/ai-parrot/src/parrot/tools/pythonrepl.py:928
async def _acquire_worker_pool(self) -> WorkerPool:
    """Select the bound pool or create a private one lazily. Reject closed owners."""
# verified: packages/ai-parrot/src/parrot/tools/pythonrepl.py:1042
@asynccontextmanager
async def _worker_session(self) -> AsyncIterator[WorkerHandle | InProcessHandle]:
    """Preserve explicit in-process selection and retain borrowed handles until turn exit."""
# WorkerPool, verified: packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:113
def __init__(self, config: WorkerConfig | None = None, output_dir: str | None = None,
             repl_kwargs: dict[str, Any] | None = None, executor: Executor | None = None,
             *, clock: Callable[[], float] = time.monotonic) -> None:
    """Initialize accounting without spawning. Validate limits before admission."""
# verified: packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:527
async def acquire(self, session_id: str) -> WorkerHandle:
    """Reject closed pools with RuntimeError and capacity exhaustion with WorkerPoolExhaustedError."""
# verified: packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:607
async def release(self, session_id: str) -> None:
    """End use and stamp idle time only after the final active borrow."""
```

### Module 4: B — application lifecycle, settings and telemetry

Depends on M3. Modify conf.py, bots/data.py, handlers/agent.py, manager/manager.py and
repl_worker/{registry,pool}.py. Update the wiki page in §10. Use existing PandasAgent kwargs
for the four optional class settings and validate before registration. Pass an authorized binding
to the clone only within the locked request. Compute access revision from effective permissions,
dataset context and allowed sources. Absence of a reliable revision requires A.

```python
# PandasAgent, verified: packages/ai-parrot/src/parrot/bots/data.py:522
repl_pool_scope: Literal["turn", "agent"] | None
repl_max_workers: int | None
repl_idle_ttl_seconds: int | None
repl_prewarm_workers: int | None
enable_repl_retirement_tool: bool = False

# BotManager, verified: packages/ai-parrot-server/src/parrot/manager/manager.py:263
async def invalidate_repl_session(self, *, tenant: str, principal: str, login: str) -> None:
    """Invalidate a trusted session on logout, expiry or revocation. Never accept raw client identity."""
async def _repl_session_end(self, request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]) -> web.StreamResponse:
    """Capture trusted identity before logout and await invalidation on success. Preserve auth errors."""
# verified: packages/ai-parrot-server/src/parrot/manager/manager.py:2075
async def _cleanup_all_bots(self, app: web.Application) -> None:
    """Drain registered pools even with no bots and preserve scoped and catalog cleanup."""
```

Use optional OpenTelemetry instruments with structured aggregate logs when unavailable. Record
live pools, tasks, children by state, active leases, session lock waits, capacity refusals, cold
starts, spare hits, reuse, closes by reason, errors and restarts. Time readiness, first execution,
refill and close from the parent using monotonic time. Limit dimensions to registered logical
agent, process, scope and bounded state/reason. Remove sensitive session keys from existing pool
logs. Never include user or session IDs, code, paths or data. Alert on cap breach, ownerless child
or overdue private cleanup.

### Module 5: Graceful worker retirement and model access

**M5a (A)** extends handle.py, pool.py and pythonrepl.py using M2's supervisor. Preserve
`kill()` as the hard stop. Store the shared retirement task until teardown completes.
**M5b (B)** connects the M3 lease and registry.py to the same API. Add the optional tool
in bots/data.py through the existing core data bundle and policy checks. Record graceful,
terminated, killed and overdue outcomes plus elapsed time through M4. This feature adds
no worker management command accepting arbitrary process identifiers.

```python
# WorkerHandle, verified: packages/ai-parrot/src/parrot/tools/repl_worker/handle.py:842
async def retire(self, *, deadline: float) -> None:
    """Request EOF when idle, escalate within the owner's monotonic deadline and confirm exit."""

# WorkerPool, verified: packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:607
async def retire_session(self, session_id: str) -> Literal["retired", "scheduled", "no_worker"]:
    """Retire only the matching generation or defer until release. Propagate teardown errors."""

# PythonREPLTool, verified: packages/ai-parrot/src/parrot/tools/pythonrepl.py:139
async def end_session(self) -> Literal["retired", "scheduled", "no_worker"]:
    """Retire the bound worker without allocation. In-process and unused tools return no_worker."""

# bots/data.py, verified: packages/ai-parrot/src/parrot/bots/data.py:1337
class EndReplSessionTool(AbstractTool):
    """End this REPL session after pending results are read. Temporary variables will be lost."""
    name: str = "end_repl_session"
    description: str = "End this REPL session after pending results are read. Temporary variables will be lost."
    async def _execute(self, **kwargs: Any) -> dict[str, str]:
        """Reject caller arguments and unauthorized contexts. Schedule only the live clone's worker."""
```

Pass the agent's request-local ContextVar to the tool at construction, never the active
clone. Use an empty Pydantic input schema with extra fields forbidden. Keep runtime framework
context separate from model arguments. Never expose the pool token or the system API.

## Worktree Strategy

Isolation: per-spec. One feature worktree with task sub-worktrees. M1 → M2 (bounded shutdown),
M3 → M1 (clone owner), M3 → M2 (admission fence), M4 → M3 (registry).
M5a → M2 (supervisor), M5b → M5a (retirement API), M5b → M4 (authorized agent binding).
Release A including M5a before B. M2 and M5a jointly deliver the private shutdown path.
Serialize edits to pool.py, registry.py, pythonrepl.py, data.py, agent.py and overlapping test
files. No exclusive builds, migrations or cross-feature dependencies. Keep process tests isolated
by temporary output roots and individual child inventories.

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| Clone ownership | M1 | Implicit and explicit config, borrowed executor, no REPL, partial setup, newer hooks, double close, outer binding and in-process mode |
| Failed handoff | M2 | Fail each pipe and Popen, cancel before spawn result and after allocation, fail request construction, cancel close twice. Assert balanced descriptors, unlink and original error |
| Admission races | M3 | Fake clock, barrier-controlled starts, cancellation while waiting, two agents, late refill, shutdown race, pressure and restart budget. Check counts at each transition |
| Identity and lifecycle | M4 | Precedence including zero, invalid config, spoofed IDs, logout success/failure, silent expiry, revocation during use, scoped cleanup, failed reload and redacted metrics |
| Retirement | M5 | Fake clock and process spies verify EOF before signals, deadline sharing, emergency preemption, no duplicate reap or slot return, cancelled callers and replacement generation safety. Test disabled, denied, stale and unused tool calls. |

### Integration Tests

| Test | Description |
|---|---|
| Handler and direct calls | Extend dataset profiles for JSON, HITL, SSE disconnect with both finish policies, early generator close and background acknowledgment. Exercise the direct mirror in test_pool.py with real clone and synthetic manager. |
| Real workers | Extend pool, handle and transport suites with AC1–6. Compare PIDs, new data, task inventories and IPC resources before fixture cleanup. Escalate resource_tracker warnings. |
| App ownership | Extend scoped lifecycle tests with concurrent first registration, user-instance eviction, removal, replacement, registry-only and full app shutdown. |
| Canary | AC7 is a staging release check outside pytest. Record the deployed versions and process count. |
| Retirement | Use test_handle.py and test_pool.py with real children that exit on EOF, stall, or ignore SIGTERM on POSIX. Race retirement with TTL, shutdown and cancellation. Verify exit status, descriptors and task counts before fixture teardown. |
| Optional tool | Exercise both routing modes in the dataset router suite and handler profiles. Simulate a model call before final DataFrame extraction. Verify result integrity, session isolation and a fresh namespace on next use. |

### Validation Contract

tests:
- packages/ai-parrot/tests/repl_worker/test_pool.py
- packages/ai-parrot/tests/repl_worker/test_handle.py
- packages/ai-parrot/tests/repl_worker/test_transport.py
- packages/ai-parrot/tests/repl_worker/test_inprocess.py
- packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py
- packages/ai-parrot/tests/unit/test_startup_memory_settings.py
- packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py
- packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py
markers: none

### Test Data / Fixtures

Use synthetic frames with different sums under identical names, weak references, explicit GC,
a request ContextVar sentinel, two tenants and principals sharing conversation IDs, fake
monotonic time, bounded event barriers and per-test descriptor and shared-memory baselines.

## 5. Acceptance Criteria

- [ ] AC1. Repeat three private turns with and without REPL for success, failure, timeout, cancellation, stream abandonment, resume and direct calls. Before owner teardown, zero clone children, hooks and tasks survive. Unowned manager and frame weakrefs expire after GC. Double close is safe.
- [ ] AC2. With zero and one configured spare, two temporary instances share one compatible logical pool. Two agents keep distinct settings. Verify precedence, startup provenance and no worker assignment on a no-REPL turn.
- [ ] AC3. Five sequential identities consume five independently replenished virgin spares with cap six. Six assigned leave no spare. Burst beyond local and aggregate limits, counting starts and retirements. Both scopes reject immediately with `WorkerPoolExhaustedError`.
- [ ] AC4. Six changing-data turns reuse a PID only for a same-identity turn that ran no user code. A turn that ran code retires its worker, and the next turn takes the prewarmed spare (issue:3c894c96d7d1; owner decision of 2026-12-20, FEAT-1060). Sums match current authorization. Two concurrent turns never interleave. Different tenants, principals and logins cannot see variables, files or frames. Revocation kills the child and blocks queued operations.
- [ ] AC5. Run longer than TTL while leased. After return plus TTL and one sweep, zero idle children, mappings, restart records and unused locks remain. At most one clean maintenance task per shared pool. Explicit HTTP session end destroys workers immediately. Verify TTL for other channels.
- [ ] AC6. Interrupt startup, refill, injection and shutdown. Simulate pressure, crash and failed reset. Verify no lost slots, orphan processes, leaked descriptors, shared segments, unsafe reuse, replay or host fallback. Owner shutdown leaves zero owned pools, tasks and executors.
- [ ] AC7. In staging run three cycles of 24 repeated, new and concurrent turns separated by more than TTL plus a sweep. Require counts to return to baseline. Compare parent and child PSS, cgroup usage, descriptors and shared memory with a warm catalog. Report latency percentiles and spare hit rate. Block expansion on sustained growth.


- [ ] AC8. A healthy idle child exits cleanly on EOF without a signal. A stalled child escalates within the original deadline. Emergency kill preempts drain. Repeated and racing retirement requests reap once and free capacity only after exit. Verify private shutdown in A and shared retirement in B.
- [ ] AC9. System calls retire idle workers and schedule active ones. The optional no-argument model tool can only schedule the current authorized worker. Reject injected targets and denied calls. An unused clone creates nothing. Preserve the final result, release the worker without closing the agent pool, leave other sessions unchanged and verify fresh state at next use.

## 6. Codebase Contract

Verified against `449600f06281e54e7b4003a055951b5ed418d2fe`. Paths below use
`C/` for `packages/ai-parrot/src/parrot/`, `W/` for `packages/ai-parrot/src/parrot/tools/repl_worker/`
and `S/` for `packages/ai-parrot-server/src/parrot/`. The edit table expands every path.

### Verified Imports

- `C/bots/data.py:28` imports `AbstractTool` from `C/tools/__init__.py:150`.
  `C/tools/abstract.py:423,438–440,782` defines its name, description, schema and
  `async _execute(self, **kwargs) -> Any` contract.

- `parrot.tools.repl_worker` exports `WorkerHandle`, `InProcessHandle`, `WorkerPool`,
  `WorkerPoolExhaustedError` and `WorkerConfig` at `W/__init__.py:14–17,39`.
  `TransportEnvelope(BaseModel)` is in `W/protocol.py:646`. Use the existing lazy import
  pattern at `C/tools/pythonrepl.py:126` to avoid cycles.
- `parrot.auth.session_identity.resolve_user_id(request: Any, session: Any = None) -> str | None`
  at `C/auth/session_identity.py:92` is imported at `S/handlers/agent.py:73`.
  `navigator_session.get_session` is imported at `S/handlers/agent.py:25`.

### Existing Class Signatures

`W/worker.py:335,378–383` verifies `serve(config: WorkerConfig, in_stream: BinaryIO,
out_stream: BinaryIO, output_dir: Optional[str] = None, repl_kwargs: Optional[dict[str, Any]] = None,
started_at: float | None = None) -> None` returns on EOF. `W/handle.py:218–231,269,636,842–868`
separates command writes, operation serialization, the kill lock and the lifecycle executor.
`async _kill_process(self) -> None` already checks for exit and runs kill and wait off-loop.

`C/bots/data.py:1301,1337–1346,3725–3750` verifies `_get_default_tools(self, tools: list = None,
use_tools: bool = True) -> List[AbstractTool]` and `_collect_deferred_data_tools(self) -> List[AbstractTool]`.
Resolve `_session_pandas_tool_var.get()` directly. The broader lookup can fall back to
a shared tool. Host variable inference still reads frames at `C/bots/data.py:4052–4065`.

| Verified at | Contract and state used |
|---|---|
| `C/tools/pythonrepl.py:112,139,328,347,928,962,1042,1160` | `default_worker_config() -> "WorkerConfig"`, `PythonREPLTool(AbstractTool)` owns `_repl_executor`. Async `_acquire_worker_pool(self)`, `_get_worker_handle(self)` and `_worker_session(self)` currently lack return annotations. The last releases per operation. `async snapshot(self) -> Dict[str, Any]` can still need the worker. |
| `C/tools/pythonpandas.py:43,156,231,250,324,336–349` | `PythonPandasTool(PythonREPLTool).create_session_clone(self, dataset_manager: Optional["DatasetManager"] = None) -> "PythonPandasTool"` bypasses initialization, shares executor and config and creates a fresh session ID. `async _get_worker_handle(self)` seeds by handle identity and name. Reset must precede seeding. |
| `C/tools/dataset_manager/tool.py:802,1337–1349` | `DatasetManager(AbstractToolkit).set_on_change(self, callback: Callable[[], None]) -> None` and `set_repl_locals_getter(self, getter: Callable[[], Awaitable[Dict[str, Any]]]) -> None` hold strong references in `_on_change_callback` and `_repl_locals_getter`. |
| `W/protocol.py:837,863–870`, `C/conf.py:438–440` | `WorkerConfig(BaseModel)` has max 0 (auto), TTL 1800 seconds, prewarm 2. Bootstrap and namespace timeouts are separate. |
| `W/pool.py:102,110–119,143–157,213,219,233,247,364,397,468,527,607,617` | `WorkerPool` constructor matches M3 before the clock addition. `_effective_ceiling(config: WorkerConfig) -> int` resolves auto. Async `_ensure_started(self) -> None`, `_top_up_prewarmed(self) -> None`, `_evict_idle(self) -> None`, `_evict_under_pressure(self) -> None` operate on session and spare maps. Acquire, release and shutdown signatures in M2–3 are retained. `WorkerPoolExhaustedError(RuntimeError)` remains the capacity signal. |
| `W/handle.py:175,321,341–384,565,1062,1108–1128,1187,1212` | `WorkerHandle` starts a subprocess via executor and four tasks. Async `wait_ready(self, timeout_s: float \| None = None) -> ReadyResponse`, `reset(self) -> None` and `kill(self) -> None`. Reset clears known variables after acknowledgment. Kill joins tasks and closes owned resources. |
| `W/transport.py:83,153–167,300` | `encode_dataframe(df: pd.DataFrame, name: str, *, strict: bool = False, max_bytes: Optional[int] = None) -> EncodedDataFrame` unlinks on fill failure. `unlink_shm(shm_name: str) -> None` handles host cleanup. Keep the fix at the awaiting handle. |

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| Turn owner | `AgentTalk(SafeUploadMixin, BaseView)` | M1 replaces only the stack type in the existing binder. The request creates the stack, binds on resume or normal entry and closes in finally. | `S/handlers/agent.py:384,1582,1642,1653,2754,2792,2803,3046` |
| Direct owner | `PandasAgent(IntentRouterMixin, BasicAgent)` | `async _catalog_snapshot_operation(self) -> AsyncIterator[None]` creates a clone only for an unbound eligible mirror. `async ask_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]` separately pins and closes its inner iterator. `async cleanup(self) -> None` chains to inherited cleanup. | `C/bots/data.py:522,563,870,938–972,2183–2245,2667`, `C/bots/abstract.py:7235` |
| Registry | `BotManager` | `async lease_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> ScopedBotEntry \| None` and `async release_scoped_bot(self, entry: ScopedBotEntry) -> None` bracket the HTTP lock. Drain before the empty-bot return in M4. | `S/manager/manager.py:263,1363,1409,2075,2729,3495`, `S/handlers/agent.py:2534–2552` |
| Generation | `BotManager` | `async reload_agent(self, name: str) -> ReloadResult`, `add_agent(self, agent: AbstractBot) -> None`, `remove_agent(self, agent: AbstractBot) -> None`. Setup paths precede app startup. | `S/manager/manager.py:1073,1560,1565,2676,3456,3647,3680` |
| HTTP invalidation | Navigator | Installed `.venv/lib/python3.12/site-packages/navigator_auth/auth.py:330–337,677` calls storage `forgot` and returns 202. `navigator_session/data.py:213` exposes identity. Sibling `../navigator-session/navigator_session/storages/abstract.py:145` invalidates then clears request keys. Verify host route on deployment. | `S/handlers/agent.py:1316–1330,2352,2612` |

### Does NOT Exist (Anti-Hallucination)

D5 found no session retirement API or corresponding LLM tool. `C/tools/pythonrepl.py:1202`
`reset_environment(self) -> None` schedules replacement on next use. It cannot deliver
bounded retirement of an idle worker. EOF covers only the cooperative child exit.

The §3 queries returned no matches. D1 has no clone turn owner or conditional hook clear.
The default `_close` at `C/tools/abstract.py:714` resets an open flag. D2 has no late spawn
reaper. D3 has no REPL process budget or app registry. D4 has no manager session invalidation
or logout adapter. `rg 'PYTHON_REPL_POOL_SCOPE' packages/*/src` also returned nothing.
`sdd/CONVENTIONS.md:29` lists no preferred provider. Standard stacks, contexts, locks,
aiohttp middleware and optional telemetry primitives cover pieces only. None owns these
multi-site transitions. No new dependency is required.

### Edit Sites (Blueprint Anchors)

Base commit `449600f06281e54e7b4003a055951b5ed418d2fe`. Counts from `grep -Fc`.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/tools/pythonrepl.py` | MODIFY | `    async def _acquire_worker_pool(self):` | `packages/ai-parrot/src/parrot/tools/pythonrepl.py:928` | 1 |
| `packages/ai-parrot/src/parrot/tools/pythonpandas.py` | MODIFY | `    def create_session_clone(` | `packages/ai-parrot/src/parrot/tools/pythonpandas.py:250` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `    def set_repl_locals_getter(self, getter: Callable[[], Awaitable[Dict[str, Any]]]) -> None:` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1341` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `    async def _catalog_snapshot_operation(self) -> AsyncIterator[None]:` | `packages/ai-parrot/src/parrot/bots/data.py:938` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `    async def _bind_session_datasets(` | `packages/ai-parrot-server/src/parrot/handlers/agent.py:1582` | 1 |
| `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` | MODIFY | `    async def _ensure_started(self) -> None:` | `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:219` | 1 |
| `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` | MODIFY | `    async def start(self) -> None:` | `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py:321` | 1 |
| `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py` | MODIFY | `class WorkerConfig(BaseModel):` | `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py:837` | 1 |
| `packages/ai-parrot/src/parrot/conf.py` | MODIFY | `PYTHON_REPL_PREWARM_WORKERS = config.getint("PYTHON_REPL_PREWARM_WORKERS", fallback=2)` | `packages/ai-parrot/src/parrot/conf.py:439` | 1 |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `    async def _cleanup_all_bots(self, app: web.Application) -> None:` | `packages/ai-parrot-server/src/parrot/manager/manager.py:2075` | 1 |
| `packages/ai-parrot/tests/repl_worker/test_pool.py` | MODIFY | `def report_dir(tmp_path, monkeypatch):` | `packages/ai-parrot/tests/repl_worker/test_pool.py:28` | 1 |
| `packages/ai-parrot/tests/repl_worker/test_handle.py` | MODIFY | `    async def test_kill_leaves_no_ready_task_or_pending_reply(self, real_worker_config, report_dir):` | `packages/ai-parrot/tests/repl_worker/test_handle.py:481` | 1 |
| `packages/ai-parrot/tests/repl_worker/test_transport.py` | MODIFY | `    async def test_no_shm_leaks_after_inject(self, real_worker_config, sample_df, repl_output_dir):` | `packages/ai-parrot/tests/repl_worker/test_transport.py:107` | 1 |
| `packages/ai-parrot/tests/repl_worker/test_inprocess.py` | MODIFY | `async def test_killed_handle_is_replaced(inprocess_tool):` | `packages/ai-parrot/tests/repl_worker/test_inprocess.py:171` | 1 |
| `packages/ai-parrot/tests/unit/test_startup_memory_settings.py` | MODIFY | `def test_repl_tool_uses_the_worker_settings(monkeypatch):` | `packages/ai-parrot/tests/unit/test_startup_memory_settings.py:145` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` | MODIFY | `async def test_session_repl_is_invisible_to_other_callers() -> None:` | `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py:808` | 1 |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | MODIFY | `async def test_reload_retires_scoped_instances(stub_bot_factory):` | `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py:714` | 1 |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` | MODIFY | `def test_router_enabled_defers_data_tools(sample_sales_df) -> None:` | `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py:200` | 1 |
| `wiki/tools/repl-worker-sandbox.md` | MODIFY | `# PythonREPLTool Sandbox: Worker-Process Execution Model` | `wiki/tools/repl-worker-sandbox.md:5` | 1 |
| `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

### Patterns to Follow

Keep asynchronous I/O, existing host memory reserve, observer verdicts, restart limits and
sandbox controls. The 3.0.2 to dev diff for data.py and handlers/agent.py is empty.
Ship the existing idle spare eviction and config reader with A. Check effective settings in
the running image. An environment change alone cannot repair 3.0.2.

### Known Risks / Gotchas

- A client conversation ID is accepted at `S/handlers/agent.py:1316`. Bind it under a verified
  login and authorization or stay private. A namespace reset cannot prove filesystem isolation.
- Existing idle eviction and booting-spare tests at `packages/ai-parrot/tests/repl_worker/test_pool.py:297,335`
  must still pass. Avoid double charging a promoted spare. A timeout does not stop an executor job.
- The consumer's 2.073 s ready time and 7.84 ms same-PID median are synthetic observations.
  Size against parent peak, real frames, CPU, cgroup headroom and aggregate server process count.
- Roll out compatible A versions first with zero turn spares. For VerizonAnalyst only, compare
  A with B at zero then one spare, six workers including the spare and 600 s idle TTL.
  Use the real handler before owner shutdown. Require AC1–9 before expansion. Disable B,
  drain and revert to A on isolation failure, saturation, sustained growth or orphan children.

### External Dependencies

No additions. Existing Pydantic at `packages/ai-parrot/pyproject.toml:54` and optional
OpenTelemetry API at `packages/ai-parrot/pyproject.toml:862` follow the guarded meter
pattern at `C/observability/subscribers/metrics.py:84–95`.

### Known Shortcuts

Silent expiry is bounded by the idle sweep when no trusted deadline or event is available.
No cross-replica invalidation service is introduced.

## Decisions

```yaml
schema_version: 1
document_id: repl-worker-pool-lifecycle-redesign
entries:
  - id: graceful-worker-retirement
    statement: Healthy workers must receive bounded cooperative retirement while emergency termination remains immediate.
    relation: requires
    about: [tools]
    targets: ["file:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py", "file:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py"]
    contradicts: []
    supersedes: []
    rationale: Control-pipe EOF allows normal child exit while the deadline preserves resource bounds.
    rejected_alternatives: ["Unbounded drain", "Exposing process identifiers to the model"]
  - id: worker-admission
    statement: Both scopes must reject excess demand immediately with WorkerPoolExhaustedError.
    relation: requires
    about: [tools]
    targets: ["file:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py"]
    contradicts: []
    supersedes: []
    rationale: Preserve TASK-1942 under overload as resolved in U3.
    rejected_alternatives: ["Bounded capacity queue"]
  - id: worker-ownership
    statement: A turn must close its private pool or return its exclusive lease to the application owner.
    relation: requires
    about: [tools, bots, server]
    targets: ["file:packages/ai-parrot/src/parrot/tools/pythonrepl.py", "file:packages/ai-parrot-server/src/parrot/handlers/agent.py", "file:packages/ai-parrot/src/parrot/bots/data.py"]
    contradicts: []
    supersedes: []
    rationale: Idle child eviction alone leaves request references in maintenance tasks.
    rejected_alternatives: ["Rely on idle eviction alone"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:a7e6f0151ff0686950342ad0732cbe8b85729a0c0c4cfc45578cc237b8eaa59a evaluation_digest=sha256:ff7521f1763d3ed871f6df7ff9cedb5f1a172a4a47e72c201f84efffc1f099e1 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: lifecycle, pandas-agent, repl-worker, session-isolation, worker-pool
- Targets resolved: 5/5
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 5,
    "targets_total": 5,
    "unmapped_tags": [
      "lifecycle",
      "pandas-agent",
      "repl-worker",
      "session-isolation",
      "worker-pool"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:ff7521f1763d3ed871f6df7ff9cedb5f1a172a4a47e72c201f84efffc1f099e1",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:a7e6f0151ff0686950342ad0732cbe8b85729a0c0c4cfc45578cc237b8eaa59a",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:e3e1d4b22353b9ceffee4097bc68bc7eec0ec00ad0f4b9cdc562f974e82cdfa2",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Promote graceful retirement — requested after proposal review. Stage A delivers bounded cooperative shutdown. Stage B adds lease coordination and opt-in model access.

- [x] **How should stages A and B be delivered: one feature with A tasks first, two separate specs, or A as a hotfix onto main for a 3.0.x patch?** — *Resolved*: One spec, stage A tasks first (single feature, single branch).
- [x] **What represents session end for the registry in v1: idle TTL plus an explicit invalidation API only, or a logout/expiry hook from navigator-auth/navigator-session wired in this feature?** — *Resolved*: Per channel: HTTP through a session-end hook; every other channel through idle TTL.
- [x] **At the ceiling in agent scope, do we accept the contract change from immediate rejection (TASK-1942) to a bounded wait?** — *Resolved*: No — keep the immediate WorkerPoolExhaustedError at the ceiling in both scopes (TASK-1942 contract stays).
- [x] **Where do per-agent pool settings (scope, max workers, TTL, prewarm) come from, given today's keys are process-global?** — *Resolved*: Agent attributes: class attributes / constructor kwargs that override the global conf.
- [x] Can SSE outlive the handler? The writer detaches while iteration continues inline (`S/handlers/agent.py:2832,3780–3835`). Separate background method continuations can outlive `post` (`S/handlers/agent.py:2385`). Close inside the continuation.
- [x] Which HTTP signal? No common logout/expiry callback found in the installed packages. Use the named logout route and explicit invalidation with the expiry fallback in §2.
- [x] Are all consumers accounted for? Uncapped `rg 'create_session_clone\(|PYTHON_REPL_' packages/*/src` found only the two production callers in §6 and no scope setting.
- [x] Where do scoped instances borrow? Inside the target lock after scoped acquisition, returning before scoped release (`S/handlers/agent.py:2534–2552`). Eviction never owns registry shutdown.
- [ ] Do failed Popen and cancellation during encode leak descriptors or shared memory? Implementation owner to reproduce under AC6 before applying targeted corrections.

## 9. Design Research Cross-Check

Status: skipped (proposal status is `review`, independent research requires `accepted`).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

## 10. Documentation

Update `wiki/tools/repl-worker-sandbox.md` with lifecycle ownership, global and per-agent
settings, budget arithmetic, identity requirements, invalidation limitations, failure semantics,
observability, staging procedure and rollback to A. Document system retirement outcomes,
EOF and escalation deadlines, emergency exceptions, the opt-in model tool, loss of temporary
variables and the distinction between ending a worker and logging out.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-19 | Jesus Lara with Codex | Draft from the reserved FEAT-1046 proposal |
| 0.2 | 2026-12-19 | Jesus Lara with Codex | Promote graceful retirement and add AC8–9 |
| 0.3 | 2026-12-20 | agent:sdd-fix:ad801468 | Amend AC4: a turn that ran user code retires its worker; only a turn that ran no code reuses it (issue:3c894c96d7d1; owner decision of 2026-12-20, FEAT-1060) |
