---
id: FW-003
query_id: Q003
type: wiki_page
intent: "Read the existing SSE endpoint page to get its frame contract."
executed_at: 2026-12-04T00:12:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-003 — StreamHandler.stream_sse frame contract and per-turn tool_event frames (FEAT-573)

## Summary

`StreamHandler.stream_sse` (`POST /bots/{bot_id}/stream/sse`) is the reference SSE implementation: it prepares a `web.StreamResponse` with SSE headers, mints a `turn_id`, subscribes `BeforeToolCallEvent`/`AfterToolCallEvent`/`ToolCallFailedEvent` on the global registry scoped by `in_turn_scope(turn_id)`, runs `bot.ask_stream` inside `turn_scope(turn_id)` and drains queued `tool_event` frames between text frames. Frame grammar (TASK-3409, FEAT-573): `{"content": delta}`, `{"type":"tool_event","data":{…}}`, `{"type":"ai_message","data": AIMessage.to_dict()}`, then `[DONE]`; errors as `error: Internal streaming error`. The module-level helpers `_tool_event_frame` and `_drain` are reusable. TASK-3409 explicitly left AgentTalk's chunked transport out of scope.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 114-187
  symbol: `StreamHandler.stream_sse`
  excerpt: |
    headers={
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "Access-Control-Allow-Origin": "*",
        "X-Accel-Buffering": "no",  # Disable nginx buffering
    },

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 114-187
  symbol: `StreamHandler.stream_sse`
  excerpt: |
    with turn_scope(turn_id):
        async for chunk in bot.ask_stream(prompt, **ask_kwargs):
            if isinstance(chunk, AIMessage):
                ai_message = chunk
                continue
            await _drain(queue, response)
            sse_data = f"data: {json_encoder({'content': chunk})}\n\n"
            await response.write(sse_data.encode("utf-8"))
            await response.drain()

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 21-55
  symbol: `_tool_event_frame`
  excerpt: |
    (event: Any, *, turn_id: str, seq: int) -> Dict[str, Any]
    Build the ``tool_event`` SSE frame body for one lifecycle tool event.

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 58-63
  symbol: `_drain`
  excerpt: |
    (queue: 'asyncio.Queue[Dict[str, Any]]', response: web.StreamResponse) -> None
    Write every queued tool_event frame to ``response`` (non-blocking on an empty queue).

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 484-518
  symbol: `StreamHandler.configure_routes`
  excerpt: |
    app.router.add_post("/bots/{bot_id}/stream/sse", self.stream_sse)
    app.router.add_post("/bots/{bot_id}/stream/ndjson", self.stream_ndjson)
    app.router.add_post("/bots/{bot_id}/stream/chunked", self.stream_chunked)
    app.router.add_get("/bots/{bot_id}/stream/ws", self.stream_websocket)

- path: `sdd/tasks/completed/TASK-3409-server-sse-tool-event-frames.md`
  symbol: `TASK-3409`
  excerpt: |
    **Feature**: FEAT-573 — Agent Terminal Workspace for `parrot agent`
    **NOT in scope**: `stream_ndjson`, `stream_chunked`, `stream_websocket` (unchanged); the CLI-side
    parser (TASK-3408); AgentTalk's chunked transport (`handlers/agent.py`); ...

## Notes

`stream_sse` is POST-only (body via `request.json()`), so browser `EventSource` (GET-only) cannot consume it; clients need fetch + ReadableStream. It sends `Access-Control-Allow-Origin: *` itself. FEAT-446 (TASK-2324) removed the auth excludes: all four `/bots/{bot_id}/stream/*` routes are authenticated by navigator-auth. `StreamHandler` resolves bots by `bot_id` with none of AgentTalk's PBAC / session ToolManager / HITL / trailer logic. Wiki ids: `sym:…/handlers/stream.py#StreamHandler.stream_sse` (0.95), `file:sdd/tasks/completed/TASK-3409-server-sse-tool-event-frames.md` (1.00). The wiki excerpt truncates the tail of `stream_sse` (final frame, [DONE], finally/unsubscribe).
[cross-lane: type=read, intent=read stream.py L150-187 for the ai_message frame, [DONE], error frame and unsubscribe finally block]
[cross-lane: type=grep, intent=locate turn_scope / in_turn_scope / get_global_registry definitions and whether AgentTalk already opens a turn_scope]
