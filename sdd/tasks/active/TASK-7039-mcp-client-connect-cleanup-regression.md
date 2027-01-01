# TASK-7039: Core regression tests for MCPClient.connect cleanup and log redaction

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:430b7cc2b487`
**Discovered-from**: `issue:9e9c7ea2105a`

---

## Context

Two ledger issues against `MCPClient.connect` are already fixed on `dev` by commit `82d5f277a2`
(HOTFIX-b49f3bc27d06-2):

- `issue:430b7cc2b487` — when `list_tools()` failed after the transport connected, the open
  session was never closed. `connect` now calls `_close_failed_session()`
  (`packages/ai-parrot/src/parrot/mcp/integration.py:439-454`).
- `issue:9e9c7ea2105a` — `MCPClient.connect` and `MCPToolManagerMixin.add_mcp_server` logged the
  remote exception text. Both now log the server name and `type(e).__name__` only
  (`integration.py:441`, `packages/ai-parrot/src/parrot/tools/mcp_mixin.py:171`).

The only tests that pin this behaviour live in the server package
(`packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py`:
`test_failed_list_tools_closes_session_once`, `test_remote_error_text_is_not_logged`). The fixed
code is in the core package, so this task adds a core-level regression test file that needs no
server harness. No production code changes.

Implements spec §3 Module 10.

---

## Scope

**Ladder**: R2 · reuses `MCPClient._close_failed_session` (verified: `packages/ai-parrot/src/parrot/mcp/integration.py:445`) · est. 0 LOC (tests only)

- Create `packages/ai-parrot/tests/mcp/test_mcp_client_connect_cleanup.py` with the tests listed
  in the blueprint.
- If a test fails against the current code, STOP and record it in the Completion Note: that means
  the fix regressed and the issue is not closable. Do not change production code in this task.

**NOT in scope**:
- Any edit under `packages/*/src/`.
- `MCPToolProxy` error text and the rate-limit log (TASK-7040).
- Server transports (TASK-7042, TASK-7041).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/mcp/test_mcp_client_connect_cleanup.py` | CREATE | Core regression tests for connect cleanup and log redaction |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.mcp import integration  # module: packages/ai-parrot/src/parrot/mcp/integration.py
from parrot.mcp.integration import MCPClient  # verified: integration.py:380
from parrot.mcp.client import MCPClientConfig  # verified: packages/ai-parrot/src/parrot/mcp/client.py:133 (integration imports it as MCPServerConfig, integration.py:27)
from parrot.tools.manager import ToolManager  # verified: used by packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py (ToolManager(include_search_tool=False))
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/mcp/integration.py
def _transport_session_cls(transport: str) -> type:  # line 57 — module-level; connect() calls
    #   `_transport_session_cls(transport)(self.config, self.logger)` (line 423). Patch this name on the
    #   module to inject a fake session class: monkeypatch.setattr(integration, "_transport_session_cls", lambda transport: factory)
class MCPClient:  # line 380
    def __init__(self, config: MCPServerConfig, tool_name_prefix: Optional[str] = None):  # line 383
        # self.logger = logging.getLogger(f"MCPClient.{config.name}")   (line 386)
        # self._session = None ; self._connected = False               (lines 387-388)
    @property
    def is_connected(self) -> bool:  # line 392
    async def connect(self):  # line 414 — on (Exception, asyncio.CancelledError): logs
        #   "Failed to connect to MCP server %s: %s" with (config.name, type(e).__name__), awaits
        #   self._close_failed_session(), re-raises the same exception object (lines 439-443)
    async def _close_failed_session(self) -> None:  # line 445 — sets self._session = None, awaits
        #   session.disconnect() once, swallows and debug-logs (type name only) a failure of that close
    async def disconnect(self):  # line 721 — returns immediately when not connected

# packages/ai-parrot/src/parrot/tools/mcp_mixin.py
class MCPToolManagerMixin:
    async def add_mcp_server(self, config, context=None) -> List[str]:  # line 57 — on failure logs
        #   "Failed to add MCP server %s: %s" with (config.name, type(e).__name__) (line 171) and re-raises
```

A config `MCPClientConfig(name="weather", url="https://example.org/mcp")` auto-detects the `http`
transport (`integration.py:403-408`), so the patched `_transport_session_cls` is called with `"http"`.

### Does NOT Exist
- ~~`MCPClient.close()`~~ — the method is `disconnect()`
- ~~`parrot.mcp.integration.MCPClient._transport`~~ — the session attribute is `_session`
- ~~a `harness` fixture in `packages/ai-parrot/tests/mcp/conftest.py`~~ — that fixture exists only in the server integration test; build the fake session locally
- ~~`fakeredis`~~ — not installed and not needed

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/mcp/test_mcp_client_connect_cleanup.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/mcp/integration.py#MCPClient.connect",
    "sym:packages/ai-parrot/src/parrot/mcp/integration.py#MCPClient._close_failed_session",
    "sym:packages/ai-parrot/src/parrot/tools/mcp_mixin.py#MCPToolManagerMixin.add_mcp_server"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `asyncio_mode = "auto"` is set for this package (`packages/ai-parrot/pyproject.toml:1119`): plain
  `async def test_...` functions run without a marker.
- The fake session is a `types.SimpleNamespace` of `unittest.mock.AsyncMock` objects; no network.
- Set `caplog.set_level(logging.DEBUG)` so debug lines are captured too.
- Use a recognisable secret string and assert it is absent from `caplog.text`.

### References in Codebase
- `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py:846-915` — the server-side versions of these tests
- `packages/ai-parrot/tests/test_mcp_rate_limit.py:97-102` — building an `MCPClient` in a core test

---

## Implementation Blueprint

### Steps (in order)
1. Create the test file from the block below — *why*: it is the whole deliverable.
2. Fill in the two `FILL IN` bodies — *why*: they are the assertions the acceptance criteria name.
3. Run the Validation Command — *why*: every test must pass against unchanged production code.

### `packages/ai-parrot/tests/mcp/test_mcp_client_connect_cleanup.py` (CREATE)
```python
"""Core regression tests: MCPClient.connect cleanup and log redaction.

Pins the fixes for issue:430b7cc2b487 and issue:9e9c7ea2105a (commit 82d5f277a2).
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from parrot.mcp import integration
from parrot.mcp.client import MCPClientConfig
from parrot.mcp.integration import MCPClient
from parrot.tools.manager import ToolManager

SECRET = "Bearer SIMULATED-REMOTE-SECRET"


def _config() -> MCPClientConfig:
    """A config whose transport auto-detects to ``http``."""
    return MCPClientConfig(name="weather", url="https://example.org/mcp")


def _install(monkeypatch: pytest.MonkeyPatch, error: BaseException, close_fails: bool = False) -> list[SimpleNamespace]:
    """Make every transport session fail tool discovery with *error*; return the sessions built."""
    built: list[SimpleNamespace] = []

    def factory(config: Any, logger: Any) -> SimpleNamespace:
        session = SimpleNamespace(
            connect=AsyncMock(),
            list_tools=AsyncMock(side_effect=error),
            call_tool=AsyncMock(),
            disconnect=AsyncMock(side_effect=OSError(SECRET) if close_fails else None),
        )
        built.append(session)
        return session

    monkeypatch.setattr(integration, "_transport_session_cls", lambda transport: factory)
    return built


@pytest.mark.parametrize("failure", [RuntimeError, asyncio.CancelledError])
@pytest.mark.parametrize("close_fails", [False, True])
async def test_failed_list_tools_closes_session_once(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: type[BaseException],
    close_fails: bool,
) -> None:
    """A discovery failure closes the open session once and re-raises the original error."""
    caplog.set_level(logging.DEBUG)
    error = failure(SECRET)
    built = _install(monkeypatch, error, close_fails)
    client = MCPClient(_config())
    with pytest.raises(failure) as raised:
        await client.connect()
    assert raised.value is error
    await client.disconnect()  # not connected: must not close a second time
    built[0].disconnect.assert_awaited_once()
    assert client._session is None and client.is_connected is False
    assert "Failed to connect to MCP server weather" in caplog.text
    assert failure.__name__ in caplog.text
    assert SECRET not in caplog.text


async def test_add_mcp_server_failure_logs_name_and_type_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ToolManager.add_mcp_server logs the server name and the error type, never the text."""
    caplog.set_level(logging.DEBUG)
    built = _install(monkeypatch, RuntimeError(SECRET))
    manager = ToolManager(include_search_tool=False)
    with pytest.raises(RuntimeError):
        await manager.add_mcp_server(_config())
    # FILL IN: assert the three log facts — "Failed to add MCP server weather" in caplog.text,
    #   "RuntimeError" in caplog.text, SECRET not in caplog.text — and the cleanup facts:
    #   "weather" not in manager.list_mcp_servers() and built[0].disconnect awaited exactly once
    #   — bounded by AC13, AC14
```
**Why this shape**: `_transport_session_cls` is the single seam `connect()` uses
(`integration.py:423`), so the tests exercise the real `MCPClient.connect` and the real
`ToolManager.add_mcp_server` with no transport. The first test was run against `dev` while this
task was written and passes for all four parameter combinations.

### FILL IN checklist
- [ ] `test_add_mcp_server_failure_logs_name_and_type_only` — the log and cleanup assertions; bounded by AC13, AC14

---

## Acceptance Criteria

Covers: AC13, AC14

- [ ] The new file holds the two tests above (the first parametrized over 2 failures × 2 close outcomes) and all pass
- [ ] No file under `packages/*/src/` is changed
- [ ] `ruff check` is clean on the new file
- [ ] The Completion Note names commit `82d5f277a2` as the fix for both issues

---

## Validation Commands

- `pytest packages/ai-parrot/tests/mcp/test_mcp_client_connect_cleanup.py -q`

---

## Test Specification

The blueprint block is the test specification. Expected: 5 test cases (4 parametrized + 1), all
passing on unchanged production code.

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
6. **Implement** — start from the Implementation Blueprint block, complete every
   `# FILL IN:` marker, and never change a path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
   (in a worktree prefix with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7039 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
