# HOTFIX-stream-routes-identity-1: Identity, security parity, multi-turn and error frames in StreamHandler

**Feature**: Brief stream-routes-identity
**Spec**: `sdd/briefs/stream-routes-identity.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: L
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Read the brief first: its Root cause, Decisions and Assumptions are binding.

---

## Scope

Apply to all four transports (SSE, NDJSON, chunked, WebSocket) through ONE shared request-preparation path:

- Identity: `resolve_user_id(request, session)`; none → 401 before `prepare()`.
- Body `user_id`: honoured only if it equals the identity or the caller's scope `is_superuser`; else ignored + warning.
- `agent:chat` PBAC check (403 before `prepare()`), same fail-open semantics as AgentTalk when PBAC is absent.
- Bot resolution: `bot_manager.get_user_bot(request, bot_id)` first, then `get_bot`; unknown → 404.
- Run `ask_stream` inside `async with bot.session(request=..., app=..., user_id=..., session_id=...)`.
- Tenant: `resolve_request_tenant(app, request)`; a body `tenant` is dropped.
- Body allowlist from the brief; accept `prompt` or `query`; empty → 400, invalid JSON → 400, invalid `output_mode` → 400.
- `session_id`: body value or `uuid4().hex`, always passed to `ask_stream`; returned in an `X-Session-Id` header
  (SSE/NDJSON/chunked), inside the final `ai_message` data and inside error frames.
- WebSocket: one default `session_id` per connection (a message may override it); `stream_start` and
  `stream_complete` carry `session_id` and `turn_id`. Identity is fixed at handshake.
- `turn_id`: body `message_id` / `turn_id` or a new uuid; the SAME value feeds `tool_event` frames and `ask_stream(turn_id=...)`.
- Errors after `prepare()`, generic message, exception only logged:
  - SSE: `data: {"type":"error","data":{"message","session_id","turn_id"}}` then `data: [DONE]`. No `error:` line.
  - NDJSON: `{"type":"error","error":message,"session_id","turn_id"}` then `{"done": true}`.
  - chunked: `\n\x00{"error": message, "session_id", "turn_id"}` (AgentTalk framing); set `X-Parrot-Stream: chunked-aimessage`.
  - WS: `{"type":"error","message":message,"session_id","turn_id"}`; the connection stays open.
- Do not convert `asyncio.CancelledError` into `HTTPInternalServerError`; unsubscribe and re-raise.
- WS subprotocol JWT: reject revoked tokens and attach the user to the request; unresolvable → 401 before `ws.prepare()`.
  Resolve the bot and run PBAC before `ws.prepare()` too.

**NOT in scope**: session ToolManager, tool/dataset/MCP PBAC filtering, any change to `agent.py`, the CLI.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | Request context, parity, error frames |
| `packages/ai-parrot-server/tests/handlers/test_stream_identity.py` | CREATE | Identity/parity/error tests |
| `packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py` | MODIFY | Fakes need identity and session() |
| `packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py` | MODIFY | Fakes need identity and session() |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.auth.session_identity import resolve_user_id          # session_identity.py:92
from parrot.auth.eval_context import build_eval_context           # eval_context.py:23
from .scope import get_scope_resolver, resolve_request_tenant     # scope.py:145,150
from ..outputs import OutputMode                                  # as in agent.py:42
from navigator_session import get_session
```

### Existing Signatures to Use
- `packages/ai-parrot-server/src/parrot/handlers/stream.py`: `_drain` :58, `_get_bot` :98, `_extract_stream_params` :107, `stream_sse` :114, `stream_ndjson` :189,
  `stream_chunked` :245, `stream_websocket` :287, `_validate_token` :344, `_handle_message` :419, `configure_routes` :484.
- `packages/ai-parrot-server/src/parrot/handlers/agent.py:173` `_check_pbac_agent_access` — copy its evaluator call (`app["security"]`, `app["abac"]._evaluator`,
  `check_access(ctx=, resource_type=ResourceType.AGENT, resource_name=, action="agent:chat", env=Environment())`),
  including its guarded import of `ResourceType`.
- `BotManager.get_user_bot(request, chatbot_id)` — `handlers` caller at `packages/ai-parrot-server/src/parrot/handlers/agent.py:1045`.
- `(await get_scope_resolver(app).resolve(request)).is_superuser`
- `AbstractBot.session(ctx=None, *, request=, app=, llm=, user_id=, session_id=)` — raises `web.HTTPUnauthorized` on PBAC deny.
- navigator-auth `AuthHandler`: `_token_is_revoked(payload)`, `get_session_user(session)`; see how
  `_auth_middleware` uses `get_session(request, payload, new=False)` for bearer tokens.

### Does NOT Exist
- ~~A shared request-context helper between `agent.py` and `stream.py`~~ — write it in `stream.py`.
- ~~`request["user_id"]` set by navigator-auth~~

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/stream.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_stream_identity.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler"
  ]
}
```

---

## Implementation Notes

- `StreamHandler` is a `BaseHandler`, not an `AgentTalk` view: do not instantiate or subclass `AgentTalk`.
- Everything that can fail with an HTTP status must run before `response.prepare()`.
- Verify the WS identity path against the installed navigator-auth before relying on it; if a user cannot be
  resolved from a valid token, fail closed and record it in the Completion Note.
- Existing tests run without navigator-auth: supply identity with a test middleware that sets `request.user`.

---

## Acceptance Criteria

- [ ] A body `user_id` from a non-superuser never reaches `ask_stream`; a superuser's does.
- [ ] `tenant`, `system_prompt`, `permission_context`, `ctx` from the body never reach `ask_stream`.
- [ ] Unauthenticated → 401; PBAC deny → 403; both before any stream bytes.
- [ ] Two requests with the same `session_id` pass the same value; without it, one is generated and returned.
- [ ] `tool_event.turn_id` equals the `turn_id` received by `ask_stream`.
- [ ] Each transport emits its error shape and never includes exception text.
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_stream_identity.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_stream_auth.py -q`

---

## Completion Note

*(Agent fills this in when done)*
