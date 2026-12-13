# TASK-6126: AgentTalk `_session_identity()` seam, dispatcher guard (both handlers) + PBAC wiki section

**Feature**: FEAT-975 — `persist_turn` flag and host-authorized session identity
**Spec**: `sdd/specs/agent-persist-turn-flag.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6124, TASK-6125
**Assigned-to**: unassigned

---

## Context

Spec Part B, Modules 6, 8 and 7 (Worktree Strategy T4 = M6 + M8 both handlers + M7). AgentTalk
has no method whose value reaches `agent.session(...)`; this task adds one overridable coroutine
`_session_identity()` (default `None`) and passes its value as `authorized_identity=` at the single
request-scoped call (G9). It also closes the dynamic-dispatch path from client data to `session()`
(G8, AC22): AgentTalk's `method_name` dispatcher and ChatHandler's `/{method_name}` dispatcher refuse
`session` as a method and strip an `authorized_identity` key from the **final** dispatched kwargs
(body and multipart attachments alike). M6 and M8 share this task because their tests share one new
file. The task ends with the PBAC wiki section (spec §10, second page).

---

## Scope

**Ladder (M6)**: R6 · reuses the one request-scoped call (`handlers/agent.py:2682`); override precedent `_get_user_session` (`:1261`), `_lease_scoped_agent` (`:2456`) · est. ~8 LOC
**Ladder (M8)**: R6 · reuses the forbidden sets (`handlers/agent.py:1060`–`:1078`, `handlers/chat.py:194`–`:198`) and the M3 strip pattern · est. ~12 LOC
**Ladder (M7)**: R6 · reuses `wiki/security/pbac-guardrails.md` (exists) · est. ~0 LOC (docs)

- AgentTalk: new `_session_identity()` before `_build_eval_context`; the call at 2682 passes
  `authorized_identity=await self._session_identity()`; `PermissionContext` imported under
  `TYPE_CHECKING`.
- AgentTalk `_check_methods`: add `"session"`; `_execute_agent_method`: strip
  `authorized_identity` from `final_kwargs` (key presence + warning).
- ChatHandler `_check_methods`: add `'session'`; strip `authorized_identity` from the merged
  `method_params` right before the dynamic call.
- Create `packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py` with every
  M6 and M8 row of spec §4 (Part B server table, incl. the real-PDP join test).
- Add `## Agent-session check and host-authorized identity (FEAT-975)` to
  `wiki/security/pbac-guardrails.md` before `## Sample policies` (spec §10 content).
- Prove mutations Y8, Y9, Y14a/b, Y15a–d and Y1's `[hook]` join test (AC13 for this task's rows).

**NOT in scope**: `session()` / `permission.py` (TASK-6125, consumed); the `persist_turn` strip
(TASK-6124 — different hunks of the same two files, `agent.py:2493`, `chat.py:456`); passing the
identity to the view-level PBAC helpers (`_check_pbac_agent_access`, `_build_eval_context`); the
HITL resume `session()` calls (`agent.py:2162`, `:2181`); stripping `authorized_identity` from the
ask/stream body (Q9 — NOT stripped there).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_session_identity`; keyword at the session call; `"session"` forbidden; final-kwargs strip |
| `packages/ai-parrot-server/src/parrot/handlers/chat.py` | MODIFY | `'session'` forbidden; merged-kwargs strip |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py` | CREATE | spec §4 Part B server rows (M6, M8, join) |
| `wiki/security/pbac-guardrails.md` | MODIFY | new section before `## Sample policies` |

---

## Codebase Contract (Anti-Hallucination)

> Re-verified on `dev` at `3a6110b9f8`: every anchor below has the spec's count and line — no drift.

### Verified Imports
```python
# agent.py — `TYPE_CHECKING` is already imported (:12) and a block exists at :88-:90; add inside it:
    from parrot.auth.permission import PermissionContext
# tests (tests/handlers/__init__.py exists)
from .test_agenttalk_sse_stream import _Bot, _post_handler, agent_module   # _Bot :101, _post_handler :185
from .test_request_tenant_binding import _chat_handler, _unwrap            # :87, :80
from parrot.handlers.chat import ChatHandler                                # test_request_tenant_binding.py:14
from parrot.handlers.agent import AgentTalk
from parrot.auth.permission import PermissionContext, UserSession, identity_eval_context  # the last created by TASK-6125
from parrot.auth.pbac import setup_pbac                                     # auth/pbac.py:69
from parrot.bots.abstract import AbstractBot
from navigator_auth.abac import pdp as pdp_module
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py (3a6110b9f8)
class AgentTalk:
    async def _build_eval_context(self) -> Any                    # :690 (view-level; unchanged)
    def _check_methods(self, bot: AbstractBot, method_name: str)  # :1058; set :1060-:1078 (`"default_tools",` :1077);
        # raises AttributeError for forbidden names (:1081-:1082)
    async def _execute_agent_method(self, bot, method_name, data, attachments, use_background) -> web.Response  # :1118
        # AttributeError/TypeError → 400 "Method ... not available." (:1127-:1134); attachments fill params (:1155-:1157);
        # `final_kwargs = method_params | remaining_kwargs` :1168; `response = await method(**final_kwargs)` :1175
    async def _get_user_session(self, data: dict) -> tuple[...]   # :1261 (override precedent)
    async def _lease_scoped_agent(self, agent, *, user_id, user_session, is_user_bot)  # :2456
    async def _post_with_agent(self, agent, *, data, ...)         # :2475; session call :2682;
        # generic `except Exception` re-raises when _public_error_response is None (:2888-:2892)
# packages/ai-parrot-server/src/parrot/handlers/chat.py (3a6110b9f8)
class ChatHandler:
    def _check_methods(self, bot, method_name)   # :192; set :194-:198 (last line `'_define_prompt', ..., 'default_tools'` :198)
    async def post(self, *args, **kwargs)        # :217; `method_name = self.request.match_info.get('method_name', None)` :387;
        # outer `session()` :463; dispatch `if method := self._check_methods(bot, method_name):` :469;
        # attachments into method_params :489-:495; `method_params = {**method_params, **data}` :505; call :506
# packages/ai-parrot/src/parrot/bots/abstract.py — AbstractBot.session(..., authorized_identity=None, **ctx_kwargs) (TASK-6125)
```

### Does NOT Exist
- ~~An AgentTalk method whose return value reaches `agent.session(...)`~~ — the call at 2682 takes named arguments only.
- ~~`_session_identity` / `authorized_identity` in `handlers/`~~ — 0 hits (3a6110b9f8).
- ~~`"session"` in either forbidden set~~ — not there today (the gap this task closes).
- ~~A body-only strip being sufficient~~ — attachments re-introduce the key (Y15c/Y15d); strip the final kwargs.
- ~~`data.get("authorized_identity")` as the hook value~~ — forbidden (Y9).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/chat.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py", "action": "CREATE"},
    {"path": "wiki/security/pbac-guardrails.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._build_eval_context",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._check_methods",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._execute_agent_method",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent",
    "sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler._check_methods",
    "sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.post"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The outer `session()` of each handler still runs first with named arguments; AC22 promises no
  **dynamic** call to `session` with client kwargs, not a specific status (the PDP may answer 401 first).
- Strip on **key presence** and on the final kwargs (`final_kwargs` / merged `method_params`), never
  only on `data` before the parameter loop.
- Join test (`test_agenttalk_identity_reaches_real_pdp`): real `AbstractBot.session` bound to the
  fake bot (`bot.session = AbstractBot.session.__get__(bot, type(bot))`, with `name`, `logger`,
  `_semaphore` set), real `setup_pbac` app, `make_mocked_request(..., app=pdp_app)` with
  `request[SESSION_OBJECT]` — no Mock request (ARCHITECTURE Rule 6).
- Run `parrot sdd techwiki check` last: both wiki pages (TASK-6124's and this one) are present by then.

---

## Implementation Blueprint

### Steps (in order)
1. `agent.py` `_session_identity` + `TYPE_CHECKING` import + the session call keyword — *why*: G9, AC20.
2. `agent.py` and `chat.py` forbidden sets + strips — *why*: G8, AC22.
3. Tests, then mutations Y8, Y9, Y14a/b, Y15a–d, Y1[hook] — *why*: AC13.
4. Wiki section, then `parrot sdd techwiki check` — *why*: spec §10, AC13.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# TYPE_CHECKING block (:88-:90) — add:
    from parrot.auth.permission import PermissionContext

# occurrences: 1 (verified: grep -cF '    async def _build_eval_context(self) -> Any:' agent.py → 690)
# BEFORE it:
    async def _session_identity(self) -> Optional["PermissionContext"]:
        """Identity ``agent.session()`` evaluates instead of the HTTP session (FEAT-975).

        Default ``None`` (the HTTP session decides, as before). A host subclass that has already
        authorized the caller (e.g. ReportBuilder's DesignTalk) overrides it. Never derive it from
        the request body, query string or headers.
        """
        return None

# occurrences: 1 (verified: grep -cF '            "default_tools",' agent.py → 1077)
# AFTER it:
            "session",

# occurrences: 1 (verified: grep -cF '        final_kwargs = method_params | remaining_kwargs' agent.py → 1168)
# AFTER it:
        if "authorized_identity" in final_kwargs:
            final_kwargs.pop("authorized_identity")
            self.logger.warning("Ignoring client-supplied 'authorized_identity' for method %s (FEAT-975)", method_name)

# occurrences: 1 (verified: grep -cF '            async with agent.session(request=self.request, app=app, user_id=user_id, session_id=user_session) as bot:' → 2682)
# REPLACE with:
            async with agent.session(
                request=self.request, app=app, user_id=user_id, session_id=user_session,
                authorized_identity=await self._session_identity(),
            ) as bot:
```

### `packages/ai-parrot-server/src/parrot/handlers/chat.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF "            '_define_prompt', 'configure_llm', 'configure_store', 'default_tools'" chat.py → 198)
# REPLACE with:
            '_define_prompt', 'configure_llm', 'configure_store', 'default_tools', 'session'

# occurrences: 1 (verified: grep -cF '                        method_params = {**method_params, **data}' chat.py → 505)
# AFTER it (before `response = await method(`):
                        if 'authorized_identity' in method_params:
                            method_params.pop('authorized_identity')
                            self.logger.warning(
                                "Ignoring client-supplied 'authorized_identity' for method %s (FEAT-975)", method_name
                            )
```
**Why**: spec M6/M8 skeletons verbatim; `method_name` is in scope in both dispatchers.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py` (CREATE)
```python
"""FEAT-975 M6/M8 — AgentTalk identity seam and dispatcher guard."""
from __future__ import annotations
# imports: the Verified Imports "tests" block above (+ pytest, contextlib.asynccontextmanager).

# Harness: _post_handler (real post/request/stream chain) with bot.session replaced by a recording
#          asynccontextmanager storing its kwargs (spec §4 Part B server table preamble).
# Tests (names verbatim, parametrised as listed):
# test_default_hook_passes_none[sync/stream]                    M6 (AC20)
# test_subclass_hook_identity_reaches_session[sync/stream]      M6 (recorded kwarg `is pc`)
# test_body_identity_ignored[sync/stream]                       M6 (body key → recorded None)
# test_agenttalk_identity_reaches_real_pdp[hook/no-hook]        M5+M6 join (real PDP; no-hook → HTTPUnauthorized, bot never asked)
# test_dispatch_refuses_session[agenttalk/chat]                 M8 (direct _execute_agent_method → 400, session never called;
#                                                               via body/query method_name and ChatHandler: exactly one outer call, named kwargs only;
#                                                               both _check_methods(bot, "session") raise AttributeError)
# test_dispatch_strips_authorized_identity[agenttalk/chat]      M8 (body {"x": 1, "authorized_identity": {...}}; also null)
# test_dispatch_strips_authorized_identity_attachment[agenttalk/chat]  M8 (attachments={"authorized_identity": [<part>]};
#                                                               method declares a defaulted authorized_identity + **kwargs → sees its default)
# FILL IN: bodies — each bounded by its §4 row and AC20–AC22.
```

### `wiki/security/pbac-guardrails.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -cF '## Sample policies' pbac-guardrails.md → 103) -->
<!-- BEFORE it: -->
## Agent-session check and host-authorized identity (FEAT-975)

<!-- FILL IN: spec §10 second bullet in full — default identity, authorized_identity semantics
     (userinfo shape, username == user_id, tenant pair passed to check_access, invalidate_cache),
     known limitations (no MFA/assurance on either branch; default-branch roles cache and tenant),
     dispatcher guard, UserSession refuses str roles, 0 is a valid tenant, fail-modes table,
     _session_identity() with a DesignTalk-style override example, "never from body/query/headers",
     view-level filters still use _build_eval_context. -->
```

### FILL IN checklist
- [ ] Recording `session` context manager + every test body — bounded by spec §4 rows and AC20–AC22.
- [ ] Wiki section — bounded by spec §10 second bullet.
- [ ] Mutation proof Y8, Y9, Y14a, Y14b, Y15a–d, Y1 (`[hook]` join row).

---

## Acceptance Criteria

- [ ] AC20 — `_session_identity()` exists (default `None`); its value is the `authorized_identity` of the request-scoped `agent.session(...)` on sync and stream; an override reaches the real PDP.
- [ ] AC21 — the only request-scoped call takes named arguments; a body `authorized_identity` never reaches `session()`.
- [ ] AC22 — no dynamic call to `session` with client kwargs (body or query `method_name`, ChatHandler route); both dispatchers drop `authorized_identity` from the final kwargs (body or attachment) and warn.
- [ ] AC13 (this task's rows) — each listed mutation RED alone; `ruff check` clean; `parrot sdd techwiki check` passes.
- [ ] AC11 — the pre-existing server suites below pass unchanged.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_request_tenant_binding.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py -q`

Also run (acceptance, not a registered test runner):
`parrot sdd techwiki check --spec sdd/specs/agent-persist-turn-flag.spec.md --root .`

---

## Test Specification

See the blueprint block for `test_agenttalk_session_identity.py`, spec §4 "Part B" server table and
the Mutation table rows Y1, Y8, Y9, Y14a–Y15d.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug agent-persist-turn-flag --feature-id FEAT-975`).
2. Read the spec (§2 AgentTalk seam + security evidence, M6, M8, §10). 3. TASK-6124 and TASK-6125 must be `done`.
4. Re-run the `grep -cF` anchors (TASK-6124 inserted 3 lines after `agent.py:2494` and 5 after `chat.py:459` — the 2682 / 505 anchors move; edit by anchor).
5. Mark `"in-progress"`. 6. Implement from the blueprint. 7. Run the Validation Commands, the mutation proof and the techwiki check.
8. Commit only the listed files. 9. `parrot sdd task close TASK-6126 agent-persist-turn-flag verified`. 10. Fill the Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-05
**Notes**: AgentTalk._session_identity() (default None) feeds authorized_identity= at the single request-scoped session() call; 'session' added to both _check_methods forbidden sets; authorized_identity stripped (key presence, warning) from AgentTalk final_kwargs and ChatHandler merged method_params, covering body and attachments. 16 tests incl. the real-PDP join. Mutations Y8, Y9, Y14a/b, Y15a-d and Y1[hook] RED on every Required test (Y14a/Y14b share one test body that checks both _check_methods, so each mutation trips both parametrisations; Y15c/Y15d were also red on the body rows because the warning disappeared with the mutation). PBAC wiki section added; parrot sdd techwiki check: Docs required — ok. Existing server suites green.

**Deviations from spec**: none
