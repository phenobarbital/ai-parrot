---
id: FC-004
query_id: Q012
type: read
intent: "Read the existing SSE endpoint and its tool_event frame helpers."
executed_at: 2026-12-04T00:20:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-004 — StreamHandler.stream_sse: existing SSE frame contract (+ tool_event)

## Summary

`POST /bots/{bot_id}/stream/sse` already streams `bot.ask_stream` as SSE: headers `text/event-stream`, `no-cache`, `keep-alive`, `Access-Control-Allow-Origin: *`, `X-Accel-Buffering: no`. Every frame is an unnamed `data:` line (no `event:`/`id:`/`retry:` fields): text → `data: {"content": chunk}`; tool lifecycle → `data: {"type":"tool_event","data":{call_id, tool_name, turn_id, seq, at, event: started|finished|failed, ...}}`; final → `data: {"type":"ai_message","data": ai_message.to_dict()}`; terminator `data: [DONE]`. Tool events come from subscribing Before/After/ToolCallFailed events on the global lifecycle registry filtered by `in_turn_scope(turn_id)` and running `ask_stream` inside `turn_scope(turn_id)`. The request body uses `prompt` (not `query`), and none of AgentTalk's PBAC, session ToolManager, auth collection, suggestions or avatar logic runs here. Error path writes `error: Internal streaming error` (not a valid SSE data field).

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

## Notes

`_tool_event_frame` and `_drain` are module-level, underscore-private helpers in stream.py — reusable by AgentTalk only via import of private names or by extraction to a shared module. agent.py has no reference to `tool_event`, `get_global_registry` or the lifecycle `turn_scope` (grep: zero hits besides the unrelated ExitStack variable). Excerpts are condensed; line ranges exact. The L160-170 comment documents a race: three `asyncio.sleep(0)` turns are needed before the final drain so a late ToolStarted is not lost.
