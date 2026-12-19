# TASK-6590: Lease-aware retirement and graceful registry drains (stage B)

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6589
**Assigned-to**: unassigned

---

## Context

Spec §3 **Module 5** — **M5b (B)** "connects the M3 lease and registry.py to the same API"; §2 **New Public Interfaces**
(system retirement semantics), §2 **Graceful retirement (A and B)**, AC8/AC9. TASK-6583 gave stage A
`WorkerHandle.retire()`, `WorkerPool.retire_session()` and `PythonREPLTool.end_session()`; TASK-6585 gave the registry its
leases; TASK-6589 gave telemetry. This task makes `end_session()` work for a leased clone and routes the registry's healthy
drains through graceful retirement instead of an immediate kill.

---

## Scope

**Ladder**: M5 · R7 · reuses `WorkerHandle.retire` / `WorkerPool.retire_session` (TASK-6583) and `ReplPoolRegistry._lease` (TASK-6585) · est. ~40 of M5's 120 LOC

- `PythonREPLTool.end_session()` with a lease provider (`_repl_lease_provider` set): never acquire. If the lease was never
  entered (unused clone) → `"no_worker"`. If it was entered → set `_retire_requested` (TASK-6583 already blocks new model
  execution while host result reads still work) and return `"scheduled"`. Duplicate calls are idempotent.
- `aclose()` of a leased clone: when `_retire_requested` is set, exit the lease with a graceful-retirement request — distinct
  from TASK-6585's uncertainty signal — so the registry retires that worker after materialization even on stream
  abandonment, through the same mechanism TASK-6585 implemented (read the merged `_lease` code first).
- Registry `_lease` exit, by outcome:
  - retirement requested, access revision changed with a healthy worker, or no demonstrated reset safety → detach the
    assignment under the registry lock, then outside the lock `await pool.retire_session(token)` (graceful: EOF, then
    escalation inside the pool's `drain_timeout_seconds`). The agent's pool stays open; other assignments are untouched;
    a waiter on the same key resolves a FRESH assignment (fresh worker or virgin spare) and re-seeds from current data.
  - reset failure, crash or ambiguous state → keep the immediate kill path (unhealthy children are not drained).
  - a delayed cleanup must never detach a replacement assignment (compare token/generation before detaching).
- Registry drains: `retire(agent)`, `shutdown()` and the idle-expiry sweep retire healthy idle children gracefully under ONE
  monotonic budget; an active lease at `retire(agent)` is fenced and retired at its exit, killed only past the deadline.
  `invalidate()` keeps the immediate kill (revocation, spec "Revocation kills the child and blocks queued operations").
- Capacity: a retiring child keeps its budget slot until its exit is confirmed (TASK-6584's accounting); retirement must
  never return a slot twice when racing TTL, shutdown or cancellation.
- Record each outcome and elapsed time through TASK-6589's `_telemetry` (`reason` = the handle's
  `_retirement_outcome`).

**NOT in scope**: the model-facing `end_repl_session` tool (TASK-6591); stage-A retirement internals (TASK-6583);
new public symbols (none — `end_session` and `retire_session` already exist after TASK-6583).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` | MODIFY | Graceful lease-exit retirement, graceful drains, replacement safety |
| `packages/ai-parrot/src/parrot/tools/pythonrepl.py` | MODIFY | Lease-aware `end_session()` and `aclose()` retirement request |
| `packages/ai-parrot/tests/repl_worker/test_pool.py` | MODIFY | Shared-retirement tests (B) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import asyncio, contextlib, time                                  # stdlib, already used by pool.py:32-37
from parrot.tools.repl_worker.pool import WorkerPool              # pool.py:110
from parrot.tools.repl_worker.handle import WorkerHandle          # handle.py (WorkerHandle.generation :1048)
# registry.py (created by TASK-6584): ReplSessionKey, ReplWorkerBudget, ReplPoolRegistry
# pool.py private (TASK-6589): _telemetry
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/pythonrepl.py
async def _acquire_worker_pool(self):                              # :928 (TASK-6580 rejects closed owners)
def execution_mode(self) -> str:                                   # :988
# after TASK-6580/6583/6585 (verify on the merged file before editing):
async def aclose(self) -> None                                     # TASK-6580 (sets _repl_closed)
async def end_session(self) -> Literal["retired", "scheduled", "no_worker"]   # TASK-6583 (_retire_requested, _repl_turn_owned)
_repl_lease_provider: Callable[[], AsyncContextManager[WorkerHandle]] | None # TASK-6585 (read with getattr(..., None))
# packages/ai-parrot/src/parrot/tools/repl_worker/pool.py (after TASK-6583)
async def retire_session(self, session_id: str) -> Literal["retired", "scheduled", "no_worker"]
# packages/ai-parrot/src/parrot/tools/repl_worker/handle.py (after TASK-6583)
async def retire(self, *, deadline: float) -> None
async def kill(self) -> None                                       # :1212
def generation(self) -> str                                        # :1048
# WorkerConfig.drain_timeout_seconds: float = 10.0                 # TASK-6579 (protocol.py:837)
```

### Does NOT Exist
- ~~`ReplPoolRegistry.end_session`~~, ~~`ReplPoolRegistry.retire_session`~~ — retirement of one assignment goes through the lease exit, never a public registry call
- ~~a public way to read the pool token~~ — the token never leaves the registry (spec "Never expose the pool token")
- ~~`WorkerHandle.retire_gracefully`~~, ~~`WorkerPool.drain`~~ — use `retire(deadline=...)` / `retire_session()`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/registry.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/pythonrepl.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_pool.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool._acquire_worker_pool",
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool.execution_mode",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py#WorkerHandle.kill",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py#WorkerHandle.generation"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Never `await` a retirement while holding the registry lock (spec lock order); detach under the lock, retire outside.
- End-session retires one worker; it never closes the agent pool, never logs the user out and never touches the
  catalog (spec "It keeps the tool, logical login and catalog usable").
- "Automatic cleanup remains mandatory when the model never calls the tool": the default lease exit path is unchanged
  unless a retirement was requested or a safety rule applies.
- A, private pools: unchanged — TASK-6583 already retires their healthy children at `aclose()`.

---

## Implementation Blueprint

### Steps (in order)
1. Lease-aware `end_session()` / `aclose()` in `pythonrepl.py` — *why*: AC9 "can only schedule the current authorized worker".
2. Lease-exit outcomes in `registry._lease` — *why*: graceful for healthy, kill for unhealthy, replacement-safe.
3. Graceful drains in `retire(agent)`, `shutdown()` and the expiry sweep — *why*: AC8 "shared retirement in B".
4. Telemetry calls — *why*: spec M5 "Record graceful, terminated, killed and overdue outcomes".
5. Tests.

### `packages/ai-parrot/src/parrot/tools/pythonrepl.py` (MODIFY)
```python
# Anchor exists only after TASK-6583: '    async def end_session(self)' — re-run grep -Fc on the merged file (expect 1).
# At the top of end_session(), BEFORE the turn-owned / pool branches:
        if getattr(self, "_repl_lease_provider", None) is not None and self.execution_mode == "worker":
            # FILL IN: lease never entered (no handle, no lease stack) → return "no_worker" without acquiring;
            #          otherwise set self._retire_requested = True and return "scheduled" (idempotent)
            #          — bounded by spec §2 "Closing an unused tool must never trigger acquisition"
            ...
# In aclose() (TASK-6580/6585), where the lease stack is closed:
        # FILL IN: when _retire_requested is set, signal a graceful retirement request to the lease before closing the
        #          lease stack — distinct from the uncertainty signal; reuse TASK-6585's mechanism
```

### `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` (MODIFY)
```python
# Anchors exist only after TASK-6585: '    async def _lease(self, key: ReplSessionKey, access_revision: str)',
# '    async def retire(self, agent: str) -> None:', '    async def shutdown(self) -> None:' — re-run grep -Fc (expect 1 each).
# In _lease's exit path:
        # FILL IN: classify the exit — retire_requested | revision_changed | unsafe_reuse → detach (lock) then
        #          await pool.retire_session(token) (no lock); reset_failed | crash | ambiguous → kill; else keep the
        #          assignment with a fresh last-active stamp. Detach only when the recorded token/generation still
        #          matches — bounded by spec §2 "A delayed cleanup must never detach a replacement"
# In retire(agent) / shutdown() / expiry sweep:
        # FILL IN: one deadline = time.monotonic() + config.drain_timeout_seconds for the whole drain; idle healthy
        #          children → handle.retire(deadline=deadline); active leases fenced and retired at exit; past the
        #          deadline → kill; invalidate() unchanged (immediate kill) — bounded by AC8
        # FILL IN: _telemetry.count("closes", agent, "agent", reason=handle._retirement_outcome) and
        #          _telemetry.observe("retirement", handle._retirement_elapsed, agent, "agent", reason=...)
```

### `packages/ai-parrot/tests/repl_worker/test_pool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'def report_dir(tmp_path, monkeypatch):' test_pool.py) — :28 ; add tests at module end
class TestLeaseRetirement:
    async def test_end_session_on_unused_leased_clone_creates_nothing(self, report_dir): ...        # FILL IN
    async def test_scheduled_retirement_runs_after_materialization(self, report_dir): ...           # FILL IN: host reads still work
    async def test_retirement_keeps_agent_pool_and_other_sessions(self, report_dir): ...            # FILL IN
    async def test_next_turn_gets_fresh_namespace(self, report_dir): ...                            # FILL IN
    async def test_retire_racing_ttl_shutdown_and_cancel_reaps_once(self, report_dir): ...          # FILL IN: slot returned once
    async def test_delayed_cleanup_never_detaches_replacement(self, report_dir): ...                # FILL IN
    async def test_invalidate_still_kills_immediately(self, report_dir): ...                        # FILL IN
```

### FILL IN checklist
- [ ] lease-aware `end_session()` and `aclose()` request
- [ ] `_lease` exit classification and replacement-safe detach
- [ ] graceful drains with one budget; invalidation unchanged
- [ ] telemetry calls
- [ ] seven tests

---

## Acceptance Criteria

- [ ] AC9 (system side): `end_session()` on a leased clone schedules only its own worker; an unused clone creates nothing; the agent pool and other sessions are unchanged; the next turn starts fresh.
- [ ] AC8 (B): registry drains retire healthy children gracefully within one deadline; emergency kill preempts; racing retirements reap once and free capacity only after exit.
- [ ] Invalidation keeps the immediate kill.
- [ ] Outcomes and elapsed time are recorded through `_telemetry`.
- [ ] Existing pool tests pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py -q`

---

## Test Specification

Spec §4 Unit "Retirement" (deadline sharing, emergency preemption, no duplicate reap or slot return, cancelled callers,
replacement generation safety) and §4 Integration "Retirement" (race retirement with TTL, shutdown and cancellation).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6589` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6590 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6590
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: a4da0691a379e180c30e36ba25688ca7380d7fc5
- Closed at (UTC): 2026-12-19T11:58:43+00:00
- Fix commits: a4da0691a379e180c30e36ba25688ca7380d7fc5

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 969.2s · Tokens: n/a |
