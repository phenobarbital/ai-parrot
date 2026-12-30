# TASK-6821: Prove isolation, lifecycle and diagnostics over MCP stdio

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6819, TASK-6820
**Assigned-to**: unassigned

## Context

Spec §3 M6 · AC1–10, AC12. A separate controller must show that another client, a popup, EOF and explicit close cannot transfer browser ownership.

TASK-6819 supplies export_har, get_response_json and list_websocket_frames. TASK-6820 supplies complete tools, route cleanup and test_browsing_cdp.py.

## Scope

**Ladder**: R7 · reuses pytest, local stdio server. Does NOT Exist `test_cdp_tab_isolation` (query: `rg 'def test_cdp_tab_isolation' packages/ai-parrot-tools`) · est. ~0 LOC

- Run three deterministic browser scenarios.
- Verify partial fixture startup cleanup.

**NOT in scope**: No test_cdp_tab_isolation or stdio fixture for this feature. Use no personal profile, shared port, remote account or live model.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py` | CREATE | Run three deterministic browser scenarios |
| `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` | MODIFY | Verify partial fixture startup cleanup |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator
from aiohttp import web
from mcp import ClientSession, StdioServerParameters, stdio_client
from playwright.async_api import async_playwright
from .test_browsing_cdp_stdio import _local_browser
import pytest
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/mcp/toolkit_server.py:218` · `_ToolkitStdioMCPServer._release_toolkit` — `async def _release_toolkit(self) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:176` · `WebBrowsingToolkit.close_browser` — `async def close_browser(self) -> Dict[str, Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:384` · `WebBrowsingToolkit.run_site_action` — `async def run_site_action(self, site: str, action: str, params: Optional[Dict[str, Any]] = None, include_requires: bool = True, stop_on_error: bool = True) -> Dict[str, Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:159` · `PlaywrightDriver.quit` — `async def quit(self) -> None:`

Only existing signatures above are baseline references. Resolve new CDP imports from the listed producer tasks or the definitions in this blueprint. Verify each before use.

### Does NOT Exist

No test_cdp_tab_isolation or stdio fixture for this feature. Use no personal profile, shared port, remote account or live model.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/mcp/toolkit_server.py#_ToolkitStdioMCPServer._release_toolkit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.close_browser",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.run_site_action",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.quit",
    "sym:packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py#test_attach_validation"
  ]
}
```

## Implementation Notes

Freeze the node IDs below without parametrization suffixes. The new files are absent on the base, so §4 defers adding them to the feature contract until they exist. Record the required refresh at handoff. Do not edit the cached JSON manually.

## Implementation Blueprint

### Steps (in order)

1. Use a temporary profile, ephemeral loopback ports and fixture-only origins. Start an aiohttp fixture with redirect, JSON, 401/404/500, transport failure, echo socket and request counters. Own Chromium separately from both stdio processes. Keep an independent controlling observer.
2. Run `parrot mcp-local browsing --config <temporary-yaml>` over stdio. Initialize, compare tools/list and tools/call under disabled and enabled profiles and exercise confirmation denials. Use bounded observable waits and no real LLM.
3. Run each frozen node on Playwright 1.60.0 and the five existing §4 regressions. Independently compare media preferences, focus, original tabs and process survival. Missing prerequisites keep the gate pending. Verify QuerySource integration and installed Chrome separately.
4. Reap only fixture-owned processes on partial setup, EOF, cancellation and normal exit. Inspect logs for synthetic secrets. Keep only sanitized logs under artifacts/logs/FEAT-1087/. Record both new pytest paths for the §4 contract refresh once files exist.

### `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py` (CREATE)

```python
"""Deterministic local MCP stdio tests with independently owned Chromium."""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

import pytest
from aiohttp import web
from mcp import ClientSession, StdioServerParameters, stdio_client


@asynccontextmanager
async def _local_browser(tmp_path: Path) -> AsyncIterator[dict[str, Any]]:
    """Own the synthetic service, Chromium and observer and unwind partial startup."""
    from playwright.async_api import async_playwright

    # FILL IN: register cleanup immediately after each allocation, then yield fixture handles (AC10).


@asynccontextmanager
async def _client(config: Path) -> AsyncIterator[ClientSession]:
    """Initialize a fixture-only client and check discovery."""
    server = StdioServerParameters(command="parrot", args=["mcp-local", "browsing", "--config", str(config)])
    async with stdio_client(server) as streams, ClientSession(*streams) as client:
        await client.initialize()
        yield client
        # FILL IN: keep the connection live for the scenario, using bounded calls (AC10).

@pytest.mark.asyncio
async def test_cdp_tab_isolation(tmp_path: Path) -> None:
    """Assert discovery, selection and event isolation with real same-URL pages."""
    # FILL IN: verify only B's events and confirmed action with A unchanged (AC2–6, AC10).
@pytest.mark.asyncio
async def test_cdp_client_lifecycle(tmp_path: Path) -> None:
    """Assert EOF and explicit detach preserve browser ownership and release callbacks."""
    # FILL IN: assert session transitions, surviving pages and separate clients (AC6, AC10, AC12).
@pytest.mark.asyncio
async def test_cdp_diagnostics(tmp_path: Path) -> None:
    """Prove advanced capabilities and denials against synthetic local data."""
    # FILL IN: exercise permissions, traffic restoration and diagnostic bounds (AC7–10).
```

**Why** — A separate controlling connection can detect browser termination and focus changes even after client EOF.

### `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` (MODIFY)

```python
# Append after the complete definition beginning `async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:`
# Expected occurrences: 1 in TASK-6812 CREATE blueprint. File absent at planning.
# Verify before editing with grep -Fc 'async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:' packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py. Stop on drift.
from pathlib import Path
from .test_browsing_cdp_stdio import _local_browser

@pytest.mark.asyncio
async def test_fixture_cleanup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate startup failure and assert the harness only terminates processes it owns."""
    # FILL IN: exercise fixture cleanup and assert §4 outcomes (AC1–10, AC12).
```

**Why** — Synthetic inputs make failure ordering and negative effects observable without a real profile.

### FILL IN checklist

- [ ] `test_browsing_cdp_stdio.py` — register cleanup immediately after each allocation, then yield fixture handles (AC10).
- [ ] `test_browsing_cdp_stdio.py` — keep the connection live for the scenario, using bounded calls (AC10).
- [ ] `test_browsing_cdp_stdio.py` — verify only B's events and confirmed action with A unchanged (AC2–6, AC10).
- [ ] `test_browsing_cdp_stdio.py` — assert session transitions, surviving pages and separate clients (AC6, AC10, AC12).
- [ ] `test_browsing_cdp_stdio.py` — exercise permissions, traffic restoration and diagnostic bounds (AC7–10).
- [ ] `test_browsing_cdp.py` — exercise fixture cleanup and assert §4 outcomes (AC1–10, AC12).

## Acceptance Criteria

- [ ] AC1–10, AC12 — Each frozen node passes independently through stdio on the required baseline. Distinct clients reject foreign cursors and preserve Chrome preferences, focus and ownership.
- [ ] AC1–10, AC12 — Partial fixture failures leave no processes or profiles behind. Run the five §4 regressions and report all gates including any missing prerequisites.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_fixture_cleanup -q`
- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py::test_cdp_tab_isolation -q`
- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py::test_cdp_client_lifecycle -q`
- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py::test_cdp_diagnostics -q`

## Test Specification

Check the observer and two independent MCP processes through clear, reload, popup creation, same-tab reselection, closed B, stale IDs, explicit disconnect, reconnection and EOF. Confirm distinct session IDs and no cross-client cursors. Keep the fixture origins synthetic and verify secrets are absent from retained records, replies, HAR and logs.

- `test_fixture_cleanup` — Simulate startup failure and assert the harness only terminates processes it owns.
- `cdp-tab-isolation` → `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py::test_cdp_tab_isolation` (required, deterministic). Two identical URLs, distinct console markers, exception, HTTP 500 and abort. Only B is observed. Confirm an action on B and verify A is unchanged.
- `cdp-client-lifecycle` → `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py::test_cdp_client_lifecycle` (required, deterministic). Same-tab reselection, reload, popup, clear, close, stale IDs, reconnection, EOF and independent ownership verification.
- `cdp-diagnostics` → `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py::test_cdp_diagnostics` (required, deterministic). Authorized and denied JSON, sanitized HAR, bidirectional frames, metrics, rule expiry and restored traffic.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6821
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: 883eb47bbde1db0050479353d8adff4dc8750577
- Closed at (UTC): 2026-12-27T04:13:42+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | test_browsing_cdp_stdio.py scenarios :: command=pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py -q :: prerequisite=Playwright 1.60.0 baseline and installed Chrome; test_browsing_screencast.py::test_real_playwright_session_produces_webm_recording :: command=pytest packages/ai-parrot-tools/tests/scraping/test_browsing_screencast.py -q :: prerequisite=launchable full Chromium (AF_UNIX singleton socket) |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 440s · Tokens: 202982 |

### Host verification (2026-12-27, /sdd-done)

- Playwright 1.60.0 overlay, bundled Chromium: CDP stdio and screencast tests, 11 passed.
- Same, with PARROT_TEST_CHROMIUM=/usr/bin/google-chrome (Chrome 153): 11 passed, after two test-only fixes.
- Test fixes: a lambda dialog listener (1.60.0 rejects `list.append`); wait for focus to settle before the baseline,
  and let tab B regain focus after the confirmed click. Headless installed Chrome drops page focus about 1.7 s after
  load with nothing attached.
