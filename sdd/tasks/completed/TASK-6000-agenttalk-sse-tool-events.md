# TASK-6000: Real-time `tool_event` frames and keep-alive on the AgentTalk SSE stream (M3)

**Feature**: FEAT-952 — Server-Sent Events framing for AgentTalk HTTP streaming
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5998, TASK-5999
**Assigned-to**: unassigned

---

## Context

`bot.ask_stream` yields only text and one final `AIMessage`; tool lifecycle events go out on the
global lifecycle registry. In SSE mode the client should see them while the agent works. This task
adds `_sse_tool_events`, an async context manager that subscribes to the turn's tool events
(`in_turn_scope(turn_id)`), sets the lifecycle `turn_scope(turn_id)` around the `ask_stream` loop,
and runs a background task that writes each event as a `tool_event` frame **as soon as it happens**
(decided 2026-12-04: real time, not batched with the next text chunk as `handlers/stream.py` does).
Before the `message` frame the handler flushes it, so every `tool_event` precedes `message`.
The same task writes the SSE comment `: keep-alive` whenever `KEEPALIVE_SECONDS` (25 s) pass with
no tool event, so a long tool run does not leave the connection silent (spec v0.2, AC18).
Implements spec §2 Overview ("Tool events") and §3 Module 3. The spec marks this module **not**
delegation-eligible: cancellation and ordering under concurrency need judgement.

---

## Scope

**Ladder**: R7 · reuses `_tool_event_frame` (`handlers/stream.py:21`), the registry subscription with `in_turn_scope` / `turn_scope` (`handlers/stream.py:137-151`, `core/events/lifecycle/turn_scope.py:21`, `:30`), the late-event race handling (`handlers/stream.py:160-172`), `KEEPALIVE_SECONDS` and the comment pattern (`handlers/connection_events.py:15`, `:101-105`) · est. 50 LOC

- Add the lifecycle imports, the `turn_scope` import aliased `lifecycle_turn_scope`, and
  `from .stream import _tool_event_frame` and `from .connection_events import KEEPALIVE_SECONDS` to
  `handlers/agent.py`; add `AsyncIterator, Awaitable, Callable`
  to the `typing` import.
- Add the module-level `_sse_tool_events(stream_resp, turn_id)` async context manager.
- In `_handle_stream_response`, wrap the `ask_stream` loop in it only when `sse=True`, and call the
  yielded `flush` right after the loop, before the `message` frame.
- Make the pump write `b": keep-alive\n\n"` when it waits `KEEPALIVE_SECONDS` without an event.
- Append the five M3 tests to `test_agenttalk_sse_stream.py` and make its `_frames` helper skip comment blocks.

**NOT in scope**: editing `handlers/stream.py` (import only); importing its `_drain` (unnamed frames);
keep-alives in chunked mode or after the `message` frame; tool events in chunked mode (the chunked path must not change); any change to
`bot.ask_stream` or `AbstractTool`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | imports; `_sse_tool_events`; wrap the loop + flush when `sse` |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | append the five M3 tests; `_frames` skips comment blocks |

---

## Codebase Contract (Anti-Hallucination)

Verified against `origin/dev` at `b7f35c6779`. TASK-5998 and TASK-5999 insert lines in `agent.py`
first: locate by anchor text, not by line number.

### Verified Imports
```python
# Already in handlers/agent.py
import contextlib                                                 # verified: handlers/agent.py:9
from typing import Dict, Any, List, Optional, Tuple, Union, TYPE_CHECKING   # verified: handlers/agent.py:11 — append AsyncIterator, Awaitable, Callable
import asyncio                                                    # verified: handlers/agent.py:17
from aiohttp import web                                           # verified: handlers/agent.py:18
from navconfig.logging import logging                             # verified: handlers/agent.py:23
from parrot.core.exceptions import HumanInteractionInterrupt      # verified: handlers/agent.py:66 — insertion anchor

# To add in handlers/agent.py — each resolves today (same lines as handlers/stream.py:10-16)
from parrot.core.events.lifecycle import (
    AfterToolCallEvent,       # re-exported: packages/ai-parrot/src/parrot/core/events/lifecycle/__init__.py:41 (in __all__ :80)
    BeforeToolCallEvent,      # :40 (__all__ :79)
    ToolCallFailedEvent,      # :42 (__all__ :81)
    get_global_registry,      # :22 (from navigator_eventbus.lifecycle.global_registry; __all__ :93)
)
from parrot.core.events.lifecycle.turn_scope import in_turn_scope, turn_scope as lifecycle_turn_scope
#   turn_scope.py:21 `def turn_scope(turn_id: str) -> Iterator[None]:` (@contextlib.contextmanager)
#   turn_scope.py:30 `def in_turn_scope(turn_id: str) -> Callable[[LifecycleEvent], bool]:`
#   The alias is REQUIRED: post() has an unrelated local named `turn_scope` (handlers/agent.py:1897, 8 occurrences).
from .stream import _tool_event_frame                             # handlers/stream.py:21; stream.py does not import agent.py (no cycle)
from .connection_events import KEEPALIVE_SECONDS                  # handlers/connection_events.py:15 (`KEEPALIVE_SECONDS = 25`); it does not import agent.py

# Tests
from parrot.tools.abstract import AbstractTool, ToolResult        # verified: tests/handlers/test_stream_tool_events.py:16; abstract.py:418, :387
from parrot.models.responses import AIMessage                     # AIMessage.turn_id: Optional[str] — responses.py:168
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/stream.py  (read-only)
def _tool_event_frame(event: Any, *, turn_id: str, seq: int) -> Dict[str, Any]:   # line 21
    # returns {"type": "tool_event", "data": {"call_id", "tool_name", "turn_id", "seq", "at",
    #          "event": "started"|"finished"|"failed", ...}} — this task writes only ["data"]
# StreamHandler.stream_sse — the mechanism to mirror:
#   registry = get_global_registry()                                             # line 137
#   async def _enqueue(event): seq += 1; queue.put_nowait(_tool_event_frame(...))  # lines 140-141
#   predicate = in_turn_scope(turn_id)                                           # line 143
#   registry.subscribe(BeforeToolCallEvent, _enqueue, where=predicate)  (+ After, Failed)   # lines 145-147
#   with turn_scope(turn_id): async for chunk in bot.ask_stream(...)            # lines 151-152
#   for _ in range(3): await asyncio.sleep(0)   # late BeforeToolCallEvent: two nested create_task hops — 160-169
#   finally: for sid in sub_ids: registry.unsubscribe(sid)                       # lines 183-185

# packages/ai-parrot-server/src/parrot/handlers/connection_events.py  (read-only) — the keep-alive pattern to mirror:
#   data = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)      # line 101
#   except TimeoutError: ... await response.write(b": keep-alive\n\n")        # lines 102-105

# navigator_eventbus.lifecycle.registry.EventRegistry (installed package)
def subscribe(self, event_type, callback, *, where=None, forward_to_bus=False, bus_serializer=None) -> str:   # registry.py:146
def unsubscribe(self, subscription_id: str) -> bool:                             # registry.py:240

# packages/ai-parrot-server/src/parrot/handlers/agent.py — state AFTER TASK-5998 / TASK-5999
def _sse_frame(event: str, data: Any) -> bytes:                                  # module level, above _auth_required_from (TASK-5998)
class AgentTalk(SafeUploadMixin, BaseView):                                      # line 139
    async def _handle_stream_response(..., tenant: Optional[str] = None, sse: bool = False, **kwargs) -> web.StreamResponse:
        #   stream_turn_id = (client_message_id or str(uuid.uuid4())) if sse else client_message_id   (TASK-5998, before `try:`)
        #   try:
        #       async for chunk in bot.ask_stream(..., turn_id=stream_turn_id, ...):   # occurrences of `async for chunk in bot.ask_stream(`: 1
        #           ...
        #       response_time_ms = int((time.perf_counter() - start_time) * 1000)    # 2 occurrences in the file; use the one right after the loop
        #       if ai_message is not None: envelope = {...}; message frame ...
        #   except asyncio.CancelledError: ...   (swallowed — logged, not re-raised)       # line 3009 at b7f35c6779
        #   except Exception as e: ... error frame ...
        #   finally: ... await stream_resp.write_eof()

# Test helpers created by TASK-5998 in tests/handlers/test_agenttalk_sse_stream.py:
#   agent_module, AgentTalk, _Recorder, _frames(recorder), _stream(monkeypatch, bot, **kwargs)
# Tool pattern to copy: tests/handlers/test_stream_tool_events.py:21-24 (`_OkTool`) and its `_FakeBot` (:27-50),
#   which runs `await _OkTool(name=...).execute()` inside ask_stream so the events carry the handler's turn scope.
```

### Does NOT Exist
- ~~`get_global_registry` / `tool_event` / `text/event-stream` in `handlers/agent.py`~~ — 0 hits at `b7f35c6779`
- ~~`_sse_tool_events`~~ — created by this task
- ~~AgentTalk opening the lifecycle `turn_scope` today~~ — only `handlers/stream.py` and `parrot/cli/session.py` do
- ~~tool events inside `bot.ask_stream`~~ — the iterator yields only `str` and one final `AIMessage`
- ~~a module-level `logger` in `handlers/agent.py`~~ — none; use `logging.getLogger(__name__)` inside the function (no new module name)
- ~~`EventRegistry.subscriptions` / `subscriber_count` public API~~ — only `subscribe`, `unsubscribe`, `has_subscribers`; tests spy on subscribe/unsubscribe instead

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#_tool_event_frame",
    "sym:packages/ai-parrot/src/parrot/core/events/lifecycle/turn_scope.py#turn_scope",
    "sym:packages/ai-parrot/src/parrot/core/events/lifecycle/turn_scope.py#in_turn_scope"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Real time.** The pump task writes each frame as soon as `_enqueue` queues it — a `started` frame must
  reach the recorder while the tool is still blocked (AC11).
- **One frame, one write.** The pump and the stream loop write to the same `StreamResponse` from two
  tasks; each frame is one complete `_sse_frame(...)` passed to a single `write()` call. Do not call
  `drain()` from the pump between partial writes.
- **Ordering before `message`.** `flush()` yields three times (`asyncio.sleep(0)`), waits until every queued
  frame is written, then stops the pump. Nothing is written by the pump after `flush()` returns.
- **No hang.** If the pump ended early (a write failed), `flush()` must not wait forever on the queue.
- **Exit always cleans up** — normal end, exception, and the swallowed `CancelledError` of
  `_handle_stream_response`: cancel the pump if still running, await it, unsubscribe all three ids.
  Wrapping the loop in `async with` makes the context exit before the handler's `except` blocks write
  the `error` frame, so no `tool_event` can follow `error`.
- **Chunked path unchanged in behaviour**: with `sse=False` the wrapper is `contextlib.nullcontext()` and
  nothing new is called on `self`.
- A failed frame write is logged and ends the pump; it never raises into the stream loop.
- **Keep-alive.** The pump waits for the queue with `asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)`;
  on `TimeoutError` it writes `b": keep-alive\n\n"` in one `write()` and waits again. Read the module global
  `KEEPALIVE_SECONDS` inside the loop (not as a default argument) — because the test patches
  `agent_module.KEEPALIVE_SECONDS`. A timeout takes no queue item, so it must not call `task_done()`.
  The timer is reset by tool events only; a comment while text chunks flow is expected and harmless.

---

## Implementation Blueprint

### Steps (in order)
1. Append `AsyncIterator, Awaitable, Callable` to the `typing` line and add the three imports below `HumanInteractionInterrupt` — *why*: `_sse_tool_events` needs them; the alias avoids the `turn_scope` local in `post`.
2. Add `_sse_tool_events` right after `_sse_frame` — *why*: module level, so the chunked `SimpleNamespace` harness never needs it (spec §7).
3. Wrap the `ask_stream` loop and call `flush` after it — *why*: the context scopes the subscription to the loop and guarantees cleanup before `message` / `error` frames.
4. Append the four tests — *why*: spec §4 M3 rows (AC11, AC14).

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

Block A — imports.
```python
# occurrences: 1 (verified: grep -c 'from typing import Dict, Any, List, Optional, Tuple, Union, TYPE_CHECKING' handlers/agent.py) — line 11
# REPLACE with:
from typing import AsyncIterator, Awaitable, Callable, Dict, Any, List, Optional, Tuple, Union, TYPE_CHECKING

# occurrences: 1 (verified: grep -c 'from parrot.core.exceptions import HumanInteractionInterrupt' handlers/agent.py) — line 66
# AFTER — insert below it:

# FEAT-952: tool lifecycle events for the AgentTalk SSE stream (same mechanism as handlers/stream.py, FEAT-573)
from parrot.core.events.lifecycle import (
    AfterToolCallEvent,
    BeforeToolCallEvent,
    ToolCallFailedEvent,
    get_global_registry,
)
from parrot.core.events.lifecycle.turn_scope import in_turn_scope, turn_scope as lifecycle_turn_scope
from .stream import _tool_event_frame
from .connection_events import KEEPALIVE_SECONDS
```

Block B — the context manager.
```python
# occurrences: 1 after TASK-5998 (verify: grep -c 'def _sse_frame(' handlers/agent.py)
# AFTER — insert below the end of `_sse_frame` (its `return f"event: ...` line), above `def _auth_required_from(`:
@contextlib.asynccontextmanager
async def _sse_tool_events(
    stream_resp: web.StreamResponse, turn_id: str
) -> AsyncIterator[Callable[[], Awaitable[None]]]:
    """Stream the turn's tool lifecycle events as ``tool_event`` SSE frames, in real time.

    On enter: subscribes ``BeforeToolCallEvent`` / ``AfterToolCallEvent`` / ``ToolCallFailedEvent`` on
    ``get_global_registry()`` with ``where=in_turn_scope(turn_id)``, sets the lifecycle
    ``turn_scope(turn_id)`` for the body, and starts one background task that writes
    ``_sse_frame("tool_event", _tool_event_frame(event, turn_id=turn_id, seq=n)["data"])`` for each event
    as it arrives (``seq`` starts at 1 and increases by 1 per event). When no event arrives for
    ``KEEPALIVE_SECONDS`` the task writes the comment ``b": keep-alive\\n\\n"`` instead.

    Yields ``flush``: an awaitable callable that lets pending dispatch tasks run (three
    ``asyncio.sleep(0)`` turns), waits until every queued event has been written, and stops the task.
    After ``flush()`` returns no further ``tool_event`` frame or keep-alive is written.

    On exit — normal, error or cancellation: cancels the task if still running and removes the three
    subscriptions. A failed frame write is logged and ends the task; it never raises into the stream loop.
    """
    registry = get_global_registry()
    queue: "asyncio.Queue[Dict[str, Any]]" = asyncio.Queue()
    seq = 0

    async def _enqueue(event: Any) -> None:
        nonlocal seq
        seq += 1
        queue.put_nowait(_tool_event_frame(event, turn_id=turn_id, seq=seq)["data"])

    async def _pump() -> None:
        # FILL IN: loop forever: `data = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)`; on
        #   `TimeoutError` write `b": keep-alive\n\n"` with ONE `await stream_resp.write(...)` and continue (AC18);
        #   otherwise write `_sse_frame("tool_event", data)` with ONE
        #   `await stream_resp.write(...)`; on `Exception` (never CancelledError) log with
        #   `logging.getLogger(__name__).warning("SSE tool_event write failed for turn %s: %s", turn_id, exc)`
        #   and return; call `queue.task_done()` in a `finally` for every item taken.
        #   A failed keep-alive write is handled like a failed frame write.
        #   Bounded by AC11, AC18 and "One frame, one write" / "never raises into the stream loop".

    predicate = in_turn_scope(turn_id)
    sub_ids = [
        registry.subscribe(BeforeToolCallEvent, _enqueue, where=predicate),
        registry.subscribe(AfterToolCallEvent, _enqueue, where=predicate),
        registry.subscribe(ToolCallFailedEvent, _enqueue, where=predicate),
    ]
    pump = asyncio.create_task(_pump())

    async def flush() -> None:
        # Late BeforeToolCallEvent: two nested create_task hops before it reaches us (handlers/stream.py:160-167).
        for _ in range(3):
            await asyncio.sleep(0)
        # FILL IN: wait until the queue is fully written OR the pump has ended — e.g. race `queue.join()` against
        #   `pump` with asyncio.wait(FIRST_COMPLETED) and cancel the loser — then cancel the pump and await it.
        #   Must never block forever when the pump died. Bounded by AC11, AC14, spec §7 "Cancellation".

    try:
        with lifecycle_turn_scope(turn_id):
            yield flush
    finally:
        # FILL IN: if the pump is not done, cancel it and await it suppressing only its CancelledError; then
        #   `registry.unsubscribe(sid)` for every id in sub_ids. Bounded by AC14.
```
**Why**: spec §3 M3 skeleton — name, signature and docstring are fixed. The subscription block is the
verbatim FEAT-573 mechanism; only delivery (a pump task instead of draining before the next chunk) differs.

Block C — attach to the loop.
```python
# occurrences: 1 (verify: grep -c 'async for chunk in bot.ask_stream(' handlers/agent.py)
# REPLACE the loop head inside `try:` and re-indent the whole `async for` statement (its call arguments and body)
#   by one level, so it reads:
        try:
            async with (
                _sse_tool_events(stream_resp, stream_turn_id) if sse else contextlib.nullcontext()
            ) as flush_tool_events:
                async for chunk in bot.ask_stream(
                    # ... unchanged arguments, `turn_id=stream_turn_id,` included ...
                ):
                    # ... unchanged body (AIMessage capture, chunk write, avatar feed) ...
                if flush_tool_events is not None:
                    # FEAT-952: every tool_event precedes the message frame (AC11).
                    await flush_tool_events()

            response_time_ms = int((time.perf_counter() - start_time) * 1000)
# FILL IN: do the re-indent without changing any argument or statement of the loop; `response_time_ms` and
#   everything after it stay at their current indentation. Bounded by AC1 (chunked bytes unchanged).
```
**Why**: `async with` exits — unsubscribing and stopping the pump — before `message`, before the `except`
blocks write `error`, and on the swallowed `CancelledError` path. `contextlib.nullcontext()` yields `None`,
so the chunked path skips `flush` and calls nothing new.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (MODIFY)
```python
# occurrences: n/a — file created by TASK-5998; APPEND at end of file. Add `import asyncio` and
#   `from parrot.tools.abstract import AbstractTool, ToolResult` to the top imports.
# In `_frames` (TASK-5998): skip blocks that start with b":" (comment lines) before asserting the two-line grammar.


class _GatedTool(AbstractTool):
    """Tool whose execution blocks until the test opens ``gate`` (pattern: test_stream_tool_events.py:21)."""

    gate: asyncio.Event | None = None

    async def _execute(self, **kwargs: Any) -> ToolResult:
        if self.gate is not None:
            await self.gate.wait()
        return ToolResult(status="success", result="ok")


# FILL IN: a fake bot whose ask_stream yields "Hel", runs `await tool.execute()`, sleeps 0.01 s, yields "lo",
#   then an AIMessage with `turn_id=kwargs["turn_id"]` (AIMessage.turn_id exists — responses.py:168), so
#   `message.metadata.turn_id` is the stream's turn id. Pattern: test_stream_tool_events.py:27-50.

# FILL IN: test_tool_event_is_real_time — run `_stream(..., sse=True, client_message_id="t-1")` as a task with a
#   gated tool; poll the recorder (bounded wait, e.g. 2 s) until a `tool_event` frame with event "started" is
#   recorded; assert the gate is still closed and no "finished" frame exists yet; open the gate; await the task.
#   Note `_Recorder.last` is set when the response is created — read it after the task has started.

# FILL IN: test_tool_events_precede_message — frames: both tool_event frames come before `message`; their `seq`
#   are 1, 2; their `turn_id` equals the request's and `message["metadata"]["turn_id"]`.

# FILL IN: test_tool_events_isolated_per_turn — two concurrent streams with different client_message_id each see
#   only their own tool_event frames. `_Recorder.last` is shared: monkeypatch `agent_module.web.StreamResponse`
#   with a factory that appends every recorder to a list instead of using `_stream`'s single-recorder patch.

# FILL IN: test_sse_keepalive_when_idle — `monkeypatch.setattr(agent_module, "KEEPALIVE_SECONDS", 0.01)`; stream with
#   the gated tool; wait (bounded) until b": keep-alive\n\n" is in recorder.writes while the gate is closed; open the
#   gate; after the stream ends assert no keep-alive write comes after the `message` frame write, and that an
#   `sse=False` run of the same bot writes none.

# FILL IN: test_tool_event_subscriptions_released — monkeypatch `agent_module.get_global_registry` with a spy that
#   forwards to the real registry and records subscribe ids / unsubscribe calls; after (a) success, (b) a bot that
#   raises after its tool ran, (c) a stream task cancelled while the gated tool blocks, every subscribed id was
#   unsubscribed and no pending task runs the pump (`asyncio.all_tasks()`).
```
**Why**: the gated tool is the only deterministic way to prove "while the tool is still running" (AC11).

### FILL IN checklist
- [ ] `agent.py::_sse_tool_events._pump` — write loop with keep-alive on timeout, failure logging, `task_done`; bounded by AC11, AC18 / one write per frame
- [ ] `agent.py::_sse_tool_events.flush` — no-hang wait, stop the pump; bounded by AC11, AC14
- [ ] `agent.py::_sse_tool_events` `finally` — cancel + await pump, unsubscribe; bounded by AC14
- [ ] `agent.py::AgentTalk._handle_stream_response` — re-indent the loop under `async with`; bounded by AC1
- [ ] `test_agenttalk_sse_stream.py` — fake bot, the five M3 tests, `_frames` skipping comments; bounded by spec §4 M3 rows

---

## Acceptance Criteria

- [ ] AC8 — on success the frames are `chunk` / `tool_event` (interleaved) → `message` → [`auth_required`] → [`suggestions`] → `done`
- [ ] AC11 — a `started` frame is written before that tool finishes; every `tool_event` precedes `message`; `tool_event.turn_id == message.metadata.turn_id`; concurrent streams never see each other's events
- [ ] AC18 — with no tool event for `KEEPALIVE_SECONDS` while the agent runs, `: keep-alive\n\n` is written; none after `message`; none in chunked mode
- [ ] AC14 — after success, failure and client cancellation no subscription and no pump task remain
- [ ] AC1 — the chunked path still passes `test_suggestions_trailer.py`, `test_agent_a2ui_stream.py`, `test_agenttalk_auth_required_stream.py`, `test_stream_tool_events.py` unedited
- [ ] TASK-5998 / TASK-5999 tests still pass
- [ ] `ruff check packages/ai-parrot-server/src/parrot/handlers/agent.py packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` passes

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_a2ui_stream.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_agenttalk_auth_required_stream.py -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `test_tool_event_is_real_time` | a `started` frame is recorded while the tool is blocked on an `asyncio.Event`, before the next `chunk` |
| `test_tool_events_precede_message` | `started` and `finished` appear before `message`; `seq` is 1, 2; `turn_id` equals the request's |
| `test_tool_events_isolated_per_turn` | two concurrent streams with different turn ids never see each other's events |
| `test_sse_keepalive_when_idle` | with the interval patched to 0.01 s and a tool blocked on an `asyncio.Event`, a `: keep-alive` comment is written before the tool's `finished` frame; none after `message`; none with `sse=False` |
| `test_tool_event_subscriptions_released` | after success, after a bot error and after cancellation the registry holds no subscription from the stream and the pump task is done |

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug agent-talk-streaming-sse --feature-id FEAT-952`)
2. **Read the spec** at the path listed above, especially §2 "Tool events" and §7 "Known Risks"
3. **Check dependencies** — TASK-5998 and TASK-5999 must be `"done"` in `sdd/tasks/index/agent-talk-streaming-sse.json`
4. **Verify the Codebase Contract** — confirm `_sse_frame` and `stream_turn_id` exist (TASK-5998) and re-run each `grep -c`
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6000 agent-talk-streaming-sse verified` (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6000
- Feature: agent-talk-streaming-sse
- Implementation SHA: fd57e936fe54d8e8eda5cbd81df9729b49f991fe
- Closed at (UTC): 2026-12-04T01:02:30+00:00
- Fix commits: fd57e936fe54d8e8eda5cbd81df9729b49f991fe

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| deviation | Blueprint prescribed asyncio.wait_for for the keep-alive wait; replaced by asyncio.timeout because Python 3.11 wait_for can swallow the pump cancellation (probed on 3.11.15). Proposed convention note for its owner: do not use asyncio.wait_for in a loop that must be cancellable while Python 3.11 is supported. |
| review | Fixed a queue.join task leak on cancel during flush. feedback_id coder-feedback:64e0cae1da54fae65b5f3256, coder-review:4b7f63509e04678f56b9af2b. Merge-tier validation 33 passed. |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 539.1s · Tokens: n/a |
