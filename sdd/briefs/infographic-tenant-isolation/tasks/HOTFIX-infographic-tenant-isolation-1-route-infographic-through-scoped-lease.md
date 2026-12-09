# HOTFIX-infographic-tenant-isolation-1: Route infographic generation through the chat's tenant/lease/lock path

**Feature**: BRIEF-infographic-tenant-isolation — Infographic generation tenant isolation
**Spec**: `sdd/briefs/infographic-tenant-isolation.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

`POST /api/v1/agents/infographic/{agent_id}` calls `get_infographic` on the shared bot with `ctx=None`: no
server-resolved tenant, no FEAT-969 scoped-instance lease, no per-instance HTTP lock — and a client-sent
`"tenant"` currently reaches `ask(tenant=...)` and is bound. The chat endpoint already does all of this
correctly. Make the infographic endpoint use the **same** machinery (Rule 1: no reimplementation). See the
brief's Root cause for every anchor.

---

## Scope

- Add a keyword-only optional `runner: Optional[Callable[[AbstractBot], Awaitable[web.Response]]] = None`
  to `AgentTalk._run_agent_request` and `AgentTalk._run_locked`. `_run_agent_request` forwards it to
  `_run_locked`; `_run_locked` awaits `runner(agent)` instead of `self._post_with_agent(agent, **kwargs)`
  when it is given, inside the **same** `async with lock:` / `local_attributes(...)` / `DatasetPolicyError`
  handling. Default `None` keeps every existing caller and test unchanged.
- In `InfographicTalk._generate_infographic`:
  - Resolve the bot with `self._resolve_bot(data)` (keep `_get_agent`'s 404 / `web.Response` handling) so
    `is_user_bot` is known.
  - Drop client `tenant` (log the same warning as `agent.py:2515`, naming FEAT-707), `permission_context`
    and `persist_turn` from `data` before building `extra_kwargs`; add the three to
    `_GENERATE_RESERVED_KEYS` as defense in depth.
  - Resolve `tenant = await resolve_request_tenant(self.request.app, self.request)` (import it from
    `.scope`, as `agent.py:54` does) and pass `tenant=tenant` to `get_infographic` (forwarded to `ask`).
  - Run the generation through `self._run_agent_request(agent, user_id=user_id, user_session=session_id,
    is_user_bot=is_user_bot, runner=<closure>)`. The closure calls `target.get_infographic(...)` on the
    **leased** instance it receives and returns the `web.Response` (HTML or JSON) — or returns the
    `KeyError`→404 / `Exception`→500 errors exactly as today. Capture `ai_message` in the closure scope so
    the FEAT-103 artifact auto-save runs after the locked section, only on success.
  - A 429 / 503 response from the lease is returned unchanged (no fallback to the shared bot).
- Write `packages/ai-parrot-server/tests/handlers/test_infographic_tenant_isolation.py`.

**NOT in scope**: rate limiting on the infographic path, per-user ToolManager swap / PBAC tool filtering,
the deterministic `/render` route, template/theme endpoints, any change to `get_infographic` or `ask`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `runner` seam on `_run_agent_request` / `_run_locked` |
| `packages/ai-parrot-server/src/parrot/handlers/infographic.py` | MODIFY | Server tenant, lease+lock via `_run_agent_request`, drop client tenant |
| `packages/ai-parrot-server/tests/handlers/test_infographic_tenant_isolation.py` | CREATE | Two concurrent tenants + client tenant ignored |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from .scope import resolve_request_tenant  # verified: handlers/agent.py:54; defined handlers/scope.py:186
from parrot.handlers.agent import AgentTalk  # verified: tests/handlers/test_agenttalk_scoped_agents.py:15
from parrot.handlers.infographic import InfographicTalk  # verified: handlers/infographic.py:77
from parrot.manager.manager import BotManager  # verified: tests/handlers/test_agenttalk_scoped_agents.py:16
from parrot.manager.scoped import ScopedBotCache  # verified: tests/handlers/test_agenttalk_scoped_agents.py:17
from parrot.registry.registry import AgentKind  # verified: tests/handlers/test_agenttalk_scoped_agents.py:18
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
async def _resolve_bot(self, data: Dict[str, Any]) -> Tuple[Optional[AbstractBot], bool]:  # line 1354
async def _get_agent(self, data: Dict[str, Any]) -> Union[AbstractBot, web.Response]:  # line 1332 (404 on None)
async def _get_user_session(self, data: dict) -> tuple[Union[str, None], Union[str, None]]:  # line 1278
async def _run_agent_request(self, agent: AbstractBot, **kwargs: Any) -> web.Response:  # line 2422
    # reads kwargs user_id / user_session / is_user_bot; 429 ScopedBotLimitError, 503 ScopedBotBuildError
async def _run_locked(self, agent: AbstractBot, **kwargs: Any) -> web.Response:  # line 2461
    # lock = agent._http_request_lock; local_attributes(*tool_manager_targets(agent)); calls _post_with_agent
async def _lease_scoped_agent(self, agent, *, user_id, user_session, is_user_bot) -> "ScopedBotEntry | None":  # line 2478
# client tenant drop pattern: lines 2513-2518; server tenant: line 2526

# packages/ai-parrot-server/src/parrot/handlers/infographic.py
_GENERATE_RESERVED_KEYS = frozenset({...})  # line 57
async def _generate_infographic(self) -> web.Response:  # line 165; get_infographic call lines 216-227
def _auto_save_infographic_artifact(...)  # called line 236

# packages/ai-parrot/src/parrot/bots/abstract.py:6280
async def get_infographic(self, question, template=None, session_id=None, user_id=None,
    use_vector_context=True, use_conversation_history=False, theme=None, accept="text/html",
    ctx=None, **kwargs) -> AIMessage  # forwards **kwargs to self.ask (line 6362)
# packages/ai-parrot/src/parrot/bots/base.py:1566 — ask(..., tenant: Optional[str] = None, ...)
```

### Does NOT Exist
- ~~`AgentTalk._run_scoped`~~ / ~~`AgentTalk.with_scoped_agent`~~ — no generic lease helper exists yet; add only the `runner` kwarg.
- ~~`get_infographic(tenant=...)` named parameter~~ — `tenant` travels through `**kwargs` to `ask`.
- ~~`InfographicTalk._lease`~~ — do not add a parallel lease implementation in `infographic.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/infographic.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_infographic_tenant_isolation.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_agent_request",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_locked",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._lease_scoped_agent",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._resolve_bot",
    "sym:packages/ai-parrot-server/src/parrot/handlers/infographic.py#InfographicTalk._generate_infographic",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#resolve_request_tenant"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Reuse, don't reimplement: the lease, lock, tool binding, 429/503 and release all come from
  `_run_agent_request` / `_run_locked`.
- The tenant must come only from `resolve_request_tenant`; a denying resolver's `HTTPException` propagates.
- `resolve_request_tenant` is patched in tests on the module that imports it — patch it on **both**
  `parrot.handlers.agent` (lease) and `parrot.handlers.infographic` (tenant passed to `get_infographic`).
- Async throughout, `self.logger`, Google docstrings, 120 cols.

---

## Implementation Blueprint

### Steps (in order)
1. Add the `runner` seam in `agent.py` — *why*: lets other AgentTalk operations reuse lease+lock.
2. Rewire `_generate_infographic` — *why*: same isolation as chat.
3. Write the tests — *why*: prove two tenants are isolated and client tenant is ignored.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
async def _run_agent_request(
    self,
    agent: AbstractBot,
    *,
    runner: Optional[Callable[[AbstractBot], Awaitable[web.Response]]] = None,
    **kwargs: Any,
) -> web.Response:
    # docstring: add "``runner`` replaces the chat body (``_post_with_agent``) with another operation on the
    # leased instance, under the same lock" ... existing body unchanged except:
    #     return await self._run_locked(target, runner=runner, **kwargs)

async def _run_locked(
    self,
    agent: AbstractBot,
    *,
    runner: Optional[Callable[[AbstractBot], Awaitable[web.Response]]] = None,
    **kwargs: Any,
) -> web.Response:
    # inside the existing try:
    #     if runner is not None:
    #         return await runner(agent)
    #     return await self._post_with_agent(agent, **kwargs)
```
Verify `Callable` / `Awaitable` are imported in `agent.py`; add to the `typing` import if not.

### `packages/ai-parrot-server/src/parrot/handlers/infographic.py` (MODIFY)
```python
# replace `agent = await self._get_agent(data)` block:
agent, is_user_bot = await self._resolve_bot(data)
if isinstance(agent, web.Response):
    return agent
if agent is None:
    return self.error(f"Agent '{self._get_agent_name(data) or '<unknown>'}' not found.", status=404)

user_id, session_id = await self._get_user_session(data)
data.pop("permission_context", None)
data.pop("persist_turn", None)
if data.pop("tenant", None) is not None:
    self.logger.warning("Ignoring client-supplied 'tenant' for infographic agent %s (FEAT-707)", agent_id)
tenant = await resolve_request_tenant(self.request.app, self.request)
# ... accept/template/theme/use_* /extra_kwargs as today ...

generated: Dict[str, Any] = {}

async def _generate(target: AbstractBot) -> web.Response:
    # FILL IN: call target.get_infographic(..., ctx=None, tenant=tenant, **extra_kwargs); on KeyError → 404,
    # Exception → 500 (same messages as today); store ai_message in generated["message"]; build and return
    # the existing HTML / JSON response from it.

response = await self._run_agent_request(
    agent, user_id=user_id, user_session=session_id, is_user_bot=is_user_bot, runner=_generate
)
if "message" in generated:
    self._auto_save_infographic_artifact(generated["message"], agent_id, user_id, session_id, template, theme)
return response
```

### FILL IN checklist
- [ ] `_generate` closure — move the existing response-building code (lines 245-end of the method) into it unchanged.

---

## Acceptance Criteria

- [ ] AC1: two concurrent infographic requests whose server-resolved tenants differ (`t1`, `t2`) run on two
      distinct leased instances (neither is the shared base bot), each `get_infographic` receives its own
      `tenant`, and both are in flight at the same time (Event-gated, no sleeps).
- [ ] AC2: a body `"tenant": "evil"` is not passed to `get_infographic`; the call receives the server tenant
      and a warning is logged; `permission_context` / `persist_turn` are not forwarded either.
- [ ] AC3: two requests for the same `(tenant, agent, user, session)` are serialized by the instance lock
      (max concurrency 1).
- [ ] AC4: a per-user cap returns 429 and a failed scoped build returns 503 without calling `get_infographic`
      on the shared bot.
- [ ] AC5: existing scoped-agent / tool-manager / infographic-route tests still pass unchanged.
- [ ] `ruff check` clean on the touched files.

---

## Validation Commands

- `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src pytest packages/ai-parrot-server/tests/handlers/test_infographic_tenant_isolation.py -q`
- `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_agents.py -q`
- `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src pytest packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py -q`
- `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src pytest packages/ai-parrot-server/tests/handlers/test_infographic_render_route.py -q`

---

## Test Specification

```python
# packages/ai-parrot-server/tests/handlers/test_infographic_tenant_isolation.py
# Reuse the harness shape of tests/handlers/test_agenttalk_scoped_agents.py (_Bot, _Meta, _manager):
# - build InfographicTalk via __new__, app["bot_manager"] = manager, make_mocked_request(
#   "POST", "/api/v1/agents/infographic/agent", match_info={"agent_id": "agent"}, app=app)
# - stub request.json(), _check_pbac_agent_access -> None, _resolve_bot -> (base, False),
#   _get_user_session -> (user, session), _auto_save_infographic_artifact -> no-op
# - monkeypatch resolve_request_tenant on parrot.handlers.agent AND parrot.handlers.infographic
#   to return the per-request tenant
# - the scoped _Bot.get_infographic is an Event-gated AsyncMock recording (id(self), kwargs["tenant"])

async def test_two_tenants_run_concurrently_on_distinct_instances(monkeypatch): ...   # AC1
async def test_client_supplied_tenant_is_ignored(monkeypatch, caplog): ...            # AC2
async def test_same_scope_is_serialized(monkeypatch): ...                              # AC3
async def test_limit_and_build_failure_do_not_fall_back(monkeypatch): ...              # AC4
```

---

## Agent Instructions

1. Work in the brief worktree `.parrot/worktrees/fix-infographic-tenant-isolation-infographic-tenant-isolation` — never on `dev`.
2. Read the brief `sdd/briefs/infographic-tenant-isolation.brief.md`.
3. Verify the Codebase Contract before writing code; fix stale entries first.
4. Mark the task `in-progress` in `sdd/briefs/infographic-tenant-isolation.index.json`, implement, run the Validation Commands.
5. Commit only the listed files; close with `parrot sdd task close HOTFIX-infographic-tenant-isolation-1 infographic-tenant-isolation verified`; fill in the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: Claude (sdd-start)
**Date**: 2026-12-09
**Notes**: runner seam on AgentTalk._run_agent_request/_run_locked; infographic now uses server tenant + lease + lock; client tenant/permission_context/persist_turn dropped. Code commit 4a7392edd5. New tests 4/4 pass; test_agenttalk_scoped_agents 14/14. test_agent_tool_manager_scope (2 fail) and test_infographic_render_route (14 fail) fail identically on the base without this change (environment: missing deps / pydantic model_rebuild).

**Deviations from spec**: none
