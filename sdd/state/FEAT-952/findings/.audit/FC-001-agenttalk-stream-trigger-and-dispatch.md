---
id: FC-001
query_id: Q010
type: grep
intent: "Locate every streaming code path inside AgentTalk (flag parsing, StreamResponse, content types)."
executed_at: 2026-12-04T00:20:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-001 — How AgentTalk triggers streaming today

## Summary

Streaming in `AgentTalk.post` is triggered only by a JSON body flag `"stream": true` (popped into `use_stream`); the inline comment states it is "Chunked HTTP streaming (no SSE/WS/NDJSON)". There is no Accept-header or query-string negotiation for streaming: `_get_output_format` / `_get_output_mode` only inspect Accept/Content-Type for json/html/markdown/plain. Streaming is force-disabled for `OutputMode.INFOGRAPHIC` and `OutputMode.INTERACTIVE`. When `use_stream` is true, post() returns `self._handle_stream_response(...)`; the only `web.StreamResponse` in the file is created there. Routes: `/api/v1/agents/chat/{agent_id}` and `/{method_name}` (see FC-005).

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1809-1810
  symbol: `AgentTalk.post`
  excerpt: |
    # Chunked HTTP streaming (no SSE/WS/NDJSON):
    use_stream = data.pop("stream", False)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1846-1847
  symbol: `AgentTalk.post`
  excerpt: |
    # FEAT-752 rev 0.3: opt-in trailing chips frame on the stream path; popped so it never reaches the bot.
    suggestions_trailer: bool = bool(data.pop("suggestions_trailer", False))

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1864-1869
  symbol: `AgentTalk.post`
  excerpt: |
    if output_mode in (OutputMode.INFOGRAPHIC, OutputMode.INTERACTIVE):
        # These modes attach an artifact (signed URL) that must be delivered
        # atomically in the final envelope — incompatible with streaming.
        use_stream = False  # force-disable streaming for these modes

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2015-2024
  symbol: `AgentTalk.post`
  excerpt: |
    if use_stream:
        return await self._handle_stream_response(
            bot=bot,
            query=query,
            session_id=session_id,
            user_id=user_id,

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1625-1627
  symbol: `AgentTalk.post`
  excerpt: |
    - When ``stream=true``: HTTP chunked ``text/plain`` response.  Text
      chunks arrive progressively; the final chunk (after a ``\\n\\x00``
      separator) is a JSON object with the AIMessage metadata envelope.

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 541-549
  symbol: `AgentTalk._get_output_format`
  excerpt: |
    accept_header = self.request.headers.get("Accept", "application/json")
    if "application/json" in accept_header:
    elif "text/html" in accept_header:
    elif "text/markdown" in accept_header:
    elif "text/plain" in accept_header:

## Notes

No occurrence of `text/event-stream` in agent.py. The HITL resume branch (`hitl_response`, L1854-1862) returns before the stream decision, so a resume is never streamed. The `use_stream` dispatch at L2015 sits inside the same try block whose except clauses build AuthRequiredEnvelope / PausedEnvelope (see FC-003).
