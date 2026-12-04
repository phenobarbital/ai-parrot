# TASK-6008: LLM override policy for AgentTalk and ChatHandler

**Feature**: FEAT-956 — LLM override policy for AgentTalk and ChatHandler
**Spec**: `sdd/specs/handlers-agent-fixes-3.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:68537446bd52`

---

## Context

Ledger `issue:68537446bd52` (vulnerability, major): `AgentTalk` and `ChatHandler` let any authenticated
client pass `llm` / `model` / `llm_config` and switch the provider, model and client configuration a bot
answers with; the `sanitize_search_params` wiring of both handlers is untested. Product decision
(2026-12-04): per-agent opt-in plus superuser. Implements spec §2 and §3 Module 1. Stacked on the
unmerged `stream-routes-identity` brief branch.

---

## Scope

- Add the policy helpers to `handlers/client_input.py`.
- Wire them into `AgentTalk._post_with_agent` and `ChatHandler.post`.
- Add `AbstractBot.allow_custom_llm` (default `False`).
- Write tests for the policy, both wirings and the sanitizer wiring of both `post` methods.

**NOT in scope**: `StreamHandler`, `BotModel` / DB migration / Agent Studio / UI wiring of the flag,
`temperature` / `max_tokens`, `handlers/thales.py`, the ABAC question.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/client_input.py` | MODIFY | Policy helpers |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Import + call site |
| `packages/ai-parrot-server/src/parrot/handlers/chat.py` | MODIFY | Import + two call sites |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `allow_custom_llm` opt-in |
| `packages/ai-parrot-server/tests/handlers/test_llm_override_policy.py` | CREATE | Tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `ebf7c9d69e1ca13897d392be7aa262f163cf4972` (tip of `fix-stream-routes-identity-stream-routes-identity`).

### Verified Imports
```python
from .client_input import sanitize_search_params  # verified: handlers/agent.py:45, handlers/chat.py:33
from .scope import get_scope_resolver  # verified: handlers/scope.py (def get_scope_resolver)
from aiohttp import web  # verified: handlers/client_input.py:8
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
async def _post_with_agent(self, agent: AbstractBot, *, data: Dict[str, Any], ...)  # line 1755
#   line 1881: if llm := data.pop("llm", None):

# packages/ai-parrot-server/src/parrot/handlers/chat.py
async def post(self, *args, **kwargs)  # line 217; pops llm/model at 402-408, session(llm=llm) at 460

# packages/ai-parrot-server/src/parrot/handlers/scope.py
def get_scope_resolver(app: Any) -> ScopeResolver  # resolver.resolve(request) is async
class RequestScope:  # frozen dataclass; is_superuser: bool = False
```

### Does NOT Exist
- ~~`allow_custom_llm` in `packages/*/src`~~ — created by this task
- ~~`AgentTalk._caller_is_superuser`~~ — only in the unmerged PR #2248
- ~~`handlers/client_input.py` on `dev`~~ — exists only on the brief branch

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/client_input.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/chat.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/abstract.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_llm_override_policy.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent",
    "sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#get_scope_resolver"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Only the exact value `True` opts a bot in or marks a superuser.
- The warning names keys and bot, never the client-supplied values.
- A request without an override must not resolve the scope.
- Both handlers restrict before their method-invocation branch (`ask` is callable through it).

---

## Implementation Blueprint

### Steps (in order)
1. Add `LLM_OVERRIDE_KEYS`, `has_llm_override`, `llm_override_allowed`, `drop_llm_override`,
   `restrict_llm_override` to `client_input.py` — *why*: one fail-closed place decides the override.
2. Call `restrict_llm_override` before the `llm` pop in `AgentTalk._post_with_agent`.
3. Gate `llm` / `model` and `data` in `ChatHandler.post`.
4. Add `self.allow_custom_llm` in `AbstractBot.__init__`.
5. Create the test file (spec §4).

---

## Acceptance Criteria

- [ ] A plain user cannot change provider / model / client configuration of a bot that did not opt in
- [ ] A superuser and an opted-in bot keep the override
- [ ] A failing scope resolver never grants it; `web.HTTPException` propagates
- [ ] No override → no scope lookup
- [ ] Sanitizer wiring of `AgentTalk.post` and `ChatHandler.post` is exercised
- [ ] `ruff check` reports nothing new on the touched files

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_llm_override_policy.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_client_input.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_stream_identity.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_tenant_metadata.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_handler_llm_defaults.py -q`

---

## Test Specification

See spec §4 Unit Tests.

---

## Completion Note

**Completed by**: Claude Code /sdd-fix session (ledger actor agent:sdd-fix:16468d7a)
**Date**: 2026-12-04
**Notes**: Implementation commits `2a3c7c76c5` and `a16dbf8249`. `client_input.py` gained
`LLM_OVERRIDE_KEYS`, `has_llm_override`, `llm_override_allowed`, `drop_llm_override` and
`restrict_llm_override`; `AgentTalk._post_with_agent` and `ChatHandler.post` call the restriction before
their method-invocation branch; `AbstractBot.allow_custom_llm` defaults to `False`. 50 tests in the new
file; the five Validation Contract files pass (116 tests). `ruff check` clean on the touched files.
Independent Claude review (no codex): CONFIRM — `ask` is callable through ChatHandler's `method_name`
branch, so the restriction moved ahead of it (one warning, no `KeyError` on `?llm` without a body `llm`);
REJECT — "AgentTalk should leave method payloads unchanged": the same reasoning requires the restriction
there. AgentTalk's call site is covered by source-order assertions only (`_post_with_agent` is too large
to drive with doubles); its sanitizer wiring is covered behaviourally through `AgentTalk.post`.

**Deviations from spec**: the first draft kept method-invocation payloads unchanged; the spec was
corrected after the review. Stacked on the unmerged `stream-routes-identity` brief branch; the PR
targets that branch, not `dev`.
