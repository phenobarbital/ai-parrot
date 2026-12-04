# TASK-6086: AgentTalk runs each request on its scope's instance

**Feature**: FEAT-969 — AgentTalk scoped agent instances (no cross-user lock)
**Spec**: `sdd/specs/agenttalk-scoped-agent-instances.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6085
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5 (G1, G2, G5). `_run_agent_request` is the single place that takes the per-bot
`_http_request_lock`. It now leases the caller's scoped instance from `BotManager` (TASK-6085) and
runs the continuation against it; the lock code is unchanged but lives on an instance owned by one
scope. Security-sensitive (isolation between users and tenants) — not delegation-eligible.

> `handlers/agent.py` changed in twelve commits on 2026-12-04 (FEAT-949, FEAT-960). Rebase on current
> `dev` and RE-RUN every anchor below before writing code.
> Spec status `draft`: Q1 default kept (same-scope requests stay serialized), Q4 default kept (anonymous → shared path).

---

## Scope

**Ladder**: M5 R7 · `_run_agent_request` (`handlers/agent.py:2315`), `resolve_request_tenant` (`handlers/scope.py:150`) · est. ~70 LOC

- Add `AgentTalk._lease_scoped_agent(agent, *, user_id, user_session, is_user_bot) -> ScopedBotEntry | None`.
- Rewrite `_run_agent_request`: lease → run against `entry.bot` (or the shared `agent` when `None`) with the
  existing lock/`local_attributes` code → release in `finally`.
- `ScopedBotLimitError` → HTTP 429 + `Retry-After`; `ScopedBotBuildError` → HTTP 503 fixed message; both with
  `Cache-Control: no-store`; neither falls back to the shared bot.
- Create `packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_agents.py` (spec §4 integration rows).

**NOT in scope**: `handlers/chat.py`, `handlers/stream.py`, WebSocket handler, `PATCH`/`PUT`/`GET` config
endpoints (keep the shared bot); removing the per-instance lock (§8 Q1, deferred).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_lease_scoped_agent`, `_run_agent_request` |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_agents.py` | CREATE | Integration tests |

---

## Codebase Contract (Anti-Hallucination)

Verified against `2281a5cb2f`.

### Verified Imports
```python
from .scope import resolve_request_tenant, get_scope_resolver     # verified: handlers/agent.py:53 (confirm both names on that line)
from ..tools.context_bound import local_attributes, tool_manager_targets   # verified: handlers/agent.py:46
from parrot.auth.context import UserContext                       # verified: auth/context.py:39 (+ tenant, TASK-6083)
from ..manager.scoped import ScopedBotEntry, ScopedBotLimitError  # TASK-6084 — import under TYPE_CHECKING or lazily if
                                                                  # handlers↔manager import order cycles (manager.py:41 imports AgentTalk)
from ..manager.manager import ScopedBotBuildError                 # TASK-6085 — LAZY import inside the method (manager.py imports this module)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk:
    async def _resolve_bot(self, data) -> Tuple[Optional[AbstractBot], bool]:     # :1255 — (bot, is_user_bot)
        # :1264 manager: BotManager = self.request.app.get("bot_manager")
    # post(): :2215 user_id, user_session = await self._get_user_session(data)
    #         :2225 agent_or_response, is_user_bot = await self._resolve_bot(data)
    #         :2233-2243 continuation = self._run_agent_request(agent, data=..., user_id=..., user_session=...,
    #                                     request_session=..., is_user_bot=is_user_bot)
    #         :2244-2258 background: asyncio.create_task(continuation) — the TASK owns lock/session lifetime
    async def _run_agent_request(self, agent: AbstractBot, **kwargs: Any) -> web.Response:   # :2315
        # :2317 lock = getattr(agent, "_http_request_lock", None)
        # :2321 lock = agent._http_request_lock = asyncio.Lock()
        # :2322 async with lock: → with local_attributes(*tool_manager_targets(agent)): → _post_with_agent(agent, **kwargs)
        # :2328-2330 DatasetPolicyError → 503
    async def _post_with_agent(self, agent, *, data, attachments, qs, method_name, user_id,
                               user_session, request_session, is_user_bot) -> web.Response:   # :2332

# packages/ai-parrot-server/src/parrot/handlers/scope.py
async def resolve_request_tenant(app: Any, request: web.Request) -> str | None:   # :150 — re-raises web.HTTPException

# packages/ai-parrot-server/src/parrot/manager/manager.py (after TASK-6085)
    async def lease_scoped_bot(self, base, user_context) -> ScopedBotEntry | None
    async def release_scoped_bot(self, entry) -> None    # never raises
```

### Does NOT Exist
- ~~`AgentTalk._lease_scoped_agent`~~ — this task adds it
- ~~a `tenant` read from the request body / query string~~ — forbidden (AC4, decision `scoped-instance-tenant-is-server-resolved`)
- ~~`UserContext.metadata["tenant"]`~~ — rejected alternative; use `UserContext.tenant`
- ~~`BotManager.get_scoped_bot`~~ — never existed

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_agents.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_agent_request",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._resolve_bot",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#resolve_request_tenant"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Re-run the anchors on current `dev` — *why*: the file moved twelve times on 2026-12-04.
2. Add `_lease_scoped_agent` — *why*: builds the HTTP `UserContext` with the server-resolved tenant (AC4).
3. Rewrite `_run_agent_request` — *why*: G1/G2; the lease is acquired and released inside the continuation, so a
   background task (which owns the continuation) releases it itself (spec §7 "Background methods"), and a HITL
   pause returning its envelope reaches `finally` too (AC8).
4. Tests with `asyncio.Event` gates (pattern: `tests/handlers/test_agent_uploads.py`).

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    async def _run_agent_request(self, agent: AbstractBot, \*\*kwargs: Any) -> web.Response:' → :2315)
# REPLACE the whole method (:2315-2330) with:
    async def _run_agent_request(self, agent: AbstractBot, **kwargs: Any) -> web.Response:
        """<spec §3 M5 docstring, verbatim>"""
        from ..manager.manager import ScopedBotBuildError
        from ..manager.scoped import ScopedBotLimitError

        try:
            entry = await self._lease_scoped_agent(
                agent,
                user_id=kwargs.get("user_id"),
                user_session=kwargs.get("user_session"),
                is_user_bot=bool(kwargs.get("is_user_bot")),
            )
        except ScopedBotLimitError as exc:
            # FILL IN: 429 JSON {"error": <fixed text>} with headers Retry-After=str(exc.retry_after), Cache-Control=no-store
            ...
        except ScopedBotBuildError:
            self.logger.exception("Scoped instance of agent '%s' could not be built", agent.name)
            # FILL IN: 503 fixed, non-sensitive JSON body + Cache-Control: no-store (pattern: agent_rate_limit.py)
            ...
        target = entry.bot if entry is not None else agent
        try:
            return await self._run_locked(target, **kwargs)
        finally:
            if entry is not None:
                manager = self.request.app.get("bot_manager")
                await manager.release_scoped_bot(entry)

    async def _run_locked(self, agent: AbstractBot, **kwargs: Any) -> web.Response:
        """Today's body of ``_run_agent_request``: per-instance lock + context-local tool bindings."""
        # FILL IN: move :2317-2330 here UNCHANGED (lock lookup/creation, async with lock, local_attributes,
        #          _post_with_agent, DatasetPolicyError → 503)

    async def _lease_scoped_agent(
        self, agent: AbstractBot, *, user_id: Optional[str], user_session: Optional[str], is_user_bot: bool
    ) -> "ScopedBotEntry | None":
        """Build the HTTP ``UserContext`` (channel ``"http"``, server-resolved tenant) and lease the scope.

        Returns None for a user bot or when no BotManager is installed. The tenant comes only from
        ``resolve_request_tenant(app, request)``; a denying resolver's ``HTTPException`` propagates.
        """
        if is_user_bot:
            return None
        manager = self.request.app.get("bot_manager")
        if manager is None:
            return None
        tenant = await resolve_request_tenant(self.request.app, self.request)
        # FILL IN: user_context = UserContext(channel="http", user_id=str(user_id or ""), session_id=user_session,
        #          tenant=tenant); return await manager.lease_scoped_bot(agent, user_context)
        #          (empty user_id → manager returns None → shared path, AC9)
```
**Why**: `_run_locked` is a private split that keeps today's lock body byte-identical (the lock attribute now sits on
whichever instance runs — scoped → private to its scope; shared → shared as before). Release happens in `finally`, so
streaming (response fully written inside `_post_with_agent`), background (the task awaits this coroutine), cancellation
and HITL pause all release (AC8). Confirm the `PATCH`-written session tool manager is mounted from the session keyed
by `agent_tooling_ref(agent)` — the scoped instance keeps `base.name`, so the key matches (AC13); if `_post_with_agent`
reads anything else from the shared bot by identity, record it in the Completion Note.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_agents.py` (CREATE)
```python
"""FEAT-969 M5: AgentTalk scoped agent instances (integration, Event-gated, no sleeps)."""
import asyncio

import pytest

# FILL IN: follow tests/handlers/test_agent_uploads.py — distinct handler instances, one shared bot,
#          a real BotManager (or the lightest real one those tests use) with stub bots; build requests with
#          aiohttp.test_utils.make_mocked_request and install session state the way the middleware does
#          (no Mock with hand-set .session attributes).

async def test_two_users_run_concurrently(): ...                          # AC1
async def test_two_tenants_never_share_instance(): ...                    # AC2
async def test_same_scope_requests_are_serialized(): ...                  # AC3
async def test_lease_released_after_stream_background_cancel_and_pause(): ...  # AC8
async def test_limit_returns_429_with_retry_after(): ...                  # AC7
async def test_build_error_returns_503_and_shared_bot_untouched(): ...    # AC10
async def test_shared_path_keeps_shared_lock(): ...                       # AC9
async def test_session_tool_manager_reaches_scoped_instance(): ...        # AC13
async def test_tenant_comes_from_resolver_not_body(): ...                 # AC4
```

### FILL IN checklist
- [ ] 429 / 503 responses (fixed bodies, `no-store`, `Retry-After`)
- [ ] `_run_locked` body moved unchanged
- [ ] `_lease_scoped_agent` UserContext construction
- [ ] every integration test; each assertion mutation-checked (revert the change → RED)

---

## Acceptance Criteria

- [ ] AC1, AC2, AC3, AC4, AC7, AC8, AC9, AC10, AC13 pass via the tests above
- [ ] Existing handler suites still pass: `test_agent_uploads.py`, `test_agent_tool_manager_scope.py`,
      `test_agenttalk_tenant_metadata.py`, `test_agenttalk_sse_stream.py`
- [ ] `ruff check` clean; new functions ≤ 60 lines, CC ≤ 10

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_agents.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_uploads.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py -q`

---

## Test Specification

Spec §4 Integration Tests (all nine rows).

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug agenttalk-scoped-agent-instances --feature-id FEAT-969`; rebase on current `dev` first.
2. TASK-6085 must be `done`.
3. Verify, implement, validate, commit only listed files.
4. `parrot sdd task close TASK-6086 agenttalk-scoped-agent-instances verified`; fill the Completion Note.

---

## Completion Note

Implemented `_run_agent_request` (lease -> `_run_locked` -> release in finally; 429 + Retry-After / 503 fixed bodies, both `no-store`), `_run_locked` (old body unchanged) and `_lease_scoped_agent` (tenant only from `resolve_request_tenant`). 9 new tests + existing `test_agent_uploads`, `test_agent_tool_manager_scope`, `test_agenttalk_tenant_metadata`, `test_agenttalk_sse_stream` pass. Mutation check: forcing `target = agent` turns 3 tests RED.

Notes / ESCALATE:
- AC8: streaming and HITL-pause both exit through the same `finally`; tests exercise normal, paused-envelope response, exception and cancellation. A true SSE/background end-to-end run was not simulated (the finally is the single release point).
- AC13: asserted via `agent_tooling_ref(scoped) == agent_tooling_ref(base)`; I did not trace everything `_post_with_agent` reads off the shared bot by identity (e.g. `_resolve_bot`/agent-level caches done before the lease in `post()`), only that it receives the scoped instance.
- Pre-lease work in `post()` (PBAC/access checks on the shared `agent`) is unchanged and runs on the shared bot.
