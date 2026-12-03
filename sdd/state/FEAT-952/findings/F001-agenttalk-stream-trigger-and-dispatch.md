---
id: F001
query_id: Q010
type: grep
intent: "Locate every streaming code path inside AgentTalk (flag parsing, StreamResponse, content types)."
executed_at: 2026-12-04T00:20:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-001, FC-002, FW-001]
---

# F001 — How AgentTalk triggers streaming today

## Summary

**[FC-001]** Streaming in `AgentTalk.post` is triggered only by a JSON body flag `"stream": true` (popped into `use_stream`); the inline comment states it is "Chunked HTTP streaming (no SSE/WS/NDJSON)". There is no Accept-header or query-string negotiation for streaming: `_get_output_format` / `_get_output_mode` only inspect Accept/Content-Type for json/html/markdown/plain. Streaming is force-disabled for `OutputMode.INFOGRAPHIC` and `OutputMode.INTERACTIVE`. When `use_stream` is true, post() returns `self._handle_stream_response(...)`; the only `web.StreamResponse` in the file is created there. Routes: `/api/v1/agents/chat/{agent_id}` and `/{method_name}` (see FC-005).

**[FC-002]** `_handle_stream_response` emits `Content-Type: text/plain; charset=utf-8` with `Transfer-Encoding: chunked` and the marker header `X-Parrot-Stream: chunked-aimessage` (`chunked-aimessage+suggestions` when `suggestions_trailer` is set). Body = raw UTF-8 text chunks from `bot.ask_stream` written as-is, then `\n\x00` + one JSON envelope built by hand from the final `AIMessage` (input, output, metadata{model, provider, session_id, turn_id, user_id, response_time, usage, finish_reason, stop_reason}, sources, tool_calls, optional a2ui_envelope, optional suggestions), then optional trailers (FC-003). The envelope is NOT `ai_message.to_dict()`. Side effects on the same loop: avatar TTS feed per chunk (FEAT-242) and bifurcated structured output via Redis (FEAT-249). No tool lifecycle events and no keep-alive are sent.

**[FW-001]** `AgentTalk` (class L139-3544) serves `POST /api/v1/agents/chat/{agent_id}`; with `"stream": true` the request is routed to `AgentTalk._handle_stream_response`, which answers `Content-Type: text/plain; charset=utf-8`, `Transfer-Encoding: chunked`, `X-Parrot-Stream: chunked-aimessage`. Text chunks are written raw; the final `AIMessage` from `bot.ask_stream` is appended as JSON after a `\n\x00` separator. There is no `text/event-stream` branch in AgentTalk today. Wiki pages: `sym:…/handlers/agent.py#AgentTalk` (symbols lookup score 1.00), `#AgentTalk.post` (0.66), `#AgentTalk._handle_stream_response` (1.00).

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

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2856-2875
  symbol: `AgentTalk._handle_stream_response`
  excerpt: |
    async def _handle_stream_response(
        self,
        bot: AbstractBot,
        query: str,
        ...
        suggestions_trailer: bool = False,
        tenant: Optional[str] = None,
        **kwargs,
    ) -> web.StreamResponse:

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2891-2903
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
        stream_headers["X-Parrot-Stream"] = "chunked-aimessage+suggestions"

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2912-2933
  symbol: `AgentTalk._handle_stream_response`
  excerpt: |
    async for chunk in bot.ask_stream(
        question=query, ... turn_id=client_message_id, llm=llm, tenant=tenant,
        defer_suggestions=suggestions_trailer, **kwargs,
    ):
        if isinstance(chunk, AIMessage):
            ai_message = chunk
        else:
            await stream_resp.write(chunk.encode("utf-8"))
            await stream_resp.drain()
            if avatar_speaker is not None: avatar_speaker.feed(chunk)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2937-2970
  symbol: `AgentTalk._handle_stream_response`
  excerpt: |
    envelope = {
        "input": ai_message.input,
        "output": ai_message.response or str(ai_message.output),
        "metadata": {"model": ..., "provider": ..., "session_id": ..., "turn_id": ...,
                     "user_id": ..., "response_time": response_time_ms, "usage": ...,
                     "finish_reason": ..., "stop_reason": ...},
        "sources": [...],      # gated by format_kwargs["include_sources"]
        "tool_calls": [...],   # name/status/output/arguments, gated by include_tool_calls
    }

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2977-2988
  symbol: `AgentTalk._handle_stream_response`
  excerpt: |
    a2ui_envelope = getattr(ai_message, "a2ui_envelope", None)
    if a2ui_envelope is not None:
        envelope["a2ui_envelope"] = a2ui_envelope
    _suggestions = _suggestions_payload(ai_message)
    if _suggestions is not None and not suggestions_trailer:
        envelope["suggestions"] = _suggestions
    separator = b"\n\x00"
    await stream_resp.write(separator + json_encoder(envelope).encode("utf-8"))
    await self._write_auth_required_trailer(stream_resp, ai_message)
    if suggestions_trailer: await self._write_suggestions_trailer(stream_resp, bot, ai_message)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 3009-3021
  symbol: `AgentTalk._handle_stream_response`
  excerpt: |
    except asyncio.CancelledError:
        self.logger.info("Stream cancelled by client for agent '%s'.", agent_name)
        self._cancel_suggestions_task(ai_message)
    except Exception as e:
        self._cancel_suggestions_task(ai_message)
        error_payload = json_encoder({"error": str(e)})
        await stream_resp.write(f"\n\x00{error_payload}".encode("utf-8"))
    finally:
        if avatar_speaker is not None: await avatar_speaker.aclose()
        await stream_resp.write_eof()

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

**From FC-001:**
No occurrence of `text/event-stream` in agent.py. The HITL resume branch (`hitl_response`, L1854-1862) returns before the stream decision, so a resume is never streamed. The `use_stream` dispatch at L2015 sits inside the same try block whose except clauses build AuthRequiredEnvelope / PausedEnvelope (see FC-003).

**From FC-002:**
Frame order on the wire: text* , NUL{envelope} , [NUL{auth_required trailer}] , [NUL{suggestions trailer}] ; on failure NUL{"error": "<str(e)>"} (raw exception text reaches the client). Excerpts above are condensed (ellipses) — line ranges are exact. Avatar speaker lifecycle (`_maybe_start_avatar_speaker`, `_detach_avatar_finish` L2707) and `_maybe_publish_bifurcated_output` are coupled to this method and must keep working under any new framing.

**From FW-001:**
Signature of `_handle_stream_response`: `(self, bot, query, session_id, user_id, search_type, return_sources, use_vector_context, use_conversation_history, output_mode, format_kwargs, llm, agent_name='', client_message_id=None, avatar_bifurcate=False, suggestions_trailer=False, tenant=None, **kwargs) -> web.StreamResponse`. The wiki excerpt is truncated after the headers block.
[cross-lane: type=read, intent=read agent.py L2856-3021 in full — loop body, envelope write, trailer order, error/cancel handling, avatar bifurcation]
[cross-lane: type=grep, intent=find where post() reads the stream flag and dispatches to _handle_stream_response, and whether Accept header is consulted]
