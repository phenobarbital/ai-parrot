---
kind: brief
slug: infographic-tenant-isolation
key: infographic-tenant-isolation
base_branch: dev
source:
  type: file
  ref: navigator-svelte FEAT-1109 Codex review, finding 2 (askdata-v7-inputs/codex/1109-infographic.md)
  url: null
jira_issue_key: null
ledger_issue: null
ledger_issues: []
claim_actor: null
created: "2026-12-08"
---

# Brief: Infographic generation bypasses tenant resolution and scoped-instance lease

## Problem
Verified finding 2 of the Codex review of navigator-svelte FEAT-1109 (ask-the-data infographic):

> The infographic handler directly invokes the resolved bot with `ctx=None`, without resolving the
> request tenant or leasing/locking the bot. In contrast, current HTTP chat leases instances by
> tenant/agent/user/session and serializes shared-instance requests. Missing tenant binding can fall
> back to the bot's tenant or `"default"`.

`POST /api/v1/agents/infographic/{agent_id}` must give the same isolation as
`POST /api/v1/agents/chat/{agent_id}`: server-resolved tenant, per-`(tenant, agent, user, session)` scoped
instance, per-instance HTTP lock, and client-supplied `tenant` ignored. This fix runs in parallel with
navigator-svelte FEAT-1109; it is not a prerequisite of it.

## Root cause
`InfographicTalk._generate_infographic` (subclass of `AgentTalk`) resolves the **shared** bot and calls
`get_infographic` on it directly, skipping the FEAT-969 machinery the chat path uses:

- `packages/ai-parrot-server/src/parrot/handlers/infographic.py:196` — `agent = await self._get_agent(data)`
  (shared bot; `is_user_bot` discarded).
- `packages/ai-parrot-server/src/parrot/handlers/infographic.py:216-226` — `await agent.get_infographic(..., ctx=None, **extra_kwargs)`
  with no `tenant=`, no lease, no `_http_request_lock`.
- `packages/ai-parrot-server/src/parrot/handlers/infographic.py:57-72` — `_GENERATE_RESERVED_KEYS` does not
  contain `tenant`, `permission_context` or `persist_turn`, so a client-sent `"tenant"` flows through
  `extra_kwargs` → `get_infographic(**kwargs)` (`packages/ai-parrot/src/parrot/bots/abstract.py:6362-6371`)
  → `ask(tenant=...)` (`packages/ai-parrot/src/parrot/bots/base.py:1566`) and is **bound as the call tenant**.
  This is worse than "no tenant": the client can pick one.
- Without a tenant the memory scope falls back to the bot's own tenant or `"default"`
  (`packages/ai-parrot/src/parrot/bots/base.py:290`).

The chat path does it right and is the machinery to reuse:
- `packages/ai-parrot-server/src/parrot/handlers/agent.py:2422` `_run_agent_request` — leases the scoped
  instance (429 on per-user cap, 503 on failed build), releases in `finally`.
- `packages/ai-parrot-server/src/parrot/handlers/agent.py:2461` `_run_locked` — per-instance
  `_http_request_lock` + `local_attributes(*tool_manager_targets(agent))`, maps `DatasetPolicyError` → 503.
- `packages/ai-parrot-server/src/parrot/handlers/agent.py:2478` `_lease_scoped_agent` — tenant only from
  `resolve_request_tenant(app, request)` (`packages/ai-parrot-server/src/parrot/handlers/scope.py:186`).
- `packages/ai-parrot-server/src/parrot/handlers/agent.py:2514-2515` — drops client `tenant` with a warning;
  `:2526` resolves it server-side and passes `tenant=tenant` to `ask` (`:2783`).

## Research findings
- `_run_locked` hard-wires `self._post_with_agent(agent, **kwargs)`; the lease/lock cannot be reused for a
  different operation without a small seam. Adding an optional `runner` callable to
  `_run_agent_request` / `_run_locked` reuses 100% of lease, lock, tool-binding, 429/503 and release logic
  (Rule 1: nothing reimplemented).
- Existing callers of `_run_agent_request` / `_run_locked` / `_lease_scoped_agent` are only `AgentTalk.post`
  and tests (`tests/handlers/test_agenttalk_scoped_agents.py`, `test_agent_tool_manager_scope.py`,
  `test_agenttalk_rate_limit.py`); a keyword-only optional `runner` defaulting to `None` keeps them unchanged.
- `ScopedBotCache` keys include the tenant (`packages/ai-parrot-server/src/parrot/manager/scoped.py:23-26`,
  `manager.py:1373` `BotScope(base.name, tenant, user_id, session_id)`), so two tenants get distinct instances.
- Reusable test harness: `_manager`, `_talk`, `_Gate`, `_Bot` patterns in
  `packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_agents.py` (Event-gated, no sleeps,
  `resolve_request_tenant` monkeypatched on `parrot.handlers.agent`).
- No open ledger issues on `handlers/infographic.py` / `handlers/agent.py` (`wikitoolkit ledger context`).

## Assumptions
(`--no-interview`: decisions settled by the request and research.)
- Base `dev` (not `main`): this is dev work for ai-parrot, per the requester.
- Scope is isolation only: tenant + lease + lock + client-tenant drop. Rate limiting
  (`enforce_agent_talk_rate_limit`), per-user tool-manager swap and PBAC tool filtering on the infographic
  path are out of scope (record as a follow-up if desired).
- Client-supplied `tenant`, `permission_context` and `persist_turn` are dropped from the infographic body,
  mirroring `agent.py:2513-2518` (warning logged for `tenant`).
- `is_user_bot` comes from `_resolve_bot` (as in chat) so user bots skip the scoped lease exactly like chat.
- The fire-and-forget artifact auto-save stays after the locked section and still uses `agent_id`.

## Fix plan
- HOTFIX-infographic-tenant-isolation-1: add an optional `runner` seam to `AgentTalk._run_agent_request` /
  `_run_locked`; route `InfographicTalk._generate_infographic` through it with the server-resolved tenant;
  drop client `tenant`/`permission_context`/`persist_turn`; tests with two concurrent tenants and a
  client-tenant-ignored check.

## Validation commands
- `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src pytest packages/ai-parrot-server/tests/handlers/test_infographic_tenant_isolation.py -q`
- `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_agents.py -q`
- `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src pytest packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py -q`
- `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src pytest packages/ai-parrot-server/tests/handlers/test_infographic_render_route.py -q`
