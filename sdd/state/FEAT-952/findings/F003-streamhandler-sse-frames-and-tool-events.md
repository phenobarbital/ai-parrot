---
id: F003
query_id: Q012
type: read
intent: "Read the existing SSE endpoint and its tool_event frame helpers."
executed_at: 2026-12-04T00:20:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-004, FC-005, FC-006, FW-002, FW-003, FW-004]
---

# F003 — StreamHandler.stream_sse: existing SSE frame contract (+ tool_event)

## Summary

**[FC-004]** `POST /bots/{bot_id}/stream/sse` already streams `bot.ask_stream` as SSE: headers `text/event-stream`, `no-cache`, `keep-alive`, `Access-Control-Allow-Origin: *`, `X-Accel-Buffering: no`. Every frame is an unnamed `data:` line (no `event:`/`id:`/`retry:` fields): text → `data: {"content": chunk}`; tool lifecycle → `data: {"type":"tool_event","data":{call_id, tool_name, turn_id, seq, at, event: started|finished|failed, ...}}`; final → `data: {"type":"ai_message","data": ai_message.to_dict()}`; terminator `data: [DONE]`. Tool events come from subscribing Before/After/ToolCallFailed events on the global lifecycle registry filtered by `in_turn_scope(turn_id)` and running `ask_stream` inside `turn_scope(turn_id)`. The request body uses `prompt` (not `query`), and none of AgentTalk's PBAC, session ToolManager, auth collection, suggestions or avatar logic runs here. Error path writes `error: Internal streaming error` (not a valid SSE data field).

**[FC-005]** StreamHandler exposes one route per transport (`/bots/{bot_id}/stream/sse|ndjson|chunked|ws`) — transport is chosen by URL, not negotiated. NDJSON uses typed lines `{"type":"content","data":chunk,"timestamp"}`, `{"type":"ai_message","data":...}`, `{"done":true}`. These routes rely on navigator-auth's global middleware (FEAT-446). AgentTalk is a class-based view registered by the bot manager at `/api/v1/agents/chat/{agent_id}` and `/api/v1/agents/chat/{agent_id}/{method_name}`; the same manager instantiates `StreamHandler()` and calls `configure_routes`. AgentTalk is imported (subclassed/reused) by agent_voice.py, a2ui.py and infographic.py.

**[FC-006]** At least eight server-side `text/event-stream` producers exist, every one hand-rolling `web.StreamResponse` + `f"data: ...\n\n"`: stream.py, chat.py (legacy ChatHandler), a2ui.py, connection_events.py, openai_compat.py, a2a/server.py (3 sites), mcp/transports (sse.py, streamable_http.py) and the planogram handler. No server-side SSE library is used (`aiohttp_sse`/`sse_response`/`EventSourceResponse`: zero hits; only the client lib `aiohttp_sse_client` in mcp/transports/sse.py). Conventions diverge: named events (`event: status`) only in planogram; comment keep-alives (`: keepalive`) in a2ui.py and a KEEPALIVE_SECONDS=25 constant in connection_events.py; OpenAI `chat.completion.chunk` frames in openai_compat.py. a2ui.py's docstring states the NUL-separator format "is AgentTalk's own, not a shared convention".

**[FW-002]** The graph surfaces three hand-rolled SSE producers, all built on `aiohttp.web.StreamResponse` with manual `data: …\n\n` framing (no SSE helper library surfaced): `StreamHandler.stream_sse` (score 0.95), `PlanogramComplianceHandler._sse_stream` (score 1.00) and `OpenAIChatCompletions._stream_response` in `handlers/openai_compat.py` (FEAT-247, score 0.71 on Q006). Each uses its own frame grammar: default-event JSON frames + `[DONE]`, named events (`event: status`), and OpenAI `chat.completion.chunk` + `data: [DONE]` respectively.

**[FW-003]** `StreamHandler.stream_sse` (`POST /bots/{bot_id}/stream/sse`) is the reference SSE implementation: it prepares a `web.StreamResponse` with SSE headers, mints a `turn_id`, subscribes `BeforeToolCallEvent`/`AfterToolCallEvent`/`ToolCallFailedEvent` on the global registry scoped by `in_turn_scope(turn_id)`, runs `bot.ask_stream` inside `turn_scope(turn_id)` and drains queued `tool_event` frames between text frames. Frame grammar (TASK-3409, FEAT-573): `{"content": delta}`, `{"type":"tool_event","data":{…}}`, `{"type":"ai_message","data": AIMessage.to_dict()}`, then `[DONE]`; errors as `error: Internal streaming error`. The module-level helpers `_tool_event_frame` and `_drain` are reusable. TASK-3409 explicitly left AgentTalk's chunked transport out of scope.

**[FW-004]** `PlanogramComplianceHandler._sse_stream(job_id)` is a small polling SSE stream: minimal headers (`Content-Type`, `Cache-Control`, `X-Accel-Buffering`), named events (`event: status`, `event: error`), swallows `asyncio.CancelledError` on client disconnect and always `write_eof()` in `finally`. It is the only in-repo use of the SSE `event:` field; it sends no `id:`/`retry:` fields and no keep-alive comments.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 21-55
  symbol: `_tool_event_frame`
  excerpt: |
    def _tool_event_frame(event: Any, *, turn_id: str, seq: int) -> Dict[str, Any]:
        data = {"call_id": event.trace_context.span_id, "tool_name": event.tool_name,
                "turn_id": turn_id, "seq": seq, "at": event.timestamp.isoformat()}
        if isinstance(event, BeforeToolCallEvent):
            data.update(event="started", args_summary=dict(event.args_summary or {}))
        ...
        return {"type": "tool_event", "data": data}

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 58-63
  symbol: `_drain`
  excerpt: |
    while not queue.empty():
        frame = queue.get_nowait()
        await response.write(f"data: {json_encoder(frame)}\n\n".encode("utf-8"))
        await response.drain()

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 114-187
  symbol: `StreamHandler.stream_sse`
  excerpt: |
    predicate = in_turn_scope(turn_id)
    sub_ids = [registry.subscribe(BeforeToolCallEvent, _enqueue, where=predicate), ...]
    with turn_scope(turn_id):
        async for chunk in bot.ask_stream(prompt, **ask_kwargs):
            if isinstance(chunk, AIMessage): ai_message = chunk; continue
            await _drain(queue, response)
            sse_data = f"data: {json_encoder({'content': chunk})}\n\n"
    ...
    meta_event = f"data: {json_encoder({'type': 'ai_message', 'data': ai_message.to_dict()})}\n\n"
    await response.write(b"data: [DONE]\n\n")

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 10-16
  symbol: `stream` (module imports)
  excerpt: |
    from parrot.core.events.lifecycle import (
        AfterToolCallEvent, BeforeToolCallEvent, ToolCallFailedEvent, get_global_registry,
    )
    from parrot.core.events.lifecycle.turn_scope import in_turn_scope, turn_scope  # provided by TASK-3402

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 178-186
  symbol: `StreamHandler.stream_sse`
  excerpt: |
    except asyncio.CancelledError as e:
        raise web.HTTPInternalServerError(reason="Client disconnected during streaming.") from e
    except Exception as e:
        logger.error("SSE stream error: %s", e, exc_info=True)
        await response.write(b"error: Internal streaming error\n\n")
    finally:
        for sid in sub_ids: registry.unsubscribe(sid)

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 189-243
  symbol: `StreamHandler.stream_ndjson`
  excerpt: |
    "Content-Type": "application/x-ndjson",
    ...
    json_encoder({"type": "content", "data": chunk, "timestamp": asyncio.get_event_loop().time()}) + "\n"
    ...
    await response.write(json_encoder({"done": True}).encode("utf-8") + b"\n")

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 484-518
  symbol: `StreamHandler.configure_routes`
  excerpt: |
    app.router.add_post("/bots/{bot_id}/stream/sse", self.stream_sse)
    app.router.add_post("/bots/{bot_id}/stream/ndjson", self.stream_ndjson)
    app.router.add_post("/bots/{bot_id}/stream/chunked", self.stream_chunked)
    app.router.add_get("/bots/{bot_id}/stream/ws", self.stream_websocket)

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: 2546-2547
  symbol: `AgentTalk` (route registration)
  excerpt: |
    router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)
    router.add_view("/api/v1/agents/chat/{agent_id}/{method_name}", AgentTalk)

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: 2773-2774
  symbol: `StreamHandler` (route registration)
  excerpt: |
    st = StreamHandler()
    st.configure_routes(self.app)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent_voice.py`
  lines: 47
  symbol: `AgentTalk` (import)
  excerpt: |
    from .agent import AgentTalk

- path: `packages/ai-parrot-server/src/parrot/handlers/a2ui.py`
  lines: 51
  symbol: `AgentTalk` (import)
  excerpt: |
    from parrot.handlers.agent import AgentTalk

- path: `packages/ai-parrot-server/src/parrot/handlers/infographic.py`
  lines: 27
  symbol: `AgentTalk` (import)
  excerpt: |
    from .agent import AgentTalk

- path: `packages/ai-parrot-server/src/parrot/handlers/a2ui.py`
  lines: 304-345
  symbol: `_get_stream`
  excerpt: |
    """GET — SSE stream of queued ``callRendererFunction`` envelopes for the session.
    Standard ``text/event-stream`` framing — NEVER the AgentTalk
    ``b'\\n\\x00'`` chunked-AIMessage separator (spec §7: that format is
    AgentTalk's own, not a shared convention).
    """
    response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache"})
    ...
    if not delivered_any:
        await response.write(b": keepalive\n\n")

- path: `packages/ai-parrot-server/src/parrot/handlers/connection_events.py`
  lines: 15-22
  symbol: `_SSE_HEADERS`
  excerpt: |
    KEEPALIVE_SECONDS = 25
    SUBSCRIBE_TIMEOUT_SECONDS = 5
    _SSE_HEADERS = {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }

- path: `packages/ai-parrot-server/src/parrot/handlers/chat.py`
  lines: 522-559
  symbol: `stream` branch of the legacy chat handler POST
  excerpt: |
    if stream:
        response = web.StreamResponse(status=200, headers={'Content-Type': 'text/event-stream', ...})
        async for event in await bot.ask_stream(question=question, ...):
            payload = json_encoder(event)
            message = f"data: {payload}\n\n"
        ...
        error_payload = json_encoder({"event": "error", "data": str(exc)})

- path: `packages/ai-parrot-server/src/parrot/handlers/openai_compat.py`
  lines: 389-421
  symbol: `_sse_chunk` (caller)
  excerpt: |
    resp = web.StreamResponse(status=200, headers={"Content-Type": "text/event-stream", ...})
    async_stream: AsyncIterator[Union[str, AIMessage]] = bot.ask_stream(question, session_id=session_id)
    async for chunk in async_stream:
        if isinstance(chunk, AIMessage): ai_message = chunk
        else: await _write_sentences(flattener.feed(chunk))

- path: `packages/ai-parrot-pipelines/src/parrot_pipelines/handlers/planogram_compliance.py`
  lines: 261-296
  symbol: `PlanogramComplianceHandler._sse_stream`
  excerpt: |
    response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    await response.write(f"event: status\ndata: {event_data}\n\n".encode())
    ...
    except asyncio.CancelledError:
        pass

- path: `packages/ai-parrot-server/src/parrot/a2a/server.py`
  lines: 1311
  symbol: `a2a.server` (SSE site 1 of 3; also L1738, L1913)
  excerpt: |
    "Content-Type": "text/event-stream",

- path: `packages/ai-parrot-server/src/parrot/mcp/transports/sse.py`
  lines: 9
  symbol: `aiohttp_sse_client` (import)
  excerpt: |
    from aiohttp_sse_client import client as sse_client

- path: `packages/ai-parrot-server/src/parrot/handlers/openai_compat.py`
  symbol: `OpenAIChatCompletions._stream_response`
  excerpt: |
    Stream the completion as OpenAI ``chat.completion.chunk`` SSE frames.

- path: `sdd/tasks/completed/TASK-3409-server-sse-tool-event-frames.md`
  symbol: `TASK-3409`
  excerpt: |
    **Feature**: FEAT-573 — Agent Terminal Workspace for `parrot agent`
    **NOT in scope**: `stream_ndjson`, `stream_chunked`, `stream_websocket` (unchanged); the CLI-side
    parser (TASK-3408); AgentTalk's chunked transport (`handlers/agent.py`); ...

## Notes

**From FC-004:**
`_tool_event_frame` and `_drain` are module-level, underscore-private helpers in stream.py — reusable by AgentTalk only via import of private names or by extraction to a shared module. agent.py has no reference to `tool_event`, `get_global_registry` or the lifecycle `turn_scope` (grep: zero hits besides the unrelated ExitStack variable). Excerpts are condensed; line ranges exact. The L160-170 comment documents a race: three `asyncio.sleep(0)` turns are needed before the final drain so a late ToolStarted is not lost.

**From FC-005:**
`stream_chunked` (L245-285) was not read in detail. Whether agent_voice.py / infographic.py subclass AgentTalk and inherit `_handle_stream_response` was not verified (only the import lines were seen) — a changed stream contract may propagate to them.

**From FC-006:**
chat.py L534 does `async for event in await bot.ask_stream(...)` (awaits an async generator) and JSON-encodes each yielded item including the final AIMessage — a legacy path that looks inconsistent with the current `AsyncIterator[Union[str, AIMessage]]` contract (FC-007); not investigated further. a2a/server.py and mcp/transports SSE sites were located by grep only, not read.

- [FW-002] on `_sse_chunk`:
  excerpt: |
    def _sse_chunk(completion_id, created, model): Build one OpenAI ``chat.completion.chunk`` SSE frame.

**From FW-002:**
Line numbers for `openai_compat.py` symbols were not returned by the module page (API outline only).
[cross-lane: type=grep, intent=confirm no aiohttp_sse / sse helper dependency exists and list any other text/event-stream producer]

**From FW-003:**
`stream_sse` is POST-only (body via `request.json()`), so browser `EventSource` (GET-only) cannot consume it; clients need fetch + ReadableStream. It sends `Access-Control-Allow-Origin: *` itself. FEAT-446 (TASK-2324) removed the auth excludes: all four `/bots/{bot_id}/stream/*` routes are authenticated by navigator-auth. `StreamHandler` resolves bots by `bot_id` with none of AgentTalk's PBAC / session ToolManager / HITL / trailer logic. Wiki ids: `sym:…/handlers/stream.py#StreamHandler.stream_sse` (0.95), `file:sdd/tasks/completed/TASK-3409-server-sse-tool-event-frames.md` (1.00). The wiki excerpt truncates the tail of `stream_sse` (final frame, [DONE], finally/unsubscribe).
[cross-lane: type=read, intent=read stream.py L150-187 for the ai_message frame, [DONE], error frame and unsubscribe finally block]
[cross-lane: type=grep, intent=locate turn_scope / in_turn_scope / get_global_registry definitions and whether AgentTalk already opens a turn_scope]

**From FW-004:**
Wiki id: `sym:packages/ai-parrot-pipelines/src/parrot_pipelines/handlers/planogram_compliance.py#PlanogramComplianceHandler._sse_stream` (score 1.00). Pattern reference only — unrelated to bot streaming.
