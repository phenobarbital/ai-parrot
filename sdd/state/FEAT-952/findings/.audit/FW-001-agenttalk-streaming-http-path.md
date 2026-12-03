---
id: FW-001
query_id: Q001
type: wiki_query
intent: "Orient: AgentTalk handler and its streaming HTTP path in the knowledge graph."
executed_at: 2026-12-04T00:12:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-001 — AgentTalk streams over chunked text/plain with a NUL-framed envelope, not SSE

## Summary

`AgentTalk` (class L139-3544) serves `POST /api/v1/agents/chat/{agent_id}`; with `"stream": true` the request is routed to `AgentTalk._handle_stream_response`, which answers `Content-Type: text/plain; charset=utf-8`, `Transfer-Encoding: chunked`, `X-Parrot-Stream: chunked-aimessage`. Text chunks are written raw; the final `AIMessage` from `bot.ask_stream` is appended as JSON after a `\n\x00` separator. There is no `text/event-stream` branch in AgentTalk today. Wiki pages: `sym:…/handlers/agent.py#AgentTalk` (symbols lookup score 1.00), `#AgentTalk.post` (0.66), `#AgentTalk._handle_stream_response` (1.00).

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 139-3544
  symbol: `AgentTalk`
  excerpt: |
    AgentTalk Handler - Universal agent conversation interface.

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1586-1692
  symbol: `AgentTalk.post`
  excerpt: |
    Endpoint: POST /api/v1/agents/chat/{agent_id}
    "stream": false,
    - When ``stream=true``: HTTP chunked ``text/plain`` response.  Text
      chunks arrive progressively; the final chunk (after a ``\\n\\x00``
      separator) is a JSON object with the AIMessage metadata envelope.

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2856-3021
  symbol: `AgentTalk._handle_stream_response`
  excerpt: |
    stream_headers = {
        "Content-Type": "text/plain; charset=utf-8",
        "Transfer-Encoding": "chunked",
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Parrot-Stream": "chunked-aimessage",
        "X-Accel-Buffering": "no",
    }
    if suggestions_trailer:
        # FEAT-752 rev 0.3: opt-in framing — the literal above stays the public default.

## Notes

Signature of `_handle_stream_response`: `(self, bot, query, session_id, user_id, search_type, return_sources, use_vector_context, use_conversation_history, output_mode, format_kwargs, llm, agent_name='', client_message_id=None, avatar_bifurcate=False, suggestions_trailer=False, tenant=None, **kwargs) -> web.StreamResponse`. The wiki excerpt is truncated after the headers block.
[cross-lane: type=read, intent=read agent.py L2856-3021 in full — loop body, envelope write, trailer order, error/cancel handling, avatar bifurcation]
[cross-lane: type=grep, intent=find where post() reads the stream flag and dispatches to _handle_stream_response, and whether Accept header is consulted]
