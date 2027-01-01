# TASK-7040: Core MCP client — no remote error text in tool results or the rate-limit log

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Core half of ledger `issue:ef0bd477f89f` (the issue is cited by TASK-7042, which owns the server
half). Two places in `packages/ai-parrot/src/parrot/mcp/integration.py` still expose the text of
a remote or transport exception, which can quote a URL, a header or a token:

1. `MCPToolProxy._execute` returns `error=str(e)` in the `ToolResult` (line 317). That text goes
   to the model and to the chat client.
2. `MCPClient.call_tool` logs the `MCPRateLimitError` object with `%s` when it gives up
   (lines 494-502).

The log line of `_execute` itself (line 311) and the connect/add paths are already redacted.

Implements spec §3 Module 11.

---

## Scope

**Ladder**: R6 · single change at two existing sites (`integration.py:317`, `integration.py:494`) · est. 6 LOC

- `MCPToolProxy._execute`: replace `error=str(e)` with a fixed-format message that names the tool,
  the server and the exception type, and nothing else.
- `MCPClient.call_tool`: drop the exception object from the "not retrying" warning; log the
  exception type instead.
- Add `packages/ai-parrot/tests/mcp/test_mcp_error_redaction.py`.

**NOT in scope**:
- `AuthorizationRequired` handling in `_execute` (still re-raised unchanged).
- The `self.logger.info(f"Tool {self.name} requires confirmation with args: {kwargs}")` line (not remote text).
- The exception objects themselves: `MCPRateLimitError` is still raised with its message.
- Server transports and `mcp_helper` (TASK-7042, TASK-7041).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/mcp/integration.py` | MODIFY | Generic `ToolResult.error`; rate-limit log without exception text |
| `packages/ai-parrot/tests/mcp/test_mcp_error_redaction.py` | CREATE | Tests for both changes |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.mcp.integration import MCPClient, MCPToolProxy  # verified: integration.py:380, integration.py:97
from parrot.mcp.client import MCPClientConfig, MCPRateLimitError  # verified: packages/ai-parrot/src/parrot/mcp/client.py:133, :481
from parrot.auth.exceptions import AuthorizationRequired  # verified: integration.py:13 (`from ..auth.exceptions import AuthorizationRequired`)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/mcp/integration.py
class MCPToolProxy(AbstractTool):  # line 97
    def __init__(self, mcp_tool_def: Dict[str, Any], mcp_client: "MCPClient", server_name: str,
                 require_confirmation=False, **kwargs):  # line 100
        # self.name = f"mcp_{server_name}_{mcp_tool_def['name']}"        (line 117)
        # self.logger = logging.getLogger(f"MCPTool.{self.name}")        (line 123)
    async def _execute(self, **kwargs) -> ToolResult:  # line 259; failure branch lines 310-323:
        #     except Exception as e:
        #         self.logger.error(
        #             "Error executing MCP tool %s on server %s: %s", self.name, self.server_name, type(e).__name__
        #         )
        #         return ToolResult(
        #             status="error",
        #             result=None,
        #             error=str(e),
        #             metadata={...},
        #         )
class MCPClient:  # line 380
    async def call_tool(self, tool_name: str, arguments: Dict[str, Any], headers: Optional[Dict[str, str]] = None):  # line 470
        # give-up branch, lines 493-503:
        #     if attempt >= max_retries or delay > max_wait:
        #         self.logger.warning(
        #             "Rate limit on tool '%s'; not retrying " "(attempt %d/%d, suggested wait %.1fs, cap %.1fs): %s",
        #             tool_name,
        #             attempt + 1,
        #             max_retries + 1,
        #             delay,
        #             max_wait,
        #             exc,
        #         )
        #         raise

# packages/ai-parrot/src/parrot/mcp/client.py
class MCPRateLimitError(MCPConnectionError):  # line 481 — MCPRateLimitError("text", retry_after=<float>)

# packages/ai-parrot/tests/test_mcp_rate_limit.py — pattern to copy for a connected client without a transport
def _make_client(session, **cfg_kwargs) -> MCPClient:  # line 97
    #     config = MCPClientConfig(name="fake", command="noop", **cfg_kwargs)
    #     client = MCPClient(config); client._session = session; client._connected = True
```

`MCPToolProxy._execute` reads `self.mcp_client.config.get_headers(context)` (awaited, line 282),
`self.mcp_client.config.transport`, `self.mcp_client.call_tool(...)` (awaited, line 290) and
`_is_delegated(self.mcp_client.config)`. A real `MCPClient` built as in `_make_client` satisfies
all of them; make `client.call_tool` fail by giving the fake session a `call_tool` that raises.

### Does NOT Exist
- ~~`parrot.mcp.integration.redact_error()` / `safe_error_text()`~~ — no redaction helper exists; write the message inline
- ~~`ToolResult.public_error`~~ — the field is `error`
- ~~`MCPToolProxy.execute_safe()`~~ — the method under test is `_execute(**kwargs)`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/mcp/integration.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/mcp/test_mcp_error_redaction.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/mcp/integration.py#MCPToolProxy._execute",
    "sym:packages/ai-parrot/src/parrot/mcp/integration.py#MCPClient.call_tool"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The new `error` text is exactly `f"MCP tool '{self.mcp_tool_def['name']}' on server '{self.server_name}' failed ({type(e).__name__})."`.
  The model still learns that the call failed and which kind of error it was; it no longer sees the
  remote message. This is the deny-by-default choice recorded in the spec's Open Questions.
- Keep the `except AuthorizationRequired: raise` branch above the generic handler untouched.
- In the rate-limit warning keep the format arguments in order and replace only the last one:
  `exc` → `type(exc).__name__`.

### References in Codebase
- `packages/ai-parrot/src/parrot/mcp/integration.py:439-441` — the redaction style already used by `connect`

---

## Implementation Blueprint

### Steps (in order)
1. Edit the two sites in `integration.py` — *why*: they are the fix.
2. Create the test file — *why*: both changes are security behaviour and need a pinned test.
3. Run the Validation Commands and `ruff check` on both files — *why*: the merge gate runs both.

### `packages/ai-parrot/src/parrot/mcp/integration.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'error=str(e),' packages/ai-parrot/src/parrot/mcp/integration.py)
# REPLACE the line `                error=str(e),` (verified: integration.py:317) with:
                # The remote text may quote a URL, a header or a token: report the type only.
                error=(
                    f"MCP tool '{self.mcp_tool_def['name']}' on server '{self.server_name}' "
                    f"failed ({type(e).__name__})."
                ),

# occurrences: 1 (verified: grep -c -F '"Rate limit on tool' packages/ai-parrot/src/parrot/mcp/integration.py)
# In the warning that starts with `"Rate limit on tool '%s'; not retrying "` (verified: integration.py:494-502)
# REPLACE its last argument line `                        exc,` (integration.py:501) with:
                        type(exc).__name__,
```
**Why**: both edits keep the call shape and change only the value that carried remote text.
Line 501 is the only bare `exc,` argument inside `call_tool`; confirm with
`grep -n '^ *exc,$' packages/ai-parrot/src/parrot/mcp/integration.py` before editing.

### `packages/ai-parrot/tests/mcp/test_mcp_error_redaction.py` (CREATE)
```python
"""MCP tool failures and rate-limit logs never carry the remote error text (issue:ef0bd477f89f)."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from parrot.auth.exceptions import AuthorizationRequired
from parrot.mcp.client import MCPClientConfig, MCPRateLimitError
from parrot.mcp.integration import MCPClient, MCPToolProxy

SECRET = "https://user:TOKEN-SIMULATED@internal.example/mcp"


class _FailingSession:
    """A transport session whose call always raises the given error."""

    def __init__(self, error: BaseException) -> None:
        self.error = error

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        raise self.error


def _client(error: BaseException, **cfg: Any) -> MCPClient:
    """A connected client over a failing session; no transport is opened."""
    client = MCPClient(MCPClientConfig(name="weather", command="noop", **cfg))
    client._session = _FailingSession(error)
    client._connected = True
    return client


def _proxy(client: MCPClient) -> MCPToolProxy:
    return MCPToolProxy(
        mcp_tool_def={"name": "ping", "description": "ping", "inputSchema": {}},
        mcp_client=client,
        server_name="weather",
    )


async def test_tool_failure_returns_type_only(caplog: pytest.LogCaptureFixture) -> None:
    """The ToolResult names the tool, the server and the error type, not the remote text."""
    caplog.set_level(logging.DEBUG)
    result = await _proxy(_client(RuntimeError(SECRET)))._execute()
    assert result.status == "error"
    assert result.error == "MCP tool 'ping' on server 'weather' failed (RuntimeError)."
    assert "TOKEN-SIMULATED" not in caplog.text


async def test_authorization_required_still_propagates() -> None:
    """The redaction does not swallow the authorization signal."""
    # FILL IN: build the error as AuthorizationRequired(tool_name="ping", message="needed", provider="x")
    #   (keyword names verified at integration.py:284-288), run `_execute()` on a proxy whose client
    #   raises it, and assert `pytest.raises(AuthorizationRequired)` — bounded by AC15
    raise NotImplementedError


async def test_rate_limit_give_up_log_has_no_error_text(caplog: pytest.LogCaptureFixture) -> None:
    """Giving up on a rate limit logs the tool and the error type only."""
    caplog.set_level(logging.DEBUG)
    client = _client(MCPRateLimitError(SECRET, retry_after=1.0), rate_limit_max_retries=0)
    with pytest.raises(MCPRateLimitError):
        await client.call_tool("ping", {})
    assert "Rate limit on tool 'ping'" in caplog.text
    assert "MCPRateLimitError" in caplog.text
    assert "TOKEN-SIMULATED" not in caplog.text
```
**Why this shape**: `rate_limit_max_retries=0` makes the first failure take the give-up branch, so
no `asyncio.sleep` runs. `_execute` is called directly (not `execute`) because the redaction lives
there; the base class wrapper is not under test. Replace the `raise NotImplementedError` line.

### FILL IN checklist
- [ ] `test_authorization_required_still_propagates` — build the error and assert it propagates; bounded by AC15

---

## Acceptance Criteria

Covers: AC15, AC16

- [ ] `MCPToolProxy._execute` returns the fixed-format `error` and never `str(e)`
- [ ] `AuthorizationRequired` still propagates from `_execute`
- [ ] The rate-limit give-up warning contains the tool name and the exception type and no exception text
- [ ] `ruff check` is clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/mcp/test_mcp_error_redaction.py -q`
- `pytest packages/ai-parrot/tests/test_mcp_rate_limit.py -q`

---

## Test Specification

The blueprint block is the test specification: three tests in the new file, plus the existing
`packages/ai-parrot/tests/test_mcp_rate_limit.py`, which must stay green (it does not assert log text).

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
9. **Close the task** with `parrot sdd task close TASK-7040 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
