# TASK-6819: Expose sanitized HAR, JSON and WebSocket evidence

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6814, TASK-6817, TASK-6818
**Assigned-to**: unassigned

## Context

Spec §3 M5 · AC5, AC7, AC8. Ordinary request detail must stay body-free. Advanced access has its own approval, resource limits and lifetime checks.

TASK-6814 supplies CaptureJournal frame lifetimes, snapshots and weak response references. TASK-6817 supplies capture validation and instance discovery. TASK-6818 supplies guarded browsing/toolkit.py and shared unit tests.

## Scope

**Ladder**: R7 · reuses Page.route and CDP session. Does NOT Exist `TabDiagnostics` (query: `rg 'class TabDiagnostics' packages/ai-parrot-tools`) · est. ~290 LOC

- Build private snapshot and body helpers.
- Expose bounded internal diagnostic views.
- Wire three evidence tools.
- Test data limits and permissions.

**NOT in scope**: No TabDiagnostics class. record_har only logs advice. Do not start native capture, add file output or store a body.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/browsing/diagnostics.py` | CREATE | Build private snapshot and body helpers |
| `packages/ai-parrot-tools/src/parrot_tools/browsing/capture.py` | MODIFY | Expose bounded internal diagnostic views |
| `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py` | MODIFY | Wire three evidence tools |
| `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` | MODIFY | Test data limits and permissions |

## Codebase Contract (Anti-Hallucination)

> **Added after TASK-6817** (verify in `browsing/toolkit.py`): inspection tools are gated by the module
> tuples `_INSPECTION_TOOLS` (excluded in launch mode) and `_ENVELOPE_TOOLS` (JSON envelope through
> `_post_execute`). Register every new tool in them and run it through `_inspect`. `get_browser_status`
> hard-codes `json_bodies`, `websockets` and `interception` to False and `active_rule` to None: report the
> real effective values for what this task adds.

> **Correction after TASK-6814** (verify in `browsing/capture.py`): `CaptureJournal` subscribes only to
> console, pageerror, request, response, requestfinished and requestfailed. `_socket_handlers` is never
> populated and no `FrameEntry` is ever stored, so there is no existing socket path to reuse. Add the
> per-page `websocket` subscription and per-socket frame listeners in `capture.py` as part of this task
> (spec §2 and M3 frame lifetimes): generation-fenced, stored in the `frames` stream only when
> `capture_websockets` is enabled, and detached by `dispose()`. Cover it with a test.

### Verified Imports

```python
from typing import Any
from .capture import CaptureJournal
from .models import NetworkEntry
from .diagnostics import _export_har, _response_json
import pytest
```

### Existing Signatures to Use

- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:124` · `WebBrowsingToolkit.__init__` — `def __init__(self, catalog_dir: Union[str, Path] = "browsing_catalog", user_data_dir: Optional[Union[str, Path]] = None, profile_directory: Optional[str] = None, browser_channel: Optional[str] = None, max_loop_iterations: int = DEFAULT_MAX_LOOP_ITERATIONS, credential_resolver: Optional[Any] = None, human_channel: Optional[Any] = None, session_based: bool = True, headless: bool = False, confirm_runs: bool = True, **kwargs: Any) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:450` · `PlaywrightDriver.record_har` — `async def record_har(self, path: str) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:520` · `PlaywrightDriver.get_network_responses` — `async def get_network_responses(self) -> List[Dict[str, Any]]:`
- `packages/ai-parrot/src/parrot/tools/toolkit.py:697` · `AbstractToolkit._create_tool_from_method` — `def _create_tool_from_method(self, name: str, bound_method: callable) -> ToolkitTool:`
- `packages/ai-parrot/src/parrot/security/redaction.py:190` · `OutputScrubber.scrub` — `def scrub(self, value: Any, tool_name: Optional[str] = None) -> Any:`

Only existing signatures above are baseline references. Resolve new CDP imports from the listed producer tasks or the definitions in this blueprint. Verify each before use.

### Does NOT Exist

No TabDiagnostics class. record_har only logs advice. Do not start native capture, add file output or store a body.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/browsing/diagnostics.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/browsing/capture.py",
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
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.record_har",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.get_network_responses",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._create_tool_from_method",
    "sym:packages/ai-parrot/src/parrot/security/redaction.py#OutputScrubber.scrub",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/capture.py#CaptureJournal",
    "sym:packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py#test_attach_validation"
  ]
}
```

## Implementation Notes

Return only validated data in the §2 envelope. Missing or expired evidence must never trigger a fresh request.

## Implementation Blueprint

### Steps (in order)

1. Expose bounded journal snapshots and retained weak references only behind the current selection guard. Reuse the journal’s socket listeners for sockets opened during capture. Enable frames only by policy, normalize ws/wss origins to http/https, allow a 512-byte sanitized text preview only on explicitly allowed origins and keep binary or unauthorized frames metadata-only.
2. Build an inline HAR 1.2 log from finished responses only. Include creator, request, response, cache and timing objects. Use milliseconds, -1 for unknown optional values, empty sensitive collections and no payloads. Select newest fitting entries within 512 KiB, return chronologically and expose omission, loss and truncation outside log.
3. Require operator opt-in, per-read confirmation, nonempty allowlist and matching page/response origin before reading a retained finished JSON or +json response. Require identity encoding and known length ≤64 KiB. Recheck actual bytes, identity and generation, cap depth at 16 and recursively redact before returning the parsed value.
4. Hide disabled tools and confirm HAR and JSON separately. Reject unavailable, evicted, compressed, binary, malformed, oversized or foreign responses without replay, caching, raw fallback or leaked exceptions. Check disabled direct calls before data access.

### `packages/ai-parrot-tools/src/parrot_tools/browsing/diagnostics.py` (CREATE)

```python
"""Private, capture-scoped browser diagnostics."""
from typing import Any
from .capture import CaptureJournal


def _export_har(journal: CaptureJournal) -> dict[str, Any]:
    """Build a bounded inline HAR from sanitized completed hops."""
    # FILL IN: choose newest fitting entries and report omission counts (AC7).


async def _response_json(journal: CaptureJournal, request_id: str, page: Any) -> Any:
    """Read an eligible response once and return only scrubbed parsed JSON."""
    # FILL IN: apply origin, retention, type, length, depth and generation gates (AC7).
```

**Why** — Private helpers keep observation and temporary effects outside automatic tool discovery.

### `packages/ai-parrot-tools/src/parrot_tools/browsing/capture.py` (MODIFY)

```python
# Add private methods inside `class CaptureJournal:`
# Expected occurrences: 1 in TASK-6814 CREATE blueprint. File absent at planning.
# Verify before editing with grep -Fc 'class CaptureJournal:' packages/ai-parrot-tools/src/parrot_tools/browsing/capture.py. Stop on drift.
# Inside CaptureJournal, reuse pruning and the current generation.
def _finished_hops(self) -> list[NetworkEntry]:
    """Snapshot retained completed HTTP responses in sequence order."""
    # FILL IN: filter out pending, failed and expired hops (AC7).

def _response_ref(self, request_id: str) -> Any:
    """Resolve a still-live weak response reference in this capture."""
    # FILL IN: deny missing or stale references without retaining a strong copy (AC7).
# Adapt the existing socket path to expose bounded frame reads (AC8).
```

**Why** — A capture-scoped journal lets old callbacks be invalidated without touching other pages.

### `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py` (MODIFY)

```python
# Edit the indicated members inside `class WebBrowsingToolkit(WebScrapingToolkit):` (verified: packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:64)
# occurrences: 1 (verified: grep -Fc 'class WebBrowsingToolkit(WebScrapingToolkit):' packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py)
# In attach construction, before discovery, gate JSON and frames by policy.
self.confirming_tools = self.confirming_tools.union({"export_har", "get_response_json"})
# Exclude all three methods in launch.
async def export_har(self, capture_id: str) -> dict[str, Any]:
    """Return a confirmed bounded sanitized HAR snapshot in memory with omission counts."""
    # FILL IN: confirm, validate and call _export_har (AC7).
async def get_response_json(self, capture_id: str, request_id: str) -> dict[str, Any]:
    """Read one authorized retained JSON response after confirmation or fail without replay."""
    # FILL IN: confirm and invoke _response_json under a live capture guard (AC7).
async def list_websocket_frames(self, capture_id: str, socket_id: str | None = None,
    direction: str | None = None, cursor: str | None = None, limit: int = 50) -> dict[str, Any]:
    """Return scoped sanitized frame records for sent or received traffic."""
    # FILL IN: validate enabled stream, direction and journal cursor (AC8).
```

**Why** — The toolkit owns the session lock, tool discovery and approval policy across calls.

### `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` (MODIFY)

```python
# Append after the complete definition beginning `async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:`
# Expected occurrences: 1 in TASK-6812 CREATE blueprint. File absent at planning.
# Verify before editing with grep -Fc 'async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:' packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py. Stop on drift.
@pytest.mark.asyncio
async def test_advanced_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Denied, malformed, binary, expired, compressed and oversized JSON."""
    # FILL IN: exercise advanced limits and assert §4 outcomes (AC5, AC7, AC8).
```

**Why** — Synthetic inputs make failure ordering and negative effects observable without a real profile.

### FILL IN checklist

- [ ] `diagnostics.py` — choose newest fitting entries and report omission counts (AC7).
- [ ] `diagnostics.py` — apply origin, retention, type, length, depth and generation gates (AC7).
- [ ] `capture.py` — filter out pending, failed and expired hops (AC7).
- [ ] `capture.py` — deny missing or stale references without retaining a strong copy (AC7).
- [ ] `toolkit.py` — confirm, validate and call _export_har (AC7).
- [ ] `toolkit.py` — confirm and invoke _response_json under a live capture guard (AC7).
- [ ] `toolkit.py` — validate enabled stream, direction and journal cursor (AC8).
- [ ] `test_browsing_cdp.py` — exercise advanced limits and assert §4 outcomes (AC5, AC7, AC8).

## Acceptance Criteria

- [ ] AC5, AC7, AC8 — HAR parses as 1.2 and never writes files. Weak response expiry yields body_unavailable. Unapproved reads perform no I/O.
- [ ] AC5, AC7, AC8 — Frames respect direction, retention, preview and origin policies. No raw payload or secret appears in responses, memory or logs.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_advanced_limits -q`

## Test Specification

- `test_advanced_limits` — Denied, malformed, binary, expired, compressed and oversized JSON. HAR shape, byte cap, exclusions and loss. Frame truncation and counters.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6819
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: 913de55cdf6c7a9dbd0cd4a0fe6e92d35969c7dd
- Closed at (UTC): 2026-12-27T03:45:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 616s · Tokens: n/a |
