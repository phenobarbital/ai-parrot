---
id: FC-006
query_id: Q014
type: grep
intent: "Find every SSE producer or helper library in the workspace (covers Q015 planogram pattern)."
executed_at: 2026-12-04T00:20:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-006 — SSE producers across the workspace: hand-rolled, no shared helper

## Summary

At least eight server-side `text/event-stream` producers exist, every one hand-rolling `web.StreamResponse` + `f"data: ...\n\n"`: stream.py, chat.py (legacy ChatHandler), a2ui.py, connection_events.py, openai_compat.py, a2a/server.py (3 sites), mcp/transports (sse.py, streamable_http.py) and the planogram handler. No server-side SSE library is used (`aiohttp_sse`/`sse_response`/`EventSourceResponse`: zero hits; only the client lib `aiohttp_sse_client` in mcp/transports/sse.py). Conventions diverge: named events (`event: status`) only in planogram; comment keep-alives (`: keepalive`) in a2ui.py and a KEEPALIVE_SECONDS=25 constant in connection_events.py; OpenAI `chat.completion.chunk` frames in openai_compat.py. a2ui.py's docstring states the NUL-separator format "is AgentTalk's own, not a shared convention".

## Citations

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

## Notes

chat.py L534 does `async for event in await bot.ask_stream(...)` (awaits an async generator) and JSON-encodes each yielded item including the final AIMessage — a legacy path that looks inconsistent with the current `AsyncIterator[Union[str, AIMessage]]` contract (FC-007); not investigated further. a2a/server.py and mcp/transports SSE sites were located by grep only, not read.
