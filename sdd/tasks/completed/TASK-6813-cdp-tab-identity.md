# TASK-6813: Bind live tabs and define inspection records

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6812
**Assigned-to**: unassigned

## Context

Spec §3 M2 · AC2, AC5. Two pages can share a title and URL. Separate driver identity from browsing eligibility so scraping never imports browsing.

TASK-6812 supplies external lifecycle in playwright_driver.py and test_browsing_cdp.py.

## Scope

**Ladder**: R7 · reuses Existing driver page and Pydantic. Does NOT Exist `TabRegistry` (query: `rg 'class TabRegistry' packages/ai-parrot-tools`) · est. ~140 LOC

- Track live identities and bind explicitly.
- Define six wire models.
- Verify identity invariants.

**NOT in scope**: No TabRegistry, enumerate_tabs, bind_tab or inspection records on the base. Keep metadata filtering in the toolkit.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py` | MODIFY | Track live identities and bind explicitly |
| `packages/ai-parrot-tools/src/parrot_tools/browsing/models.py` | MODIFY | Define six wire models |
| `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` | MODIFY | Verify identity invariants |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator
from parrot_tools.scraping.drivers.playwright_driver import PlaywrightDriver
import pytest
from parrot_tools.browsing.models import InspectionConfig, TabInfo
```

### Existing Signatures to Use

- `packages/ai-parrot-tools/src/parrot_tools/browsing/models.py:315` · `class WebTaskRequest(BaseModel):` marks the insertion point. Preserve its existing fields here.

- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:62` · `PlaywrightDriver.__init__` — `def __init__(self, config: Optional[PlaywrightConfig] = None) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:81` · `PlaywrightDriver.start` — `async def start(self) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:159` · `PlaywrightDriver.quit` — `async def quit(self) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py:11` · `AbstractDriver` — `class AbstractDriver(ABC):`

Only existing signatures above are baseline references. Resolve new CDP imports from the listed producer tasks or the definitions in this blueprint. Verify each before use.

### Does NOT Exist

No TabRegistry, enumerate_tabs, bind_tab or inspection records on the base. Keep metadata filtering in the toolkit.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/browsing/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/models.py#WebTaskRequest",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.__init__",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.start",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.quit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py#AbstractDriver",
    "sym:packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py#test_attach_validation"
  ]
}
```

## Implementation Notes

Use driver-local identity only. Validate sanitized filters and title retrieval races again at the MCP boundary.

## Implementation Blueprint

### Steps (in order)

1. Keep opaque IDs stable by Page and context identity within the external session. Enumerate live candidates without focusing or creating pages. Revalidate on bind before replacing _page and _context together.
2. Purge closed objects and invalidate all IDs on disconnect or quit. Distinguish unknown, stale and closed targets. Keep origin policy in browsing to avoid an import cycle.
3. Implement the six §2 schemas with strict operator bounds and exact normalized origins. Serialize UTC RFC 3339 times, monotonic millisecond durations and unavailable fields as null. Test duplicate URLs, reorder, popups, navigation and close races independently of future MCP methods.

### `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py` (MODIFY)

```python
# Edit the indicated members inside `class PlaywrightDriver(AbstractDriver):` (verified: packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:47)
# occurrences: 1 (verified: grep -Fc 'class PlaywrightDriver(AbstractDriver):' packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py)
def enumerate_tabs(self) -> list[tuple[str, str, Any]]:
    """Return internal (tab ID, context ID, Page) triples for live pages without focusing them."""
    # FILL IN: Maintain session-local mappings through lifecycle and disconnect (AC2).
def bind_tab(self, tab_id: str) -> Any:
    """Bind the matching live Page and context, rejecting unknown, stale or closed targets."""
    # FILL IN: Reject closed or stale IDs and atomically bind a live pair (AC2).
```

**Why** — The driver owns the browser connection and can distinguish external resources from resources it launched.

### `packages/ai-parrot-tools/src/parrot_tools/browsing/models.py` (MODIFY)

```python
# Insert before `class WebTaskRequest(BaseModel):` (verified: packages/ai-parrot-tools/src/parrot_tools/browsing/models.py:315)
# occurrences: 1 (verified: grep -Fc 'class WebTaskRequest(BaseModel):' packages/ai-parrot-tools/src/parrot_tools/browsing/models.py)
# Insert these models before WebTaskRequest. Retain all existing catalog types.
class InspectionConfig(BaseModel):
    """Validate operator-only settings, origins and bounds, rejecting unknown options."""
    model_config = {"extra": "forbid", "strict": True}
    connection_mode: Literal["launch", "attach"] = "launch"
    cdp_endpoint_url: str | None = None
    include_other_contexts: bool = False
    capture_console: bool = True
    capture_network: bool = True
    max_console_messages: int = Field(default=1000, ge=1, le=5000)
    max_network_requests: int = Field(default=500, ge=1, le=5000)
    allowed_origins: list[str] = Field(default_factory=list)
    allow_json_bodies: bool = False
    capture_websockets: bool = False
    allow_interception: bool = False
    # FILL IN: normalize exact origins and validate operator policy per §2 (AC2, AC5).

class TabInfo(BaseModel):
    """Expose scrubbed metadata for one authorized page."""
    tab_id: str
    context_id: str
    title: str
    url: str
    selected: bool

class ConsoleEntry(BaseModel):
    """Represent a bounded console event or uncaught exception."""
    id: str
    seq: int
    timestamp: datetime
    navigation: int
    source: Literal["console", "pageerror"]
    level: Literal["debug", "info", "log", "warning", "error"]
    message: str
    truncated: bool
    # FILL IN: preserve original type and nullable url, line, column, stack per §2 (AC3).

class NetworkEntry(BaseModel):
    """Represent the latest sanitized state of one HTTP hop."""
    request_id: str
    seq: int
    timestamp: datetime
    navigation: int
    method: str
    url: str
    resource_type: str
    state: Literal["pending", "headers", "finished", "failed"]
    intercepted: bool
    # FILL IN: nullable status, mime, duration_ms, size_bytes, failure, redirected_from/to (AC4).

class FrameEntry(BaseModel):
    """Represent direction, size and permitted sanitized text from one socket."""
    id: str
    seq: int
    timestamp: datetime
    navigation: int
    socket_id: str
    url: str
    direction: Literal["sent", "received"]
    kind: Literal["text", "binary"]
    size_bytes: int
    preview: str | None = None
    truncated: bool

class CapturePage(BaseModel):
    """Validate a bounded single-stream result, cursor and gap metadata."""
    capture_id: str
    tab_id: str
    started_at: datetime
    items: list[ConsoleEntry] | list[NetworkEntry] | list[FrameEntry]
    next_cursor: str | None
    has_more: bool
    dropped: int
    gap: bool
    # FILL IN: reject mixed streams and enforce serialized limits and UTC (AC5).
```

**Why** — Pydantic validates wire data before the toolkit can apply side effects.

### `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` (MODIFY)

```python
# Append after the complete definition beginning `async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:`
# Expected occurrences: 1 in TASK-6812 CREATE blueprint. File absent at planning.
# Verify before editing with grep -Fc 'async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:' packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py. Stop on drift.
from parrot_tools.browsing.models import InspectionConfig, TabInfo

@pytest.mark.asyncio
async def test_tab_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Duplicate URL/title, filters, context isolation, reordered pages, popup, navigation, close during title retrieval, unknown and expired IDs."""
    # FILL IN: exercise tab identity and assert §4 outcomes (AC2, AC5).
```

**Why** — Synthetic inputs make failure ordering and negative effects observable without a real profile.

### FILL IN checklist

- [ ] `playwright_driver.py` — Maintain session-local mappings through lifecycle and disconnect (AC2).
- [ ] `playwright_driver.py` — Reject closed or stale IDs and atomically bind a live pair (AC2).
- [ ] `models.py` — normalize exact origins and validate operator policy per §2 (AC2, AC5).
- [ ] `models.py` — preserve original type and nullable url, line, column, stack per §2 (AC3).
- [ ] `models.py` — nullable status, mime, duration_ms, size_bytes, failure, redirected_from/to (AC4).
- [ ] `models.py` — reject mixed streams and enforce serialized limits and UTC (AC5).
- [ ] `test_browsing_cdp.py` — exercise tab identity and assert §4 outcomes (AC2, AC5).

## Acceptance Criteria

- [ ] AC2, AC5 — Live identities survive reorder and navigation. Closed, stale and unknown targets never cause fallback, page creation or focus.
- [ ] AC2, AC5 — All six schemas enforce §2 field contracts. Reject wildcard origins, coerced booleans, unknown settings and counts outside 1–5000.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_tab_identity -q`

## Test Specification

- Exercise config parsing, field bounds, homogeneous page validation and UTC JSON serialization. Keep browser-side filter and title race assertions for the session tools task.
- `test_tab_identity` — Duplicate URL/title, filters, context isolation, reordered pages, popup, navigation, close during title retrieval, unknown and expired IDs.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6813
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: 6a9568a0542025049923351980de838a6a806848
- Closed at (UTC): 2026-12-27T02:57:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 702s · Tokens: n/a |
