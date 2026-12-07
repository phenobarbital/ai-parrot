# TASK-5914: Authenticated voice WebSocket base (`AuthenticatedVoiceWS`)

**Feature**: FEAT-941 — Voice Speak & Transcribe Endpoints (HTTP + WebSocket)
**Spec**: `sdd/specs/voice-speak-transcribe-endpoints.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 **Module 3** (goal G5, AC7). Both new sockets (`/ws/transcribe/{agent_id}`, TASK-5916;
`/ws/speak/{agent_id}`, TASK-5917) are excluded from navigator-auth's middleware (a browser cannot send
`Authorization` on a WebSocket handshake), so the handler is the only gate. This base class does the whole
handshake once: JWT from the `jwt` subprotocol (or a first `auth` frame), the navigator session loaded from the
token payload, the agent resolved through `BotManager.get_bot(..., request=request)` so PBAC runs as for HTTP,
and — decided by the owner on 2026-12-02 — a watcher that closes an open socket when the session ends (logout
or expiry).

**Security-sensitive** (spec: not delegation-eligible): `enforce_agent_access` fails OPEN when it finds no
session, so the order "session first, then `get_bot`" is what makes the socket fail closed. Implement and
review with the thinking model.

---

## Scope

**Ladder**: R7 · reuses `TokenValidator` (core/ws_auth.py:44), `navigator_session.get_session` (handlers/agent.py:24), `BotManager.get_bot` (manager.py:857), `AgentAccessDenied` (auth/agent_guard.py:27), `RedisStorage.load_session` (navigator_session/storages/redis.py:111) · est. 150 LOC

- Create `voice_ws.py` with `JWT_SUBPROTOCOL`, the five `WS_CLOSE_*` codes, `VoiceWSContext`,
  `AuthenticatedVoiceWS` (`__init__`, `handle`, `serve`, `send_error`) plus private helpers.
- Handshake order (each step fails closed): token → session → bot_manager → agent/PBAC → `connected` +
  `auth_success` frames → `serve(ctx)` alongside the session watcher.
- Create `test_voice_ws_auth.py`.

**NOT in scope**: any message protocol (subclasses in TASK-5916/5917 own `serve`); route registration
(TASK-5918); host auth-middleware exclusions (documented in TASK-5919); re-checking the JWT `exp` claim;
a shared helper for `VoiceChatHandler` / `AudioFormWSHandler` (do not touch them).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py` | CREATE | Auth + session + PBAC base for agent-scoped voice sockets |
| `packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py` | CREATE | Handshake, fail-closed and session re-check tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from aiohttp import WSMsgType, web                     # aiohttp 3.14 (used by voice/handler.py)
from navconfig.logging import logging                   # agent_voice.py:42
from navigator_session import get_session               # handlers/agent.py:24
from navigator_session.conf import SESSION_STORAGE      # navigator_session/conf.py:25 (request key of the storage)
from pydantic import BaseModel, ConfigDict
from parrot.auth.agent_guard import AgentAccessDenied   # auth/agent_guard.py:27
from parrot.core.ws_auth import AuthenticatedUser, TokenValidator   # core/ws_auth.py:30 (__all__)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/core/ws_auth.py
@dataclass
class AuthenticatedUser:            # line 34 — a dataclass, not pydantic
    user_id: str; username: str; email: str = ""; roles: List[str]; permissions: List[str]
    raw_payload: Dict[str, Any]     # the decoded JWT payload; EMPTY in the no-backend test fallback
class TokenValidator:               # line 44
    def __init__(self, *, secret_key=None, algorithm="HS256", validator_func=None, allow_anonymous=False)  # line 54
    async def validate(self, token: str) -> Optional[AuthenticatedUser]   # line 77; validator_func(token) -> dict|None
                                                                          # is tried first (sync or async)

# navigator_session/__init__.py (site-packages)
async def get_session(request, userdata: dict = None, new: bool = False, ignore_cookie: bool = True
                      ) -> Optional[SessionData]           # line 55 — caches request[SESSION_OBJECT]; once cached it
                                                           # returns the cached object (useless for a re-check);
                                                           # RuntimeError when request[SESSION_STORAGE] is missing
# navigator_session/storages/redis.py (site-packages)
async def load_session(self, request, userdata: dict = None, response=None, new: bool = False,
                       ignore_cookie: bool = True, merge_userdata: bool = False) -> SessionData   # line 111
#   reads session:{request[SESSION_ID]} on every call; returns None once logout deleted the key; never saves (no TTL bump)

# packages/ai-parrot-server/src/parrot/manager/manager.py
async def get_bot(self, name: str, new: bool = False, session_id: str = "",
                  request: Optional[web.Request] = None, **kwargs) -> AbstractBot   # line 857
#   raises AgentAccessDenied when PBAC denies; returns None for an unknown name.
#   The manager is reachable as request.app.get("bot_manager") (handlers/agent.py:1054).

# packages/ai-parrot/src/parrot/auth/eval_context.py
async def build_eval_context(request) -> object | None   # line 23 — getattr(request, "session") else get_session(request)
#   → finds the session this task cached on the request; returns None (PBAC fails OPEN) when there is none.

# Precedent (read, do not import): voice/handler.py:1080 _authenticate_from_protocol; :1127 handle_websocket
#   (WebSocketResponse(heartbeat=30.0, max_msg_size=..., protocols=[selected] or None)).
```

### Does NOT Exist
- ~~A shared function that extracts the `jwt` subprotocol token~~ — only private methods in `VoiceChatHandler` and `AudioFormWSHandler`; do NOT import them; write a private static helper here.
- ~~`TokenValidator` revocation / expiry re-check~~ — it only decodes the JWT; liveness comes from the navigator session.
- ~~A navigator_session call that re-validates an already-loaded session~~ — the watcher calls `request[SESSION_STORAGE].load_session(...)` directly.
- ~~`request.session` on a WebSocket request~~ — the auth middleware does not run there; the session lives in `request[SESSION_OBJECT]` after `get_session`.
- ~~`AuthenticatedUser.session_id`~~ — not a field.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/voice_ws.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/core/ws_auth.py#TokenValidator",
    "sym:packages/ai-parrot/src/parrot/core/ws_auth.py#TokenValidator.validate",
    "sym:packages/ai-parrot/src/parrot/core/ws_auth.py#AuthenticatedUser",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.get_bot",
    "sym:packages/ai-parrot/src/parrot/auth/agent_guard.py#AgentAccessDenied"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Never echo the token.** `WebSocketResponse(protocols=(JWT_SUBPROTOCOL,))` makes aiohttp select `jwt` from
  the client's offered list; pass the protocols tuple only when the client offered `jwt` (else `()`).
- Always `ws.prepare()` before rejecting, then `ws.close(code=..., message=...)`: a handshake refused at the HTTP
  level gives the browser no close code, and the front relies on 4401/4403/4404/4503.
- Order is binding: token → `get_session` → `bot_manager` → `get_bot(request=request)`. `get_bot` must never run
  without a loaded session (PBAC fails open).
- Binary frames before auth are dropped; the `auth` frame must arrive within `auth_timeout` (wall clock, not per frame).
- The watcher reads the **storage** (`load_session`), never `get_session` (cached). It never saves the session.
- Log user ids and agent ids only; never tokens or payloads.

### References in Codebase
- `packages/ai-parrot-integrations/src/parrot/voice/handler.py:1080-1240` — subprotocol parsing + frame loop.
- `packages/parrot-formdesigner/src/parrot_formdesigner/api/audio_ws.py:440-505` — first-frame auth with a timeout.

---

## Implementation Blueprint

### Steps (in order)
1. Write the module constants, `VoiceWSContext` and the `AuthenticatedVoiceWS` skeleton below — *why*: TASK-5916/5917
   subclass it and use `send_error`, `_send_frame` and the `WS_CLOSE_*` names verbatim.
2. Implement `_authenticate` (subprotocol token, else first `auth` frame within `auth_timeout`) — *why*: AC7 step 1.
3. Implement `handle` in the fixed order with the close codes — *why*: fail closed; PBAC needs the session first.
4. Implement `_watch_session` — *why*: owner decision 2026-12-02 (logout closes open sockets), AC7.
5. Write `test_voice_ws_auth.py`; run the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py` (CREATE)
```python
"""Authenticated, agent-scoped voice WebSockets (FEAT-941).

Base class for ``/ws/transcribe/{agent_id}`` and ``/ws/speak/{agent_id}``: JWT from the ``jwt`` subprotocol (or a
first ``auth`` frame), navigator session loaded from the token payload, agent resolved with PBAC, and a watcher
that closes the socket when the session ends. Every step fails closed.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from typing import Any, Dict, Optional

from aiohttp import WSMsgType, web
from navconfig.logging import logging
from navigator_session import get_session
from navigator_session.conf import SESSION_STORAGE
from pydantic import BaseModel, ConfigDict

from parrot.auth.agent_guard import AgentAccessDenied
from parrot.core.ws_auth import AuthenticatedUser, TokenValidator

JWT_SUBPROTOCOL: str = "jwt"
WS_CLOSE_BAD_REQUEST, WS_CLOSE_UNAUTHORIZED, WS_CLOSE_FORBIDDEN, WS_CLOSE_NOT_FOUND, WS_CLOSE_UNAVAILABLE = (
    4400, 4401, 4403, 4404, 4503,
)


class VoiceWSContext(BaseModel):
    """What a voice socket knows after the handshake."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    ws: Any  # aiohttp WebSocketResponse
    user: Any  # parrot.core.ws_auth.AuthenticatedUser
    agent: Any  # AbstractBot
    agent_id: str
    session_id: str  # uuid4 per connection


class AuthenticatedVoiceWS:
    """Base for agent-scoped voice WebSockets (see spec §3 Module 3 for the step order)."""

    _logger_name: str = "Parrot.AuthenticatedVoiceWS"

    def __init__(
        self, *, token_validator: Optional[TokenValidator] = None, auth_timeout: float = 10.0,
        max_msg_size: int = 4 * 1024 * 1024, session_recheck_interval: float = 30.0,
    ) -> None:
        """``token_validator`` defaults to ``TokenValidator(allow_anonymous=False)``; interval <= 0 disables the watcher."""
        self.token_validator = token_validator or TokenValidator(allow_anonymous=False)
        self.auth_timeout = auth_timeout
        self.max_msg_size = max_msg_size
        self.session_recheck_interval = session_recheck_interval
        self.logger = logging.getLogger(self._logger_name)

    async def handle(self, request: web.Request) -> web.WebSocketResponse:
        """aiohttp GET handler: auth, session, agent (PBAC), then ``serve`` alongside the session watcher."""
        token = self._protocol_token(request)
        ws = web.WebSocketResponse(
            heartbeat=30.0, max_msg_size=self.max_msg_size, protocols=(JWT_SUBPROTOCOL,) if token else ()
        )
        await ws.prepare(request)
        watcher: Optional[asyncio.Task] = None
        try:
            # FILL IN: steps 1-3 in this exact order, each closing with its code and returning ws:
            #   user = await self._authenticate(ws, token) → None: WS_CLOSE_UNAUTHORIZED;
            #   session = await get_session(request, user.raw_payload, new=False) (any Exception → None) → None: 4401;
            #   manager = request.app.get("bot_manager") → None: WS_CLOSE_UNAVAILABLE;
            #   agent = await manager.get_bot(agent_id, request=request): AgentAccessDenied → WS_CLOSE_FORBIDDEN,
            #   None → WS_CLOSE_NOT_FOUND — bounded by AC7 and the fail-closed rule above.
            # FILL IN: build ctx (session_id=str(uuid.uuid4())), send {"type": "connected", "session_id", "authenticated":
            #   True} and {"type": "auth_success", "user": {"user_id", "username"}}; start the watcher when
            #   session_recheck_interval > 0; then `await self.serve(ctx)`.
            pass
        finally:
            if watcher is not None:
                watcher.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await watcher
            if not ws.closed:
                await ws.close()
        return ws
```

### `voice_ws.py` (CREATE, continued — append inside `class AuthenticatedVoiceWS`, below `handle`)
```python
    async def serve(self, ctx: VoiceWSContext) -> None:
        """Subclass hook: the message loop (``ping`` → ``pong`` is handled by the subclasses' loops)."""
        raise NotImplementedError("AuthenticatedVoiceWS subclasses implement serve()")

    async def send_error(self, ws: Any, code: str, message: str, **extra: Any) -> None:
        """Send ``{"type": "error", "code", "message", **extra}``; never raises on a closed socket."""
        await self._send_frame(ws, {"type": "error", "code": code, "message": message, **extra})

    async def _send_frame(self, ws: Any, payload: Dict[str, Any]) -> bool:
        """Send one JSON frame; return False (never raise) when the socket is already closed."""
        if ws.closed:
            return False
        try:
            await ws.send_json(payload)
        except (ConnectionResetError, RuntimeError):
            return False
        return True

    @staticmethod
    def _protocol_token(request: web.Request) -> Optional[str]:
        """Return the token from ``Sec-WebSocket-Protocol: jwt, <token>``, or None."""
        parts = [p.strip() for p in request.headers.get("Sec-WebSocket-Protocol", "").split(",") if p.strip()]
        if JWT_SUBPROTOCOL not in parts:
            return None
        rest = [p for p in parts if p != JWT_SUBPROTOCOL]
        return rest[0] if rest else None

    async def _authenticate(self, ws: web.WebSocketResponse, token: Optional[str]) -> Optional[AuthenticatedUser]:
        """Validate the subprotocol token, else wait up to ``auth_timeout`` for a ``{"type":"auth","token"}`` frame."""
        if token:
            return await self.token_validator.validate(token)
        # FILL IN: loop on ws.receive() with the REMAINING time of one auth_timeout deadline (loop.time());
        #   drop BINARY frames; a TEXT frame that is not JSON or not type "auth" → return None; CLOSE/ERROR or
        #   timeout → None; on an "auth" frame return await self.token_validator.validate(str(data.get("token", ""))).
        return None

    async def _watch_session(self, request: web.Request, ws: web.WebSocketResponse, user: AuthenticatedUser) -> None:
        """Close the socket with 4401 ``session_expired`` once the navigator session is gone (logout or expiry)."""
        while not ws.closed:
            await asyncio.sleep(self.session_recheck_interval)
            # FILL IN: storage = request.get(SESSION_STORAGE); session = await storage.load_session(request=request,
            #   userdata=user.raw_payload, new=False, ignore_cookie=True) — missing storage or any Exception → None;
            #   None → self.logger.info(user_id only) and await ws.close(code=WS_CLOSE_UNAUTHORIZED,
            #   message=b"session_expired"); return — bounded by AC7 (fail closed, never save the session).
```
**Why this shape**: the step order and close codes are the spec decision `voice-ws-session-from-jwt`; `_send_frame`
is the one place that tolerates a vanished client, so subclasses never crash their worker tasks on a closed
socket. `json` is imported for the FILL IN in `_authenticate`. Keep `serve` raising: a subclass that forgets to
override it must fail loudly in tests, not serve an empty loop.

### `packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py` (CREATE)
```python
"""AuthenticatedVoiceWS handshake, fail-closed paths and session re-check (FEAT-941, AC7)."""
from __future__ import annotations

import asyncio

import pytest
from aiohttp import WSMsgType, web
from navigator_session.conf import SESSION_STORAGE

from parrot.auth.agent_guard import AgentAccessDenied
from parrot.core.ws_auth import TokenValidator
from parrot.handlers import voice_ws
from parrot.handlers.voice_ws import AuthenticatedVoiceWS, VoiceWSContext


class _PingWS(AuthenticatedVoiceWS):
    """Minimal subclass: answers ping with pong."""

    async def serve(self, ctx: VoiceWSContext) -> None:
        async for msg in ctx.ws:
            if msg.type == WSMsgType.TEXT and msg.json().get("type") == "ping":
                await ctx.ws.send_json({"type": "pong"})


def _validator() -> TokenValidator:
    return TokenValidator(validator_func=lambda t: {"user_id": "u1", "username": "ana"} if t == "good" else None)


# FILL IN: fixtures — a fake BotManager (get_bot returns an object / None / raises AgentAccessDenied("bot") and
#   records whether it was called), a fake storage with load_session(...) returning a session or None, an aiohttp
#   middleware that sets request[SESSION_STORAGE] = storage, and an app factory mounting _PingWS(...).handle at
#   "/ws/test/{agent_id}"; monkeypatch voice_ws.get_session (module attribute) per test.

# FILL IN: tests (use aiohttp_client; client.ws_connect(path, protocols=("jwt", "good"))):
#   test_voice_ws_subprotocol_echoes_jwt_only — ws.protocol == "jwt"; the response header never holds "good".
#   test_voice_ws_first_message_auth_and_timeout — {"type":"auth","token":"good"} → "connected" then "auth_success";
#     auth_timeout=0.2 and no frame → close code 4401; a binary frame before auth is ignored.
#   test_voice_ws_fail_closed — invalid token → 4401; get_session None → 4401 AND get_bot never called;
#     get_session raising RuntimeError → 4401; AgentAccessDenied → 4403; get_bot None → 4404; no "bot_manager" → 4503.
#   test_voice_ws_session_recheck_closes_on_logout — session_recheck_interval=0.05: load_session → None (and raising)
#     closes with 4401 and close message "session_expired"; a live session keeps ping/pong working after 0.2 s;
#     interval 0 → load_session never called.
```
**Why**: a real `TokenValidator` with `validator_func` avoids patching JWT internals; patching the module
attribute `voice_ws.get_session` is the seam because `voice_ws` imports the name at module level.

### FILL IN checklist
- [ ] `handle` — steps 1-3 order, close codes, frames, watcher start; AC7
- [ ] `_authenticate` — deadline loop, binary drop; AC7
- [ ] `_watch_session` — storage read, fail closed, no save; AC7
- [ ] Test fixtures and the four tests; AC7

---

## Acceptance Criteria

- [ ] AC7: the handshake echoes only `jwt`; invalid token, missing session or auth timeout → close 4401; PBAC denial → 4403; unknown agent → 4404; missing `bot_manager` → 4503; an open socket whose navigator session disappears is closed with 4401 `session_expired` within `session_recheck_interval`.
- [ ] `get_bot` is never called when the session could not be loaded (test asserts it).
- [ ] `ruff check packages/ai-parrot-server/src/parrot/handlers/voice_ws.py packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py` clean.
- [ ] `from parrot.handlers.voice_ws import AuthenticatedVoiceWS, VoiceWSContext, JWT_SUBPROTOCOL, WS_CLOSE_UNAUTHORIZED` works.

---

## Validation Commands
- `pytest packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py -q`

---

## Test Specification

`test_voice_ws_subprotocol_echoes_jwt_only`, `test_voice_ws_first_message_auth_and_timeout`,
`test_voice_ws_fail_closed`, `test_voice_ws_session_recheck_closes_on_logout` — aiohttp test client
(`aiohttp_client`, pytest-aiohttp 1.1.1, `asyncio_mode = "auto"` in packages/ai-parrot-server/pyproject.toml).
No real JWT backend, Redis or bot: `TokenValidator(validator_func=...)`, a fake storage, a fake manager.

---

## Agent Instructions

When you pick up this task:
1. **Work in the feature worktree** (`parrot sdd worktree ensure --slug voice-speak-transcribe-endpoints --feature-id FEAT-941`)
2. **Read the spec** (§2 Overview point 2, §3 Module 3, §7 Known Risks)
3. **Check dependencies** — none
4. **Verify the Codebase Contract**; fix a stale entry here first
5. **Update status** → `"in-progress"` in `sdd/tasks/index/voice-speak-transcribe-endpoints.json`; commit only that file
6. **Implement** from the blueprint; complete every `# FILL IN:`; never change a fixed signature or name
7. **Verify** — Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src`
8. **Commit the code** — the two files above only
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5914 voice-speak-transcribe-endpoints verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-5914
- Feature: voice-speak-transcribe-endpoints
- Implementation SHA: 2dc98236ac193d9b3cb04d5a5a0cc8883cf758c8
- Closed at (UTC): 2026-12-02T23:01:57+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | AuthenticatedVoiceWS delivered as specified; no corrections. Merge-tier: 52 passed. |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 422.2s · Tokens: n/a |
