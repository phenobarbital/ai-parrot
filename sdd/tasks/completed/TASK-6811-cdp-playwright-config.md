# TASK-6811: Validate external mode in PlaywrightConfig

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Spec §3 M1 · AC1. The low-level dataclass also has direct callers. Reject unsafe combinations even if upstream validation is bypassed.

Only the Playwright dataclass changes. It has no import dependency on DriverConfig or the live browser.

## Scope

**Ladder**: R7 · reuses DriverRegistry and connect_over_cdp. Does NOT Exist `ChromeAttachment` (query: `rg 'class ChromeAttachment' packages/ai-parrot-tools`) · est. ~115 LOC

- Validate external configuration.

**NOT in scope**: No third engine or ChromeAttachment. Keep Obscura separate and leave driver startup to its consumer.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py` | MODIFY | Validate external configuration |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Literal
```

### Existing Signatures to Use

- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py:11` · `PlaywrightConfig` — `class PlaywrightConfig:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py:108` · `PlaywrightConfig.__post_init__` — `def __post_init__(self) -> None:`

### Does NOT Exist

No third engine or ChromeAttachment. Keep Obscura separate and leave driver startup to its consumer.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py#PlaywrightConfig",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py#PlaywrightConfig.__post_init__"
  ]
}
```

## Implementation Notes

engine and cdp_endpoint_url are at lines 101–102. Dataclass validation runs in __post_init__.

## Implementation Blueprint

### Steps (in order)

1. Append the field at the end of the dataclass to preserve positional callers. Check the literal at runtime because dataclass annotations alone do not reject invalid strings.
2. Extend __post_init__ without broadening the engine set. Reject attach with a non-Playwright engine, non-Chromium type, missing endpoint or context-changing arguments. Ignore headless for attach.
3. Exercise default, direct and Obscura construction. Keep the dataclass isolated (37 affected symbols). The lifecycle task supplies negative unit cases.

### `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py` (MODIFY)

```python
# Edit the indicated members inside `class PlaywrightConfig:` (verified: packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py:11)
# occurrences: 1 (verified: grep -Fc 'class PlaywrightConfig:' packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py)
# Extend the typing import with Literal and append after obscura_allow_private_network.
connection_mode: Literal["launch", "attach"] = "launch"

# In __post_init__ keep the engine, browser and Obscura checks.
# FILL IN: Reject unknown modes and incompatible external settings before setup (AC1).
```

**Why** — Direct driver construction must enforce the same policy before browser I/O.

### FILL IN checklist

- [ ] `playwright_config.py` — Reject unknown modes and incompatible external settings before setup (AC1).

## Acceptance Criteria

- [ ] AC1 — The dataclass rejects conflicting launch options in attach before startup and retains existing defaults on launch.
- [ ] AC1 — Direct construction cannot combine external Chrome with Obscura, recording or emulation.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_playwright_driver.py::TestPlaywrightDriverIsAbstractDriver -q`

## Test Specification

- The dataclass rejects conflicting launch options in attach before startup and retains existing defaults on launch. Direct construction cannot combine external Chrome with Obscura, recording or emulation.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6811
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: da15977fa4f96f58dbf41a91fe179c38f8e2e84b
- Closed at (UTC): 2026-12-26T20:03:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: unknown · Tokens: n/a |
