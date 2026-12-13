---
type: feature
base_branch: dev
status: approved
projects: [server]
tags: [security, identity, agent-talk]
e2e:
  policy: none
docs:
  policy: none
---

# Feature Specification: AgentTalk authenticated user identity

**Feature ID**: FEAT-954
**Date**: 2026-12-04
**Author**: Claude (sdd-fix)
**Status**: approved

## 1. Motivation & Business Requirements

### Problem Statement

Fix the one claimed issue of FixPlan group `fixgroup:cf31779f6f70`:
`issue:5b26b5daa92f` — `AgentTalk._get_user_session` takes `user_id` from the request body or query
string before it resolves the authenticated identity, with no superuser or ownership check. Any
authenticated caller can therefore run a turn as another `user_id`: conversation history, memory and
per-user tooling are all keyed by that value. Authorization is the explicit `/sdd-fix` invocation.

### Goals

- G1. The `user_id` AgentTalk uses is the authenticated identity of the caller.
- G2. A different client-supplied `user_id` is honoured only for a superuser; otherwise it is ignored
  and logged. This is the same rule the `stream-routes-identity` brief applies to
  `/bots/{bot_id}/stream/*`.

### Non-Goals (explicitly out of scope)

- No change to `session_id` handling, to the PBAC `agent:chat` check, or to tenant resolution.
- No body allowlist for AgentTalk and no change to the other client-controlled `ask()` arguments.
- No change to `StreamHandler` (owned by the `stream-routes-identity` brief).
- No HTTP 401 when no identity resolves: the method keeps returning `None`, as it does today.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:593848e5db3bac8c6a9974958c7dde1248789d1587a51d9e505a5f7d9ad50f00 evaluation_digest=sha256:e821c31768caed507e71d3a8f50000c9075ec1268825b4666256775562f88b86 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`AgentTalk._get_user_session(data)` keeps its signature and return type. Its `user_id` resolution
changes from "client value first" to:

1. `trusted` = `self.request.get("user_id")` (the host-middleware hook, set server-side, kept as is)
   or else `resolve_user_id(self.request, request_session)`.
2. `requested` = `data.pop("user_id", None)` (always removed from `data`, as today).
3. If `requested` is `None` or `""`, or `str(requested) == str(trusted)`: use `trusted`.
4. Otherwise ask the new private coroutine `AgentTalk._caller_is_superuser()`. When it returns
   `True`, use `requested`. When it returns `False`, use `trusted` and log one warning
   (`Ignoring client-supplied user_id for agent request`); the warning never contains the
   requested value.

`_caller_is_superuser()` returns
`(await get_scope_resolver(self.request.app).resolve(self.request)).is_superuser is True`.
It re-raises `web.HTTPException` and returns `False` on any other exception (fail closed, debug
log). It is called only in step 4, so requests without a foreign `user_id` pay nothing.

`A2UIHandler` and `InfographicTalk` inherit the method and get the same rule with no edit.

### Integration Points

- `parrot.handlers.scope.get_scope_resolver` — reused unchanged; honours a host-installed resolver.
- `parrot.auth.session_identity.resolve_user_id` — reused unchanged.

## 3. Module Breakdown

### Module 1 — Identity rule in AgentTalk

- Modify `packages/ai-parrot-server/src/parrot/handlers/agent.py`: extend the existing
  `from .scope import resolve_request_tenant` import with `get_scope_resolver`; add
  `_caller_is_superuser`; rewrite the `user_id` part of `_get_user_session` and its docstring.
- Create `packages/ai-parrot-server/tests/handlers/test_agenttalk_user_identity.py`.

## 4. Test Specification

### Unit Tests

Build the handler with `object.__new__(AgentTalk)`, a fake request (a `dict` subclass with
`session`, `app` and `user` attributes) and a stub resolver installed at `app["scope_resolver"]`.

- no client `user_id` → authenticated id, returned as `str`.
- client `user_id` equal to the authenticated id (also `int` vs `str`) → accepted, no warning,
  resolver not called.
- different client `user_id`, non-superuser → authenticated id, one warning, `user_id` removed
  from `data`.
- different client `user_id`, superuser → client value as `str`.
- resolver raises `RuntimeError` → authenticated id (fail closed); raises `web.HTTPForbidden` →
  propagates.
- no authenticated identity and non-superuser → `None`, client value not used.
- `request["user_id"]` set by host middleware → wins over `resolve_user_id`.
- `session_id`: client value kept; a fresh hex id is generated when absent.

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_agenttalk_user_identity.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_tenant_metadata.py
- packages/ai-parrot-server/tests/handlers/test_agent_uploads.py
markers: none

### Test Data / Fixtures

No shared fixtures; each test builds its own fake request.

## 5. Acceptance Criteria

- A non-superuser cannot make AgentTalk run with a `user_id` other than their own.
- A superuser can still pass another `user_id`.
- A client that sends its own `user_id` keeps working with no warning.
- A failing scope resolver never grants the override.
- `user_id` is removed from `data` in every branch and the returned value is `str` or `None`.
- The listed tests pass; `ruff check` reports nothing on the two files.

## 6. Codebase Contract

Verified at `b916606e102e28581c1884ad45f8ec3cc412a983` (origin/dev).

### Verified Imports

- `from .scope import resolve_request_tenant` — `packages/ai-parrot-server/src/parrot/handlers/agent.py:47`
- `from parrot.auth.session_identity import resolve_user_id` — `agent.py:63`
- `from navigator_session import get_session` — `agent.py:24`; `import contextlib` — `agent.py:9`
- `get_scope_resolver(app: Any) -> ScopeResolver` — `packages/ai-parrot-server/src/parrot/handlers/scope.py:145`

### Existing Class Signatures

- `class AgentTalk(SafeUploadMixin, BaseView)` — `agent.py:139`
- `async def _get_user_session(self, data: dict) -> tuple[Union[str, None], Union[str, None]]` — `agent.py:979`;
  the vulnerable line is `agent.py:1011`. Callers: `agent.py:1094`, `agent.py:1649`,
  `handlers/a2ui.py:136`, `handlers/infographic.py:200`.
- `RequestScope.is_superuser: bool = False` — `scope.py:40`; `ScopeResolver.resolve(request)` is async.
- `SessionScopeResolver` reads `session[AUTH_SESSION_OBJECT]["superuser"]` and accepts only a `bool`.

### Does NOT Exist

- No `AgentTalk._caller_is_superuser` and no `is_superuser` helper in `agent.py`.
- `StreamHandler._resolve_connection` / `_StreamConnection` are not on `dev` (unmerged brief branch):
  do not import them.
- No existing test calls `AgentTalk._get_user_session` directly.

### Edit Sites

| File | Action | Anchor | Occurrences |
|---|---|---|---|
| packages/ai-parrot-server/src/parrot/handlers/agent.py | MODIFY | `from .scope import resolve_request_tenant` | 1 |
| packages/ai-parrot-server/src/parrot/handlers/agent.py | MODIFY | `async def _get_user_session(self, data: dict)` | 1 |
| packages/ai-parrot-server/tests/handlers/test_agenttalk_user_identity.py | CREATE | — | — |

## 7. Implementation Notes & Constraints

No new dependency. Keep the diff inside the two listed files. `test_agenttalk_tenant_metadata.py`
asserts the literal `from .scope import resolve_request_tenant` in the source: keep that exact
substring (write the import as `from .scope import resolve_request_tenant, get_scope_resolver`).
Behaviour change for integrators: a non-superuser service account that sent another user's
`user_id` now runs as itself; it needs the superuser flag or a host `ScopeResolver` that grants it.

## Consequences

<!-- decision-audit: input_digest=sha256:593848e5db3bac8c6a9974958c7dde1248789d1587a51d9e505a5f7d9ad50f00 evaluation_digest=sha256:e821c31768caed507e71d3a8f50000c9075ec1268825b4666256775562f88b86 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/532298106388/scratchpad/dev-clone/sdd/specs/handlers-agent-fixes-2.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: not recorded
- Unmapped tags: agent-talk, identity, security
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
      "identity",
      "security"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/532298106388/scratchpad/dev-clone/sdd/specs/handlers-agent-fixes-2.spec.md"
    }
  ],
  "evaluation_digest": "sha256:e821c31768caed507e71d3a8f50000c9075ec1268825b4666256775562f88b86",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:593848e5db3bac8c6a9974958c7dde1248789d1587a51d9e505a5f7d9ad50f00",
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

Use `.parrot/worktrees/feat-FEAT-954-handlers-agent-fixes-2`, base `origin/dev`. One task.
