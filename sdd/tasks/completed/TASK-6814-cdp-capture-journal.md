# TASK-6814: Record bounded console and network evidence

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6813
**Assigned-to**: unassigned

## Context

Spec §3 M3 · AC3–5, AC8. The driver getter only copies _responses. A selection needs incremental sanitized evidence independent of browser history.

TASK-6813 supplies InspectionConfig, ConsoleEntry, NetworkEntry, FrameEntry, CapturePage and shared unit tests.

## Scope

**Ladder**: R7 · reuses OutputScrubber, Page events, collections and monotonic clock. Does NOT Exist `CaptureJournal` (query: `rg 'class CaptureJournal' packages/ai-parrot-tools`) · est. ~280 LOC

- Implement one selected-page journal.
- Verify ordering, privacy and budgets.

**NOT in scope**: No CaptureJournal on the base. Never fill _responses, inspect console arguments, replay traffic or implement public diagnostic tools here.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/browsing/capture.py` | CREATE | Implement one selected-page journal |
| `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` | MODIFY | Verify ordering, privacy and budgets |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Any
from parrot.security.redaction import OutputScrubber
from .models import CapturePage, ConsoleEntry, FrameEntry, InspectionConfig, NetworkEntry
import pytest
from parrot_tools.browsing.capture import CaptureJournal
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/security/redaction.py:156` · `OutputScrubber` — `class OutputScrubber:`
- `packages/ai-parrot/src/parrot/security/redaction.py:174` · `OutputScrubber.__init__` — `def __init__(self, policy: Optional[ScrubPolicy] = None, tool_name: str = "unknown") -> None:`
- `packages/ai-parrot/src/parrot/security/redaction.py:190` · `OutputScrubber.scrub` — `def scrub(self, value: Any, tool_name: Optional[str] = None) -> Any:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:520` · `PlaywrightDriver.get_network_responses` — `async def get_network_responses(self) -> List[Dict[str, Any]]:`

Only existing signatures above are baseline references. Resolve new CDP imports from the listed producer tasks or the definitions in this blueprint. Verify each before use.

### Does NOT Exist

No CaptureJournal on the base. Never fill _responses, inspect console arguments, replay traffic or implement public diagnostic tools here.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/browsing/capture.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/redaction.py#OutputScrubber",
    "sym:packages/ai-parrot/src/parrot/security/redaction.py#OutputScrubber.__init__",
    "sym:packages/ai-parrot/src/parrot/security/redaction.py#OutputScrubber.scrub",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.get_network_responses",
    "sym:packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py#test_attach_validation"
  ]
}
```

## Implementation Notes

An update moves the same record ID forward. A cursor must never skip that new version or consume another reader’s data.

## Implementation Blueprint

### Steps (in order)

1. Bind one journal to a unique session/capture scope before registration. Subscribe synchronously to console, pageerror, request, response, requestfinished and requestfailed. Own page/socket listener lifetimes here. Fence old callbacks after every await and unwind partial registration without waiting on the run lock.
2. Correlate by Request identity. Keep a single latest version per hop with a higher sequence on each update. Link redirects, ignore orphan events and distinguish failure before or after headers from completed HTTP errors. Record navigation boundaries. Never block callbacks on unbounded work.
3. Strip URL credentials, queries and fragments, sensitive assignments and whole header lines before OutputScrubber. Recursively sanitize text, embedded URLs, locations, stack, frames and errors before storage and release. Keep only normalized MIME and length as header evidence. Retain neither bodies, post data, cookies nor remote handles. Allow bounded weak references only.
4. Cap counts per config, frames at 500, serialized evidence at 4 MiB, age at 15 minutes, strings at 4 KiB, stack at 16 KiB and lists at 128 KiB. Bound pending maps, handlers, references and tombstones. Evict oldest on writes and prune on reads and expiry. Count losses including unfit records.
5. Bind opaque cursors to session, capture, stream, normalized filters and last scanned sequence. Scan ascending, advance past nonmatches, preserve the next match and resume at the oldest retained entry with gap on overrun. Reject invalid cursors. Keep reads nonconsuming and details local.

### `packages/ai-parrot-tools/src/parrot_tools/browsing/capture.py` (CREATE)

```python
"""Bounded evidence for an explicitly selected Page."""
from typing import Any
from parrot.security.redaction import OutputScrubber
from .models import CapturePage, ConsoleEntry, FrameEntry, InspectionConfig, NetworkEntry


class CaptureJournal:
    """Retain bounded, scrubbed evidence from one explicitly selected page."""
    def __init__(self, config: InspectionConfig, tab_id: str, capture_id: str) -> None:
        """Bind validated limits and immutable scope before collecting evidence."""
        self._scrubber = OutputScrubber()
        # FILL IN: scoped indexes, budgets, generation and expiry timer (AC5).
    def subscribe(self, page: Any) -> None:
        """Register selected-page listeners once and unwind partial setup on error."""
        # FILL IN: attach exact callbacks, rollback and sanitize before retention (AC3–5, AC8).
    def read(self, stream: str, filters: dict[str, Any], cursor: str | None, limit: int) -> CapturePage:
        """Validate stream and cursor, paginate sanitized updates and signal data loss."""
        # FILL IN: nonconsuming filtered paging and loss accounting per §2 (AC4–5).
    def detail(self, stream: str, entry_id: str) -> ConsoleEntry | NetworkEntry:
        """Return one retained record or report entry_unavailable without leaking foreign IDs."""
        # FILL IN: prune and check stream membership without revealing foreign IDs (AC5).
    def dispose(self) -> None:
        """Invalidate callbacks, detach handlers, cancel expiry and discard retained data."""
        # FILL IN: invalidate first, unhook page and sockets and clear references (AC5, AC8).
```

**Why** — A capture-scoped journal lets old callbacks be invalidated without touching other pages.

### `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` (MODIFY)

```python
# Append after the complete definition beginning `async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:`
# Expected occurrences: 1 in TASK-6812 CREATE blueprint. File absent at planning.
# Verify before editing with grep -Fc 'async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:' packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py. Stop on drift.
from parrot_tools.browsing.capture import CaptureJournal

@pytest.mark.asyncio
async def test_event_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    """Logs, page errors, redirection, duplicate URLs, abort, orphan events, pending→finished after cursor and concurrent completion."""
    # FILL IN: exercise event versions and assert §4 outcomes (AC3–5, AC8).

@pytest.mark.asyncio
async def test_capture_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Invalid cursor, mismatched filters, zero/maximum limits, eviction gaps, TTL, byte overflow, oversized entries and late callbacks."""
    # FILL IN: exercise capture bounds and assert §4 outcomes (AC3–5, AC8).

@pytest.mark.asyncio
async def test_evidence_privacy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Inject synthetic secrets and prompt text into every field, including titles and exceptions."""
    # FILL IN: exercise evidence privacy and assert §4 outcomes (AC3–5, AC8).
```

**Why** — Synthetic inputs make failure ordering and negative effects observable without a real profile.

### FILL IN checklist

- [ ] `capture.py` — scoped indexes, budgets, generation and expiry timer (AC5).
- [ ] `capture.py` — attach exact callbacks, rollback and sanitize before retention (AC3–5, AC8).
- [ ] `capture.py` — nonconsuming filtered paging and loss accounting per §2 (AC4–5).
- [ ] `capture.py` — prune and check stream membership without revealing foreign IDs (AC5).
- [ ] `capture.py` — invalidate first, unhook page and sockets and clear references (AC5, AC8).
- [ ] `test_browsing_cdp.py` — exercise event versions and assert §4 outcomes (AC3–5, AC8).
- [ ] `test_browsing_cdp.py` — exercise capture bounds and assert §4 outcomes (AC3–5, AC8).
- [ ] `test_browsing_cdp.py` — exercise evidence privacy and assert §4 outcomes (AC3–5, AC8).

## Acceptance Criteria

- [ ] AC3–5, AC8 — The same ID can reappear with higher sequence after pending. Redirect links and failed versus completed states are correct.
- [ ] AC3–5, AC8 — Loss and gap are visible. Expiry, eviction, oversize, filtered reads, stale callbacks and socket cleanup meet §2. No synthetic secrets survive.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_event_versions -q`
- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_capture_bounds -q`
- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_evidence_privacy -q`

## Test Specification

- `test_event_versions` — Logs, page errors, redirection, duplicate URLs, abort, orphan events, pending→finished after cursor and concurrent completion.
- `test_capture_bounds` — Invalid cursor, mismatched filters, zero/maximum limits, eviction gaps, TTL, byte overflow, oversized entries and late callbacks.
- Use synthetic journal events and inspect retained snapshots and captured logs here. Extend the same assertions through the MCP boundary in the session and stdio tests.
- `test_evidence_privacy` — Inject synthetic secrets and prompt text into every field, including titles and exceptions. Check memory snapshots, errors, MCP output and captured logs.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6814
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: 11bd843785a86803ee2561dc2307991444899659
- Closed at (UTC): 2026-12-27T03:16:05+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 1008s · Tokens: n/a |
