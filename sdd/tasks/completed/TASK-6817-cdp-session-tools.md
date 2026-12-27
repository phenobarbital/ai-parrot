# TASK-6817: Expose nine capture and tab tools with safe cleanup

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6812, TASK-6813, TASK-6814
**Assigned-to**: unassigned

## Context

Spec §3 M4 · AC2–6. A client must list before binding and prove capture ownership on every read. Selection and shutdown share the existing run lock.

TASK-6812 supplies WebScrapingToolkit configuration and earlier scraping/toolkit.py edits. TASK-6813 supplies enumerate_tabs, bind_tab, InspectionConfig and TabInfo. TASK-6814 supplies CaptureJournal and test_browsing_cdp.py.

## Scope

**Ladder**: R7 · reuses Toolkit discovery, confirmations, run lock. Does NOT Exist `select_tab` (query: `rg 'def select_tab' packages/ai-parrot-tools`) · est. ~240 LOC

- Discover and serialize inspection tools.
- Block inherited execution paths.
- Verify session and stream controls.

**NOT in scope**: No select_tab, inspection surface or stop override on WebBrowsingToolkit at baseline. Keep catalog execution closed in attach mode until guarded. Exclude advanced methods from this task.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py` | MODIFY | Discover and serialize inspection tools |
| `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py` | MODIFY | Block inherited execution paths |
| `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` | MODIFY | Verify session and stream controls |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Any, Dict
from parrot_tools.scraping.toolkit import WebScrapingToolkit
from .models import InspectionConfig, TabInfo
from .capture import CaptureJournal
import pytest
from parrot_tools.browsing.toolkit import WebBrowsingToolkit
```

### Existing Signatures to Use

- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:124` · `WebBrowsingToolkit.__init__` — `def __init__(self, catalog_dir: Union[str, Path] = "browsing_catalog", user_data_dir: Optional[Union[str, Path]] = None, profile_directory: Optional[str] = None, browser_channel: Optional[str] = None, max_loop_iterations: int = DEFAULT_MAX_LOOP_ITERATIONS, credential_resolver: Optional[Any] = None, human_channel: Optional[Any] = None, session_based: bool = True, headless: bool = False, confirm_runs: bool = True, **kwargs: Any) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:164` · `WebBrowsingToolkit._ensure_session_driver` — `async def _ensure_session_driver(self) -> AbstractDriver:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:176` · `WebBrowsingToolkit.close_browser` — `async def close_browser(self) -> Dict[str, Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:744` · `WebScrapingToolkit.scrape` — `async def scrape(self, url: str, plan: ScrapingPlan | dict[str, Any] | None = None, objective: str | None = None, steps: list[dict[str, Any]] | None = None, selectors: list[dict[str, Any]] | None = None, save_plan: bool = False, browser_config_override: dict[str, Any] | None = None, max_refinement_attempts: int = 1) -> ScrapingResult:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:909` · `WebScrapingToolkit.crawl` — `async def crawl(self, start_url: str, depth: int = 1, max_pages: int | None = None, follow_selector: str | None = None, follow_pattern: str | None = None, plan: ScrapingPlan | dict[str, Any] | None = None, objective: str | None = None, save_plan: bool = False, concurrency: int = 1) -> Any:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:532` · `WebScrapingToolkit.plan_create` — `async def plan_create(self, url: str, objective: str, hints: dict[str, Any] | None = None, force_regenerate: bool = False, snapshot: PageSnapshot | None = None, auto_snapshot: bool = True) -> ScrapingPlan:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:405` · `WebScrapingToolkit.stop` — `async def stop(self) -> None:`
- `packages/ai-parrot/src/parrot/tools/toolkit.py:597` · `AbstractToolkit._generate_tools` — `def _generate_tools(self) -> None:`
- `packages/ai-parrot/src/parrot/tools/toolkit.py:697` · `AbstractToolkit._create_tool_from_method` — `def _create_tool_from_method(self, name: str, bound_method: callable) -> ToolkitTool:`
- `packages/ai-parrot/src/parrot/mcp/toolkit_server.py:218` · `_ToolkitStdioMCPServer._release_toolkit` — `async def _release_toolkit(self) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:209` · `PlaywrightDriver.reload` — `async def reload(self) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py:11` · `AbstractDriver` — `class AbstractDriver(ABC):`

Only existing signatures above are baseline references. Resolve new CDP imports from the listed producer tasks or the definitions in this blueprint. Verify each before use.

### Does NOT Exist

No select_tab, inspection surface or stop override on WebBrowsingToolkit at baseline. Keep catalog execution closed in attach mode until guarded. Exclude advanced methods from this task.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.__init__",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit._ensure_session_driver",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.close_browser",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py#WebScrapingToolkit.scrape",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py#WebScrapingToolkit.crawl",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py#WebScrapingToolkit.plan_create",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py#WebScrapingToolkit.stop",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._generate_tools",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._create_tool_from_method",
    "sym:packages/ai-parrot/src/parrot/mcp/toolkit_server.py#_ToolkitStdioMCPServer._release_toolkit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.reload",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py#AbstractDriver",
    "sym:packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py#test_attach_validation",
    "sym:packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py#test_tab_identity",
    "sym:packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py#test_evidence_privacy"
  ]
}
```

## Implementation Notes

Use the §2 wire fields exactly. Listing returns session_id and tabs, selection returns session_id, tab_id, capture_id and started_at. A closed selection reports tab_closed until reselection. Disconnect purges all mappings. Validate the selected top-level origin after every asynchronous lookup and exclude third-party payloads.

Return {status: "ok", result: ...} or {status: "error", error: {code, message, retryable}} per §2. Retryability is limited to temporary connection failures and timeouts. Never auto-retry mutations. Keep IDs and status counts local to one instance.

## Implementation Blueprint

### Steps (in order)

1. Extract strict InspectionConfig from operator kwargs before super. Require session_based and confirm_runs. Reject profile, channel, binary, emulation or recording overrides. Build instance exclusions and confirming_tools before discovery. Hide inspection methods in launch. Hide and directly deny scrape, crawl and plan_create on attach before setup.
2. Make list_tabs the only lazy attach/reconnect path. Limit to live HTTP(S) pages in the default context unless include_other_contexts is true. Enforce exact scheme, host and effective port when configured. Apply case-insensitive literal filters to sanitized title and URL. Recheck identity after awaiting titles and ignore popups until explicit selection.
3. Under _run_lock validate the new target first. Same live tab returns its current capture. Invalidate callbacks and detach old resources before switching. Bind, install listeners then publish IDs and UTC start. Roll back failed installation. Fence navigation, close and disconnect immediately and schedule bounded cleanup. Never use the session fallback to run unguarded attach actions.
4. Validate every argument before effects. Confirm reload and clear via the framework. Reload keeps capture and records a boundary. Clear rotates ID, evidence, cursors and routes on the same tab. Close and stop share unlocked cleanup with parent stop in finally to avoid recursion.
5. Validate capture, origin and generation before all reads and after awaits. Bound filters to 256 literal characters, UTC since, limits 1–100, default 50, inclusive ordered HTTP statuses 100–599 and failed_only for transport failures. Preserve stable §2 error codes without raw browser data.

### `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py` (MODIFY)

```python
# Edit the indicated members inside `class WebBrowsingToolkit(WebScrapingToolkit):` (verified: packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:64)
# occurrences: 1 (verified: grep -Fc 'class WebBrowsingToolkit(WebScrapingToolkit):' packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py)
# Before super in __init__, merge instance-specific exclusions and confirmations.
# FILL IN: validate kwargs, fail closed for unguarded catalog calls and own a generation (AC2, AC6).
# In attach, extend the existing confirmation set before tool generation.
self.confirming_tools = self.confirming_tools.union({"reload_tab", "clear_browser_logs"})
self.exclude_tools = (*self.exclude_tools, "scrape", "crawl", "plan_create")
# Keep the launch confirmations untouched and exclude all nine new names in launch.
async def _stop_unlocked(self) -> None:
    """Dispose capture before releasing the session while the caller owns _run_lock."""
    try:
        # FILL IN: fence active callbacks and release owned resources (AC6).
        self._selection = None
    finally:
        await super().stop()

async def list_tabs(self, url: str | None = None, title: str | None = None) -> dict[str, Any]:
    """Connect on demand and list allowed tabs with literal filters and sanitized metadata."""
    # FILL IN: list eligible TabInfo records under the session lock (AC2).
async def select_tab(self, tab_id: str) -> dict[str, Any]:
    """Validate the live ID, bind its Page and begin an isolated capture without focus changes."""
    # FILL IN: bind and subscribe a CaptureJournal with rollback (AC2).
async def get_browser_status(self) -> dict[str, Any]:
    """Report current state, compatibility and loss counters without connecting."""
    # FILL IN: report §2 state and installed version without connecting (AC2, AC5).
async def list_console_messages(self, capture_id: str, levels: list[str] | None = None,
    text: str | None = None, since: str | None = None, cursor: str | None = None, limit: int = 50) -> dict[str, Any]:
    """Validate capture and UTC time, then return filtered sanitized console records."""
    # FILL IN: validate literal filters and use journal.read (AC3).
async def get_console_message(self, capture_id: str, message_id: str) -> dict[str, Any]:
    """Return bounded message detail and stack when supplied by Chrome."""
    # FILL IN: scope journal.detail to console (AC3).
async def list_network_requests(self, capture_id: str, resource_types: list[str] | None = None,
    url: str | None = None, status_min: int | None = None, status_max: int | None = None,
    failed_only: bool = False, since: str | None = None, cursor: str | None = None, limit: int = 50) -> dict[str, Any]:
    """Validate inclusive 100–599 range and filters. failed_only selects transport failures."""
    # FILL IN: validate range and use journal.read (AC4).
async def get_network_request(self, capture_id: str, request_id: str) -> dict[str, Any]:
    """Return one sanitized hop with timing and redirect links, excluding bodies."""
    # FILL IN: scope journal.detail to HTTP hops (AC4).
async def clear_browser_logs(self, capture_id: str) -> dict[str, Any]:
    """After confirmation rotate capture on the same tab, leaving Chrome logs intact."""
    # FILL IN: rotate capture after confirmation (AC3).
async def reload_tab(self, capture_id: str) -> dict[str, Any]:
    """Reload the verified selected tab once after confirmation, keeping listeners."""
    # FILL IN: retain capture across one confirmed reload (AC3).
async def close_browser(self) -> Dict[str, Any]:
    """Serialize release and return legacy closed and recording_path values."""
    # FILL IN: use shared unlocked cleanup and preserve legacy shape (AC6).
async def stop(self) -> None:
    """Release routes and listeners and call parent stop even after partial failure."""
    async with self._run_lock:
        await self._stop_unlocked()
```

**Why** — The toolkit owns the session lock, tool discovery and approval policy across calls.

### `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py` (MODIFY)

```python
# Edit the indicated members inside `class WebScrapingToolkit(AbstractToolkit):` (verified: packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:266)
# occurrences: 1 (verified: grep -Fc 'class WebScrapingToolkit(AbstractToolkit):' packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py)
# First executable lines of scrape, crawl and plan_create, before any config merge or I/O:
if self._config.connection_mode == "attach":
    # FILL IN: reject with unsupported_mode before driver, registry or LLM use (AC6).
    # Preserve the original method signature and launch path.
```

**Why** — Discovery filters alone cannot stop direct Python calls or unsafe configuration.

### `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` (MODIFY)

```python
# Append after the complete definition beginning `async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:`
# Expected occurrences: 1 in TASK-6812 CREATE blueprint. File absent at planning.
# Verify before editing with grep -Fc 'async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:' packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py. Stop on drift.
from parrot_tools.browsing.toolkit import WebBrowsingToolkit

@pytest.mark.asyncio
async def test_capture_control(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same-tab idempotence, listener rollback, clear rotation, disabled streams, no status side effects and stale details."""
    # FILL IN: exercise capture control and assert §4 outcomes (AC2–6).
```

**Why** — Synthetic inputs make failure ordering and negative effects observable without a real profile.

### FILL IN checklist

- [ ] `toolkit.py` — validate kwargs, fail closed for unguarded catalog calls and own a generation (AC2, AC6).
- [ ] `toolkit.py` — fence active callbacks and release owned resources (AC6).
- [ ] `toolkit.py` — list eligible TabInfo records under the session lock (AC2).
- [ ] `toolkit.py` — bind and subscribe a CaptureJournal with rollback (AC2).
- [ ] `toolkit.py` — report §2 state and installed version without connecting (AC2, AC5).
- [ ] `toolkit.py` — validate literal filters and use journal.read (AC3).
- [ ] `toolkit.py` — scope journal.detail to console (AC3).
- [ ] `toolkit.py` — validate range and use journal.read (AC4).
- [ ] `toolkit.py` — scope journal.detail to HTTP hops (AC4).
- [ ] `toolkit.py` — rotate capture after confirmation (AC3).
- [ ] `toolkit.py` — retain capture across one confirmed reload (AC3).
- [ ] `toolkit.py` — use shared unlocked cleanup and preserve legacy shape (AC6).
- [ ] `toolkit.py` — reject with unsupported_mode before driver, registry or LLM use (AC6).
- [ ] `test_browsing_cdp.py` — exercise capture control and assert §4 outcomes (AC2–6).

## Acceptance Criteria

- [ ] AC2–6 — Only attach discovers all nine tools. Status never connects and reports §2 capabilities, Playwright version, IDs, counts, loss and rule state without endpoint or content.
- [ ] AC2–6 — Same-tab selection is idempotent. Stale IDs, closed tabs and navigation across policy boundaries fail closed. Clear rotates and reload retains capture. Explicit listing alone reconnects.
- [ ] AC2–6 — Framework confirmation gates reload and clear. Cleanup is repeatable and returns the legacy close shape with null recording_path for attach.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_capture_control packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_tab_identity packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_evidence_privacy -q`

## Test Specification

- Extend test_tab_identity with sanitized URL and title filters, close-during-title, duplicate matches and context policy. Extend test_evidence_privacy to cover titles, errors and serialized MCP responses.
- `test_capture_control` — Same-tab idempotence, listener rollback, clear rotation, disabled streams, no status side effects and stale details.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6817
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: 2be570a1c698a35d4f1dc25ae7591f2e4e9c46fc
- Closed at (UTC): 2026-12-27T03:25:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | packages/ai-parrot-tools/tests/scraping/test_browsing_screencast.py::test_real_playwright_session_produces_webm_recording :: command=pytest packages/ai-parrot-tools/tests/scraping/test_browsing_screencast.py :: prerequisite=writable Chrome crash-report directory under ~/.config/google-chrome-beta |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 297s · Tokens: 204294 |
