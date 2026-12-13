---
kind: brief
slug: stream-routes-identity
key: stream-routes-identity
base_branch: dev
source:
  type: text
  ref: "homologar stream routes a AgentTalk"
  url: null
jira_issue_key: null
ledger_issue: null
created: "2026-12-04"
---

# Brief: Homologate the bot stream routes with AgentTalk (identity, multi-turn, errors)

## Problem
Request (verbatim): "homologar las rutas de streaming de ai-parrot-server
(`/bots/{bot_id}/stream/sse`, `/ndjson`, `/chunked`, `/ws`) con AgentTalk: (1) identidad basada en la
sesión/token autenticado, no en el body; (2) soporte de user_id resuelto en servidor; (3) multi-turn pasando
session_id; (4) emisión correcta de errores en cada formato de stream (SSE estándar en vez de la línea
`error:` no estándar). Observado además: el turn_id de los tool_event SSE difiere del que usa bot.ask_stream."

## Root cause
`StreamHandler` treats the request body as the whole call: `_extract_stream_params` removes only `prompt`
and forwards every other key into `bot.ask_stream` (`packages/ai-parrot-server/src/parrot/handlers/stream.py:111`). Identity is never resolved, so `user_id`
is whatever the client sends (or `anonymous`), and `tenant`, `system_prompt`, `permission_context` and
`ctx` — named parameters of `ask_stream` (`packages/ai-parrot/src/parrot/bots/base.py:2252`) — are
client-controlled. The bot is fetched with `bot_manager.get_bot` only (`packages/ai-parrot-server/src/parrot/handlers/stream.py:102`): no `agent:chat` PBAC
check, no user-bot resolution, no `bot.session()`, all of which AgentTalk applies. SSE errors are written
as a non-standard `error:` line (`packages/ai-parrot-server/src/parrot/handlers/stream.py:182`), WebSocket errors leak `str(e)` (`packages/ai-parrot-server/src/parrot/handlers/stream.py:468`).

## Research findings
- AgentTalk references: `_check_pbac_agent_access` (`packages/ai-parrot-server/src/parrot/handlers/agent.py:173`), `_get_user_session` (`packages/ai-parrot-server/src/parrot/handlers/agent.py:979`),
  `_resolve_bot` (`packages/ai-parrot-server/src/parrot/handlers/agent.py:1045`), `AbstractBot.session` (`packages/ai-parrot/src/parrot/bots/abstract.py:5293`).
- AgentTalk itself prefers the body `user_id` over the identity (`packages/ai-parrot-server/src/parrot/handlers/agent.py:1011`). It is NOT copied and NOT changed here.
- The SSE handler generates its own `turn_id` for `tool_event` frames and never passes it to `ask_stream`.
- The WS subprotocol JWT path only validates the token: no user is attached and revocation is not checked.
- Only in-repo consumer of the routes: `ServerAgentProxy` via `_iter_sse` (`packages/ai-parrot/src/parrot/cli/loaders.py:85`).
- Blast radius of `StreamHandler`: `test_stream_cli_roundtrip.py`, `test_stream_tool_events.py`; also
  `tests/unit/test_stream_auth.py` and `tests/integration/test_saas_auth_hardening.py`.

## Decisions
1. `user_id` comes from the authenticated session/token. A different body `user_id` is honoured only for a
   superuser; otherwise it is ignored with a warning.
2. Full security parity: `agent:chat` PBAC, server-resolved tenant, body allowlist, user-bot resolution,
   `bot.session()`. Session ToolManager and tool/dataset/MCP filtering are out of scope.
3. SSE errors become a standard `data:` frame; the CLI is updated and still accepts the legacy `error:` line.

## Assumptions (not asked)
- No resolvable identity → 401 (parity with `@is_authenticated()`); never `anonymous`.
- Body allowlist: `prompt`/`query`, `session_id`, `user_id`, `message_id`/`turn_id`, `search_type`,
  `search_kwargs`, `metric_type`, `limit`, `score_threshold`, `ensemble_config`, `return_sources`,
  `use_vector_context`, `use_conversation_history`, `use_tools`, `output_mode`, `llm`, `model`,
  `temperature`, `max_tokens`. Everything else is dropped and logged.
- Success payloads keep their current shapes (the chunked trailer is not converted to AgentTalk's envelope).
- Error messages are generic; exception text is only logged (AgentTalk's `str(e)` is not copied).

## Fix plan
- HOTFIX-stream-routes-identity-1: server — request context, security parity, session_id/turn_id, error frames.
- HOTFIX-stream-routes-identity-2: CLI — understand the SSE error frame, keep the legacy line.

## Validation commands
- `pytest packages/ai-parrot-server/tests/handlers/test_stream_identity.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_stream_auth.py -q`
- `pytest packages/ai-parrot/tests/cli/test_loaders_server.py -q`
