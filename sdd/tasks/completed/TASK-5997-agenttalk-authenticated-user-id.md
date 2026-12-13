# TASK-5997: AgentTalk uses the authenticated identity as user_id

**Feature**: FEAT-954 — AgentTalk authenticated user identity
**Spec**: `sdd/specs/handlers-agent-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:5b26b5daa92f`

---

## Context

Ledger `issue:5b26b5daa92f` (vulnerability, major): `AgentTalk._get_user_session` takes `user_id` from the
request body / query string before the authenticated identity, with no superuser or ownership check. An
authenticated caller can run a turn as another user (history, memory, per-user tooling are keyed by it).
Implements spec §2 and §3 Module 1.

---

## Scope

- Change `AgentTalk._get_user_session` so the authenticated identity is the `user_id`; a different
  client-supplied `user_id` is honoured only for a superuser, otherwise ignored with one warning.
- Add the private coroutine `AgentTalk._caller_is_superuser`.
- Write unit tests for every branch.

**NOT in scope**: `session_id` handling, PBAC, tenant resolution, a body allowlist, `StreamHandler`,
returning 401 when no identity resolves, any other handler file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Identity rule + `_caller_is_superuser` |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_user_identity.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `b916606e102e28581c1884ad45f8ec3cc412a983` (origin/dev).

### Verified Imports
```python
import contextlib  # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:9
from aiohttp import web  # already imported in agent.py
from navigator_session import get_session  # verified: agent.py:24
from .scope import resolve_request_tenant  # verified: agent.py:47
from parrot.auth.session_identity import resolve_user_id  # verified: agent.py:63
from parrot.handlers.scope import get_scope_resolver  # verified: packages/ai-parrot-server/src/parrot/handlers/scope.py:145
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py:139
class AgentTalk(SafeUploadMixin, BaseView):
    async def _get_user_session(self, data: dict) -> tuple[Union[str, None], Union[str, None]]:  # line 979
    # vulnerable line 1011:
    #   user_id = data.pop("user_id", None) or self.request.get("user_id", None)

# packages/ai-parrot-server/src/parrot/handlers/scope.py
class RequestScope:  # line 40, frozen dataclass
    is_superuser: bool = False
def get_scope_resolver(app: Any) -> ScopeResolver:  # line 145; resolver.resolve(request) is async

# packages/ai-parrot/src/parrot/auth/session_identity.py:92
def resolve_user_id(request: Any, session: Any = None) -> str | None:
```

### Does NOT Exist
- ~~`AgentTalk._caller_is_superuser`~~ — created by this task
- ~~`parrot.handlers.stream._StreamConnection` / `StreamHandler._resolve_connection`~~ — not on `dev`
- ~~`request.is_superuser`~~ / ~~`resolve_user_id(...).is_superuser`~~ — superuser comes only from `RequestScope`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_user_identity.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_user_session",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#get_scope_resolver",
    "sym:packages/ai-parrot/src/parrot/auth/session_identity.py#resolve_user_id"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep the literal substring `from .scope import resolve_request_tenant` in `agent.py`:
  `tests/handlers/test_agenttalk_tenant_metadata.py` asserts it.
- The warning must not contain the requested `user_id`.
- `user_id` is popped from `data` in every branch; the return value is `str` or `None`.

---

## Implementation Blueprint

### Steps (in order)
1. Extend the scope import — *why*: `_caller_is_superuser` needs `get_scope_resolver`.
2. Add `_caller_is_superuser` right above `_get_user_session` — *why*: one fail-closed place decides the override.
3. Rewrite the `user_id` part of `_get_user_session` and its docstring — *why*: the trusted identity must win.
4. Create the test file — *why*: no test exercises this method today.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from .scope import resolve_request_tenant' agent.py)
# REPLACE `from .scope import resolve_request_tenant` (verified: agent.py:47) with:
from .scope import resolve_request_tenant, get_scope_resolver

# occurrences: 1 (verified: grep -c 'async def _get_user_session(self, data: dict)' agent.py)
# BEFORE — insert above `async def _get_user_session(self, data: dict)` (verified: agent.py:979)
    async def _caller_is_superuser(self) -> bool:
        """Return True only when the request scope marks the caller as superuser."""
        try:
            scope = await get_scope_resolver(self.request.app).resolve(self.request)
        except web.HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - fail closed
            self.logger.debug("Unable to resolve request scope: %s", exc)
            return False
        return getattr(scope, "is_superuser", False) is True

# INSIDE `_get_user_session` — replace the line at agent.py:1011 and the `if not user_id:` block
        requested = data.pop("user_id", None)
        session_id = data.pop("session_id", None)
        request_session = None
        with contextlib.suppress(AttributeError):
            request_session = self.request.session or await get_session(self.request)
        user_id = self.request.get("user_id", None) or resolve_user_id(self.request, request_session)
        # FILL IN: honour `requested` only when it differs from `user_id` AND
        #          `await self._caller_is_superuser()`; otherwise log one warning — bounded by spec §2 steps 3-4
```
**Why**: the client value becomes a request, not the source of truth; the host hook `request["user_id"]`
is server-set and stays trusted.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_user_identity.py` (CREATE)
```python
"""FEAT-954 TASK-5997 — AgentTalk resolves user_id from the authenticated identity."""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from aiohttp import web

# FILL IN: fake request (dict subclass with session/app/user), stub resolver, one test per
#          bullet of spec §4 Unit Tests — bounded by spec §4
```
**Why this shape**: the method is tested directly on `object.__new__(AgentTalk)`; no aiohttp app is needed.

### FILL IN checklist
- [ ] `agent.py::AgentTalk._get_user_session` — override branch; bounded by spec §2 steps 3-4
- [ ] `test_agenttalk_user_identity.py` — test bodies; bounded by spec §4 Unit Tests

---

## Acceptance Criteria

- [ ] A non-superuser cannot obtain a `user_id` other than the authenticated one
- [ ] A superuser can pass another `user_id`
- [ ] A client sending its own `user_id` gets no warning and no scope lookup
- [ ] A failing scope resolver never grants the override; `web.HTTPException` propagates
- [ ] `user_id` is removed from `data` in every branch
- [ ] `ruff check` clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_user_identity.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_tenant_metadata.py -q`

---

## Test Specification

See spec §4 Unit Tests: one test per bullet.

---

## Agent Instructions

Work in the feature worktree (`parrot sdd worktree ensure --slug handlers-agent-fixes-2 --feature-id FEAT-954`),
verify the Codebase Contract, implement, run the Validation Commands with
`PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`, commit only the two listed files, then close the task.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: Claude Code /sdd-fix session (ledger actor agent:sdd-fix:114521a0)
**Date**: 2026-12-04
**Notes**: `_get_user_session` now resolves `request["user_id"]` (host hook) or the authenticated identity
first; a different client `user_id` is honoured only when `_caller_is_superuser()` is true, otherwise ignored
with one warning that omits the value. 10 unit tests added; the three Validation Contract files pass
(51 tests). `ruff check` and `black --check` clean. Unrelated: `test_a2ui_handler.py::TestStream::
test_delivers_pending_call_renderer_function` fails identically on unmodified dev sources (keepalive frame).

**Deviations from spec**: none
