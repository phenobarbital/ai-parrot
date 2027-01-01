# TASK-7041: WebSocket MCP client session — host-only URL and error types in logs

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:b1f6d281e039`

---

## Context

Ledger `issue:b1f6d281e039` (and the WebSocket part of `issue:ef0bd477f89f`): the client session
`WebSocketMCPSession` in `packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py`
logs the full URL on success (line 357) and the exception object on failure (lines 374, 386, 394,
429, 431), and copies the exception text into the `MCPConnectionError` message (line 377). A
user-supplied WebSocket URL can carry credentials in its userinfo or query, and a transport error
can quote the URL or a header. Verified still present on `dev` by running the session against a
fake `ClientSession`: both the success line and the failure line contained the secret.

Implements spec §3 Module 12.

---

## Scope

**Ladder**: R6 · single changes at existing log sites (`websocket.py:357-431`) · est. 9 LOC

- `WebSocketMCPSession.connect`: log the server name and the URL host only on success; log the
  server name and `type(e).__name__` on failure; raise `MCPConnectionError` with the type name and
  `from e`.
- `WebSocketMCPSession._receive_messages` and `_handle_message`: log exception types only.
- Create `packages/ai-parrot-server/tests/mcp/test_websocket_session_log_redaction.py`.

**NOT in scope**:
- `WebSocketMCPServer` and `WebSocketConnection` (the server side, lines 22-289).
- `PUBLIC_ONLY_ATTR` and the `guarded_session()` choice (line 323): unchanged.
- The `RuntimeError(f"MCP error: ...")` built from a JSON-RPC error (line 410): it is an exception,
  not a log line; `MCPToolProxy` redacts it (TASK-7040).
- The `"Session ID: %s"` info line (line 423).
- `sse.py` (TASK-7042).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py` | MODIFY | Redact seven log/raise sites of `WebSocketMCPSession` |
| `packages/ai-parrot-server/tests/mcp/test_websocket_session_log_redaction.py` | CREATE | Redaction tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from urllib.parse import urlparse  # stdlib — NOT yet imported in websocket.py (imports are lines 1-15); add it
from parrot.mcp.client import MCPClientConfig, MCPConnectionError  # verified: websocket.py:14
from parrot.mcp.transports import websocket as ws_module  # module under test
from parrot.mcp.transports.websocket import WebSocketMCPSession  # verified: websocket.py:291
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py
from aiohttp import web, WSMsgType, ClientSession, ClientWebSocketResponse  # line 8 — `ClientSession` is a
#   module global: tests replace it with monkeypatch.setattr(ws_module, "ClientSession", lambda: fake)
PUBLIC_ONLY_ATTR = "_public_only_destination"  # line 18
class WebSocketMCPSession:  # line 291
    def __init__(self, config: MCPClientConfig, logger):  # line 302
    async def connect(self):  # line 315
        #   self._session = guarded_session() if public_only else ClientSession()          (line 323)
        #   self._websocket = await self._session.ws_connect(url, params=params, headers=headers)   (lines 351-355)
        #   self.logger.info("Connected to WebSocket MCP server: %s", url)                  (line 357)
        #   self._receiver_task = asyncio.create_task(self._receive_messages())             (line 363)
        #   await asyncio.sleep(0.1) ; await self._initialize_session()                     (lines 366-369)
        #   except Exception as e:                                                          (lines 373-377)
        #       self.logger.error("Failed to connect to WebSocket MCP server: %s", e)
        #       self._connected = False
        #       await self.disconnect()
        #       raise MCPConnectionError(f"WebSocket connection failed: {e}")
    async def _receive_messages(self):  # line 379
        #       self.logger.error("WebSocket error: %s", self._websocket.exception())       (line 386)
        #       self.logger.error("Error in message receiver: %s", e)                       (line 394)
    async def _handle_message(self, message_data: str):  # line 398
        #       self.logger.error("Invalid JSON from server: %s", e)                        (line 429)
        #       self.logger.error("Error handling message: %s", e)                          (line 431)
    async def _initialize_session(self):  # line 433
    async def disconnect(self):  # line 535 — closes the websocket and the aiohttp session, logs "Disconnected from WebSocket MCP server"
```

### Does NOT Exist
- ~~`parrot.mcp.transports.websocket.redact_url()`~~ — no helper exists; use `urlparse(url).hostname` inline
- ~~`WebSocketMCPSession.url`~~ — the URL is `self.config.url`
- ~~`MCPClientConfig.host`~~ for a websocket config — only `url`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/mcp/test_websocket_session_log_redaction.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py#WebSocketMCPSession.connect",
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py#WebSocketMCPSession._receive_messages",
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py#WebSocketMCPSession._handle_message"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Rule: server name, `type(exc).__name__`, host only for a URL. Never `%s` of an exception object
  or of the URL. Never `exc_info=True`.
- `urlparse(url).hostname` drops scheme, userinfo, port, path and query.
- Add `from e` to the re-raise so the original stays reachable as `__cause__`.
- Do not reformat the file (it has trailing whitespace on some lines); change only the lines listed.

### References in Codebase
- `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py:334-344` — the redaction style to copy

---

## Implementation Blueprint

### Steps (in order)
1. Add the `urlparse` import and edit the seven sites — *why*: they are the fix.
2. Create the test file — *why*: pins the redaction for the success and the failure paths.
3. Run the Validation Command and `ruff check` on both files — *why*: the merge gate runs both.

### `packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py` (MODIFY)
```python
# Add to the imports (after `from dataclasses import dataclass`, websocket.py:7):
from urllib.parse import urlparse

# Each anchor below occurs once (verified with grep -c -F '<anchor>' on the file).
# websocket.py:357 — REPLACE `self.logger.info("Connected to WebSocket MCP server: %s", url)` with:
            self.logger.info(
                "Connected to WebSocket MCP server %s on host %s", self.config.name, urlparse(url).hostname
            )

# websocket.py:374 — REPLACE `self.logger.error("Failed to connect to WebSocket MCP server: %s", e)` with:
            self.logger.error(
                "Failed to connect to WebSocket MCP server %s: %s", self.config.name, type(e).__name__
            )

# websocket.py:377 — REPLACE `raise MCPConnectionError(f"WebSocket connection failed: {e}")` with:
            raise MCPConnectionError(f"WebSocket connection failed: {type(e).__name__}") from e

# websocket.py:386 — REPLACE `self.logger.error("WebSocket error: %s", self._websocket.exception())` with:
                    self.logger.error("WebSocket error: %s", type(self._websocket.exception()).__name__)

# websocket.py:394 — REPLACE `self.logger.error("Error in message receiver: %s", e)` with:
            self.logger.error("Error in message receiver: %s", type(e).__name__)

# websocket.py:429 — REPLACE `self.logger.error("Invalid JSON from server: %s", e)` with:
            self.logger.error("Invalid JSON from server: %s", type(e).__name__)

# websocket.py:431 — REPLACE `self.logger.error("Error handling message: %s", e)` with:
            self.logger.error("Error handling message: %s", type(e).__name__)
```
**Why**: the call shapes stay; only the values that carried the URL or remote text change.

### `packages/ai-parrot-server/tests/mcp/test_websocket_session_log_redaction.py` (CREATE)
```python
"""WebSocketMCPSession logs the URL host and error types only (issue:b1f6d281e039)."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from parrot.mcp.client import MCPClientConfig, MCPConnectionError
from parrot.mcp.transports import websocket as ws_module
from parrot.mcp.transports.websocket import WebSocketMCPSession

SECRET = "TOKEN-SIMULATED"
URL = f"wss://user:{SECRET}@ws.example/mcp?key={SECRET}"


class _Socket:
    """A websocket that yields no messages."""

    closed = False

    def __aiter__(self) -> "_Socket":
        return self

    async def __anext__(self) -> Any:
        raise StopAsyncIteration

    async def close(self) -> None:
        self.closed = True

    async def send_str(self, data: str) -> None:
        return None


class _Http:
    """Stand-in for aiohttp.ClientSession."""

    def __init__(self, error: BaseException | None = None) -> None:
        self.error = error
        self.closed = False

    async def ws_connect(self, url: str, **kwargs: Any) -> _Socket:
        if self.error is not None:
            raise self.error
        return _Socket()

    async def close(self) -> None:
        self.closed = True


def _session(monkeypatch: pytest.MonkeyPatch, error: BaseException | None = None) -> tuple[WebSocketMCPSession, _Http]:
    http = _Http(error)
    monkeypatch.setattr(ws_module, "ClientSession", lambda: http)
    config = MCPClientConfig(name="weather", url=URL, transport="websocket")
    return WebSocketMCPSession(config, logging.getLogger("MCPClient.weather")), http


async def test_connect_failure_logs_and_raises_type_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A failed connect names the server and the error type; the session is closed."""
    caplog.set_level(logging.DEBUG)
    original = RuntimeError(SECRET)
    session, http = _session(monkeypatch, original)
    with pytest.raises(MCPConnectionError) as raised:
        await session.connect()
    assert SECRET not in str(raised.value) and "RuntimeError" in str(raised.value)
    assert raised.value.__cause__ is original
    assert SECRET not in caplog.text
    assert "weather" in caplog.text and "RuntimeError" in caplog.text
    assert http.closed is True


async def test_successful_connect_logs_host_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The success line shows the host, not the userinfo, path or query."""
    caplog.set_level(logging.DEBUG)
    session, _ = _session(monkeypatch)

    async def initialize() -> None:
        return None

    monkeypatch.setattr(session, "_initialize_session", initialize)
    await session.connect()
    # FILL IN: feed one malformed frame through `await session._handle_message("{not json " + SECRET)`,
    #   then `await session.disconnect()`; assert SECRET not in caplog.text, "ws.example" in caplog.text
    #   and "JSONDecodeError" in caplog.text — bounded by AC19
```
**Why this shape**: the set-up was run against `dev` while this task was written; today both
tests fail only on the `SECRET`/`__cause__` assertions. `connect` sleeps 0.1 s before
initializing; that is real time and acceptable.

### FILL IN checklist
- [ ] `test_successful_connect_logs_host_only` — the malformed-frame call, the disconnect and the three assertions; bounded by AC19

---

## Acceptance Criteria

Covers: AC19

- [ ] No log call of `WebSocketMCPSession` passes an exception object or the URL
- [ ] `MCPConnectionError` raised by `connect` has no exception text and keeps `__cause__`
- [ ] Both tests pass
- [ ] `ruff check` is clean on both files (pre-existing findings in untouched lines excepted — report them, do not fix them)

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/mcp/test_websocket_session_log_redaction.py -q`

---

## Test Specification

The blueprint block is the test specification: two tests.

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
   (in a worktree prefix with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7041 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
