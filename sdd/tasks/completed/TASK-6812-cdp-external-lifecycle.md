# TASK-6812: Attach and release externally owned Chrome

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6809, TASK-6810, TASK-6811
**Assigned-to**: unassigned

## Context

Spec §3 M1 · AC1, AC12. External Chrome must survive every exit. The registry currently resolves launch binaries and omits the endpoint for Playwright.

TASK-6809 supplies Playwright 1.60.0 and compatible lock. TASK-6810 supplies DriverConfig.connection_mode and merge protection. TASK-6811 supplies PlaywrightConfig.connection_mode validation.

## Scope

**Ladder**: R7 · reuses DriverRegistry and connect_over_cdp. Does NOT Exist `ChromeAttachment` (query: `rg 'class ChromeAttachment' packages/ai-parrot-tools`) · est. ~115 LOC

- Forward trusted config.
- Bound discovery and detach.
- Build session configuration.
- Exercise configuration and cleanup.

**NOT in scope**: No ChromeAttachment or trusted Playwright endpoint forwarding on the base. Keep selection, focus and tool visibility outside this task.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py` | MODIFY | Forward trusted config |
| `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py` | MODIFY | Bound discovery and detach |
| `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py` | MODIFY | Build session configuration |
| `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` | CREATE | Exercise configuration and cleanup |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import asyncio
import aiohttp
from typing import Any, Optional
from playwright.async_api import async_playwright  # lazy
from parrot_tools.scraping.drivers.abstract import AbstractDriver
from parrot_tools.scraping.drivers.playwright_config import PlaywrightConfig
from parrot_tools.scraping.drivers.playwright_driver import PlaywrightDriver
from parrot_tools.scraping.toolkit_models import DriverConfig
from parrot_tools.scraping.toolkit import WebScrapingToolkit
import pytest
from parrot_tools.scraping.toolkit_models import resolve_browser_binary
```

### Existing Signatures to Use

- `packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py:178` · `_PlaywrightSetup.get_driver` — `async def get_driver(self) -> AbstractDriver:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py:58` · `DriverRegistry.get` — `def get(cls, driver_type: str) -> Callable[[DriverConfig], Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:62` · `PlaywrightDriver.__init__` — `def __init__(self, config: Optional[PlaywrightConfig] = None) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:81` · `PlaywrightDriver.start` — `async def start(self) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:159` · `PlaywrightDriver.quit` — `async def quit(self) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:596` · `PlaywrightDriver._start_obscura_cdp` — `async def _start_obscura_cdp(self, browser_launcher: Any) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:307` · `WebScrapingToolkit.__init__` — `def __init__(self, driver_type: Literal["selenium", "playwright", "obscura"] = "playwright", browser: Literal["chrome", "firefox", "edge", "safari", "undetected", "webkit"] = "chrome", headless: bool = True, session_based: bool = False, mobile: bool = False, mobile_device: str | None = None, auto_install: bool = True, default_timeout: int = 10, retry_attempts: int = 3, delay_between_actions: float = 1.0, overlay_housekeeping: bool = True, disable_images: bool = False, custom_user_agent: str | None = None, browser_binary: str | None = None, plans_dir: str | Path | None = None, llm_client: Any | None = None, cdp_endpoint_url: str | None = None, obscura_binary: str | None = None, obscura_port: int = 9222, obscura_stealth: bool = False, obscura_allow_private_network: bool = False, confine_paths: bool = False, record_video: bool = False, **kwargs: Any) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:389` · `WebScrapingToolkit.start` — `async def start(self) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:405` · `WebScrapingToolkit.stop` — `async def stop(self) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py:11` · `AbstractDriver` — `class AbstractDriver(ABC):`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py:71` · `DriverConfig` — `class DriverConfig(BaseModel):`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py:138` · `DriverConfig.merge` — `def merge(self, overrides: Optional[Dict[str, Any]] = None) -> DriverConfig:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py:28` · `resolve_browser_binary` — `def resolve_browser_binary(browser_binary: Optional[str], browser: str = "chrome", channel: Optional[str] = None) -> Optional[str]:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py:11` · `PlaywrightConfig` — `class PlaywrightConfig:`

Only existing signatures above are baseline references. Resolve new CDP imports from the listed producer tasks or the definitions in this blueprint. Verify each before use.

### Does NOT Exist

No ChromeAttachment or trusted Playwright endpoint forwarding on the base. Keep selection, focus and tool visibility outside this task.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py#_PlaywrightSetup.get_driver",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py#DriverRegistry.get",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.__init__",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.start",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.quit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver._start_obscura_cdp",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py#WebScrapingToolkit.__init__",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py#WebScrapingToolkit.start",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py#WebScrapingToolkit.stop",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py#AbstractDriver",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py#DriverConfig",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py#DriverConfig.merge",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py#resolve_browser_binary",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py#PlaywrightConfig"
  ]
}
```

## Implementation Notes

Map failures to safe invalid_config, unsupported_mode, cdp_timeout or cdp_unavailable diagnostics. No raw endpoint or exception logging.

## Implementation Blueprint

### Steps (in order)

1. Extract trusted mode before the parent consumes kwargs. Check the original backend, browser, session reuse, emulation and recording flags before any setup. Forward the endpoint only for explicit attach and skip binary lookup there.
2. Set external ownership before awaiting. Require literal loopback HTTP, explicit 1–65535 port and at most a trailing slash. Reject credentials, other paths, query and fragment. Fetch /json/version with async aiohttp, no redirects and a 64 KiB streaming cap. Validate the returned browser websocket scheme, browser path, address and port before use.
3. Bound startup including discovery and connect by default_timeout. Require Playwright ≥1.60.0 with no_defaults=True. Report unsupported_mode with the required version if missing. Never weaken or retry. Preserve launch, Obscura and owned recording paths.
4. Unwind partial setup, timeout, cancellation and repeated quit without closing external pages, contexts or Chrome. Clear references even on failure. Assert no implicit launch, selection, context creation, focus, navigation or setting changes.

### `packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py` (MODIFY)

```python
# Edit the indicated members inside `class _PlaywrightSetup:` (verified: packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py:166)
# occurrences: 1 (verified: grep -Fc 'class _PlaywrightSetup:' packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py)
# Inside _PlaywrightSetup, retain the two local driver imports.
async def get_driver(self) -> AbstractDriver:
    """Forward validated mode to Playwright, skipping binary resolution for external Chrome."""
    browser = (self._config.browser or "chromium").lower()
    pw_browser = _BROWSER_TO_PLAYWRIGHT.get(browser, browser)
    attaching = self._config.connection_mode == "attach"
    # FILL IN: retain existing argument mapping in PlaywrightConfig, changing only these keywords (AC1).
    pw_config = PlaywrightConfig(
        browser_type=pw_browser,
        headless=self._config.headless,
        timeout=self._config.default_timeout,
        mobile=self._config.mobile,
        device_name=self._config.mobile_device,
        extra_http_headers={"User-Agent": self._config.custom_user_agent} if self._config.custom_user_agent else None,
        user_data_dir=self._config.user_data_dir,
        channel=self._config.browser_channel,
        record_video_dir=self._config.record_video_dir,
        connection_mode=self._config.connection_mode,
        cdp_endpoint_url=self._config.cdp_endpoint_url if attaching else None,
        executable_path=None if attaching else resolve_browser_binary(
            self._config.browser_binary, browser, self._config.browser_channel
        ),
    )
    driver = PlaywrightDriver(pw_config)
    await driver.start()
    return driver
```

**Why** — Binary resolution belongs to launch. External attachment has a validated endpoint instead.

### `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py` (MODIFY)

```python
# Edit the indicated members inside `class PlaywrightDriver(AbstractDriver):` (verified: packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:47)
# occurrences: 1 (verified: grep -Fc 'class PlaywrightDriver(AbstractDriver):' packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py)
# Keep async_playwright lazy in start. Add private discovery alongside the existing lifecycle.
async def _validated_websocket(self, endpoint: str) -> str:
    """Resolve only a bounded, matching browser debugger on literal loopback."""
    # FILL IN: implement discovery and safe error mapping under the startup deadline (AC1).

async def start(self) -> None:
    """Validate endpoint, attach with no_defaults=True within default_timeout and unwind on failure."""
    # FILL IN: branch before launch or Obscura and unwind partial resources (AC1, AC12).
    # Within validated attach only, after lazy Playwright startup and endpoint validation:
    browser_launcher = self._playwright.chromium
    websocket = await self._validated_websocket(self.config.cdp_endpoint_url)
    # Derive remaining_ms from the original deadline. Fail before connect if expired.
    self._browser = await browser_launcher.connect_over_cdp(
        websocket, no_defaults=True, timeout=remaining_ms
    )

async def quit(self) -> None:
    """Idempotently disconnect on attach without closing external contexts, tabs or process."""
    # FILL IN: release the client and clear fields in finally, retaining owned recording logic (AC1).
```

**Why** — The driver owns the browser connection and can distinguish external resources from resources it launched.

### `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py` (MODIFY)

```python
# Edit the indicated members inside `class WebScrapingToolkit(AbstractToolkit):` (verified: packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:266)
# occurrences: 1 (verified: grep -Fc 'class WebScrapingToolkit(AbstractToolkit):' packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py)
# In WebScrapingToolkit.__init__ before super().__init__(**kwargs):
connection_mode = kwargs.pop("connection_mode", "launch")
# FILL IN: validate trusted attach combinations before recording setup (AC1).
# Add connection_mode=connection_mode to the existing DriverConfig call.
# Keep start and stop on the existing DriverRegistry and _quit_driver paths.
```

**Why** — Discovery filters alone cannot stop direct Python calls or unsafe configuration.

### `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` (CREATE)

```python
"""Synthetic tests for externally owned browser sessions."""
import pytest
from parrot_tools.scraping.drivers.playwright_config import PlaywrightConfig
from parrot_tools.scraping.drivers.playwright_driver import PlaywrightDriver
from parrot_tools.scraping.toolkit_models import DriverConfig
from parrot_tools.scraping.toolkit import WebScrapingToolkit

@pytest.mark.asyncio
async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject malformed URL, redirect, remote websocket, incompatible profile/video/backend and override injection before effects."""
    # FILL IN: exercise attach validation and assert §4 outcomes (AC1, AC12).

@pytest.mark.asyncio
async def test_attach_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Timeout, partial startup, cancellation, empty contexts, ownership and double quit."""
    # FILL IN: exercise attach cleanup and assert §4 outcomes (AC1, AC12).
```

**Why** — Synthetic inputs make failure ordering and negative effects observable without a real profile.

### FILL IN checklist

- [ ] `driver_context.py` — retain existing argument mapping in PlaywrightConfig, changing only these keywords (AC1).
- [ ] `playwright_driver.py` — implement discovery and safe error mapping under the startup deadline (AC1).
- [ ] `playwright_driver.py` — branch before launch or Obscura and unwind partial resources (AC1, AC12).
- [ ] `playwright_driver.py` — release the client and clear fields in finally, retaining owned recording logic (AC1).
- [ ] `toolkit.py` — validate trusted attach combinations before recording setup (AC1).
- [ ] `test_browsing_cdp.py` — exercise attach validation and assert §4 outcomes (AC1, AC12).
- [ ] `test_browsing_cdp.py` — exercise attach cleanup and assert §4 outcomes (AC1, AC12).

## Acceptance Criteria

- [ ] AC1, AC12 — Discovery rejects remote, redirected, oversized and malformed responses. Only a validated browser websocket receives no_defaults=True.
- [ ] AC1, AC12 — Errors and cancellation release local resources. Browser, context and tabs survive double quit. Regression checks retain Obscura and recording.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_attach_validation -q`
- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_attach_cleanup -q`

## Test Specification

This task creates the §4 unit file. Its pytest nodes are task-local until the file exists. At handoff flag the new operand for the spec contract refresh and regeneration via `parrot sdd tests contract`. Never hand-edit the cached test contract.

- `test_attach_validation` — Reject malformed URL, redirect, remote websocket, incompatible profile/video/backend and override injection before effects.
- `test_attach_cleanup` — Timeout, partial startup, cancellation, empty contexts, ownership and double quit. Assert no launch or implicit page. Require no_defaults=True on attach and reject an unsupported client without retry.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6812
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: 320d5105f992824cbf3cb9e275555fede0bb94fb
- Closed at (UTC): 2026-12-27T02:43:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 821s · Tokens: n/a |
