# TASK-7046: Web deep-link resume carries the authorized context

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:47a1097366b3`

---

## Context

Ledger `issue:47a1097366b3` (major bug, FEAT-1089 review). Two findings about the A2UI web
deep-link resume:

1. `BotManager._a2ui_deeplink_invoker` (`packages/ai-parrot-server/src/parrot/manager/manager.py:2095`)
   calls `agent.ask(question=..., session_id=..., user_id=...)` with no `permission_context`, no
   `tenant`, and outside `agent.session()`. Tool dispatch is already bound by `protected_dispatch`
   in `DeepLinkResumeHandler.resume` (dev commit `f57fef3483`), but everything that reads the
   caller from the ask arguments or the session (userdata, per-tenant skills, data guards) sees no
   caller.
2. `DeepLinkResumeHandler.handle()` (`packages/ai-parrot-server/src/parrot/handlers/deeplink.py:113`)
   is a public method that consumes a token and runs the turn with no authorization. No route
   uses it (`setup_deeplink_routes` mounts `landing` and `resume` only); only tests call it.

`resume()` already authorizes the request (`authorize_protected_action(..., action="agent:chat")`)
and holds the admitted `PermissionContext`; `_inject` receives it but does not forward it to the
invoker. This task forwards it and makes the unauthorized path private.

Implements spec §3 Module 17.

---

## Scope

**Ladder**: R6 · reuses `AbstractBot.session(authorized_identity=...)` (verified: `packages/ai-parrot/src/parrot/bots/abstract.py:6273`) and `BaseBot.ask(permission_context=, tenant=)` (verified: `packages/ai-parrot/src/parrot/bots/base.py:1557`) · est. 20 LOC

- `DeepLinkResumeHandler._inject`: pass `permission_context=context` to the invoker.
- Rename `DeepLinkResumeHandler.handle` to `_handle` (private) and say in its docstring that it
  authorizes nothing and must never be routed.
- `BotManager._a2ui_deeplink_invoker`: accept a keyword-only `permission_context`; refuse with
  `web.HTTPForbidden` when it is `None` (deny by default); otherwise run the turn inside
  `agent.session(app=self.app, user_id=..., session_id=..., authorized_identity=permission_context)`
  and call `bot.ask(..., permission_context=permission_context, tenant=permission_context.tenant_id)`.
- Update the tests that call `handle(` and the two test invokers with a fixed keyword list.

**NOT in scope**:
- `DeepLinkResumeHandler.resume` authorization order (already fixed by `f57fef3483`).
- `_a2ui_deeplink_runtime_factory` and `A2UIRuntime`.
- The Telegram / MS Teams resume paths (they do not use this handler).
- Crew cache code in `manager.py` (TASK-7048).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/deeplink.py` | MODIFY | Forward the context to the invoker; `handle` → `_handle` |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `_a2ui_deeplink_invoker` uses the authorized context and `agent.session()` |
| `packages/ai-parrot-server/tests/test_deeplink_resume_web.py` | MODIFY | `handle(` → `_handle(` (9 call sites); `fake_invoker` accepts `permission_context` |
| `packages/ai-parrot-server/tests/integration/test_a2ui_e2e.py` | MODIFY | `handle(` → `_handle(` (1 call site); `invoker` accepts `permission_context` |
| `packages/ai-parrot-server/tests/handlers/test_navigator_side_routes.py` | MODIFY | Update the invoker test; add three tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from aiohttp import web  # verified: packages/ai-parrot-server/src/parrot/manager/manager.py:20
from parrot.auth.permission import PermissionContext, build_principal_context  # verified: packages/ai-parrot-server/src/parrot/handlers/deeplink.py:30
from parrot.handlers.deeplink import DeepLinkResumeHandler  # verified: packages/ai-parrot-server/tests/handlers/test_navigator_side_routes.py:11
from parrot.outputs.a2ui.deeplink import DeepLinkService  # verified: packages/ai-parrot-server/tests/handlers/test_navigator_side_routes.py:12
from parrot.manager.manager import BotManager  # verified: packages/ai-parrot-server/tests/handlers/test_navigator_side_routes.py:108
from parrot.models.responses import AIMessage  # verified: packages/ai-parrot-server/tests/handlers/test_navigator_side_routes.py:109
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/deeplink.py
ResumeInvoker = Callable[..., Awaitable[Any]]  # line 46 (comment lines 44-45 describe the keywords)
class DeepLinkResumeHandler:  # line 86
    async def handle(self, token: str) -> tuple[dict[str, Any], int]:  # line 113 — consume + build_principal_context + _inject
    async def _inject(self, payload: ResumePayload, context: PermissionContext) -> tuple[dict[str, Any], int]:  # line 131
        # lines 139-144:
        #     result = await self.invoker(
        #         agent_name=payload.agent_id,
        #         query=query,
        #         session_id=payload.session_id,
        #         user_id=payload.user_id,
        #     )
    async def resume(self, request: web.Request) -> web.Response:  # line 189 — authorizes, then `await self._inject(payload, context)` (line 210)

# packages/ai-parrot-server/src/parrot/manager/manager.py
class BotManager:
    app: web.Application = None  # line 276
    async def _a2ui_deeplink_invoker(self, *, agent_name: str, query: str, session_id: str, user_id: str):  # line 2095
        # body lines 2102-2107:
        #     agent = await self.get_bot(agent_name)
        #     reply = await agent.ask(question=query, session_id=session_id, user_id=user_id)
        #     to_text = getattr(reply, "to_text", None)
        #     if to_text is None:
        #         return reply
        #     return to_text() if callable(to_text) else to_text
# `TYPE_CHECKING` block: manager.py:174 (typing import at line 8 already has Optional and TYPE_CHECKING)

# packages/ai-parrot/src/parrot/bots/abstract.py:6273 — async context manager
    async def session(self, ctx=None, *, request=None, app=None, llm=None, user_id=None, session_id=None,
                      authorized_identity: Optional[PermissionContext] = None, **ctx_kwargs) -> AsyncIterator["AbstractBot"]:
        # raises TypeError when authorized_identity is not a PermissionContext (line 6341);
        # raises web.HTTPUnauthorized when the PDP denies agent:chat for that identity

# packages/ai-parrot/src/parrot/bots/base.py:1543
    async def ask(self, question: str, session_id=None, user_id=None, ..., permission_context: Optional[Any] = None,  # line 1557
                  ..., tenant: Optional[str] = None, *, persist_turn: bool = True, **kwargs) -> AIMessage:  # tenant: line 1565

# packages/ai-parrot/src/parrot/auth/permission.py
class PermissionContext:  # line 88
    user_id  # property, line 139
    tenant_id  # property, line 144
def build_principal_context(principal: str, *, channel: str, tenant_id: Optional[str] = None, roles=None) -> "PermissionContext":  # line 176

# packages/ai-parrot-server/tests/conftest.py
def identify(request, user_id, **session_kwargs):  # line 291
def navigator_pdp(grants=NAVIGATOR_GRANTS):  # line 315
```

### Does NOT Exist
- ~~`ResumeInvoker` Protocol class~~ — it is a plain `Callable[..., Awaitable[Any]]` alias; do not add a Protocol
- ~~`DeepLinkResumeHandler.consume()`~~ — token consumption is `self.service.consume(token)`
- ~~`BotManager.get_bot(name, permission_context=...)`~~ — `get_bot` takes no permission context here; call `await self.get_bot(agent_name)` as today
- ~~`PermissionContext.tenant`~~ — the attribute is `tenant_id`
- ~~`agent.session(permission_context=...)`~~ — the keyword is `authorized_identity`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/deeplink.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/manager/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/test_deeplink_resume_web.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/integration/test_a2ui_e2e.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_navigator_side_routes.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/deeplink.py#DeepLinkResumeHandler.handle",
    "sym:packages/ai-parrot-server/src/parrot/handlers/deeplink.py#DeepLinkResumeHandler._inject",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._a2ui_deeplink_invoker"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Deny by default: the invoker never calls `ask` without a `PermissionContext`.
- Do not catch the `web.HTTPUnauthorized` that `agent.session()` raises on a PDP deny; `resume()`
  lets `web.HTTPException` propagate.
- Keep the return contract of the invoker (text of the reply, or the reply itself when it has no
  `to_text`).
- `manager.py` has no `from __future__ import annotations`: annotate with the string form
  `Optional["PermissionContext"]` and import the class under the existing `TYPE_CHECKING` block.
- In the tests, rename only the method call `.handle(` → `._handle(`; do not touch other names.

### References in Codebase
- `packages/ai-parrot-server/src/parrot/handlers/agent.py:3166` — AgentTalk runs a turn inside `agent.session(... authorized_identity=...)`
- `packages/ai-parrot-server/src/parrot/handlers/agent.py:3234` — AgentTalk passes `permission_context=` and `tenant=` to `bot.ask`
- `packages/ai-parrot-server/src/parrot/handlers/knowledge.py:192` — same pair passed to `ask_stream`

---

## Implementation Blueprint

### Steps (in order)
1. Edit `deeplink.py` — *why*: the handler owns the admitted context; the invoker cannot use what it never receives.
2. Edit `_a2ui_deeplink_invoker` in `manager.py` — *why*: this is where the turn runs without a caller.
3. Update the three test files — *why*: nine tests call the renamed method and two invokers reject unknown keywords.
4. Run the Validation Commands and `ruff check` on the five files.

### `packages/ai-parrot-server/src/parrot/handlers/deeplink.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '    async def handle(self, token: str) -> tuple[dict[str, Any], int]:' packages/ai-parrot-server/src/parrot/handlers/deeplink.py)
# REPLACE the signature line (verified: deeplink.py:113) and the docstring's first paragraph:
    async def _handle(self, token: str) -> tuple[dict[str, Any], int]:
        """Consume ``token`` and inject the action WITHOUT authorizing a caller.

        Private on purpose: it trusts the identity stored in the token. Never mount it on a
        route; the routed entry point is :meth:`resume`, which authorizes the request first.

        Returns a friendly body + 410 on expired/replayed tokens.
        """

# occurrences: 1 (verified: grep -c -F '        result = await self.invoker(' packages/ai-parrot-server/src/parrot/handlers/deeplink.py)
# In `_inject`, REPLACE the call at deeplink.py:139-144 with:
        result = await self.invoker(
            agent_name=payload.agent_id,
            query=query,
            session_id=payload.session_id,
            user_id=payload.user_id,
            permission_context=context,
        )
```
Also update the comment above `ResumeInvoker` (lines 44-45) to
`#: Signature: (agent_name, query, session_id, user_id, permission_context) -> Awaitable[Any].`,
and replace the two remaining mentions of ``handle()`` in the class docstring (line 95) and in
the module docstring if present with ``resume()``.

**Why**: `context` is the `PermissionContext` `resume()` obtained from
`authorize_protected_action`, so the turn runs as the caller the PDP just admitted. The rename
removes the only public consume path that skips authorization.

### `packages/ai-parrot-server/src/parrot/manager/manager.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '    async def _a2ui_deeplink_invoker(self, *, agent_name: str, query: str, session_id: str, user_id: str):' packages/ai-parrot-server/src/parrot/manager/manager.py)
# REPLACE the method at manager.py:2095-2107 with:
    async def _a2ui_deeplink_invoker(
        self,
        *,
        agent_name: str,
        query: str,
        session_id: str,
        user_id: str,
        permission_context: Optional["PermissionContext"] = None,
    ):
        """``ResumeInvoker`` for the A2UI deep-link web route (FEAT-469 TASK-2574).

        Runs the structured ``a2ui_action`` turn as the caller the route authorized: inside
        ``agent.session(authorized_identity=permission_context)`` and with the same context and
        tenant passed to ``ask``.

        Raises:
            web.HTTPForbidden: No authorized context was supplied; the agent is not invoked.
            web.HTTPUnauthorized: The PDP denies ``agent:chat`` for that identity.
        """
        if permission_context is None:
            raise web.HTTPForbidden(reason="Access denied")
        agent = await self.get_bot(agent_name)
        async with agent.session(
            app=self.app,
            user_id=user_id,
            session_id=session_id,
            authorized_identity=permission_context,
        ) as bot:
            reply = await bot.ask(
                question=query,
                session_id=session_id,
                user_id=user_id,
                permission_context=permission_context,
                tenant=permission_context.tenant_id,
            )
        to_text = getattr(reply, "to_text", None)
        if to_text is None:
            return reply
        return to_text() if callable(to_text) else to_text

# occurrences: 1 (verified: grep -c '^if TYPE_CHECKING:$' packages/ai-parrot-server/src/parrot/manager/manager.py)
# AFTER — insert below `if TYPE_CHECKING:` (verified: manager.py:174), as its first line:
    from parrot.auth.permission import PermissionContext
```
**Why**: the refusal comes before `get_bot` so a call without a context has no effect at all.
`agent.session` binds the request context and evaluates `agent:chat` for the authorized identity.

### `packages/ai-parrot-server/tests/test_deeplink_resume_web.py` (MODIFY)
```python
# occurrences: 9 (verified: grep -c -F '.handle(' packages/ai-parrot-server/tests/test_deeplink_resume_web.py)
# Ambiguous by design: replace ALL nine `.handle(` with `._handle(`.
# occurrences: 1 (verified: grep -c -F 'async def fake_invoker(*, agent_name, query, session_id, user_id):' packages/ai-parrot-server/tests/test_deeplink_resume_web.py)
# REPLACE line 45 with:
        async def fake_invoker(*, agent_name, query, session_id, user_id, permission_context=None):
```
**Why**: `_inject` now passes one more keyword.

### `packages/ai-parrot-server/tests/integration/test_a2ui_e2e.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '.handle(' packages/ai-parrot-server/tests/integration/test_a2ui_e2e.py)  -> line 371: `._handle(`
# occurrences: 1 (verified: grep -c -F 'async def invoker(*, agent_name, query, session_id, user_id):' packages/ai-parrot-server/tests/integration/test_a2ui_e2e.py)
# REPLACE line 352 with:
        async def invoker(*, agent_name, query, session_id, user_id, permission_context=None):
```

### `packages/ai-parrot-server/tests/handlers/test_navigator_side_routes.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'async def test_web_deeplink_invoker_returns_json_serializable_text():' packages/ai-parrot-server/tests/handlers/test_navigator_side_routes.py)
# REPLACE the body of that test (lines 103-123) so the fake bot has a session() and a context is passed,
# then APPEND the three tests below at the end of the file.
import contextlib  # add to the imports at the top of the file

from parrot.auth.permission import build_principal_context  # add to the imports at the top of the file


def _recording_bot(reply: Any, calls: dict[str, Any]) -> Any:
    """A bot double recording the session and ask keywords."""
    from types import SimpleNamespace

    async def ask(**kwargs: Any) -> Any:
        calls["ask"] = kwargs
        return reply

    bot = SimpleNamespace(ask=ask)

    @contextlib.asynccontextmanager
    async def session(**kwargs: Any):
        calls["session"] = kwargs
        yield bot

    bot.session = session
    return bot


async def test_web_deeplink_invoker_runs_as_the_authorized_caller():
    """The turn runs inside agent.session() with the admitted context and its tenant."""
    # FILL IN: build `context = build_principal_context(principal="u", channel="web", tenant_id="acme")`,
    #   call BotManager._a2ui_deeplink_invoker(SimpleNamespace(get_bot=..., app=None), agent_name="a",
    #   query="q", session_id="s", user_id="u", permission_context=context) with a `_recording_bot`,
    #   then assert calls["session"]["authorized_identity"] is context,
    #   calls["ask"]["permission_context"] is context and calls["ask"]["tenant"] == "acme" — bounded by AC23


async def test_web_deeplink_invoker_refuses_without_context():
    """No context: HTTPForbidden, and neither get_bot nor ask runs."""
    # FILL IN: get_bot is an AsyncMock; call without permission_context inside
    #   pytest.raises(web.HTTPForbidden); assert get_bot.assert_not_awaited() — bounded by AC23


async def test_resume_forwards_the_admitted_context_and_has_no_public_consume():
    """resume() hands its PermissionContext to the invoker; `handle` is gone."""
    # FILL IN: reuse the "allowed" set-up of test_web_resume_binding (mint, navigator_pdp, identify),
    #   use an AsyncMock invoker, call handler.resume(request), then assert
    #   invoker.await_args.kwargs["permission_context"].user_id == "owner" and
    #   not hasattr(DeepLinkResumeHandler, "handle") — bounded by AC23, AC24
```
For `test_web_deeplink_invoker_returns_json_serializable_text`: keep its purpose (the result is
JSON-serializable text), build the fake bot with `_recording_bot(reply, {})`, pass
`SimpleNamespace(get_bot=get_bot, app=None)` as `self` and
`permission_context=build_principal_context(principal="u", channel="web")`.

**Why**: the existing invoker test used a bot with only `ask`; the invoker now enters
`agent.session()` first and refuses a call without a context.

### FILL IN checklist
- [ ] `test_web_deeplink_invoker_runs_as_the_authorized_caller` — body; bounded by AC23
- [ ] `test_web_deeplink_invoker_refuses_without_context` — body; bounded by AC23
- [ ] `test_resume_forwards_the_admitted_context_and_has_no_public_consume` — body; bounded by AC23, AC24

---

## Acceptance Criteria

Covers: AC23, AC24

- [ ] `_a2ui_deeplink_invoker` refuses a call without `permission_context` before resolving the agent
- [ ] With a context, the turn runs inside `agent.session(authorized_identity=<context>)` and `ask` receives `permission_context=<context>` and `tenant=<context>.tenant_id`
- [ ] `DeepLinkResumeHandler` has no attribute `handle`; `_handle` exists and is not routed
- [ ] The five files pass `ruff check`

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_navigator_side_routes.py -q`
- `pytest packages/ai-parrot-server/tests/test_deeplink_resume_web.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_a2ui_e2e.py -q`
- `pytest packages/ai-parrot-server/tests/manager/test_deeplink_routes_mounted.py -q`

---

## Test Specification

New tests are the three blueprint stubs above. Existing tests that must still pass unchanged in
meaning: `test_web_resume_binding` (all seven cases), every test of `TestDeepLinkResumeWeb`, and
`test_e2e_deeplink_to_action`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7046 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
