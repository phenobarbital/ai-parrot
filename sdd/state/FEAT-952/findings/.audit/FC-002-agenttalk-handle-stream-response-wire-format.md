---
id: FC-002
query_id: Q011
type: read
intent: "Read AgentTalk's current streaming implementation end to end (line range from Q010)."
executed_at: 2026-12-04T00:20:00Z
duration_ms: 0
parent_id: FC-001
depth: 1
---

# FC-002 — AgentTalk._handle_stream_response: exact wire format

## Summary

`_handle_stream_response` emits `Content-Type: text/plain; charset=utf-8` with `Transfer-Encoding: chunked` and the marker header `X-Parrot-Stream: chunked-aimessage` (`chunked-aimessage+suggestions` when `suggestions_trailer` is set). Body = raw UTF-8 text chunks from `bot.ask_stream` written as-is, then `\n\x00` + one JSON envelope built by hand from the final `AIMessage` (input, output, metadata{model, provider, session_id, turn_id, user_id, response_time, usage, finish_reason, stop_reason}, sources, tool_calls, optional a2ui_envelope, optional suggestions), then optional trailers (FC-003). The envelope is NOT `ai_message.to_dict()`. Side effects on the same loop: avatar TTS feed per chunk (FEAT-242) and bifurcated structured output via Redis (FEAT-249). No tool lifecycle events and no keep-alive are sent.

## Citations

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

## Notes

Frame order on the wire: text* , NUL{envelope} , [NUL{auth_required trailer}] , [NUL{suggestions trailer}] ; on failure NUL{"error": "<str(e)>"} (raw exception text reaches the client). Excerpts above are condensed (ellipses) — line ranges are exact. Avatar speaker lifecycle (`_maybe_start_avatar_speaker`, `_detach_avatar_finish` L2707) and `_maybe_publish_bifurcated_output` are coupled to this method and must keep working under any new framing.
