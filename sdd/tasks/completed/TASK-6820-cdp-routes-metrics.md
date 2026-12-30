# TASK-6820: Scope request interception and performance metrics

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6817, TASK-6819
**Assigned-to**: unassigned

## Context

Spec §3 M5 · AC6, AC8, AC9. A routing callback can run while an action owns the lock. Release every paused request and keep other clients’ handlers intact.

TASK-6817 supplies unlocked cleanup and selection lifetime. TASK-6819 supplies diagnostics.py, capture views, discovery and shared unit file.

## Scope

**Ladder**: R7 · reuses Page.route and CDP session. Does NOT Exist `TabDiagnostics` (query: `rg 'class TabDiagnostics' packages/ai-parrot-tools`) · est. ~290 LOC

- Manage a temporary rule and metrics session.
- Wire controls and all cleanup paths.
- Prove release and isolation.

**NOT in scope**: No TabDiagnostics class or scoped rule owner on the base. Do not expose arbitrary CDP commands or global route removal.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/browsing/diagnostics.py` | MODIFY | Manage a temporary rule and metrics session |
| `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py` | MODIFY | Wire controls and all cleanup paths |
| `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` | MODIFY | Prove release and isolation |

## Codebase Contract (Anti-Hallucination)

> **Added after TASK-6817** (verify in `browsing/toolkit.py`): inspection tools are gated by the module
> tuples `_INSPECTION_TOOLS` (excluded in launch mode) and `_ENVELOPE_TOOLS` (JSON envelope through
> `_post_execute`). Register every new tool in them and run it through `_inspect`. `get_browser_status`
> hard-codes `json_bodies`, `websockets` and `interception` to False and `active_rule` to None: report the
> real effective values for what this task adds.

### Verified Imports

```python
from typing import Any
from .capture import CaptureJournal
from .diagnostics import _install_rule, _metrics, _remove_rule
import pytest
```

### Existing Signatures to Use

- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:124` · `WebBrowsingToolkit.__init__` — `def __init__(self, catalog_dir: Union[str, Path] = "browsing_catalog", user_data_dir: Optional[Union[str, Path]] = None, profile_directory: Optional[str] = None, browser_channel: Optional[str] = None, max_loop_iterations: int = DEFAULT_MAX_LOOP_ITERATIONS, credential_resolver: Optional[Any] = None, human_channel: Optional[Any] = None, session_based: bool = True, headless: bool = False, confirm_runs: bool = True, **kwargs: Any) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:176` · `WebBrowsingToolkit.close_browser` — `async def close_browser(self) -> Dict[str, Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:415` · `PlaywrightDriver.intercept_requests` — `async def intercept_requests(self, handler: Callable) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:565` · `PlaywrightDriver._cdp_screenshot` — `async def _cdp_screenshot(self, full_page: bool) -> bytes:`
- `packages/ai-parrot/src/parrot/tools/toolkit.py:697` · `AbstractToolkit._create_tool_from_method` — `def _create_tool_from_method(self, name: str, bound_method: callable) -> ToolkitTool:`

Only existing signatures above are baseline references. Resolve new CDP imports from the listed producer tasks or the definitions in this blueprint. Verify each before use.

### Does NOT Exist

No TabDiagnostics class or scoped rule owner on the base. Do not expose arbitrary CDP commands or global route removal.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/browsing/diagnostics.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.__init__",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.close_browser",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit._stop_unlocked",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.intercept_requests",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver._cdp_screenshot",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._create_tool_from_method",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/diagnostics.py#_export_har",
    "sym:packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py#test_attach_validation"
  ]
}
```

## Implementation Notes

Use only the five specified metrics. Never route through context-wide handlers or issue caller-selected commands.

## Implementation Blueprint

### Steps (in order)

1. Gate both route operations by operator opt-in and confirmation. Require a live capture and explicitly allowed origin. Accept one exact absolute same-origin path for GET fetch/XHR only, TTL 1–60 seconds. Reject credentials, wildcards, query, fragments, traversal and overlapping rules before effects.
2. Use a keyed Page callback. Abort only matching live requests, fall back for others and always release paused traffic without awaiting _run_lock. Track ID, hits and expiry. Remove only that callback on stop, timeout, navigation, switch, clear, failure, close or disconnect.
3. Disable effects immediately on stale generation. Refuse a switch if safe removal fails. Stop idempotently for the matching capture and rule. Verify normal traffic and unrelated handlers survive cleanup.
4. Use a fresh Page CDP session for Performance.enable and Performance.getMetrics. Return timestamped JSHeapUsedSize in bytes, Nodes and Documents counts, TaskDuration and ScriptDuration in seconds and explicit missing names. Always disable and detach with nested finally even on cancellation.

### `packages/ai-parrot-tools/src/parrot_tools/browsing/diagnostics.py` (MODIFY)

```python
# Append after the complete definition beginning `def _export_har(journal: CaptureJournal) -> dict[str, Any]:`
# Expected occurrences: 1 in TASK-6819 CREATE blueprint. File absent at planning.
# Verify before editing with grep -Fc 'def _export_har(journal: CaptureJournal) -> dict[str, Any]:' packages/ai-parrot-tools/src/parrot_tools/browsing/diagnostics.py. Stop on drift.
# Append to the private diagnostics module.
async def _metrics(page: Any) -> dict[str, Any]:
    """Read fixed counters and release the temporary Page CDP session."""
    session = await page.context.new_cdp_session(page)
    # FILL IN: enable, collect, disable and detach with nested finally (AC8).

async def _install_rule(page: Any, journal: CaptureJournal, path: str, ttl_seconds: int) -> dict[str, Any]:
    """Own exactly one keyed abort callback in the selected capture."""
    # FILL IN: bind handler, deadline, hit accounting and fallback behavior (AC9).

async def _remove_rule(page: Any, journal: CaptureJournal, rule_id: str) -> None:
    """Disable and unroute only the owned callback."""
    # FILL IN: use the same matcher and handler and retain failure state (AC9).
```

**Why** — Private helpers keep observation and temporary effects outside automatic tool discovery.

### `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py` (MODIFY)

```python
# Edit the indicated members inside `class WebBrowsingToolkit(WebScrapingToolkit):` (verified: packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:64)
# occurrences: 1 (verified: grep -Fc 'class WebBrowsingToolkit(WebScrapingToolkit):' packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py)
# In attach construction, before discovery, gate both route methods by policy.
self.confirming_tools = self.confirming_tools.union(
    {"start_request_interception", "stop_request_interception"}
)
# Exclude all three methods in launch. Integrate removal into _stop_unlocked.
async def start_request_interception(self, capture_id: str, path: str, ttl_seconds: int = 30) -> dict[str, Any]:
    """Install one confirmed expiring abort rule after scope and origin validation."""
    # FILL IN: confirm, validate origin and path and call _install_rule (AC9).
async def stop_request_interception(self, capture_id: str, rule_id: str) -> dict[str, Any]:
    """Remove only the matching confirmed rule, idempotently within its capture."""
    # FILL IN: confirm and call _remove_rule, also on all terminal paths (AC9).
async def get_page_metrics(self, capture_id: str) -> dict[str, Any]:
    """Read allowlisted performance counters and always detach the temporary CDP session."""
    # FILL IN: guard _metrics and verify generation after the await (AC8).
```

**Why** — The toolkit owns the session lock, tool discovery and approval policy across calls.

### `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` (MODIFY)

```python
# Append after the complete definition beginning `async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:`
# Expected occurrences: 1 in TASK-6812 CREATE blueprint. File absent at planning.
# Verify before editing with grep -Fc 'async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:' packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py. Stop on drift.
@pytest.mark.asyncio
async def test_route_release(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exact match, nonmatch fallback, concurrent rule, timeout, exceptions, cleanup, foreign route survival and CDP detach."""
    # FILL IN: exercise route release and assert §4 outcomes (AC6, AC8, AC9).
```

**Why** — Synthetic inputs make failure ordering and negative effects observable without a real profile.

### FILL IN checklist

- [ ] `diagnostics.py` — enable, collect, disable and detach with nested finally (AC8).
- [ ] `diagnostics.py` — bind handler, deadline, hit accounting and fallback behavior (AC9).
- [ ] `diagnostics.py` — use the same matcher and handler and retain failure state (AC9).
- [ ] `toolkit.py` — confirm, validate origin and path and call _install_rule (AC9).
- [ ] `toolkit.py` — confirm and call _remove_rule, also on all terminal paths (AC9).
- [ ] `toolkit.py` — guard _metrics and verify generation after the await (AC8).
- [ ] `test_browsing_cdp.py` — exercise route release and assert §4 outcomes (AC6, AC8, AC9).

## Acceptance Criteria

- [ ] AC6, AC8, AC9 — One approved rule affects only the scoped path and Page. Failed removal prevents switching and leaves unrelated handlers intact.
- [ ] AC6, AC8, AC9 — Cancellation, timeout, errors and teardown leave no paused request or temporary CDP session. Metrics report units and missing values.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_route_release -q`

## Test Specification

- `test_route_release` — Exact match, nonmatch fallback, concurrent rule, timeout, exceptions, cleanup, foreign route survival and CDP detach.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6820
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: 1ee09662ff14ea686180ee3f2addbf6d2a35bff2
- Closed at (UTC): 2026-12-27T04:02:17+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 848s · Tokens: n/a |
