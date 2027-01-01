# TASK-7042: SSE client session and DELETE mcp-servers — no remote error text, payload or full URL in logs

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-7036
**Assigned-to**: unassigned
**Discovered-from**: `issue:ef0bd477f89f`

---

## Context

Ledger `issue:ef0bd477f89f`: server-side MCP code still logs or returns raw remote error text,
which can quote a URL, a header or a token. Verified on `dev`:

- **Already fixed** — `MCPHelperHandler.post` answers activation failures with a generic message
  and logs `type(exc).__name__` (`packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py:334-344`,
  commit `82d5f277a2`; pinned by `test_post_connection_error_is_not_echoed`).
- **Still present** — `SseMCPSession` (`packages/ai-parrot-server/src/parrot/mcp/transports/sse.py`)
  redacts only when the config is marked public-only. Otherwise it logs the full events URL
  (line 328), the SSE error payload (line 347), the connection event payload (line 352) and the
  exception text (lines 359, 364), and it copies the exception text into the
  `MCPConnectionError` message (line 318).
- **Still present** — `MCPServerItemHandler.delete` logs the exception object at
  `mcp_helper.py:469-473`, `483-487` and `495-499`.

The WebSocket session is TASK-7041; `MCPToolProxy` and the rate-limit log are TASK-7040.

Implements spec §3 Module 13.

Line numbers in this file are those of `origin/dev` `24c1eed180`. The tasks this one depends on shift
them: locate every edit by the quoted anchor text and re-run the `grep -c` given with it.

---

## Scope

**Ladder**: R6 · single changes at existing log sites (`sse.py:318-364`, `mcp_helper.py:469-499`) · est. 14 LOC

- `SseMCPSession`: always log like the public-only branch does — exception type only, no event
  payload, host only for the events URL; the `MCPConnectionError` message carries the exception
  type, with the original chained as `__cause__`.
- `MCPServerItemHandler.delete`: the three log calls pass `type(exc).__name__`.
- Tests: a new SSE session test file and one test added to the existing DELETE unit tests.

**NOT in scope**:
- `SseMCPServer` (the server side of the transport, lines 21-262 of `sse.py`).
- `WebSocketMCPSession` (TASK-7041). `http.py`, `stdio.py`, `unix.py`.
- Any behaviour change of DELETE (name resolution, authorization): other tasks own those.
- `MCPHelperHandler.post`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/mcp/transports/sse.py` | MODIFY | Redact six log/raise sites of `SseMCPSession` |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | Three log calls of `MCPServerItemHandler.delete` |
| `packages/ai-parrot-server/tests/mcp/test_sse_session_log_redaction.py` | CREATE | SSE session redaction tests |
| `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` | MODIFY | One DELETE log-redaction test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from urllib.parse import urlparse  # stdlib — NOT yet imported in sse.py (imports are lines 1-15); add it
from parrot.mcp.client import MCPClientConfig, MCPConnectionError  # verified: sse.py:12
from parrot.mcp.transports import sse as sse_module  # module under test
from parrot.mcp.transports.sse import SseMCPSession  # verified: sse.py:264
from parrot.handlers.mcp_helper import MCPServerItemHandler  # verified: mcp_helper.py:440 (already imported by the unit test, line 11-16)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/mcp/transports/sse.py
from aiohttp_sse_client import client as sse_client  # line 8 — tests patch `sse_module.sse_client.EventSource`
from parrot.mcp.transports.websocket import PUBLIC_ONLY_ATTR  # line 14
class SseMCPSession(HttpMCPSession):  # line 264
    def __init__(self, config: MCPClientConfig, logger):  # line 267 — sets self._sse_task, self._session_id, self._sse_ready (asyncio.Event)
    async def connect(self):  # line 273; its last handler (lines 316-318):
        #     except Exception as e:
        #         await self.disconnect()
        #         raise MCPConnectionError(f"SSE connection failed: {e}") from e
    async def _listen_sse(self):  # line 320
        #     events_url = self.config.events_path or self.config.url            (lines 322-324)
        #     public_only = getattr(self.config, PUBLIC_ONLY_ATTR, False)        (line 326)
        #     if not public_only:
        #         self.logger.debug("Connecting to SSE endpoint: %s", events_url)  (lines 327-328)
        #     ...
        #     if event.type == 'error':
        #         if public_only:
        #             self.logger.error("SSE stream reported an error")            (lines 343-347)
        #         else:
        #             self.logger.error("SSE Error: %s", event.data)
        #         continue
        #     if event.type == 'connection':
        #         if not public_only:
        #             self.logger.debug("SSE Connection event: %s", event.data)    (lines 350-353)
        #         continue
        #     ...
        #     except Exception as e:
        #         self.logger.error("Error processing SSE event: %s", type(e).__name__ if public_only else e)   (line 359)
        #     ...
        #     except Exception as e:
        #         self.logger.error("SSE connection error: %s", type(e).__name__ if public_only else e)         (line 364)
    async def disconnect(self):  # line 379

# packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py
logger = logging.getLogger(__name__)  # line 54 — module-level; tests patch "parrot.handlers.mcp_helper.logger"
class MCPServerItemHandler(BaseView):  # line 440
    async def delete(self) -> web.Response:  # line 447 — three best-effort steps, each with its own except:
        #   logger.warning("Failed to remove MCP server '%s' from ToolManager: %s", server_name, exc)   (lines 469-473)
        #   logger.error("Failed to soft-delete MCP config for '%s': %s", server_name, exc)             (lines 483-487)
        #   logger.debug("Vault cleanup for '%s': %s", vault_name, exc)                                 (lines 495-499)

# packages/ai-parrot/tests/unit/test_mcp_helper_handler.py
def _make_mock_request(method="GET", match_info=None, body=None, session=None) -> MagicMock:  # line 24
def _make_handler(handler_cls, request, session_data=None) -> MagicMock:  # line 60
class TestMCPServerItemHandlerDelete:  # line 417 — tests call `await MCPServerItemHandler.delete(handler)` with
    #   patch("parrot.handlers.mcp_helper._get_tool_manager", new_callable=AsyncMock),
    #   patch("parrot.handlers.mcp_helper.MCPPersistenceService"),
    #   patch("parrot.handlers.mcp_helper.delete_vault_credential", new_callable=AsyncMock)
class TestFactoryMap:  # line 508
```

### Does NOT Exist
- ~~`parrot.mcp.transports.sse.redact()` / `safe_url()`~~ — no helper exists; use `urlparse(url).hostname` inline
- ~~`SseMCPSession.logger.exception(...)` calls~~ — there are none; do not add any (a traceback prints the exception text)
- ~~`MCPServerItemHandler.logger`~~ — the handler uses the module-level `logger`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/mcp/transports/sse.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/mcp/test_sse_session_log_redaction.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_mcp_helper_handler.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/sse.py#SseMCPSession.connect",
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/sse.py#SseMCPSession._listen_sse",
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py#MCPServerItemHandler.delete",
    "sym:packages/ai-parrot/tests/unit/test_mcp_helper_handler.py#TestMCPServerItemHandlerDelete"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Rule for every log line in this task: server or session name, `type(exc).__name__`, host only for
  a URL. Never `%s` of an exception object, an event payload or a full URL. Never `exc_info=True`.
- Keep `from e` on the re-raise: the original exception stays reachable as `__cause__` for a
  debugger, it is just not copied into the message.
- `public_only` is still read in `_listen_sse` for the guarded session (line 332); only the
  logging stops depending on it.
- Do not reformat `sse.py` (it has trailing whitespace on some lines); change only the lines listed.

### References in Codebase
- `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py:334-344` — the redaction style to copy
- `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py:1301-1319` — an existing "secret not in logs" test

---

## Implementation Blueprint

### Steps (in order)
1. Edit the six sites in `sse.py` — *why*: they log or re-raise remote text for every non-public-only config.
2. Edit the three log calls in `mcp_helper.py` — *why*: same rule for the DELETE handler.
3. Create the SSE test file; add the DELETE test — *why*: each redaction is pinned by a test.
4. Run the Validation Commands and `ruff check` on the four files — *why*: the merge gate runs both.

### `packages/ai-parrot-server/src/parrot/mcp/transports/sse.py` (MODIFY)
```python
# Add to the imports (after `from typing import Dict, Any, Optional`, sse.py:6):
from urllib.parse import urlparse

# occurrences: 1 (verified: grep -c -F 'raise MCPConnectionError(f"SSE connection failed: {e}") from e' .../sse.py) — sse.py:318
            raise MCPConnectionError(f"SSE connection failed: {type(e).__name__}") from e

# occurrences: 1 (verified: grep -c -F 'self.logger.debug("Connecting to SSE endpoint: %s", events_url)' .../sse.py) — sse.py:327-328
# REPLACE the two lines `if not public_only:` + that debug call with one unconditional call:
        self.logger.debug("Connecting to SSE endpoint on host %s", urlparse(events_url).hostname)

# occurrences: 1 (verified: grep -c -F 'self.logger.error("SSE Error: %s", event.data)' .../sse.py) — sse.py:343-348
# REPLACE the whole `if public_only: ... else: ...` pair inside `if event.type == 'error':` with:
                            self.logger.error("SSE stream reported an error")
                            continue

# occurrences: 1 (verified: grep -c -F 'self.logger.debug("SSE Connection event: %s", event.data)' .../sse.py) — sse.py:350-353
# REPLACE the `if not public_only:` + debug call inside `if event.type == 'connection':` with:
                            self.logger.debug("SSE connection event received")
                            continue

# occurrences: 2 (verified: grep -c -F 'type(e).__name__ if public_only else e' .../sse.py) — sse.py:359 and sse.py:364
# The anchor is ambiguous by design: change BOTH. Line 359 is
#   `self.logger.error("Error processing SSE event: %s", type(e).__name__ if public_only else e)`
# and line 364 is
#   `self.logger.error("SSE connection error: %s", type(e).__name__ if public_only else e)`.
# In each, replace the second argument with `type(e).__name__`.
```
**Why**: the public-only branches already show the safe wording; this makes them the only
behaviour. `urlparse(...).hostname` drops userinfo, path and query.

### `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` (MODIFY)
```python
# occurrences: 1 each (verified: grep -c -F '"Failed to remove MCP server' / '"Failed to soft-delete MCP config' /
#   '"Vault cleanup for' packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py)
# In MCPServerItemHandler.delete, in each of the three logging calls (mcp_helper.py:469-473, 483-487, 495-499)
# REPLACE the last argument line `                exc,` with:
                type(exc).__name__,
```
**Why**: same rule as `post`. These are the only three `exc,` argument lines inside `delete`;
confirm with `grep -n '^ *exc,$' packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py`
(expected: exactly three hits, all inside `delete`; on dev they sit between lines 447 and 500, and
TASK-7035 rewrote the method around them, so go by the three message strings, not by line number).
If TASK-7035 left any other log call of `delete` that passes `exc`, give it the same treatment.

### `packages/ai-parrot-server/tests/mcp/test_sse_session_log_redaction.py` (CREATE)
```python
"""SseMCPSession never logs remote error text, event payloads or the full events URL."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pytest

from parrot.mcp.client import MCPClientConfig, MCPConnectionError
from parrot.mcp.transports import sse as sse_module
from parrot.mcp.transports.sse import SseMCPSession

SECRET = "TOKEN-SIMULATED"
URL = f"https://user:{SECRET}@events.example/sse?key={SECRET}"


def _session() -> SseMCPSession:
    config = MCPClientConfig(name="weather", url=URL, transport="sse")
    return SseMCPSession(config, logging.getLogger("MCPClient.weather"))


class _Source:
    """Stand-in for aiohttp_sse_client's EventSource."""

    def __init__(self, events: list[Any] | None = None, error: BaseException | None = None) -> None:
        self.events = events or []
        self.error = error

    async def __aenter__(self) -> "_Source":
        if self.error is not None:
            raise self.error
        return self

    async def __aexit__(self, *exc_info: Any) -> bool:
        return False

    def __aiter__(self) -> Any:
        return self._iterate()

    async def _iterate(self) -> Any:
        for event in self.events:
            yield event


async def test_connect_failure_message_has_type_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The MCPConnectionError names the error type; the original stays as its cause."""
    caplog.set_level(logging.DEBUG)
    session = _session()
    original = RuntimeError(SECRET)

    async def listen() -> None:
        session._sse_ready.set()

    async def initialize() -> None:
        raise original

    monkeypatch.setattr(session, "_listen_sse", listen)
    monkeypatch.setattr(session, "_initialize_session", initialize)
    with pytest.raises(MCPConnectionError) as raised:
        await session.connect()
    assert SECRET not in str(raised.value) and "RuntimeError" in str(raised.value)
    assert raised.value.__cause__ is original
    assert SECRET not in caplog.text


@pytest.mark.parametrize("kind", ["enter", "events"])
async def test_listener_logs_no_payload_and_host_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, kind: str
) -> None:
    """A failing stream and error/connection events are logged without their text or the full URL."""
    caplog.set_level(logging.DEBUG)
    session = _session()
    if kind == "enter":
        source = _Source(error=RuntimeError(SECRET))
    else:
        source = _Source(
            events=[SimpleNamespace(type="error", data=SECRET), SimpleNamespace(type="connection", data=SECRET)]
        )
    monkeypatch.setattr(sse_module.sse_client, "EventSource", lambda *args, **kwargs: source)
    await session._listen_sse()
    assert SECRET not in caplog.text
    assert "events.example" in caplog.text
    # FILL IN: for kind == "enter" also assert "RuntimeError" in caplog.text; for kind == "events"
    #   assert "SSE stream reported an error" in caplog.text — bounded by AC17
```
**Why this shape**: both tests were run against `dev` while this task was written: the set-up
works and today they fail on exactly the `SECRET` assertions. `_listen_sse` swallows its own
errors, so it can be awaited directly.

### `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^class TestFactoryMap:' packages/ai-parrot/tests/unit/test_mcp_helper_handler.py)
# BEFORE — insert above the comment banner that precedes `class TestFactoryMap:` (verified: line 508),
# as the last method of class TestMCPServerItemHandlerDelete (4-space method indentation):

    @pytest.mark.asyncio
    async def test_delete_logs_error_types_only(self) -> None:
        """DELETE logs the type of each failure, never its text."""
        secret = "Bearer SIMULATED-REMOTE-SECRET"
        req = _make_mock_request(match_info={"agent_id": "a1", "server_name": "perplexity"})
        handler = _make_handler(MCPServerItemHandler, req)
        record = UserMCPServerConfig(
            server_name="perplexity",
            agent_id="a1",
            user_id="test-user-42",
            vault_credential_name="mcp_perplexity_a1",
        )

        with (
            patch("parrot.handlers.mcp_helper._get_tool_manager", new_callable=AsyncMock) as mock_tm,
            patch("parrot.handlers.mcp_helper._activation_scope", new_callable=AsyncMock, return_value=({}, "a1")),
            patch("parrot.handlers.mcp_helper.MCPPersistenceService") as mock_ps,
            patch(
                "parrot.handlers.mcp_helper.delete_vault_credential",
                new_callable=AsyncMock,
                side_effect=RuntimeError(secret),
            ),
            patch("parrot.handlers.mcp_helper.logger") as mock_logger,
        ):
            mock_tool_manager = MagicMock()
            mock_tool_manager.list_mcp_servers.return_value = ["perplexity"]
            mock_tool_manager.get_mcp_config.return_value = SimpleNamespace()
            mock_tool_manager.remove_mcp_server = AsyncMock(side_effect=RuntimeError(secret))
            mock_tm.return_value = mock_tool_manager
            mock_ps.return_value.load_user_mcp_configs = AsyncMock(return_value=[record])
            mock_ps.return_value.remove_user_mcp_config = AsyncMock(side_effect=RuntimeError(secret))

            response = await MCPServerItemHandler.delete(handler)

        assert response.status == 200
        logged = repr(mock_logger.mock_calls)
        assert secret not in logged
        # FILL IN: assert "RuntimeError" appears in `logged` at least three times (one per failed step:
        #   ToolManager removal, soft-delete, Vault cleanup) — bounded by AC18
```
**Why this set-up**: after TASK-7035 and TASK-7036, DELETE loads the caller's saved record
(`load_user_mcp_configs`), walks `tool_manager.list_mcp_servers()` synchronously (so the manager is a
`MagicMock` with an `AsyncMock` `remove_mcp_server`), and calls `_activation_scope`. The three DELETE
tests TASK-7035 updated in this class use the same doubles: copy their set-up if a name differs.
`UserMCPServerConfig` is imported at the top of the file by TASK-7035, `SimpleNamespace` and
`MagicMock` at lines 4-5.

**Why**: the module logger is patched, so the test does not depend on log propagation settings.
`repr` of the recorded calls contains every argument, including an exception object if one were
still passed.

### FILL IN checklist
- [ ] `test_sse_session_log_redaction.py::test_listener_logs_no_payload_and_host_only` — the per-kind positive assertions; bounded by AC17
- [ ] `test_mcp_helper_handler.py::test_delete_logs_error_types_only` — the positive assertions; bounded by AC18

---

## Acceptance Criteria

Covers: AC17, AC18

- [ ] No log call of `SseMCPSession` passes an exception object, an event payload or a full URL
- [ ] `MCPConnectionError` raised by `SseMCPSession.connect` has no exception text and keeps `__cause__`
- [ ] The three log calls of `MCPServerItemHandler.delete` pass `type(exc).__name__`
- [ ] `ruff check` is clean on the four files (pre-existing findings in untouched lines of `sse.py` excepted — report them, do not fix them)

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/mcp/test_sse_session_log_redaction.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_helper_handler.py -q`

---

## Test Specification

The blueprint blocks are the test specification: three SSE cases (one + two parametrized) and one
DELETE case. The existing tests of `test_mcp_helper_handler.py` must stay green.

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
9. **Close the task** with `parrot sdd task close TASK-7042 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
