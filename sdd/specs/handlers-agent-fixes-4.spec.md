---
type: feature
base_branch: dev
status: approved
feature_id: FEAT-960
projects: [ai-parrot-server]
tags: [agenttalk, websocket, sse, rate-limiting, ledger-fix]
e2e:
  policy: none
  reason: Request-state and header-parsing fixes inside two handler modules; covered by deterministic unit tests that drive the real handler methods with request doubles. No deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/server/agenttalk-streaming.md]
  api_modules: []
---

# Feature Specification: AgentTalk WebSocket reauth and streaming review leftovers

**Feature ID**: FEAT-960
**Date**: 2026-12-04
**Author**: Claude (sdd-fix)
**Status**: approved

## 1. Motivation & Business Requirements

### Problem Statement

This spec fixes the four issues that `/sdd-fix fixgroup:be2ccf6075d2` kept after it released the group's eight FEAT-949
issues. The live FEAT-949 sdd-worker owns those eight: the user told it to "fix all issues first" at 2026-12-04T02:20Z,
and it is fixing them in its own worktree. FEAT-949 is the group's only open parent, but it owns none of the code below,
so this spec is new rather than an extension of FEAT-949. FEAT-952 and FEAT-953 are merged and closed
(PR #2258, PR #2262). Authorization: the explicit `/sdd-fix` invocation.

Verified against `origin/dev` `c3ae143df9`:

- `issue:895772a07d6a` (major): the FEAT-953 branch conflicted with `dev` in `agent.py` and `stream.py`. The merge
  `ba2e2523a0` kept the WebSocket guard: `_admit_stream_request` handles its own 429/503/401/403, so a 429 never
  becomes "Internal streaming error". It also kept `install_agent_talk_rate_limit` and `request.pop(SESSION_OBJECT)`.
  It did not re-check the feature tests. `test_stream_rate_limit.py::test_ws_preauth_does_not_need_session_storage`
  fails on `dev` with `KeyError: 'authenticated'`. dev's TASK-6014 preauth (`stream.py:841`) never marks the request
  authenticated: it forwards the subprotocol token as a bearer header on a request clone. The test still asserts the
  pre-merge FEAT-953 behaviour (`request["authenticated"] is True`, `test_stream_rate_limit.py:385`).
- `issue:6c5f199ad5c0` (minor): `_retain_rate_limit_token` (`stream.py:727`) resolves the candidate principal on
  the live request (`stream.py:756`). On the default path, `resolve_agent_talk_principal` calls
  `get_session(request, payload, new=False)`. When no session is cached yet, navigator-session loads the token's
  session and writes it to `request[SESSION_OBJECT]`, `request[SESSION_REQUEST_KEY]`, `request[SESSION_KEY]` and
  `request[SESSION_ID]` (`navigator_session/__init__.py:106-107`, `storages/redis.py:231-234`, `:366-369`).
  `_restore_rate_limit_identity` (`stream.py:766`) restores only the token context and the pinned principal. A
  rejected switch to user B therefore leaves B's session cached, and the next same-principal renewal for A then
  loads B's session and is rejected as a conflict. AC8 of FEAT-953 says a rejection must not corrupt the current
  principal.
- `issue:62a7d6a42df3` (minor): (1) the `_ws_subprotocol_preauth_middleware` docstring says a WS request "without a
  valid subprotocol token, is untouched" (`stream.py:867-868`), but the code raises `HTTPUnauthorized` when `jwt`
  is offered with a missing or invalid token. (2) `_sse_tool_events` (`agent.py:152`) repeats
  `abort(); await asyncio.gather(pump, return_exceptions=True)` four times (`agent.py:256-257`, `:260-261`,
  `:279-280`, `:290-291`).
- `issue:8b93c523449d` (low): (1) the wiki Order rule is already fixed on `dev` (`486b5bcbd7`, wiki line 149).
  (2) `_resolve_stream_format` (`agent.py:727`) selects SSE by substring (`agent.py:741`), so
  `Accept: text/event-stream;q=0` selects SSE. Its `ValueError` echoes the unbounded client value with `!r`
  (`agent.py:748`), and `AgentTalk.post` returns that text in the 400 body (`agent.py:2056`). (3) `stream.py:84`
  `_SUPERUSER_ASK_KEYS` is a stale name: a bot with `allow_custom_llm is True` also admits those keys
  (`stream.py:277`).

### Goals

- A rejected WebSocket reauthentication leaves the request's navigator-session keys exactly as they were, so a later
  same-principal renewal still succeeds.
- `test_stream_rate_limit.py` passes on the merged tree and asserts dev's preauth contract.
- `Accept` negotiation honours `q=0`, and a 400 for an invalid `stream_format` no longer echoes the client value.
- The four review leftovers are cleaned up: the docstring, the duplicated abort pair, the constant name, and the
  wiki's Accept sentence.

### Non-Goals (explicitly out of scope)

- `resolve_agent_talk_principal` and every other part of `agent_rate_limit.py`: FEAT-959 (`issue:505ba5bfc33e`)
  owns that module.
- The eight FEAT-949 issues of the same FixPlan group: the live FEAT-949 worker owns them.
- Any other change to the WebSocket handshake, admission or error frames.
- Shrinking `_sse_tool_events` beyond the extracted helper. The ~145-vs-110 line estimate is noted, not a target.
- Wildcard media ranges (`*/*`, `text/*`) do not select SSE, exactly as today.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:94774c614caedd925815ca43e6375fb69a53762b44e6ecda78583280f017b18e evaluation_digest=sha256:de23ed6480fd6d4de4640723a2c6801abea74625024ec83faa3b86045a54eb47 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**WebSocket reauth (M1, `stream.py`).** `_retain_rate_limit_token` snapshots the four navigator-session request
keys (`SESSION_OBJECT`, `SESSION_REQUEST_KEY`, `SESSION_KEY`, `SESSION_ID`, imported from `navigator_session.conf`)
before it resolves the candidate principal. On both rejection paths (resolver `web.HTTPException`, principal
mismatch), `_restore_rate_limit_identity` puts each key back: a key that was absent is removed, a key that was present
gets its previous value. Accepted renewals keep the candidate's state unchanged. The snapshot is taken only on the
pinned-principal path, which is the only path that resolves a candidate. Any other exception from the resolver still
propagates. The keys are restored before it does, so state stays consistent even then.

**Stale test (M1).** `test_ws_preauth_does_not_need_session_storage` keeps its purpose: preauth must accept a
valid JWT without session storage. It now asserts dev's contract instead:

- the downstream handler is awaited once with a clone that carries `Authorization: Bearer token`;
- neither the original nor the clone has `authenticated` set;
- the clone carries `_agent_talk_validated_token`;
- `resolve_agent_talk_principal(clone)` gives `(None, "alice")` with no session.

**Streaming leftovers (M2).**
- `stream.py`: correct the preauth docstring sentence about invalid tokens. Rename `_SUPERUSER_ASK_KEYS` to
  `_LLM_OVERRIDE_ASK_KEYS` (both uses), and make its comment say what admits the keys.
- `agent.py` `_sse_tool_events`: one nested `async def _abort_and_reap() -> None` runs `abort()`, then
  `await asyncio.gather(pump, return_exceptions=True)`. The four call sites use it, and their order relative to
  `raise` and logging is unchanged.
- `agent.py` `_resolve_stream_format`: with `stream_format is None`, parse `Accept` as comma-separated media ranges.
  SSE is selected only if some range's media type, trimmed and lowercased without parameters, equals
  `text/event-stream` and its `q` is above 0. A missing `q` counts as 1. A `q` that `float()` cannot parse, or that
  is NaN, ignores that range. The invalid-value `ValueError` becomes the fixed text
  `Invalid stream_format: expected 'chunked' or 'sse'`, without the client value.
- `wiki/server/agenttalk-streaming.md:36`: the Accept sentence adds the `q=0` exception.

### Integration Points

- `navigator_session.conf` — `SESSION_OBJECT` (already imported, `stream.py:10`), `SESSION_REQUEST_KEY`, `SESSION_KEY`,
  `SESSION_ID` (all defined in navigator-session 1.1.1 `conf.py:29-44`).
- `parrot.handlers.agent_rate_limit.resolve_agent_talk_principal` — called unchanged.

## 3. Module Breakdown

### Module 1 — WebSocket reauth state

- Modify `packages/ai-parrot-server/src/parrot/handlers/stream.py` (`_retain_rate_limit_token`,
  `_restore_rate_limit_identity`, import line).
- Modify `packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py` (fix the stale test, add the
  reauth-session regression test).

### Module 2 — Streaming review leftovers

- Modify `packages/ai-parrot-server/src/parrot/handlers/stream.py` (docstring, constant rename).
- Modify `packages/ai-parrot-server/src/parrot/handlers/agent.py` (`_sse_tool_events`, `_resolve_stream_format`).
- Modify `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (Accept `q` cases, bounded error).
- Modify `wiki/server/agenttalk-streaming.md` (Accept sentence).

Both modules touch `stream.py`, so they ship as one task.

## 4. Test Specification

### Unit Tests

- `test_ws_preauth_does_not_need_session_storage` (rewritten): handler awaited once with a bearer clone; no
  `authenticated` key on either request; the clone carries the validated token; principal `(None, "alice")`.
- `test_ws_rejected_reauth_restores_session_keys` (new): a `get_session` double that mirrors navigator-session caching
  (writes the four keys for the payload's user). Pin alice, present bob's token, and assert `False`. The four keys are
  exactly as before the call, whether they were all absent or held alice's session. A following renewal with a second
  alice token returns `True`.
- `test_resolve_stream_format` gains cases: `text/event-stream;q=0` → chunked, `text/event-stream; q=0.0` → chunked,
  `application/json, text/event-stream;q=0.5` → sse, `TEXT/EVENT-STREAM` → sse, `text/event-stream;q=abc` → chunked,
  `text/event-streamx` → chunked, `*/*` → chunked.
- `test_resolve_stream_format_rejects_unknown`: the message equals the fixed text and never contains the value
  (e.g. a 10,000-character value).
- Existing tests in the contract files stay green.

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
- packages/ai-parrot-server/tests/handlers/test_stream_identity.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_rate_limit.py
markers: none

### Test Data / Fixtures

Existing helpers only: `_ws_request(app)` (`test_stream_rate_limit.py:77`), `_token_auth(tokens)` (`:82`),
`_selector(accept)` (`test_agenttalk_sse_stream.py:412`).

## 5. Acceptance Criteria

- A rejected WebSocket principal switch leaves `SESSION_OBJECT`, `SESSION_REQUEST_KEY`, `SESSION_KEY` and
  `SESSION_ID` on the request exactly as before, and the next same-principal renewal succeeds.
- `test_stream_rate_limit.py` passes on the merged tree, including the rewritten preauth test.
- `Accept: text/event-stream;q=0` selects the chunked framing. An invalid `stream_format` returns 400 with the fixed
  message and without the client value.
- `_sse_tool_events` has one abort-and-reap helper and no repeated `abort()` + `gather(pump, …)` pair.
- `_SUPERUSER_ASK_KEYS` no longer exists. The preauth docstring states that an offered but missing or invalid `jwt`
  token is rejected with 401.
- The wiki Accept sentence documents the `q=0` exception, and `parrot sdd techwiki check` passes for the page.
- The four contract test files pass with `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`, and
  `ruff check` and `black --check` (line length 120) report nothing new on the touched Python files.

## 6. Codebase Contract

Verified at `c3ae143df9` (`origin/dev`).

### Verified Imports

- `from navigator_session.conf import SESSION_OBJECT` — `stream.py:10` (extend to `SESSION_ID, SESSION_KEY,
  SESSION_OBJECT, SESSION_REQUEST_KEY`; all four are module constants in navigator-session 1.1.1 `conf.py`).
- `from navigator_session import get_session` — `stream.py:9`.
- `resolve_agent_talk_principal` — imported into `stream.py` from `.agent_rate_limit`; tests patch it as
  `parrot.handlers.stream.resolve_agent_talk_principal`.

### Existing Class Signatures

- `StreamHandler._retain_rate_limit_token(self, request: web.Request, decoded: tuple[str | None, Dict[str, Any]]) -> bool`
  — `stream.py:727`; rejection paths at `stream.py:757-762`.
- `StreamHandler._restore_rate_limit_identity(request, previous_token, previous_principal, missing) -> None`
  (staticmethod) — `stream.py:766`. Its signature may grow a snapshot parameter; it is private and has no other caller.
- `StreamHandler._ws_subprotocol_preauth_middleware(self, request, handler)` — `stream.py:841`.
- `_sse_tool_events(stream_resp, turn_id, *, transport=None)` (async context manager) — `agent.py:152`; nested
  `abort()` at `agent.py:239`.
- `AgentTalk._resolve_stream_format(self, stream_format: Any) -> str` — `agent.py:727`.

### Does NOT Exist

- No `_abort_and_reap` and no `_LLM_OVERRIDE_ASK_KEYS` anywhere yet.
- No test that asserts navigator-session keys after a rejected reauth.
- `client_input.LLM_OVERRIDE_KEYS` exists but also holds `llm_config`. Do not swap it in: that would change which
  keys the stream path strips.

### Edit Sites

| File | Action | Anchor | Occurrences |
|---|---|---|---|
| packages/ai-parrot-server/src/parrot/handlers/stream.py | MODIFY | `from navigator_session.conf import SESSION_OBJECT` | 1 |
| packages/ai-parrot-server/src/parrot/handlers/stream.py | MODIFY | `_SUPERUSER_ASK_KEYS` | 2 |
| packages/ai-parrot-server/src/parrot/handlers/stream.py | MODIFY | `candidate_principal = await resolve_agent_talk_principal(request)` | 1 |
| packages/ai-parrot-server/src/parrot/handlers/stream.py | MODIFY | `def _restore_rate_limit_identity(` | 1 |
| packages/ai-parrot-server/src/parrot/handlers/stream.py | MODIFY | `Every other route, and a WS request without a valid subprotocol` | 1 |
| packages/ai-parrot-server/src/parrot/handlers/agent.py | MODIFY | `await asyncio.gather(pump, return_exceptions=True)` | 4 |
| packages/ai-parrot-server/src/parrot/handlers/agent.py | MODIFY | `return "sse" if "text/event-stream" in accept.lower() else "chunked"` | 1 |
| packages/ai-parrot-server/src/parrot/handlers/agent.py | MODIFY | `raise ValueError(f"Invalid stream_format` | 1 |
| packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py | MODIFY | `assert request["authenticated"] is True` | 1 |
| packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py | MODIFY | `(None, "application/json", "chunked"),` | 1 |
| wiki/server/agenttalk-streaming.md | MODIFY | ``- An `Accept` header containing `text/event-stream` selects SSE`` | 1 |

## 7. Implementation Notes & Constraints

- The live FEAT-949 worktree also edits `agent.py`, but only its dataset-context code (`AgentTalk.patch`, `post`
  context resolution). Keep the `agent.py` diff inside `_sse_tool_events` and `_resolve_stream_format`.
- FEAT-959 lists `test_stream_rate_limit.py` in its validation contract but does not edit it. Its feature tier
  would show the stale preauth test as a pre-existing red until this fix merges.
- Behaviour change: a client sending `Accept: text/event-stream;q=0` now gets the chunked framing. The 400 body for
  an invalid `stream_format` no longer repeats the value.
- No new dependency, file or public symbol.

## Consequences

<!-- decision-audit: input_digest=sha256:94774c614caedd925815ca43e6375fb69a53762b44e6ecda78583280f017b18e evaluation_digest=sha256:de23ed6480fd6d4de4640723a2c6801abea74625024ec83faa3b86045a54eb47 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/527161149586/scratchpad/dev-clone/sdd/specs/handlers-agent-fixes-4.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, server
- Unmapped tags: agenttalk, ledger-fix, rate-limiting, sse, websocket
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
    "subsystems": [
      "auth",
      "server"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "agenttalk",
      "ledger-fix",
      "rate-limiting",
      "sse",
      "websocket"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/527161149586/scratchpad/dev-clone/sdd/specs/handlers-agent-fixes-4.spec.md"
    }
  ],
  "evaluation_digest": "sha256:de23ed6480fd6d4de4640723a2c6801abea74625024ec83faa3b86045a54eb47",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:94774c614caedd925815ca43e6375fb69a53762b44e6ecda78583280f017b18e",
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

- **Policy**: `required`. One sentence in `wiki/server/agenttalk-streaming.md` ("Accept header negotiation"):
  `q=0` does not select SSE.
- **Pages**: `wiki/server/agenttalk-streaming.md`.
- **API modules**: none.

## Worktree Strategy

One feature worktree `feat-FEAT-960-handlers-agent-fixes-4` off `origin/dev`, one task.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Claude (sdd-fix) | Created by /sdd-fix from fixgroup:be2ccf6075d2 (issues 895772a07d6a, 6c5f199ad5c0, 62a7d6a42df3, 8b93c523449d); the group's eight FEAT-949 issues were released to the live FEAT-949 worker |
