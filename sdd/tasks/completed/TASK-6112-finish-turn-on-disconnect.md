# TASK-6112: Finish the turn when the client disconnects (M4)

**Feature**: FEAT-973 — AgentTalk stream failure contract — typed errors and turns that outlive the client
**Spec**: `sdd/specs/agenttalk-stream-failure-contract.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6109, TASK-6111
**Assigned-to**: unassigned

---

## Context

Spec §2 "A turn that outlives the client" (steps 1-5), §3 Module 4, AC9–AC13, AC20, AC21. Today a
failed chunk write raises out of the `async for` over `bot.ask_stream(...)`, the generator is
abandoned and the agent never finishes the turn. An agent that opts in with
`finish_turn_on_disconnect = True` keeps its stream read to the end while the handler writes nothing
more — including the independent SSE tool-event writer task (`_sse_tool_events` pump), which today
keeps writing keep-alives and queueing lifecycle events.

---

## Scope

**Ladder**: R7 · reuses the chunk writes (`agent.py:3605`, `:3607`), the `_sse_tool_events` pump write
(`agent.py:252`) and `_publish` (`agent.py:219`), `_cancel_suggestions_task` (`agent.py:3437`), the
existing `finally` that closes the avatar speaker (`agent.py:3725-3726`) · est. ~65 LOC

- `AbstractBot.finish_turn_on_disconnect: bool = False` with a docstring line.
- `_sse_tool_events(..., *, transport=None, detach: asyncio.Event | None = None)`: when `detach` is
  set the pump writes nothing (no `tool_event`, no keep-alive) and ends at its next wake-up,
  `_publish` drops events, `flush` writes nothing; subscriptions stay until context exit.
- `_handle_stream_response`: local `client_gone = False`; in SSE mode one `detach = asyncio.Event()`
  passed to `_sse_tool_events`. A chunk `write`/`drain` raising `ConnectionError`, when
  `getattr(bot, "finish_turn_on_disconnect", False)` is true → set both, one INFO log line (agent name
  + turn id), continue the loop. While set: no write, drain or avatar feed; skip `message`,
  `auth_required`, `suggestions`, `done`, `error`; no `write_eof`; avatar closed by the existing
  `finally` (not `_detach_avatar_finish`); a pending `ai_message._suggestions_task` is cancelled with
  `_cancel_suggestions_task(ai_message)` and reaped with `await asyncio.gather(task, return_exceptions=True)`.
- A failed write of the tool-event pump itself still only ends the pump; it does NOT set `client_gone`.
- Append the seven M4 tests to the server test file.

**NOT in scope**: `handler_cancellation` (host setting, documented by TASK-6113); a server-side time
limit for the detached turn (none, by design — spec §10); the FEAT-249 Mode B Redis publish
(`_maybe_publish_bifurcated_output`) is not a client write and stays as is; the WebSocket / realtime
voice handlers.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `finish_turn_on_disconnect` class attribute |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `detach` on `_sse_tool_events`; `client_gone` in `_handle_stream_response` |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py` | MODIFY | M4 tests (file created by TASK-6110) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# agent.py already imports asyncio, contextlib, logging, uuid (module top) — verified by use at agent.py:186-330
from parrot.handlers.agent import KEEPALIVE_SECONDS            # agent.py:84 (module attribute; tests patch agent_module.KEEPALIVE_SECONDS)
# test file (created by TASK-6110) already has:
from .test_agenttalk_sse_stream import _Bot, _Recorder, _frames, _message, _stream, agent_module
# add for the tool-event test:
from .test_agenttalk_sse_stream import _GatedTool               # test_agenttalk_sse_stream.py:476
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):  # line 281
    scoped_instances: bool = True                                                       # line 292
    """False keeps this agent a single shared instance on AgentTalk (requests are serialized)."""   # line 293 ← insert after

# packages/ai-parrot-server/src/parrot/handlers/agent.py
@contextlib.asynccontextmanager
async def _sse_tool_events(                                                             # line 186
    stream_resp: web.StreamResponse, turn_id: str, *, transport: asyncio.Transport | None = None   # line 187
) -> AsyncIterator[Callable[[], Awaitable[None]]]:
    def _publish(event: Any) -> None:                                                   # line 219
        queue.put_nowait(_tool_event_frame(event, turn_id=turn_id, seq=seq)["data"])    # line 224
    async def _pump() -> None:                                                          # line 236
        async with asyncio.timeout(KEEPALIVE_SECONDS): data = await queue.get()         # lines 240-241
        frame = _sse_frame("tool_event", data)                                          # line 246
        except TimeoutError: frame = b": keep-alive\n\n"                                # lines 247-248
        await stream_resp.write(frame)                                                  # line 252
    async def flush() -> None:                                                          # line 301
        while early: _publish(early.pop(next(iter(early))))                             # lines 305-306
        await stop()                                                                    # puts the None sentinel, waits for the pump

class AgentTalk(...):
    @staticmethod
    def _cancel_suggestions_task(ai_message: Optional[AIMessage]) -> None:              # line 3437 (cancels if not done; does NOT await)
    async def _handle_stream_response(self, ...):
        ai_message: Optional[AIMessage] = None                                          # line 3572
        avatar_speaker = await self._maybe_start_avatar_speaker(session_id)             # line 3577
        stream_turn_id = (client_message_id or str(uuid.uuid4())) if sse else client_message_id   # line 3579
        _sse_tool_events(stream_resp, stream_turn_id, transport=getattr(self.request, "transport", None))   # line 3582
        await stream_resp.write(_sse_frame("chunk", {"text": chunk}))                   # line 3605
        await stream_resp.write(chunk.encode("utf-8"))                                  # line 3607
        await stream_resp.drain()                                                       # line 3608
        if avatar_speaker is not None: avatar_speaker.feed(chunk)                       # lines 3609-3610
        if flush_tool_events is not None: await flush_tool_events()                     # lines 3611-3613
        response_time_ms = int((time.perf_counter() - start_time) * 1000)               # line 3615
        if ai_message is not None:  (envelope, message frame, auth_required, suggestions trailer)   # line 3617 .. 3683
        if avatar_bifurcate and ...: await self._maybe_publish_bifurcated_output(...)   # ~3687 (Redis, not a client write — keep)
        if avatar_speaker is not None: self._detach_avatar_finish(avatar_speaker, agent_name, session_id)   # lines 3700-3702
        if sse: await stream_resp.write(_sse_frame("done", {}))                          # lines 3704-3706
        except asyncio.CancelledError: ...                                               # line 3708
        except Exception as e: (error frame / raw trailer — reshaped by TASK-6110)        # line 3711
        finally: if avatar_speaker is not None: await avatar_speaker.aclose()            # lines 3724-3726
                 try: await stream_resp.write_eof()                                      # line 3728

# Test helpers (packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py)
class _Recorder:  __init__(self, **kwargs) (headers=kwargs["headers"]); writes: list[bytes]; eof: bool;
                  async write / drain / write_eof; force_close(); body                    # line 31
class _Bot(message, *, suggestions=False)  # yields "Hel", "lo\nworld", then message; with suggestions and
                                           # defer_suggestions=True sets message._suggestions_task   # line 101
async def _stream(monkeypatch, bot, *, response_factory=_Recorder, logger=None, **kwargs) -> _Recorder   # line 141
    # asserts isinstance(response, _Recorder) → a _Recorder SUBCLASS is a valid response_factory
class _GatedTool(AbstractTool)                                                           # line 476
class _ToolBot(gate, *, raises_after_tool=False)                                         # line 488 (pattern for a tool-emitting bot)
async def _wait_until(predicate)                                                         # line 545
def _has_tool_event(recorder, event_name, *, turn_id=None)                               # line 554
# keep-alive patching pattern: monkeypatch.setattr(agent_module, "KEEPALIVE_SECONDS", 0.01)   # line 674
```

### Does NOT Exist
- ~~`AbstractBot.finish_turn_on_disconnect`~~, ~~`client_gone`~~, ~~a `detach` parameter on `_sse_tool_events`~~ — added here (`grep -rn "finish_turn_on_disconnect\|client_gone" packages/*/src` → 0 hits; `grep -n detach agent.py` → only `_detach_avatar_finish`).
- ~~a helper that awaits the suggestions task~~ — `_cancel_suggestions_task` only cancels; reap inline with `asyncio.gather(task, return_exceptions=True)`.
- ~~a disconnect check on the tool-event pump's own failed write~~ — it ends the pump only (unchanged); it must not set `client_gone`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#_sse_tool_events",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response"
  ]
}
```

`_handle_stream_response` is a grandfathered long function (ARCHITECTURE.md Rule 4 ratchet): add only
the guards below — no new nesting level beyond the `try/except ConnectionError` around the chunk write.

---

## Implementation Blueprint

### Steps (in order)
1. Add the class attribute — *why*: AC9, the opt-in lives on the agent (`getattr` keeps fakes working).
2. Add `detach` to `_sse_tool_events` (pump, `_publish`, `flush`) — *why*: AC12, the pump is its own task.
3. Guard the chunk write in `_handle_stream_response` — *why*: AC11, AC13.
4. Gate everything after the loop on `client_gone`; cancel + reap suggestions — *why*: AC12, AC21.
5. Append the tests — *why*: spec §4 M4 rows.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    """False keeps this agent a single shared instance on AgentTalk (requests are serialized)."""' packages/ai-parrot/src/parrot/bots/abstract.py)
# AFTER — insert below that docstring line (verified: abstract.py:293)
    finish_turn_on_disconnect: bool = False
    """True keeps reading the agent's stream after the AgentTalk client disconnects, writing nothing more (FEAT-973)."""
```
**Why**: same declaration style as `scoped_instances` right above it. TASK-6109 edited this file
earlier (import + `should_switch_on`); re-verify the anchor.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY — `_sse_tool_events`)
```python
# occurrences: 1 (verified: grep -cF '    stream_resp: web.StreamResponse, turn_id: str, *, transport: asyncio.Transport | None = None' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# REPLACE the signature line (verified: agent.py:187)
    stream_resp: web.StreamResponse,
    turn_id: str,
    *,
    transport: asyncio.Transport | None = None,
    detach: asyncio.Event | None = None,

# occurrences: 1 (verified: grep -cF '        queue.put_nowait(_tool_event_frame(event, turn_id=turn_id, seq=seq)["data"])' ...)
# BEFORE — first statement of `_publish` (verified: agent.py:219-224)
        if detach is not None and detach.is_set():
            return

# occurrences: 1 (verified: grep -cF '                await stream_resp.write(frame)' ...)
# BEFORE — inside `_pump`, just above the write's `try:` (verified: agent.py:250-252)
            if detach is not None and detach.is_set():
                # FEAT-973 M4: the client left — write nothing more (no tool_event, no keep-alive).
                if queued:
                    queue.task_done()
                return

# `flush` (verified: agent.py:301-306): skip the `while early:` re-publish when detached (`_publish` already
# drops it — no extra code needed); `stop()` then finds the pump done or puts the sentinel as today.
```
Extend the docstring with the skeleton's sentence (spec §3 M4). **Why**: the pump wakes at least every
`KEEPALIVE_SECONDS`, so it ends at its next wake-up without being cancelled; subscriptions stay until
the context exits (unchanged `finally`).

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY — `_handle_stream_response`)
```python
# occurrences: 1 (verified: grep -cF '                _sse_tool_events(stream_resp, stream_turn_id, transport=getattr(self.request, "transport", None))' ...)
# BEFORE `try:` above it (verified: agent.py:3579-3580): add
        client_gone = False
        detach = asyncio.Event() if sse else None
# and REPLACE the call (verified: agent.py:3582) with
                _sse_tool_events(
                    stream_resp, stream_turn_id, transport=getattr(self.request, "transport", None), detach=detach
                )

# occurrences: 1 (verified: grep -cF '                            await stream_resp.write(_sse_frame("chunk", {"text": chunk}))' ...)
# REPLACE the `else:` branch body of the chunk loop (verified: agent.py:3603-3610)
                    else:
                        if client_gone:
                            continue
                        try:
                            if sse:
                                await stream_resp.write(_sse_frame("chunk", {"text": chunk}))
                            else:
                                await stream_resp.write(chunk.encode("utf-8"))
                            await stream_resp.drain()
                        except ConnectionError:
                            if not getattr(bot, "finish_turn_on_disconnect", False):
                                raise
                            client_gone = True
                            if detach is not None:
                                detach.set()
                            self.logger.info(
                                "AgentTalk client left agent '%s' turn %s; finishing the turn without writing",
                                agent_name,
                                stream_turn_id,
                            )
                            continue
                        if avatar_speaker is not None:
                            avatar_speaker.feed(chunk)

# occurrences: 1 (verified: grep -cF '            response_time_ms = int((time.perf_counter() - start_time) * 1000)' ...)
# BEFORE that line (verified: agent.py:3615) — cancel + reap the deferred suggestions task (AC21)
            if client_gone:
                self._cancel_suggestions_task(ai_message)
                _suggestions_task = getattr(ai_message, "_suggestions_task", None)
                if _suggestions_task is not None:
                    await asyncio.gather(_suggestions_task, return_exceptions=True)

# occurrences: 1 (verified: grep -cF '            if ai_message is not None:' ...)
# REPLACE (verified: agent.py:3617)
            if ai_message is not None and not client_gone:

# occurrences: 1 (verified: grep -cF '                self._detach_avatar_finish(avatar_speaker, agent_name, session_id)' ...)
# REPLACE its guard `            if avatar_speaker is not None:` (verified: agent.py:3700, the line above)
            if avatar_speaker is not None and not client_gone:

# occurrences: 1 (verified: grep -cF '                await stream_resp.write(_sse_frame("done", {}))' ...)
# REPLACE its guard `            if sse:` (verified: agent.py:3704, the line above)
            if sse and not client_gone:

# `except Exception as e:` branch (verified: agent.py:3711; reshaped by TASK-6110 — re-locate it via
# `grep -n '_sse_frame("error"' agent.py`): keep `_cancel_suggestions_task(ai_message)` and the log line;
# wrap the frame/trailer write so that `if client_gone:` writes nothing (AC12, spec §2 last sentence).

# occurrences: 1 (verified: grep -cF '                await stream_resp.write_eof()' ...)
# REPLACE the `try: await stream_resp.write_eof() except ...` block in `finally` (verified: agent.py:3727-3730)
            if not client_gone:
                try:
                    await stream_resp.write_eof()
                except Exception:
                    self.logger.warning("Unable to finish stream response for agent '%s'", agent_name, exc_info=True)
```
**Why**: the avatar speaker, when present, is closed by the existing `finally` (`aclose`) because
`_detach_avatar_finish` is skipped. Mode B Redis publish (`_maybe_publish_bifurcated_output`) is untouched.
A `RuntimeError` on the write is not a `ConnectionError` → propagates as today (AC13).

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py` (MODIFY — append)
```python
# add imports: `from .test_agenttalk_sse_stream import _GatedTool` (and asyncio/logging if not yet imported)


class _GoneRecorder(_Recorder):
    """Response whose writes fail with ConnectionResetError from the second chunk write onward."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.attempts = 0          # every write/drain/write_eof attempt AFTER the failure
        self.failed = False
        self.chunk_writes = 0

    async def write(self, data: bytes) -> None:
        if self.failed:
            self.attempts += 1
            raise ConnectionResetError("client gone")
        if data.startswith(b"event: chunk\n"):      # _sse_frame format: agent.py:155
            self.chunk_writes += 1
            if self.chunk_writes == 2:
                self.failed = True
                raise ConnectionResetError("client gone")
        await super().write(data)

    async def drain(self) -> None:
        if self.failed:
            self.attempts += 1

    async def write_eof(self) -> None:
        if self.failed:
            self.attempts += 1
        await super().write_eof()


class _CountingBot(_Bot):
    """_Bot that records whether its stream was read to the end."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.finished = False

    async def ask_stream(self, **kwargs):
        async for item in super().ask_stream(**kwargs):
            yield item
        self.finished = True


async def test_disconnect_default_abandons_turn(monkeypatch):
    bot = _CountingBot(_message())
    await _stream(monkeypatch, bot, response_factory=_GoneRecorder, sse=True)
    assert bot.finished is False


async def test_disconnect_opt_in_finishes_turn(monkeypatch):
    bot = _CountingBot(_message())
    bot.finish_turn_on_disconnect = True
    await _stream(monkeypatch, bot, response_factory=_GoneRecorder, sse=True)
    assert bot.finished is True


async def test_disconnect_opt_in_writes_nothing_more(monkeypatch):
    # FILL IN: opt-in bot; capture the recorder; assert recorder.attempts == 0, recorder.eof is False,
    #          and no "message"/"done"/"error" frame in _frames(recorder) — bounded by AC12
    ...


async def test_disconnect_opt_in_tool_events_detached(monkeypatch):
    # FILL IN: monkeypatch.setattr(agent_module, "KEEPALIVE_SECONDS", 0.01); a bot (pattern: _ToolBot line 488)
    #          that yields one chunk, a second chunk (fails), then runs a _GatedTool (gate already set) and
    #          sleeps > KEEPALIVE_SECONDS before its final AIMessage; opted in, sse=True.
    #          Assert: no tool_event frame and no b": keep-alive" in the writes after the failure,
    #          recorder.attempts == 0, the stream was read to the end — bounded by AC12
    ...


async def test_disconnect_opt_in_agent_failure_is_logged(monkeypatch):
    # FILL IN: opted-in bot that yields two chunks then raises RuntimeError; logger=MagicMock();
    #          handler returns; recorder.attempts == 0; logger.error (or the TASK-6110 log call) was called — AC12
    ...


async def test_disconnect_opt_in_cancels_deferred_suggestions(monkeypatch):
    # FILL IN: _CountingBot(_message(), suggestions=True), opted in; _stream(..., sse=True, suggestions_trailer=True)
    #          (kwarg verified: _handle_stream_response `suggestions_trailer: bool = False`, agent.py:3532); after return:
    #          bot.message._suggestions_task.done() is True (cancelled or finished — awaited before return)
    #          and no "suggestions" frame — AC21
    ...


async def test_disconnect_non_connection_error_propagates(monkeypatch):
    # FILL IN: a _Recorder subclass whose second chunk write raises RuntimeError; opted-in _CountingBot;
    #          assert bot.finished is False and the stream ends as today (error branch reached) — AC13
    ...
```
**Why**: reuse the SSE helpers (spec §4 Test Data); `_stream` accepts any `_Recorder` subclass.
`_GoneRecorder` triggers on SSE chunk frames; the M4 tests run with `sse=True`.

### FILL IN checklist
- [ ] `test_disconnect_opt_in_writes_nothing_more`
- [ ] `test_disconnect_opt_in_tool_events_detached`
- [ ] `test_disconnect_opt_in_agent_failure_is_logged`
- [ ] `test_disconnect_opt_in_cancels_deferred_suggestions`
- [ ] `test_disconnect_non_connection_error_propagates`

---

## Acceptance Criteria

- [ ] AC9 — `AbstractBot.finish_turn_on_disconnect` exists and is `False` by default.
- [ ] AC10 — with the default, a client disconnect has today's effect.
- [ ] AC11 — opted in, the agent's stream is consumed to its end after a disconnect.
- [ ] AC12 — after the disconnect no further `write`/`drain` by the handler or the tool-event writer; no `write_eof` by the handler; lifecycle events no longer queued; avatar fed nothing more.
- [ ] AC13 — only `ConnectionError` on a chunk write counts as a disconnect.
- [ ] AC20 — on a usable connection an SSE stream still ends with exactly one of `done` / `error`.
- [ ] AC21 — the deferred suggestions task is cancelled and awaited before the handler returns.
- [ ] AC14 — `test_agenttalk_sse_stream.py` passes unmodified.
- [ ] `ruff check` clean on the three files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

---

## Test Specification

`test_disconnect_default_abandons_turn`, `test_disconnect_opt_in_finishes_turn`,
`test_disconnect_opt_in_writes_nothing_more`, `test_disconnect_opt_in_tool_events_detached`,
`test_disconnect_opt_in_agent_failure_is_logged`, `test_disconnect_opt_in_cancels_deferred_suggestions`,
`test_disconnect_non_connection_error_propagates` (spec §4, M4).

---

## Agent Instructions

1. Work in the feature worktree, never on `dev`. TASK-6109 and TASK-6111 must be `done`.
2. Verify the anchors (grep -c = 1) before editing; line numbers shift after TASK-6110/6111 insertions.
3. Implement; run the Validation Commands; commit only the listed files.
4. Close with `parrot sdd task close TASK-6112 agenttalk-stream-failure-contract verified`; fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: finish_turn_on_disconnect attr, detach on _sse_tool_events, client_gone gating in _handle_stream_response; 7 M4 tests pass; SSE and resume suites unmodified.

**Deviations from spec**: none
