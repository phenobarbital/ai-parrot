---
type: feature
base_branch: dev
status: approved
projects: [server]
tags: [security, agent-talk, llm]
e2e:
  policy: none
docs:
  policy: none
---

# Feature Specification: LLM override policy for AgentTalk and ChatHandler

**Feature ID**: FEAT-956
**Date**: 2026-12-04
**Author**: Claude (sdd-fix)
**Status**: approved

## 1. Motivation & Business Requirements

### Problem Statement

Fix the one claimed issue of FixPlan group `fixgroup:56b6fd3d0158`:
`issue:68537446bd52` — `AgentTalk` and `ChatHandler` let any authenticated client pass `llm` / `model`
(and, through `**data`, `llm_config`) and so switch the provider, model and client configuration a bot
answers with. The `stream-routes-identity` brief already restricts this on `/bots/{bot_id}/stream/*`.
The same issue reports that no test exercises `sanitize_search_params` through `AgentTalk.post` or
`ChatHandler.post`. Authorization is the explicit `/sdd-fix` invocation.

Product decision (user, 2026-12-04): **per-agent opt-in plus superuser**. The admin UI uses the
override ("retry with another model" in `AgentChat.svelte`), so a blanket superuser-only rule was
rejected.

### Goals

- G1. A client-supplied `llm`, `model` or `llm_config` reaches a bot through `AgentTalk` or
  `ChatHandler` only when the bot opts in (`allow_custom_llm is True`) or the caller is a superuser.
- G2. Otherwise the three arguments are dropped, one warning is logged (keys and bot name, never the
  values) and the bot's configured model answers. The request still succeeds.
- G3. `AbstractBot` exposes the opt-in as `allow_custom_llm`, default `False`.
- G4. Tests cover the policy, both handlers' wiring, and the `sanitize_search_params` wiring of
  `AgentTalk.post` and `ChatHandler.post`.

### Non-Goals (explicitly out of scope)

- No change to `StreamHandler`: it stays superuser-only (owned by the `stream-routes-identity` brief).
- No `BotModel` column, DB migration, Agent Studio field or UI wiring for `allow_custom_llm`; DB-defined
  bots therefore stay superuser-only until that follow-up lands.
- No change to `temperature` / `max_tokens` or to `handlers/thales.py`.
- The ABAC question in the issue ("subprotocol-only WS stream request when a PDP is installed") is not
  investigated here.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:52a36eb2b2a26671eb02a9930849516936fe83423e510c5a88e5fc240151f746 evaluation_digest=sha256:4d0b01f34a73cc8caa11d104f6d9067f7093559df2372b020eca4fcee3cce2c8 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Base: this feature is **stacked on the unmerged `stream-routes-identity` brief branch**
(`fix-stream-routes-identity-stream-routes-identity`, tip `ebf7c9d69e`), because
`handlers/client_input.py` and the sanitizer wiring exist only there. The PR targets that branch.

`handlers/client_input.py` gains:

- `LLM_OVERRIDE_KEYS = ("llm", "model", "llm_config")`.
- `has_llm_override(data) -> bool` — any of the keys is present with a non-`None` value.
- `async llm_override_allowed(request, bot) -> bool` — `True` when `getattr(bot, "allow_custom_llm",
  False) is True`; otherwise `(await get_scope_resolver(request.app).resolve(request)).is_superuser is
  True`. Re-raises `web.HTTPException`; any other resolver exception returns `False` (fail closed).
- `drop_llm_override(data, bot_name) -> None` — pops the three keys; one warning when any was set.
- `async restrict_llm_override(request, bot, data) -> None` — no-op without an override (no scope
  lookup); otherwise drops unless allowed.

`AgentTalk._post_with_agent` calls `await restrict_llm_override(self.request, agent, data)` right
before `llm = data.pop("llm", None)`; `model` / `llm_config` no longer reach `ask()` through `**data`.

`ChatHandler.post` resolves the bot, then calls `await restrict_llm_override(self.request, chatbot,
data)` and only afterwards pops `llm` / `model` (now with a `None` default). Both handlers restrict
**before** their method-invocation branch, because `ask` itself is callable through `method_name`.

`AbstractBot.__init__` sets `self.allow_custom_llm` from the `allow_custom_llm` kwarg, falling back to
a class attribute of the subclass; only the exact value `True` opts in.

### Integration Points

- `parrot.handlers.scope.get_scope_resolver` — reused unchanged; honours a host-installed resolver.
- `parrot.handlers.client_input.sanitize_search_params` — reused unchanged (tests only).

## 3. Module Breakdown

### Module 1 — LLM override policy

- Modify `packages/ai-parrot-server/src/parrot/handlers/client_input.py` (helpers).
- Modify `packages/ai-parrot-server/src/parrot/handlers/agent.py` (import + call site).
- Modify `packages/ai-parrot-server/src/parrot/handlers/chat.py` (import + two call sites).
- Modify `packages/ai-parrot/src/parrot/bots/abstract.py` (`allow_custom_llm`).
- Create `packages/ai-parrot-server/tests/handlers/test_llm_override_policy.py`.

## 4. Test Specification

### Unit Tests

- helpers: key tuple; `has_llm_override`; opt-in bot allowed with no scope lookup; superuser flag and
  opt-in flag must be exactly `True` (strings, ints, `MagicMock` rejected); failing resolver → `False`;
  `web.HTTPForbidden` propagates; the real default `SessionScopeResolver` decides when no resolver is
  installed; the warning never contains values; no override → no scope lookup.
- `AbstractBot.allow_custom_llm`: default `False`, kwarg `True`, kwarg `"true"` rejected, subclass class
  attribute, kwarg overrides the class attribute.
- `AgentTalk`: the restriction precedes the only `data.pop("llm"` in the source; `AgentTalk.post`
  (auth decorator unwrapped) rejects unsafe search arguments with HTTP 400 before identity resolution
  and normalizes valid ones in place.
- `ChatHandler.post` (auth decorator unwrapped, stub bot manager): a plain user gets `llm=None`,
  `model=None` and no `llm_config` at `session()` and `ask()`, with and without `llm` in the query
  string; a superuser or an opted-in bot keeps all three; no override → no scope lookup; unsafe search
  arguments → HTTP 400; valid ones forwarded sanitized.

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_llm_override_policy.py
- packages/ai-parrot-server/tests/handlers/test_client_input.py
- packages/ai-parrot-server/tests/handlers/test_stream_identity.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_tenant_metadata.py
- packages/ai-parrot-server/tests/handlers/test_agent_handler_llm_defaults.py
markers: none

### Test Data / Fixtures

No shared fixtures; each test builds its own request and bot doubles.

## 5. Acceptance Criteria

- A non-superuser cannot change provider, model or client configuration of a bot that did not opt in,
  through `AgentTalk` or `ChatHandler`.
- A superuser, and any caller of a bot with `allow_custom_llm = True`, still can.
- A failing scope resolver never grants the override.
- Requests without an override pay no scope resolution.
- The listed tests pass; `ruff check` reports nothing new on the touched files.

## 6. Codebase Contract

Verified at `ebf7c9d69e1ca13897d392be7aa262f163cf4972` (tip of `fix-stream-routes-identity-stream-routes-identity`).

### Verified Imports

- `from .client_input import sanitize_search_params` — `handlers/agent.py:45`, `handlers/chat.py:33`
- `get_scope_resolver(app: Any) -> ScopeResolver` — `packages/ai-parrot-server/src/parrot/handlers/scope.py`
- `from aiohttp import web`, `logger = logging.getLogger(__name__)` — `handlers/client_input.py`

### Existing Class Signatures

- `AgentTalk._post_with_agent(self, agent: AbstractBot, *, data, attachments, ...)` — `agent.py:1755`;
  the override site is `if llm := data.pop("llm", None):` at `agent.py:1881`; `llm=llm` and `**data`
  are forwarded to `ask()` / `ask_stream()`.
- `ChatHandler.post` — `chat.py:217`; pops `llm` / `model` at `chat.py:402-408` only when `llm` is in
  the query string; `chatbot.session(..., llm=llm, ...)` at `chat.py:460`; `ask` / `ask_stream` receive
  `llm=llm, model=model, **data`.
- `AbstractBot.__init__(self, name=..., **kwargs)` — `packages/ai-parrot/src/parrot/bots/abstract.py:357`.
- `BaseBot.ask` consumes `kwargs.pop("llm")`, `kwargs.get("model")`, `kwargs.pop("llm_config", {})` —
  `packages/ai-parrot/src/parrot/bots/base.py:678-679`.
- `RequestScope.is_superuser: bool = False`; `ScopeResolver.resolve(request)` is async.

### Does NOT Exist

- No `allow_custom_llm` anywhere in `packages/*/src` (only a UI-only prop in `AgentChat.svelte` /
  `ChatInput.svelte`).
- No `AgentTalk._caller_is_superuser` on this base (it is in the unmerged PR #2248): do not use it.
- `handlers/client_input.py` is not on `dev`.

### Edit Sites

| File | Action | Anchor | Occurrences |
|---|---|---|---|
| packages/ai-parrot-server/src/parrot/handlers/client_input.py | MODIFY | `from typing import Any, Dict, MutableMapping, Optional` | 1 |
| packages/ai-parrot-server/src/parrot/handlers/agent.py | MODIFY | `if llm := data.pop("llm", None):` | 1 |
| packages/ai-parrot-server/src/parrot/handlers/chat.py | MODIFY | `# getting the question:` | 1 |
| packages/ai-parrot/src/parrot/bots/abstract.py | MODIFY | `# FEAT-181: Provider-Agnostic Prompt Caching` | 1 |
| packages/ai-parrot-server/tests/handlers/test_llm_override_policy.py | CREATE | — | — |

## 7. Implementation Notes & Constraints

Bot methods invoked through `method_name` no longer receive `llm` / `model` / `llm_config` from a
non-superuser on a bot that did not opt in (review finding: `ask` is callable that way).
No new dependency. Behaviour change for integrators: a non-superuser client that sends `llm` / `model`
to a bot that did not opt in now gets the bot's configured model, silently for the client (HTTP 200,
one server warning). The admin UI's "retry with another model" therefore has no effect for
non-superusers until the agent sets `allow_custom_llm = True`.

## Consequences

<!-- decision-audit: input_digest=sha256:52a36eb2b2a26671eb02a9930849516936fe83423e510c5a88e5fc240151f746 evaluation_digest=sha256:4d0b01f34a73cc8caa11d104f6d9067f7093559df2372b020eca4fcee3cce2c8 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: sdd/specs/handlers-agent-fixes-3.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: not recorded
- Unmapped tags: agent-talk, llm, security
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "agent-talk",
      "llm",
      "security"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "sdd/specs/handlers-agent-fixes-3.spec.md"
    }
  ],
  "evaluation_digest": "sha256:4d0b01f34a73cc8caa11d104f6d9067f7093559df2372b020eca4fcee3cce2c8",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:52a36eb2b2a26671eb02a9930849516936fe83423e510c5a88e5fc240151f746",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

None.

## 10. Documentation

Policy: none. Internal security correction; request and response shapes are unchanged.

## Worktree Strategy

Use `.parrot/worktrees/feat-FEAT-956-handlers-agent-fixes-3`, re-pointed at the brief tip
`ebf7c9d69e`. One task. The PR targets `fix-stream-routes-identity-stream-routes-identity`.
