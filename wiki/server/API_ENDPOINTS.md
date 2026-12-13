# API Endpoints Reference

[Back to README](https://github.com/phenobarbital/ai-parrot/blob/main/README.md)

Primary HTTP endpoints exposed by the application as configured in `app.py` and handler modules. All routes are served by `aiohttp` under navigator’s middleware (auth/session).

## Authentication
Endpoints generally require a valid session (navigator-auth). Provide session cookie or Authorization header as configured.

---
## Chat and Bots

### Bot management UI endpoints
- Registered via `BotManagement.setup(self.app, r'/api/v1/bot_management{slash:/?}{bot:[^/]*}')`.
  - GET `/api/v1/bot_management` — List all available chatbots and their configuration summary.
  - PUT `/api/v1/bot_management?bot={name}` — Upload files/URLs to index into a chatbot's vector store. Optional form fields: `loader`, `source_type` and loader-specific kwargs.

### Feedback types
- GET `/api/v1/feedback_types/{feedback_type}` — List enum values by category (`good` or `bad`).

### Bot feedback
- POST `/api/v1/bot_feedback` — Submit chatbot feedback (BigQuery backend).

### Prompt library
- Base `/api/v1/chatbots/prompt_library` — ModelView CRUD for `PromptLibrary`.

### Chatbot usage and shared questions
- Base `/api/v1/chatbots_usage` — ModelView for `ChatbotUsage` (BigQuery).
- POST `/api/v1/chatbots_usage` — Record a chatbot usage event (writes to BigQuery).
- Request body (JSON):
  - `chatbot_id` (uuid, required): Bot identifier.
  - `sid` (uuid, optional): Session id. If omitted, server may generate it in some contexts.
  - `user_id` (int, optional): User id. If omitted, resolved from session when available.
  - `source_path` (str, optional, default: `web`): Source identifier/path.
  - `platform` (str, optional, default: `web`): Client platform.
  - `origin` (str, optional): Client IP. Filled from request when omitted.
  - `user_agent` (str, optional): HTTP User-Agent. Filled from request when omitted.
  - `question` (str, optional): Prompt sent to the bot.
  - `response` (str, optional): Model response text.
  - `used_at` (int, required): Event time in epoch milliseconds.
  - `event_timestamp` (datetime/string, optional): Timestamp; if provided it's normalized.
  
  Notes:
  - The server computes `_at` internally as `"{sid}:{used_at}"` when missing.
  - UUID and datetime fields are normalized to strings for BigQuery storage.

  Example:
  ```bash
  curl -X POST http://<host>/api/v1/chatbots_usage \
    -H "Content-Type: application/json" \
    -d '{
      "chatbot_id": "00000000-0000-0000-0000-000000000000",
      "sid": "11111111-1111-1111-1111-111111111111",
      "user_id": 1,
      "question": "Hello?",
      "response": "Hi!",
      "used_at": 1737062400000
    }'
  ```

  Response (201):
  ```json
  {
    "message": "Chatbot Usage recorded.",
    "question": "Hello?",
    "sid": "11111111-1111-1111-1111-111111111111"
  }
  ```
- GET `/api/v1/chatbots/questions/{sid}` — Retrieve a shared Q/A by session ID.

### Chat endpoints
- GET `/api/v1/chats` — List available chats (registered by `BotManager`).
- GET `/api/v1/chat/{chatbot_name}` — Get chatbot metadata and configuration summary.
- POST `/api/v1/chat/{chatbot_name}` — Converse with the chatbot. JSON body requires `query`; optional: `search_type`, `return_sources`, `llm`, `model`, and additional kwargs.
- POST `/api/v1/chat/{chatbot_name}/{method_name}` — Invoke a public bot method. Missing required parameters will be reported with `required_params`.

---
## AgentTalk — dataset contexts (FEAT-949)

A dataset context is a server-declared catalog profile of a `PandasAgent` (declared under `contexts` in the
agent's `dataset_manager` configuration). The client selects a context by name; it never sends the context's
datasource definitions. See [Dataset Context Profiles](../tools/dataset-context-profiles.md) for the full
contract.

### PATCH /api/v1/agents/chat/{agent_id} — dataset-context keys
- Body keys: `dataset_context` (string, or `null` to clear the active context) and `query_slugs` (list of at
  most 20 items; each `{"slug": ..., "name": ..., "description": ...}` or a bare slug string). Extra slugs are
  added to the context catalog and never overwrite an existing dataset name.
- Response (200): `agent`, `dataset_context`, `datasets`, `added_query_slugs`, `skipped_query_slugs`, `message`.
- Authorization: `agent:chat` when the body carries only dataset keys. A body with a tool/MCP key
  (`tools`, `mcp_servers`, `tool_config`), or an empty body, requires `agent:configure`.
- Status codes: `400` for an invalid payload (bad context name, bad slug, more than 20 slugs, unknown item key, or
  unknown top-level key in a dataset-only body) or an agent that is not a `PandasAgent`; `403` when the access check denies the action; `404` for a context
  the agent does not declare.

### POST /api/v1/agents/chat/{agent_id} — `dataset_context`
- Optional body key `dataset_context` selects the context for this turn, overriding the session's active
  context. It is consumed by the server and is not forwarded to the agent.
- Status codes: `503` when the configured dataset policy cannot be evaluated (also for dataset-context `PATCH`);
  `400` for a name that does not match `^[a-z][a-z0-9_-]{0,63}$`; `404` for a context the agent
  does not declare. A session pointer to an undeclared context is cleared and the default catalog is used.

### GET|PATCH|PUT|POST|DELETE /api/v1/agents/datasets/{agent_id}?dataset_context=
- Optional query parameter `dataset_context` selects the catalog the endpoint reads or mutates. Without it,
  the session's active context applies, if one is set.
- Status codes: `400` for an invalid context name; `403` when the agent's policy denies the caller; `404` for a
  context the agent does not declare; `503` when the configured dataset policy cannot be evaluated.
- Datasets the dataset policy denies the caller are removed from the catalog before the request is served.

---
## Agents (NextStop)
Base: `/api/v1/agents/nextstop` (registered in `app.py`).

- GET `/api/v1/agents/nextstop` — Return stored records for the current user (from `troc.nextstop_responses`).
- POST `/api/v1/agents/nextstop` — Start a background job; responds 202 with `task_id`.
- GET `/api/v1/agents/nextstop/results/{sid}` — Background job status/result by `task_id`.
- GET `/api/v1/agents/nextstop/status` — Agent status payload.
- GET `/api/v1/agents/nextstop/find_jobs` — Find background jobs for current user.

### POST /api/v1/agents/nextstop
Starts a background task handled by `NextStopAgent`. Requires authentication.

Accepted JSON body (send one of the following selectors):
- `store_id` (string) — generate report for a specific store.
- `manager_id` (string) and `employee_id` (string) — compare employee vs manager.
- `employee_id` (string) — generate report for an employee.
- `manager_id` (string) — generate team performance report.
- `query` (string) — free-form query.

Optional fields:
- `program` (string, default: `hisense`) — used as `program_slug`.
- `project` (string, default: `Navigator`) — used in manager/team flows.

Responses:
- 202 Accepted
  - Returns `task_id` and echo of selector fields. Use this id to poll results.
- 400 Bad Request
  - When no selector is provided.

Examples:

Store report
```bash
curl -X POST "$HOST/api/v1/agents/nextstop" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{
    "store_id": "BBY1028",
    "program": "hisense"
  }'
```

Team performance
```bash
curl -X POST "$HOST/api/v1/agents/nextstop" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{
    "manager_id": "aplacencia@hisenseretail.com",
    "program": "hisense"
  }'
```

Free-form query
```bash
curl -X POST "$HOST/api/v1/agents/nextstop" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{
    "query": "Generate a weekly performance report",
    "program": "hisense"
  }'
```

### GET /api/v1/agents/nextstop/results/{task_id}
Returns background job status tracked in Redis.

Response payload (subset):
- `task_id` (string)
- `status` (string: pending|running|done|failed)
- `result` (any)
- `error` (string|null)
- `stacktrace` (string|null)
- `attributes` (object)
- `created_at`, `started_at`, `finished_at`

### GET /api/v1/agents/nextstop
Returns the list of `NextStopStore` records that belong to the current user (filtered by `employee_id` or `manager_id` from the session), or 204 when none.

### GET /api/v1/agents/nextstop/find_jobs
Lists jobs for the current user according to tracker attributes (`agent_name`, `user_id`).

Notes:
- Handlers come from `resources.nextstop.NextStopAgent` and `parrot/handlers/agents/*`.
- Job tracking uses `BackgroundService` with `tracker_type='redis'`. Ensure Redis is configured via `CACHE_URL`.

---
## Agent Studio (FEAT-467)

Base: `/api/v1/astudio` (registered by `setup_studio_routes`, called
from `BotManager.setup()`). Unified surface for building, configuring,
testing, and scheduling agents. Full reference:
[`wiki/bots/agent_studio_api.md`](../bots/agent_studio_api.md).

- GET/POST `/api/v1/astudio/agents[/{name}]`, POST `.../reload`, DELETE
  `/{name}` — agent lifecycle (registry + DB merged listing, hot reload,
  factory-origin delete).
- GET/POST `/api/v1/astudio/drafts[/{name}]`, POST `.../activate`,
  DELETE `/{name}` — the code-generation draft → activate pipeline
  (AST-validated, never imported until explicitly activated).
- GET/PUT/DELETE `/api/v1/astudio/agents/{name}/files/{kind}[/{filename}]`
  — sandboxed per-agent identity/kb/skills asset files.
- GET/POST `/api/v1/astudio/skills[/{id}]`, PUT/DELETE `/{id}`, POST
  `/agents/{name}/skills/import/{id}`, POST `/skills/resync` — shared,
  org-wide skills catalog (Postgres-first, best-effort registry dual-write).
- GET/POST `/api/v1/astudio/keys`, DELETE `/{provider}` — BYOK per-user
  LLM API keys (AES-GCM encrypted; plaintext never returned).
- POST `/api/v1/astudio/agents/{name}/test/ask`, DELETE `.../test`, POST
  `/tools/{slug}/execute`, POST `/agents/{name}/tools` — deterministic +
  conversational testing surface, tool/toolkit assignment.
- GET `/api/v1/astudio/toolkits/{slug}/schema`, POST
  `/agents/{name}/toolkits` — toolkit configuration schemas + assignment
  (wiki/dataset_manager/infographic first-class, generic otherwise).
- GET `/api/v1/astudio/catalog/{kind}` (`base-classes`\|`llm-clients`\|
  `tools`\|`vector-stores`) — reference catalogs, all reusing existing
  sources of truth.
- POST/DELETE `/api/v1/astudio/assistant` — the AgentStudio meta-agent, a
  conversational assistant that builds agents/skills/KB files (absorbs
  the `/api/v1/agents/factory` YAML-write path internally; that endpoint's
  contract is unchanged).
- PATCH `/api/v1/parrot/scheduler/schedules/{schedule_id}`
  (`action="run_now"`) and GET `.../last-result` — related scheduler
  additions (not under `/astudio`): trigger one immediate execution and
  read its last result, without disturbing the schedule's own state.

---
## Tools Catalog
- GET `/api/v1/agent_tools` — Returns the list of available tool definitions registered in the app.

---
## WebSocket Endpoints

### /ws/userinfo — Structured-output push channel (FEAT-249)

Authenticated WebSocket for real-time push of **structured payloads** and
in-process user-to-user direct messages.

**Connect**: `wss://<host>/ws/userinfo`

**Subscribe to an agent session's structured output**:
```json
{ "type": "subscribe", "content": { "channel": "<session_id>" } }
```
Confirmation: `{ "type": "subscribed", "channel": "<session_id>" }`

**Structured-output envelope** (`StructuredOutputMessage`) delivered to subscribers:
```jsonc
{
  "type": "<chart|data|canvas|tool_call>",
  "session_id": "<session_id>",
  "payload": { /* type-dependent content */ },
  "turn_id": "<turn-id | null>"
}
```

**Unsubscribe**:
```json
{ "type": "unsubscribe", "content": { "channel": "<session_id>" } }
```

**Cross-worker delivery**: `UserSocketManager.broadcast_to_channel` is in-process.
For multi-worker (gunicorn) deployments, the agent publishes structured outputs via
the Redis transport (`RedisBroadcastForwarder`) and `run_output_subscriber` fans them
out locally. Requires `ENABLE_STRUCTURED_OUTPUT_TRANSPORT=true` and `REDIS_URL`.

See also: `packages/ai-parrot-server/src/parrot/handlers/user.py` (`UserSocketManager`),
`packages/ai-parrot-integrations/src/parrot/integrations/liveavatar/output_transport.py`.

---
## Notes
- Additional routes may be available depending on navigator integrations. See `app.py` and handler classes for details.
- Error payloads are standardized via `BaseView.error` and `JSONResponse` helpers.


