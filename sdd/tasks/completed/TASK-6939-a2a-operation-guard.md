# TASK-6939: Require a verified caller on every A2A operation route

**Feature**: FEAT-1102 — A2A caller isolation and terminal task integrity
**Spec**: `sdd/specs/transport-lifecycle.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6936
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1 (Verified ingress), server half. `A2AServer.setup` registers every operation handler directly
on the router. When the host installs no `A2ASecurityMiddleware`, or a policy has `require_auth=False`, the
handlers run for anyone: they parse the body, create tasks, call the agent and its tools, and open SSE streams.
This task adds a final guard at route registration that requires the typed identity the middleware stores in
`request["a2a_identity"]`, and binds that identity for the duration of the request so later tasks can scope
tasks (TASK-6941) and conversations (TASK-6942) by it.

**Private work.** This feature is under coordinated disclosure (advisory GHSA-chw9-6998-pjgr). Commit only in
this repository; never push to, or open a pull request on, any other remote.

---

## Scope

**Ladder**: R7 · reuses `get_request_identity` (`packages/ai-parrot-server/src/parrot/a2a/security.py:2008`) · est. 85 LOC (module total, shared with TASK-6936)

- Add `A2AServer._require_a2a_identity(request) -> CallerIdentity`: returns the validated identity or raises
  `web.HTTPUnauthorized`.
- In `setup`, wrap every operation route (both REST bindings, push CRUD, `/rpc`) with a private guard that
  calls `_require_a2a_identity` BEFORE the handler runs, binds an immutable snapshot of the identity in a
  per-server `ContextVar`, and resets it in a `finally` block.
- Leave the agent-card routes (`_handle_agent_card`, all `.well-known` paths) unguarded.
- Migrate the transport tests: authenticated happy paths, plus negative tests proving zero execution.

**NOT in scope**: task ownership checks (TASK-6941); session derivation and replacing `_extract_identity`
(TASK-6942); cancellation (TASK-6943); integration-manager mounts (TASK-6940); changing
`A2ASecurityMiddleware` or any authenticator; extended-card handling beyond what the guard on `/rpc` gives.

---

## Files to Create / Modify

| File | Action | Purpose |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/a2a/server.py` | MODIFY | Guard, `_require_a2a_identity`, caller context variable |
| `packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py` | MODIFY | Authenticated fixture; 401 matrix for REST |
| `packages/ai-parrot-server/tests/unit/test_a2a_v1_jsonrpc.py` | MODIFY | Authenticated fixture; 401 for `/rpc` and aliases |
| `packages/ai-parrot-server/tests/unit/test_a2a_push_notifications.py` | MODIFY | Authenticated `push_app` fixture |
| `packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py` | MODIFY | Authenticated `a2a_app` fixture |
| `packages/ai-parrot-server/tests/test_a2a_a2ui_dispatch.py` | MODIFY | Authenticated `a2a_client` fixture |
| `packages/ai-parrot-server/tests/integration/test_a2a_v1_roundtrip.py` | MODIFY | Authenticated roundtrip |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# server.py imports nothing from parrot.a2a.security today, and security.py imports nothing from server.py.
from parrot.a2a.security import CallerIdentity, get_request_identity   # security.py:120, :2008
import contextvars                                                      # standard library; not yet imported
# already imported in server.py: asyncio, contextlib, json, uuid, web (aiohttp), Optional, Dict, Any
```

### Existing Signatures to Use

```python
# packages/ai-parrot-server/src/parrot/a2a/security.py:2008
def get_request_identity(request: web.Request) -> Optional[CallerIdentity]:
    return request.get("a2a_identity")
# A2ASecurityMiddleware.middleware (security.py:1597) sets request["a2a_identity"] = identity (:1673)
# and, when policy.require_auth is False (:1619), calls the handler WITHOUT setting it.

# packages/ai-parrot-server/src/parrot/a2a/server.py
class A2AServer:                                             # :87
    def __init__(...): ...                                   # :121 — ends with self.logger = logging.getLogger(...)
    def setup(self, app, url=None, *, register_well_known=True) -> None:   # :234
    async def _handle_agent_card(self, request)              # :1268  (public discovery — stays unguarded)
    async def _handle_send_message(self, request)            # :1274
    async def _handle_stream_message(self, request)          # :1321  (prepares the SSE response first)
    async def _handle_get_task / _handle_list_tasks / _handle_cancel_task / _handle_subscribe   # :1696-:1749
    async def _handle_push_config_create / _get / _list / _delete                                # :1772-:1818
    async def _handle_jsonrpc(self, request)                 # :1862
    def _spawn_background(self, coro) -> "asyncio.Task"      # :1253 — asyncio.ensure_future(coro)
```

`asyncio.ensure_future` copies the current context when it creates the task, so a caller bound in the guard is
already captured by background work started inside the handler.

### Does NOT Exist

- `A2AServer._require_a2a_identity` — this task adds it.
- `A2AServer.add_security(...)` — no such method; hosts install `A2ASecurityMiddleware(...).middleware` on the app.
- `request["identity"]`, `request["user"]`, `request.a2a_identity` — the only key is `request["a2a_identity"]`.
- A shared `conftest.py` helper for authenticated A2A apps — none; each test file gets its own small fixture
  helper. Do not create or edit a `conftest.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/a2a/server.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_a2a_v1_jsonrpc.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_a2a_push_notifications.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/test_a2a_a2ui_dispatch.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/integration/test_a2a_v1_roundtrip.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/a2a/server.py#A2AServer",
    "sym:packages/ai-parrot-server/src/parrot/a2a/security.py#CallerIdentity",
    "sym:packages/ai-parrot-server/src/parrot/a2a/security.py#get_request_identity"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- The guard runs before `request.json()`, before `web.StreamResponse.prepare`, before `Task.create`.
- Missing or wrongly typed identity → HTTP 401. Policy denials stay 403 and stay in the middleware.
- The guard must work when the middleware is absent and when a policy sets `require_auth=False`.
- Never keep the current caller on `self` or on the wrapped agent: use the context variable only.
- The snapshot is immutable: store `identity.model_copy(deep=True)`.
- Log 401s at `info` with the path only. Never log headers, tokens or bodies.
- Tests authenticate through a tiny test-only aiohttp middleware that sets `request["a2a_identity"]` from a
  header chosen by the test (the spec allows "hosts supplying verified identities own the trust boundary").

---

## Implementation Blueprint

### Steps (in order)

1. Add the imports and the per-server context variable in `__init__` — because a module-level variable would
   leak a caller between two servers mounted on one app.
2. Add `_require_a2a_identity`, `_current_caller` and `_guard`.
3. In `setup`, wrap every operation handler with `self._guard(...)`. Do not touch the agent-card routes.
4. Migrate each test file's app fixture to install the test identity middleware, then add the negative tests.
5. Run every Validation Command; a pre-existing test that breaks because it called an operation anonymously is
   migrated to the authenticated fixture, never deleted.

### `packages/ai-parrot-server/src/parrot/a2a/server.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'class A2AServer:' packages/ai-parrot-server/src/parrot/a2a/server.py) — :87
# 1. Imports — add `import contextvars` next to `import contextlib`, and after the parrot.a2a.models import block:
from parrot.a2a.security import CallerIdentity, get_request_identity

# 2. In __init__, directly ABOVE the line `self.logger = logging.getLogger(f"A2A.{agent.name}")` (occurrences: 1):
        # FEAT-1102 — verified caller of the request being served. Per server instance, never on the agent.
        self._caller_var: contextvars.ContextVar[Optional[CallerIdentity]] = contextvars.ContextVar(
            f"a2a_caller_{id(self)}", default=None
        )

# 3. New methods — insert directly ABOVE `    def setup(` (occurrences: 1, server.py:234):
    def _require_a2a_identity(self, request: web.Request) -> CallerIdentity:
        """Return the validated identity of the request or raise ``HTTPUnauthorized`` before execution."""
        identity = get_request_identity(request)
        if not isinstance(identity, CallerIdentity):
            self.logger.info("A2A request rejected (401): no verified caller for %s", request.path)
            raise web.HTTPUnauthorized(
                text=json.dumps({"error": {"code": "Unauthorized", "message": "Authentication required"}}),
                content_type="application/json",
            )
        return identity

    def _current_caller(self) -> Optional[CallerIdentity]:
        """Return the verified caller bound to the current request, or ``None`` outside a network request."""
        return self._caller_var.get()

    def _guard(self, handler: Any) -> Any:
        """Wrap an operation handler so it only runs for a verified caller."""

        async def guarded(request: web.Request) -> web.StreamResponse:
            identity = self._require_a2a_identity(request)
            token = self._caller_var.set(identity.model_copy(deep=True))
            try:
                return await handler(request)
            finally:
                self._caller_var.reset(token)

        return guarded
```

```python
# 4. In setup(): every `add_post` / `add_get` / `add_delete` whose handler is NOT `self._handle_agent_card`
#    gets its handler wrapped. Example for the first block — apply the same change to all of them:
        app.router.add_post(f"{bp}/message/send", self._guard(self._handle_send_message))
        app.router.add_post(f"{bp}/message/stream", self._guard(self._handle_stream_message))
        # FILL IN: wrap the remaining operation routes — the four task routes, the four v1.0 colon routes,
        # the four push-config routes and `{bp}/rpc` — bounded by AC1 (every operation) and AC3 (the six
        # agent-card registrations stay exactly as they are).
```

**Why this shape**: wrapping at registration makes the guard independent of host middleware order and of
`require_auth` (spec §2 Overview: "A final handler guard requires the resulting typed identity even if a host
omits the middleware, skips a route or disables a policy"). `_current_caller` is the single read point
TASK-6941 and TASK-6942 use.

### Test files (MODIFY) — the same helper in each file

```python
# Add near the top of each of the six test files (after the imports):
from parrot.a2a.security import CallerIdentity

TEST_CALLER_HEADER = "X-Test-Caller"


@web.middleware
async def _test_identity_middleware(request, handler):
    """Test-only stand-in for A2ASecurityMiddleware: a header names the verified caller."""
    subject = request.headers.get(TEST_CALLER_HEADER)
    if subject:
        request["a2a_identity"] = CallerIdentity(
            agent_name=subject, principal_subject=subject, principal_issuer="test-issuer"
        )
    return await handler(request)


AUTH = {TEST_CALLER_HEADER: "alice"}
```

```python
# packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py
# occurrences: 1 (verified: grep -c 'def a2a_app(mock_agent):' <file>) — :27. Change ONE line in the fixture:
    app = web.Application(middlewares=[_test_identity_middleware])
# FILL IN: add `headers=AUTH` (merged with any existing headers) to every request in this file that targets an
# operation route — bounded by AC16. Agent-card requests keep working without it.

class TestOperationRequiresVerifiedIdentity:
    """TASK-6939 — AC1/AC3."""

    @pytest.mark.parametrize("method,path", [
        ("post", "/a2a/message/send"), ("post", "/a2a/message:send"),
        ("post", "/a2a/message/stream"), ("post", "/a2a/message:stream"),
        ("get", "/a2a/tasks"), ("get", "/a2a/tasks/x"),
        ("post", "/a2a/tasks/x/cancel"), ("post", "/a2a/tasks/x:cancel"),
        ("get", "/a2a/tasks/x/subscribe"), ("post", "/a2a/tasks/x:subscribe"),
        ("post", "/a2a/rpc"),
    ])
    async def test_operation_requires_verified_identity(self, aiohttp_client, a2a_app, mock_agent, method, path):
        client = await aiohttp_client(a2a_app)
        resp = await getattr(client, method)(path, json={"message": {"role": "user", "parts": [{"text": "hi"}]}})
        assert resp.status == 401
        assert resp.headers.get("Content-Type", "").startswith("application/json")  # no SSE headers
        mock_agent.ask.assert_not_called()

    async def test_bare_mount_denies_operations(self, aiohttp_client, mock_agent):
        # FILL IN: build web.Application() with NO middleware, setup the server, POST message/send with AUTH
        # headers → 401 (a header alone is not an identity) — bounded by AC1 "including a bare mount".
        ...

    async def test_agent_card_stays_public(self, aiohttp_client, a2a_app):
        # FILL IN: GET /.well-known/agent-card.json without headers → 200, and the body has no credential or
        # extended-card field — bounded by AC3.
        ...

    async def test_caller_is_bound_and_reset(self, aiohttp_client, mock_agent):
        # FILL IN: capture server._current_caller() from inside mock_agent.ask (side_effect); assert it is the
        # "alice" identity during the call and None after the response — bounded by "reset in a finally block".
        ...
```

The other five files: change only the app/fixture construction to pass
`middlewares=[_test_identity_middleware]` and add `headers=AUTH` to operation requests. The verified fixture
anchors (each occurs once) are `def push_app(mock_agent):` (test_a2a_push_notifications.py:90),
`def a2a_app(mock_agent: MagicMock) -> web.Application:` (test_a2a_inbound_text.py:28),
`async def a2a_client(aiohttp_client, tmp_path):` (test_a2a_a2ui_dispatch.py:35),
`class TestJsonRpcV1Methods:` (test_a2a_v1_jsonrpc.py:40) and `class TestV1Roundtrip:`
(test_a2a_v1_roundtrip.py:45). In test_a2a_v1_jsonrpc.py also add one test that posts each JSON-RPC method
name, v1.0 and v0.3 alias, without headers and expects 401 with `mock_agent.ask` not called. In the roundtrip
file, if the client used is `A2AClient`, read how it sends headers before changing the fixture.

**Why**: the fixtures must authenticate or every positive test becomes a 401 (spec §4 Test Data: "Migrate
authenticated happy paths in the §6 test files … Preserve negative tests without authentication").

### FILL IN checklist

- [ ] All remaining operation routes wrapped in `setup` (13 beyond the two shown).
- [ ] `headers=AUTH` on every operation request in the six test files.
- [ ] Three test bodies in `TestOperationRequiresVerifiedIdentity`.
- [ ] JSON-RPC alias 401 test.
- [ ] A 403 test: install the real `A2ASecurityMiddleware` with a policy that denies the caller and assert 403
      with no agent call — bounded by AC2. Read `SecurityPolicy` (security.py:218) for the deny field first.

---

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC16

- [ ] Every operation route returns 401 without a verified identity, before body parsing, task creation,
      agent/tool execution or SSE headers; this includes an app with no middleware.
- [ ] A caller denied by policy receives 403 and nothing executes.
- [ ] Agent-card routes stay anonymous and expose no credentials or extended card.
- [ ] The caller is bound only for the duration of the request and is never stored on the server or agent.
- [ ] All six migrated test files pass with authenticated success paths.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_a2a_v1_jsonrpc.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_a2a_push_notifications.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py -q`
- `pytest packages/ai-parrot-server/tests/test_a2a_a2ui_dispatch.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_a2a_v1_roundtrip.py -q`

Run with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`.

---

## Test Specification

See the blueprint. No remote model, no real tool, no sleeps.

---

## Agent Instructions

1. Read this file and spec §2 Overview and §3 Module 1.
2. Verify the Codebase Contract against the source before editing; TASK-6936 must already be merged
   (`CallerIdentity.principal_subject` exists).
3. Implement exactly the seven files above. No `conftest.py`, no new file.
4. Run every Validation Command.
5. If another test file outside this list fails because it called an operation route anonymously, do not edit
   it: record the file and the failing test in the Completion Note.
6. Commit only these files: `feat(transport-lifecycle): TASK-6939 — verified caller guard on A2A operations`.
7. Do not push to any remote other than this repository's `origin`.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-31
**Notes**: All 15 operation routes are guarded; agent-card routes stay public. The six migrated test files pass.

**Outside the task's file list (not edited, per the task instruction)**:
`packages/ai-parrot-server/tests/integration/test_a2ui_e2e.py::TestE2E::test_e2e_a2a_round_trip` now fails with
401 because it calls `message:send` anonymously. It needs an identity middleware and header in its fixture.

Reuse Assessment | operation authentication | get_request_identity, A2ASecurityMiddleware | every route
Decision | R7 | no route-level guard existed | new private guard
Close | omitted: none | unverified: none | residual: the e2e test above

**Deviations from spec**: the push-config routes were added to the 401 matrix and two extra policy tests were written.
