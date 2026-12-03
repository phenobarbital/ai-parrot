---
id: FC-003
query_id: Q023
type: grep
intent: "Check how the streaming path handles HITL pause / auth-required / suggestions envelopes."
executed_at: 2026-12-04T00:20:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-003 — auth_required, suggestions and HITL pause in stream mode

## Summary

In stream mode, auth-required and suggestions travel as extra NUL-prefixed JSON trailers after the envelope: `{"auth_required": {...}, "turn_id", "retry_safe"}` (FEAT-777) and `{"suggestions": [...], "turn_id"}` (FEAT-752, only with `suggestions_trailer`; otherwise suggestions sit inside the envelope). The non-stream path instead returns dedicated HTTP-200 JSON bodies: `AuthRequiredEnvelope` (on `AuthorizationRequired`/`CredentialRequired`) and `PausedEnvelope` (on `HumanInteractionInterrupt`). There is no `PausedEnvelope` frame on the stream path: `_handle_stream_response` catches `Exception` itself and writes `NUL{"error": str(e)}`, so an interrupt raised inside `bot.ask_stream` after headers are sent would not reach post()'s `except HumanInteractionInterrupt` branch (inference from control flow — not exercised by a test read in this lane).

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2812-2829
  symbol: `AgentTalk._write_auth_required_trailer`
  excerpt: |
    trailer = {
        "auth_required": payload.model_dump(mode="json"),
        "turn_id": str(getattr(ai_message, "turn_id", "") or ""),
        "retry_safe": bool(retry_safe),
    }
    await stream_resp.write(b"\n\x00" + json_encoder(trailer).encode("utf-8"))

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2831-2854
  symbol: `AgentTalk._write_suggestions_trailer`
  excerpt: |
    await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
    ...
    trailer = {"suggestions": payload, "turn_id": str(getattr(ai_message, "turn_id", "") or "")}
    await stream_resp.write(b"\n\x00" + json_encoder(trailer).encode("utf-8"))

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2076-2092
  symbol: `AgentTalk.post`
  excerpt: |
    except (AuthorizationRequired, CredentialRequired) as exc:
        ...
        envelope = AuthRequiredEnvelope(**payload.model_dump(), retry_safe=retry_safe)
        return web.json_response(envelope.model_dump(), status=200)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2093-2195
  symbol: `AgentTalk.post`
  excerpt: |
    except HumanInteractionInterrupt as exc:
        # FEAT-204: SUSPEND path ... HTTP 200 — the paused envelope IS the agent's turn.
        ...
        paused = PausedEnvelope(turn_id=interaction_id, interaction_id=interaction_id, ...)
        return web.json_response(paused.model_dump(), status=200)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 86-117
  symbol: `PausedEnvelope`
  excerpt: |
    class PausedEnvelope(BaseModel):

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1995-1996
  symbol: `AgentTalk.post`
  excerpt: |
    self._turn_auth_pending = turn_scope.enter_context(collect_auth_requirements())
    turn_scope.enter_context(track_turn())

- path: `packages/ai-parrot/src/parrot/core/exceptions.py`
  lines: 12-18
  symbol: `HumanInteractionInterrupt`
  excerpt: |
    class HumanInteractionInterrupt(ParrotError):
        """Raised when an agent tool requests human interaction to continue.

## Notes

`turn_scope` in agent.py (L1897) is a `contextlib.ExitStack`, unrelated to `parrot.core.events.lifecycle.turn_scope.turn_scope` used by stream.py (FC-004). HITL-in-stream is an open design point for an SSE contract: a `paused` event type does not exist today.
[cross-lane: type=wiki_query, intent=check FEAT-204 / FEAT-940 specs for whether HITL suspend is declared unsupported in stream mode]
