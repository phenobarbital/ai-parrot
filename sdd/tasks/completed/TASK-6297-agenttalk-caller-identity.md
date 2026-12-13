# TASK-6297: AgentTalk forwards the server-resolved caller identity

**Feature**: FEAT-1003 — Ontology agent and IntentRouterMixin fixes
**Spec**: `sdd/specs/ontology-intent-router-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Once routing runs in `ask()` (TASK-6296), a governed agent served over HTTP still denies every
question: AgentTalk drops any client-supplied `permission_context` (`agent.py:2530`) and passes none of
its own, so the router sees no identity. This task implements spec §3 Module 4 (goal G3, AC10):
AgentTalk builds the `PermissionContext` from the server session with `permission_context_for` — the
same way `with_request_caller` does — and passes it to `bot.ask()`, `bot.followup()` and the stream
path. Decided in the spec (`agenttalk-forwards-server-identity`): every bot gets it; no opt-in flag.

---

## Scope

**Ladder**: R7 · reuses `permission_context_for` (`handlers/caller_context.py:29`), `get_scope_resolver` (`handlers/scope.py:181`), the failure handling of `with_request_caller` (`caller_context.py:65-87`) · est. ~15 LOC

- Extend the `caller_context` import in `handlers/agent.py` with `permission_context_for`.
- Directly after `tenant = await resolve_request_tenant(app, self.request)` in `_post_with_agent`,
  resolve the identity once: `HTTPException` propagates; any other exception logs a warning naming the
  agent and continues with `permission_context = None`.
- Pass `permission_context=permission_context` to `_handle_stream_response(...)`, `bot.followup(...)`
  and `bot.ask(...)` in `_post_with_agent`.
- Keep `data.pop("permission_context", None)` (`agent.py:2530`) — the body can never supply it.
- Create `packages/ai-parrot-server/tests/handlers/test_agenttalk_caller_identity.py`.

**NOT in scope**:
- The legacy chat handler (`handlers/chat.py`) and `invoke()` — deferred by the spec.
- `bots/base.py` / the mixin — TASK-6296 / TASK-6300 consume the identity; this task only passes it.
- The a2ui and deeplink handlers — they already pass a `permission_context`.
- Any opt-in flag (`requires_caller_identity` does not exist and must not be added).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | import; identity resolution after the tenant; 3 call sites |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_caller_identity.py` | CREATE | AC10 tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` @ `21c7341b19` on 2026-12-09.

### Verified Imports
```python
from aiohttp import web  # verified: handlers/agent.py:19 (already imported)
from parrot.handlers.caller_context import with_request_caller  # verified: handlers/agent.py:38 — extend to `permission_context_for, with_request_caller`
from .scope import resolve_request_tenant, get_scope_resolver  # verified: handlers/agent.py:54 (already imported)
from parrot.handlers.caller_context import permission_context_for  # verified: handlers/caller_context.py:29
from parrot.auth.permission import PermissionContext, UserSession  # verified: handlers/caller_context.py:14
from parrot.handlers.agent import AgentTalk  # verified: handlers/agent.py:384 (tests)
import parrot.handlers.agent as agent_module  # pattern verified: tests/handlers/test_dataset_context_profiles.py:220 monkeypatches it
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/caller_context.py
async def permission_context_for(request: web.Request, scope: RequestScope) -> PermissionContext | None:  # line 29
    # returns None when scope.user_id is falsy; roles only from request.user / session; channel="http"
def with_request_caller(method):  # line 65 — failure handling to copy (lines 74-83):
    #     scope = await get_scope_resolver(request.app).resolve(request)
    #     context = await permission_context_for(request, scope)
    # except web.HTTPException: raise
    # except Exception:  # noqa: BLE001 - identity failures must not widen access
    #     logger.warning("...; continuing as anonymous", exc_info=True); context = None

# packages/ai-parrot-server/src/parrot/handlers/scope.py
def get_scope_resolver(app: Any) -> ScopeResolver:  # line 181

# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk(SafeUploadMixin, BaseView):        # line 384
async def _post_with_agent(self, agent: AbstractBot, *, data, attachments, qs, method_name, user_id, user_session, request_session, is_user_bot, ...)  # line 2512 (keyword-only after agent)
    #   app = self.request.app                                    2526
    #   agent_name = agent.name                                   2528
    #   data.pop("permission_context", None)                      2530
    #   tenant = await resolve_request_tenant(app, self.request)  2543
    #   return await self._handle_stream_response(  2748 ... `sse=(stream_framing == "sse"),` 2764, `tenant=tenant,` 2765, `**data,` 2766
    #   response: AIMessage = await bot.followup(   2770 ... `data=followup_data,` 2773 ... `**data,` 2780
    #   response: AIMessage = await bot.ask(        2788 ... `turn_id=client_message_id,` 2797, `tenant=tenant,` 2800, `**data,` 2801
async def _handle_stream_response(self, bot, query, session_id, user_id, search_type, return_sources, use_vector_context,
                                  use_conversation_history, output_mode, format_kwargs, llm, agent_name="", client_message_id=None,
                                  avatar_bifurcate=False, suggestions_trailer=False, tenant=None, sse=False, **kwargs)  # line 3627
    #   `async for chunk in bot.ask_stream(..., tenant=tenant, defer_suggestions=..., **kwargs)`  line 3702 — permission_context reaches it via **kwargs

# packages/ai-parrot/src/parrot/bots/agent.py
async def followup(self, question, turn_id, data, session_id=None, user_id=None, ..., **kwargs) -> AIMessage:  # line 1519
    # `return await self.ask(..., **kwargs)` at 1570 — forwards permission_context to ask()

# Test helpers to reuse (import them, as test_persist_turn_body_stripped.py:11-12 does):
#   tests/handlers/test_dataset_context_profiles.py:179 `_pandas_agent()`, :209 `_post_talk(monkeypatch)` — sets
#     handler._request = SimpleNamespace(headers={}, app={}) and patches agent_module.resolve_request_tenant
#   tests/handlers/test_agenttalk_sse_stream.py `_post_handler(monkeypatch, body, accept=...)` (patches resolve_request_tenant at :215)
#   tests/handlers/test_persist_turn_body_stripped.py:54-71 — calling talk._post_with_agent(agent, data=..., attachments={}, qs={},
#     method_name=None, user_id=..., user_session=..., request_session={}, is_user_bot=True) and reading agent.ask.await_args.kwargs
```

### Does NOT Exist
- ~~AgentTalk passing `permission_context=` anywhere~~ — `grep -c 'permission_context=' handlers/agent.py` → 0 today; added here.
- ~~`requires_caller_identity`~~ — no opt-in flag; every bot gets the identity.
- ~~a public getter for the data-catalog request context~~ — `parrot.datacatalog.caller` keeps it private; use `permission_context_for`.
- ~~building a `PermissionContext` from the request body~~ — never; body values are dropped.
- ~~`get_scope_resolver` import in `caller_context` for this module~~ — `agent.py` already imports `get_scope_resolver` from `.scope` (line 54); do not re-import it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_caller_identity.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/caller_context.py#permission_context_for",
    "sym:packages/ai-parrot-server/src/parrot/handlers/caller_context.py#with_request_caller",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#get_scope_resolver",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response",
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#BasicAgent.followup"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
`with_request_caller` (`caller_context.py:65-87`) to the letter: resolve the scope with
`get_scope_resolver(app).resolve(self.request)`, build with `permission_context_for`, re-raise
`web.HTTPException`, and treat any other exception as anonymous with a warning.

### Key Constraints
- Resolve once per request, before the bot call; never read identity from `data`.
- Failures never widen access: `permission_context = None` means anonymous.
- `self.logger.warning(..., exc_info=True)` naming `agent_name`; no `print`.
- Known risk (spec §7): tools that read the ambient identity now see the real caller. Run the existing
  AgentTalk handler tests listed under Validation Commands and report any behaviour change in the
  Completion Note.

**Regression check** (outside the spec's Validation Contract; run by hand before closing, report any failure in the Completion Note):
- `packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py`
- `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py`
- `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py`
- `packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_agents.py`
- `packages/ai-parrot-server/tests/handlers/test_llm_override_policy.py`

---

## Implementation Blueprint

### Steps (in order)
1. Extend the import — *why*: `permission_context_for` is the only server-side builder of the identity.
2. Add the resolution block after the tenant line — *why*: same request, same resolver, computed once for all three call sites.
3. Add the kwarg to the three call sites — *why*: `ask_stream()` is reached through `_handle_stream_response(**kwargs)`, `ask()` directly, `followup()` forwards to `ask()`.
4. Write the tests, then run the existing AgentTalk tests — *why*: every AgentTalk turn now carries an identity.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from parrot.handlers.caller_context import with_request_caller' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# REPLACE line 38 with:
from parrot.handlers.caller_context import permission_context_for, with_request_caller
```
```python
# occurrences: 1 (verified: grep -c 'tenant = await resolve_request_tenant(app, self.request)' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# AFTER — insert below `        tenant = await resolve_request_tenant(app, self.request)` (verified: agent.py:2543)
        # FEAT-1003: the server-resolved caller identity for every bot turn (never from the body,
        # which had its `permission_context` dropped above). Mirrors with_request_caller.
        try:
            permission_context = await permission_context_for(
                self.request, await get_scope_resolver(app).resolve(self.request)
            )
        except web.HTTPException:
            raise
        except Exception:  # noqa: BLE001 - identity failures must not widen access
            self.logger.warning(
                "Caller identity for agent %s could not be resolved; continuing as anonymous",
                agent_name,
                exc_info=True,
            )
            permission_context = None
```
```python
# occurrences: 1 (verified: grep -c 'sse=(stream_framing == "sse"),' agent.py) — _handle_stream_response call
# AFTER `                        sse=(stream_framing == "sse"),` (verified: agent.py:2764):
                        permission_context=permission_context,

# occurrences: 1 (verified: grep -c 'data=followup_data,' agent.py) — bot.followup call
# AFTER `                        data=followup_data,` (verified: agent.py:2773):
                        permission_context=permission_context,

# occurrences: 4 (verified: grep -c 'turn_id=client_message_id,' agent.py → 2797, 3829, 4103, 4129)
# FILL IN: disambiguate — use the one inside `response: AIMessage = await bot.ask(` (agent.py:2788), i.e. line 2797,
#   preceded by `output_mode=output_mode,` and followed by `format_kwargs=format_kwargs,`. AFTER it:
                        permission_context=permission_context,
```
**Why**: a keyword before `**data` is safe because `data` no longer holds `permission_context` (popped at 2530).

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_caller_identity.py` (CREATE)
```python
"""FEAT-1003 M4 — AgentTalk passes the server-resolved PermissionContext to every bot turn."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web

import parrot.handlers.agent as agent_module
from parrot.auth.permission import PermissionContext, UserSession

from .test_agenttalk_sse_stream import _post_handler
from .test_dataset_context_profiles import _pandas_agent, _post_talk

_SERVER_IDENTITY = PermissionContext(
    session=UserSession(user_id="user-1", tenant_id="demo-company", roles=frozenset({"employee"})),
    channel="http",
)


def _patch_identity(monkeypatch: pytest.MonkeyPatch, *, result: object = _SERVER_IDENTITY, error: Exception | None = None) -> None:
    """Patch the resolver and builder on the handler module, as resolve_request_tenant is patched."""
    monkeypatch.setattr(
        agent_module, "get_scope_resolver", lambda app: SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace()))
    )
    monkeypatch.setattr(agent_module, "permission_context_for", AsyncMock(return_value=result, side_effect=error))


@pytest.mark.asyncio
async def test_agenttalk_passes_caller_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    # FILL IN: ask path via talk._post_with_agent (see test_persist_turn_body_stripped.py:54-71) → agent.ask kwargs carry
    #   _SERVER_IDENTITY; stream path via _post_handler(..., accept="text/event-stream") → bot.calls[-1]["permission_context"];
    #   followup path → the followup() kwargs carry it — bounded by AC10
    ...

# FILL IN: test_agenttalk_ignores_body_permission_context (body {"permission_context": {...}} → the server object is passed),
#   test_agenttalk_identity_failure_is_anonymous (RuntimeError → permission_context None + talk.logger.warning called;
#   web.HTTPForbidden() → propagates via pytest.raises) — bounded by AC10
```
**Why**: patching the two names on `parrot.handlers.agent` is the spec §4 instruction (same technique as
`resolve_request_tenant`); reusing `_post_talk` / `_post_handler` keeps the request surface identical to
the existing AgentTalk tests.

### FILL IN checklist
- [ ] `agent.py` — disambiguate the `turn_id=client_message_id,` anchor (4 occurrences); bounded by AC10
- [ ] Test bodies for ask / stream / followup / body-drop / failure; bounded by AC10

---

## Acceptance Criteria

- [ ] AC10 — `ask()`, `ask_stream()` and `followup()` receive the `PermissionContext` returned by
      `permission_context_for`; a body `permission_context` is still dropped; a non-HTTP resolution
      error yields `permission_context=None` and a warning; a `web.HTTPException` propagates.
- [ ] Existing AgentTalk handler tests below pass unchanged (report any behaviour change in the Completion Note).
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_caller_identity.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_handler_llm_defaults.py -q`

---

## Test Specification

Spec §4 rows for M4: `test_agenttalk_passes_caller_identity`, `test_agenttalk_ignores_body_permission_context`,
`test_agenttalk_identity_failure_is_anonymous` (see the CREATE block).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug ontology-intent-router-fixes --feature-id FEAT-1003`).
2. Run tests with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src:packages/ai-parrot-tools/src`.
3. Commit only the two listed files; close with `parrot sdd task close TASK-6297 ontology-intent-router-fixes verified`.

---

## Completion Note


- Task: TASK-6297
- Feature: ontology-intent-router-fixes
- Implementation SHA: 6e89c4586526e66acbfa0b0aaad261196d8374cb
- Closed at (UTC): 2026-12-09T19:13:46+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 367s · Tokens: n/a |
