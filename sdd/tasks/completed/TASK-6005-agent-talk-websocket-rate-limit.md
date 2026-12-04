# TASK-6005: WebSocket identity, admission frames and limiter installation

**Feature**: FEAT-953 — AgentTalk HTTP and WebSocket Rate Limiting
**Spec**: `sdd/specs/agent-talk-ratelimit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6003
**Assigned-to**: unassigned

## Context

Implements spec §3 M3. Retain the app IdP-validated identity and guard each stream_request without charging handshakes or control frames.

## Scope

**Ladder**: R7 · M3 · reuses StreamHandler validator/dispatch/routes (packages/ai-parrot-server/src/parrot/handlers/stream.py:344,419,484); gap N3 · G1–G5, AC3/AC7–AC10 · est. 100 non-test LOC.

Install the shared limiter before route registration. Extend only the existing app-bound JWT validation and WS path to retain/pin identity, reject principal switching, validate object frames and map admission failures to protocol frames. Preserve all existing routes and non-WS HTTP behavior.

**NOT in scope**: other tasks' deliverables, new runtime APIs/files/dependencies, per-agent overrides,
in-memory fallback, provider token budgets, or a new authentication implementation.

**Parallelism**: TASK-6003 supplies install_agent_talk_rate_limit, resolve_agent_talk_principal and enforce_agent_talk_rate_limit from packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py. Owns stream.py and its test file; no dependency on agent.py edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | Installation and WebSocket-only quota/identity behavior |
| `packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py` | CREATE | Protocol, identity, registration and disabled-mode tests |

## Codebase Contract (Anti-Hallucination)

Verified authoring base: `84a1816174a170da3d996f655ff08804c95e3ab4`. Dependency-created symbols are explicitly marked;
they do not exist on this base and must be checked after their producer lands.

### Verified Imports

```python
from __future__ import annotations
import json
from unittest.mock import AsyncMock, Mock
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request
from navigator.views import BaseHandler  # stream.py:7
from parrot.bots import AbstractBot  # stream.py:8
from parrot.handlers.stream import StreamHandler  # stream.py:66
from parrot.handlers.agent_rate_limit import (
    enforce_agent_talk_rate_limit, install_agent_talk_rate_limit, resolve_agent_talk_principal,
)  # TASK-6003 supplies these declarations
# Existing stream.py imports retain their exact names and paths.
```

Standard-library imports are runtime facilities. Pydantic validators/configuration,
aiohttp test utilities and redis.asyncio imports were checked in the installed environment.
No packages may be installed by this task. Relative new-module imports below refer to the
same dependency-created public symbols named here, not pre-existing exports.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/stream.py:66`: `StreamHandler(BaseHandler)`; class anchor occurs once.
- `:344`: `_validate_token(self, request: web.Request, token: str) -> bool`; app['auth']._idp.decode_token(code=token) at :363 returns `(tenant, payload)`.
- `:287`: `stream_websocket(self, request: web.Request) -> web.WebSocketResponse`; prepare at :317 occurs before dispatch loop.
- `:419`: `_handle_message(self, ws: web.WebSocketResponse, data: dict, bot: AbstractBot, request: web.Request)`; stream_request at :452, start acknowledgment :456.
- `:484`: `configure_routes(self, app: web.Application)`; adds routes and preauth middleware.
- `:107`: `_extract_stream_params` consumes `prompt`, not the docstring's query.
- `packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py:54`: aiohttp TestServer fixture mounts the real StreamHandler with a fake bot manager; imports TestServer at :10.
- M1 signatures are dependency-created; preserve exact spec signatures and error mapping.
- Verified after TASK-6003 landed (`handlers/agent_rate_limit.py`): `resolve_agent_talk_principal(request)` reads
  `request["_agent_talk_validated_token"]` as `(tenant, payload)`, pins its result in
  `request["_agent_talk_rate_limit_principal"]` and returns that pinned value WITHOUT re-reading the token on later
  calls. Validating a replacement `auth` frame therefore has to set the candidate token, remove the pin, resolve,
  compare, and restore both the previous token and pin on rejection. The enabled limiter is
  `request.app["agent_talk_rate_limiter"]` (`None` when disabled).

### Does NOT Exist

- N3: no rate-limit guard or retained validated token principal exists in stream.py.
- The current _validate_token returns only bool; do not assume it attached identity.
- Do not use another TokenValidator or modify /ws/user notification behavior.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/stream.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._validate_token",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_websocket",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._handle_message",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.configure_routes",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._extract_stream_params"
  ]
}
```

## Implementation Notes

Use the shared activated environment; worktree imports must use
`PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`. Never run `uv sync`
in the worktree. Save logs under the primary checkout's `artifacts/logs/FEAT-953/`.
Use async I/O, existing aiohttp/Pydantic/Redis facilities, black and ruff. No dependency
changes or edits outside this task's file table. Preserve other workers' changes.
Blueprint FILL IN markers are planning instructions; remove every one from completed code.
No Delegation Contract is emitted: implementation branches/test bodies remain for the worker.


## Implementation Blueprint

### Steps (in order)

1. Install the M1 limiter at configure_routes entry — why: BotManager already supplies Redis and standalone stream hosts use this same route setup.
2. Retain successful IdP (tenant,payload) under _agent_talk_validated_token, only adding identity work when enabled — why: a true boolean alone cannot key a shared quota. Do not change JWT verifier or disabled token acceptance.
3. Resolve and pin the trusted principal before ws.prepare without admission; validate replacement auth against the existing principal — why: reauth must not change caller mid-connection. Roll back candidate context after rejection.
4. Validate object frames, then charge only stream_request before stream_start — why: JSON scalars/control frames must not consume quota and rate failures must not be mislabeled Invalid JSON.
5. Emit exact §2 429/503 frames with retry delay and preserve ping/retry; close 1008 after unexpected 401/403 during dispatch — why: already-upgraded sockets cannot send HTTP errors.
6. Run protocol and identity matrices through real handler/test sockets where practical — why: callback-only tests miss upgrade/middleware ordering.

### `packages/ai-parrot-server/src/parrot/handlers/stream.py` (MODIFY)

```python
# Anchor: class StreamHandler(BaseHandler):
# verified: packages/ai-parrot-server/src/parrot/handlers/stream.py:66; occurrences: 1 (grep -Fc).
# Add relative imports equivalent to Verified Imports:
from .agent_rate_limit import (
    enforce_agent_talk_rate_limit, install_agent_talk_rate_limit, resolve_agent_talk_principal,
)
# Merge these bounded changes into the existing methods; do not replace the class.
class StreamHandler(BaseHandler):
    """Retain all existing transports; add shared admission to chat WebSocket."""

    def configure_routes(self, app: web.Application):  # verified: stream.py:484
        """Install before registering routes; preserve existing route/middleware setup."""
        install_agent_talk_rate_limit(app)
        # FILL IN: retain the full original registration body below this call (AC1).

    async def _validate_token(self, request: web.Request, token: str) -> bool:
        """Retain app IdP validation and enabled-only same-principal context checks."""
        # verified: stream.py:344; preserve decoder and boolean return contract.
        # FILL IN: stage validated tuple, compare candidate principal, rollback on failure (AC8).

    async def stream_websocket(self, request: web.Request) -> web.WebSocketResponse:
        """Pin enabled quota identity before prepare without charging the handshake."""
        # verified: stream.py:287; preserve socket lifecycle and normal frames.
        # FILL IN: resolve/pin before ws.prepare; validate object frames (AC7/AC8).

    async def _handle_message(
        self, ws: web.WebSocketResponse, data: dict, bot: AbstractBot, request: web.Request,
    ):
        """Charge stream_request before acknowledgment; preserve usable control frames."""
        # verified: stream.py:419; preserve existing successful stream loop.
        # FILL IN: await enforce_agent_talk_rate_limit(request) before stream_start (AC7).
        # FILL IN: explicit 429/503 frames; no start/content/complete on denial (AC7).
        # FILL IN: same-principal reauth, ping grammar, 401/403 close 1008 (AC8).
```

**Why**: All changes stay inside one existing class; no new public API or alternate auth backend is permitted.

### `packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py` (CREATE)

```python
"""WebSocket admission and trusted-principal coverage for FEAT-953."""
from __future__ import annotations
import json
from unittest.mock import AsyncMock, Mock
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request
from parrot.handlers.stream import StreamHandler

@pytest.mark.asyncio
async def test_ws_rate_errors_keep_control_frames_usable(monkeypatch: pytest.MonkeyPatch) -> None:
    """A denied stream sends one 429/503 frame, no stream work; ping and retry remain usable."""
    # FILL IN: exact frame grammar, retry_after and zero dispatch/start/complete.

@pytest.mark.asyncio
async def test_ws_trusted_identity_and_reauth(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cookie/header/JWT-only principal pinning and rejected-switch rollback are safe."""
    # FILL IN: canonical equivalence, missing/conflicting claims, scope failures, same-principal renewal.

@pytest.mark.asyncio
async def test_ws_invalid_and_control_frames_are_free(monkeypatch: pytest.MonkeyPatch) -> None:
    """JSON scalars/invalid/unknown/auth/ping/handshake never consume chat quota."""
    # FILL IN: object boundary and deliberate error handling, not broad Invalid JSON masking.

def test_limiter_installation_and_disabled_compatibility(monkeypatch: pytest.MonkeyPatch) -> None:
    """Routes retain middleware and existing endpoints; disabled setup needs no Redis."""
    # FILL IN: enabled missing Redis fails setup, disabled adds no identity/token work.
```

**Why**: The protocol must remain useful under rate rejection; assert real observable frames and upgrade behavior.


### FILL IN checklist

- [ ] Install without changing Redis ownership or routes.
- [ ] Implement enabled-only trusted token context/pin/reauth rollback.
- [ ] Complete frame validation, known-error paths and exactly-one admission.
- [ ] Complete cookie/header/JWT-only and disabled-mode regression matrix.

## Acceptance Criteria

- [ ] AC7: exact 429/503 frame, no acknowledgment/agent work/complete, ping/retry usable.
- [ ] AC3/AC8: trusted canonical principal before handshake; no mid-socket switching; rejected auth preserves prior context.
- [ ] Only recognized stream_request charges; malformed/unknown/control frames and handshake do not.
- [ ] Disabled token acceptance, auth middleware order, prompt grammar and non-WS stream endpoints remain unchanged.
- [ ] Startup installs idempotently and enabled-without-Redis fails; tests and black/ruff pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py -q`

## Test Specification

Parameterize 429/503/401/403; ensure rate errors bypass the broad JSON error handler. Use independently created sockets with the same principal to show no connection-local counter; real cross-worker quota proof is assigned to integration evidence. Reset env with monkeypatch for every test.

## Agent Instructions

1. Use `$sdd-start` to provision the FEAT-953 feature worktree; never implement on dev.
2. Read `sdd/specs/agent-talk-ratelimit.spec.md` and verify dependency completion in `sdd/tasks/index/agent-talk-ratelimit.json`.
3. Reverify each source/import anchor, and dependency-created contracts after those tasks land.
4. Implement only this task's declared files from its blueprint and complete the FILL IN checklist.
5. Run its narrow Validation Commands and configured formatting/lint checks. Store evidence under artifacts/logs/FEAT-953/.
6. Commit only scoped implementation files. Complete through `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD.
7. Let finalization own the Completion Note, active-to-completed move and SDD state; do not manually mark completion or use legacy task-close commands.


## Completion Note


- Task: TASK-6005
- Feature: agent-talk-ratelimit
- Implementation SHA: 1fd22a9014864e04589815a8cf8388cab6d32a88
- Closed at (UTC): 2026-12-04T00:58:00+00:00
- Fix commits: 1fd22a9014864e04589815a8cf8388cab6d32a88

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_fixes | preauth middleware order and dispatch error guard; feedback coder-feedback:461d5d229b1ebccec87e5755, coder-feedback:3b97f876e9319b040ea2a586; verification: merge validation 14 passed |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 467s · Tokens: n/a |
| task_commit | bb50de7711 (merged by 8b9881c8c6) |
