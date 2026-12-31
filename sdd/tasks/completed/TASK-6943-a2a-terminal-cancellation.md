# TASK-6943: Make cancellation final on the server and stop late output

**Feature**: FEAT-1102 — A2A caller isolation and terminal task integrity
**Spec**: `sdd/specs/transport-lifecycle.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6937, TASK-6942
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5 (Terminal transitions), server half. Both cancel handlers assign
`task.status = TaskStatus(state=TaskState.CANCELED)` and return; the worker keeps running and its result later
overwrites the status (`task.complete(...)`, or a direct `task.status = TaskStatus(state=TaskState.COMPLETED)`
in the stream paths) and appends artifacts. TASK-6937 made the model's writers refuse a terminal task; this
task routes every remaining server write through that guard, signals the task's own worker on cancel, and
makes a connected stream end with exactly one final status.

**Private work.** This feature is under coordinated disclosure (advisory GHSA-chw9-6998-pjgr). Commit only in
this repository; never push to, or open a pull request on, any other remote.

---

## Scope

**Ladder**: R7 · reuses `Task.complete` (`packages/ai-parrot/src/parrot/a2a/models.py:494`) · est. 110 LOC (module total, shared with TASK-6937)

- Add `A2AServer._cancel_owned_task(task_id) -> Task`, used by `_handle_cancel_task` and `_rpc_cancel_task`.
- Track the processing handle of each task (`self._task_workers`), registered before first exposure and
  released on every exit path.
- Replace every direct `task.status = ...` and bare `task.artifacts.append(...)` in the server with guarded
  writes: `Task._transition_terminal` for terminal outcomes, a terminal check before intermediate writes.
- Streams: check after each await and before each chunk; after cancellation send no buffered output, emit one
  final `statusUpdate` matching the stored state, and close.
- Cancel of an already terminal owned task → HTTP 400 / RPC -32002 (`TaskNotCancelableError`), result unchanged.
- Tests.

**NOT in scope**: the model methods (TASK-6937); ownership lookups (TASK-6941); cancelling provider-side work
that ignores cancellation (spec §7: cooperative only); push delivery.

---

## Files to Create / Modify

| File | Action | Purpose |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/a2a/server.py` | MODIFY | Guarded writes, worker handles, `_cancel_owned_task` |
| `packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py` | MODIFY | Cancel-vs-late-result tests |
| `packages/ai-parrot-server/tests/integration/test_a2a_v1_roundtrip.py` | MODIFY | Lifecycle orderings over the wire |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# already imported in server.py: asyncio, Task, TaskState, TaskStatus, Artifact, Message, serialize_task_state, web
# Task._transition_terminal(status: TaskStatus, artifact: Optional[Artifact] = None) -> bool   — added by TASK-6937
```

### Existing Signatures to Use

```python
# packages/ai-parrot-server/src/parrot/a2a/server.py  (base-commit line numbers; re-locate by function name)
def _owned_task(self, task_id) -> Optional[Task]            # added by TASK-6941
def _register_owned_task(self, task: Task) -> None          # added by TASK-6941
def _spawn_background(self, coro) -> "asyncio.Task"         # :1253 — keeps a strong ref in self._background_tasks
async def _handle_cancel_task(self, request) -> web.Response                 # :1733
#     terminal_states = {COMPLETED, FAILED, CANCELED}  (REJECTED missing); task.status = TaskStatus(state=CANCELED)  (:1746)
async def _rpc_cancel_task(self, params, version) -> Dict[str, Any]          # :1991  same pattern (:1998)
def _a2a_http_error(self, error_name: str, message: str = "") -> web.Response   # :1234
class _A2ARpcError(Exception)                                                # :71 — "TaskNotFoundError" → -32001, "TaskNotCancelableError" → -32002

# Direct state/output writers at the base commit (spec §6 "State and output writers"); recheck with
#   grep -nE "task\.status = |artifacts\.append" packages/ai-parrot-server/src/parrot/a2a/server.py
#   :589  _dispatch_a2ui_message      task.status = TaskStatus(state=COMPLETED)
#   :603  _dispatch_a2ui_message      task.artifacts.append(Artifact(... name="a2ui-response" ...))
#   :816  _on_missing_credential      task.status = TaskStatus(state=INPUT_REQUIRED)
#   :817  _on_missing_credential      task.artifacts.append(<consent artifact>)
#   :1550 _stream_with_ask_stream     task.artifacts.append(artifact)
#   :1565 _stream_with_ask_stream     task.status = TaskStatus(state=COMPLETED)
#   :1595 _stream_fallback            task.artifacts.append(artifact)
#   :1609 _stream_fallback            task.status = TaskStatus(state=COMPLETED)
#   :1746 _handle_cancel_task, :1998 _rpc_cancel_task
# Guarded already by TASK-6937 (model methods): task.working / task.complete / task.fail call sites.

# packages/ai-parrot/src/parrot/a2a/models.py
# _TERMINAL_STATES (private frozenset, added by TASK-6937): COMPLETED, FAILED, CANCELED, REJECTED
```

### Does NOT Exist

- `A2AServer._cancel_owned_task`, `self._task_workers` — this task adds them.
- `Task.cancel()` — no such method; cancel through `task._transition_terminal(TaskStatus(state=TaskState.CANCELED))`.
- A per-task `asyncio.Event` or cancellation token on `Task` — none; add no field to the wire model.
- `TaskNotCancelableError` as a Python exception class to raise — on REST use `self._a2a_http_error("TaskNotCancelableError")`,
  on RPC raise `_A2ARpcError("TaskNotCancelableError")`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/a2a/server.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/integration/test_a2a_v1_roundtrip.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/a2a/server.py#A2AServer",
    "sym:packages/ai-parrot/src/parrot/a2a/models.py#Task"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- Order on cancel: authorize → mark CANCELED (model guard) → signal the worker. Marking first means a result
  that races the signal is already refused.
- Signal only the handle registered for that task. Never `cancel()` the aiohttp request handler task of a
  blocking `message/send`, and never another task's worker: for a blocking request no handle is registered,
  the terminal guard alone discards the late result.
- No `await` between setting a terminal status and appending its artifact.
- A stream that loses to cancellation: stop reading/forwarding chunks, drop anything buffered, send one final
  `statusUpdate` with the stored state, end the response. Already sent chunks are not retracted.
- Release the handle in a done-callback so it is removed on success, failure and cancellation alike.
- `asyncio.CancelledError` inside the worker must not be turned into `task.fail(...)`.

---

## Implementation Blueprint

### Steps (in order)

1. Add `self._task_workers` in `__init__` and the helpers `_track_worker` and `_cancel_owned_task`.
2. Register the handle at both `returnImmediately` sites.
3. Rewrite both cancel handlers on top of `_cancel_owned_task`.
4. Convert the eight direct writers listed in the contract.
5. Add the stream checks.
6. Tests.

### `packages/ai-parrot-server/src/parrot/a2a/server.py` (MODIFY)

```python
# In __init__, BELOW `self._task_owners: Dict[str, tuple] = {}` (added by TASK-6941; occurrences: 1):
        # FEAT-1102 — task id → background processing handle (returnImmediately only).
        self._task_workers: Dict[str, "asyncio.Task"] = {}

# Insert directly BELOW the `_spawn_background` method (anchor `    def _spawn_background(self, coro) -> "asyncio.Task":`,
# occurrences: 1, :1253):
    def _track_worker(self, task: Task, worker: "asyncio.Task") -> None:
        """Record the processing handle of ``task`` and release it when the worker exits."""
        self._task_workers[task.id] = worker
        worker.add_done_callback(lambda _w, tid=task.id: self._task_workers.pop(tid, None))

    def _cancel_owned_task(self, task_id: Optional[str]) -> Task:
        """Authorize, then cancel. Distinguish an unavailable task from an owned terminal task.

        Raises:
            LookupError: The task is missing, foreign or unowned.
            RuntimeError: The task is owned but already terminal.
        """
        task = self._owned_task(task_id)
        if task is None:
            raise LookupError("task not found")
        if not task._transition_terminal(TaskStatus(state=TaskState.CANCELED)):
            raise RuntimeError("task not cancelable")
        worker = self._task_workers.get(task.id)
        if worker is not None and not worker.done():
            worker.cancel()
        return task
```

```python
# returnImmediately sites (2; in _handle_send_message and _rpc_send_message). Replace
#   `self._spawn_background(self.process_message(message, task=task))`
# with:
                self._track_worker(task, self._spawn_background(self.process_message(message, task=task)))

# _handle_cancel_task — replace the body after `task_id = request.match_info["task_id"]` with:
        try:
            task = self._cancel_owned_task(task_id)
        except LookupError:
            return self._a2a_http_error("TaskNotFoundError")
        except RuntimeError:
            return self._a2a_http_error("TaskNotCancelableError")
        return self._versioned_response(task.to_dict(version), version)

# _rpc_cancel_task — same, raising _A2ARpcError("TaskNotFoundError") / _A2ARpcError("TaskNotCancelableError").
# FILL IN: keep the not-found message identical to the one TASK-6941 chose for the other lookups — AC7.
```

```python
# process_message — in the existing `except Exception as e:` handler nothing changes (task.fail is guarded).
# Add ABOVE it:
        except asyncio.CancelledError:
            # Cancellation won: the task is already CANCELED. Do not record a failure.
            raise

# Direct writers — conversions:
#   _stream_fallback          artifact + COMPLETED  →
        result = await self._ask_agent(question, message)
        artifact = Artifact.from_response(result)
        if not task._transition_terminal(TaskStatus(state=TaskState.COMPLETED), artifact):
            await self._send_final_status(response, task, version)   # FILL IN: see below
            return
#   _dispatch_a2ui_message    build the response artifact first, then one
#                             `task._transition_terminal(TaskStatus(state=TaskState.COMPLETED), artifact_or_None)`
#   _on_missing_credential    INPUT_REQUIRED is not terminal: guard with
#                             `if task.status.state in {COMPLETED, FAILED, CANCELED, REJECTED}: return <existing sentinel>`
#                             before assigning status and appending the consent artifact.
#   _stream_with_ask_stream   FILL IN: before each chunk is sent and after each await, check the task state; on a
#                             terminal state stop iterating, drop the buffer, do not append the artifact. Replace
#                             the final `task.status = COMPLETED` with `_transition_terminal(...)`.
# FILL IN: add a private `_send_final_status(response, task, version)` only if the same "one final
# statusUpdate from the stored state" block would otherwise be written three times; it emits
# {"statusUpdate": {"taskId", "contextId", "status": {"state": serialize_task_state(task.status.state, version)},
# "final": True}} — bounded by AC15 (exactly one final status, matching the stored outcome).
# FILL IN: the terminal-state set used in server.py — import nothing new; compare with the four TaskState
# members inline or through a private module constant in server.py. Do not import `_TERMINAL_STATES` from
# parrot.a2a.models (private to that module).
```

**Why this shape**: `_cancel_owned_task` is the name and contract fixed by the Interface Skeleton ("Authorize
first. Distinguish an unavailable task from an owned terminal task, then signal its worker"). Marking before
signalling is what makes cancellation win a race (spec §3 Module 5).

### Tests (MODIFY)

```python
# packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py — append:
class TestCancelWinsAgainstLateResult:
    """TASK-6943 — AC12–AC15."""

    @pytest.mark.parametrize("late", ["success", "failure"])
    async def test_cancel_wins_against_late_result(self, aiohttp_client, mock_agent, late):
        # FILL IN: mock_agent.ask waits on an asyncio.Event (no sleeps). Send returnImmediately, cancel the
        # task, release the event with a result or an exception, await the worker. Then GET the task: state
        # CANCELED, no artifact, history unchanged; server._task_workers has no entry for it — AC12, AC13.
        ...

    async def test_completion_first_then_cancel(self, aiohttp_client, a2a_app):
        # FILL IN: complete a task, cancel it → 400 on REST / -32002 on RPC, artifact still present — AC14.
        ...

    async def test_cancel_does_not_touch_other_worker(self, aiohttp_client, mock_agent):
        # FILL IN: two in-flight tasks of the same caller; cancel one; release both; the other COMPLETES — AC13.
        ...

    async def test_blocking_request_is_not_cancelled(self, aiohttp_client, mock_agent):
        # FILL IN: blocking message/send held on an event has no entry in _task_workers.
        ...

    async def test_stream_emits_one_final_status(self, aiohttp_client, mock_agent):
        # FILL IN: streaming agent yields one chunk then waits on an event; cancel; release more chunks.
        # Parse the SSE body: exactly one frame with "final": true, state canceled, and no artifactUpdate
        # after the cancel — AC15.
        ...
```

`test_a2a_v1_roundtrip.py` (anchor `class TestV1Roundtrip:`, occurrences 1): add the lifecycle orderings of
spec §4 Integration "Lifecycle" — cancel before the worker starts, during streaming, after consent suspension
and after completion — each asserting the final event and a subsequent read agree.

### FILL IN checklist

- [ ] RPC cancel handler; identical not-found text.
- [ ] `_stream_with_ask_stream` checks and guarded completion; `_send_final_status` decision.
- [ ] Terminal-set constant in server.py.
- [ ] Five unit test bodies and the roundtrip lifecycle tests.
- [ ] After editing: `grep -nE "task\.status = " packages/ai-parrot-server/src/parrot/a2a/server.py` shows only
      the guarded INPUT_REQUIRED assignment.

---

## Acceptance Criteria

Covers: AC12, AC13, AC14, AC15, AC16, AC18

- [ ] No server path changes the status, artifacts or history of a terminal task, including late success and failure.
- [ ] Authorized cancellation signals only that task's worker, suppresses later output and releases the handle.
- [ ] Cancelling an owned terminal task returns 400 / -32002 and leaves the saved result unchanged.
- [ ] A connected stream emits exactly one final status equal to the stored state and sends no buffered output
      after cancellation.
- [ ] The spec §4 regression suite passes; nothing public is added beyond the spec.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_a2a_v1_roundtrip.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_a2a_v1_jsonrpc.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_a2a_push_notifications.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_a2a_credential_gate.py -q`
- `pytest packages/ai-parrot-server/tests/test_a2a_a2ui_dispatch.py -q`

Run with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`. Only the first two files are edited
by this task; the others must stay green.

---

## Test Specification

See the blueprint. Deterministic barriers (`asyncio.Event`) only; no timing sleeps.

---

## Agent Instructions

1. Read this file and spec §3 Module 5.
2. Verify the Codebase Contract; TASK-6937 and TASK-6942 must be merged. Re-run the writer grep from the
   contract and treat any writer not listed there as in scope for this task's guard.
3. Implement exactly the three files above.
4. Run every Validation Command.
5. Commit only these files: `feat(transport-lifecycle): TASK-6943 — final cancellation and guarded task writes`.
6. Do not push to any remote other than this repository's `origin`.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-31
**Notes**: Cancel marks the task first, then signals only its background worker; server writes are guarded; streams
emit one final status taken from the stored state. The only remaining `task.status =` is the guarded
INPUT_REQUIRED write.
Reuse Assessment | terminal writes | Task._transition_terminal, _spawn_background | all writers and streams
Decision | R7 | no worker registry or cancel helper existed | private helpers
Close | omitted: none | unverified: real providers | residual: see below

**Residual** (cooperative cancellation, spec §7): a connected stream whose provider yields nothing after the cancel
stays open until the next chunk or the generator ends. Blocking requests have no worker handle; their late result is
discarded by the guard. A tool already running is not interrupted on blocking requests.

**Deviations from spec**: the A2UI stream now reports the stored task state (it always reported `completed`).
