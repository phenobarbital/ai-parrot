# TASK-6810: Protect DriverConfig attachment settings

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Spec §3 M1 · AC1. A per-call browser override currently reaches data.update in merge. Allow only trusted construction to choose attachment.

DriverConfig is independent of the Playwright dataclass. Only this task changes toolkit_models.py.

## Scope

**Ladder**: R7 · reuses DriverRegistry and connect_over_cdp. Does NOT Exist `ChromeAttachment` (query: `rg 'class ChromeAttachment' packages/ai-parrot-tools`) · est. ~115 LOC

- Declare launch or attach and protect merge.

**NOT in scope**: No ChromeAttachment class or existing connection_mode. Leave the registry, browser startup and shared unit file to the consumer.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py` | MODIFY | Declare launch or attach and protect merge |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Any, Dict, Literal, Optional
from pydantic import BaseModel, model_validator
```

### Existing Signatures to Use

- `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py:71` · `DriverConfig` — `class DriverConfig(BaseModel):`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py:138` · `DriverConfig.merge` — `def merge(self, overrides: Optional[Dict[str, Any]] = None) -> DriverConfig:`

### Does NOT Exist

No ChromeAttachment class or existing connection_mode. Leave the registry, browser startup and shared unit file to the consumer.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py#DriverConfig",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py#DriverConfig.merge"
  ]
}
```

## Implementation Notes

The current endpoint and recording fields are at lines 130 and 135. Keep internal copies intact.

## Implementation Blueprint

### Steps (in order)

1. Append the field to the existing model so omitted values preserve launch. Validate attach against the original backend and browser because Edge also maps to Chromium.
2. Prevent overrides from selecting or changing connection policy before data.update. Preserve safe internal profile and recording merges in launch and the separate Obscura endpoint behavior.
3. Check construction, copy and merge with synthetic settings. Keep the high-impact model isolated (31 affected symbols). The consuming lifecycle task supplies the new negative tests.

### `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py` (MODIFY)

```python
# Edit the indicated members inside `class DriverConfig(BaseModel):` (verified: packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py:71)
# occurrences: 1 (verified: grep -Fc 'class DriverConfig(BaseModel):' packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py)
# Append after the recording field in DriverConfig.
connection_mode: Literal["launch", "attach"] = "launch"

# In merge, before data.update(overrides), preserve the existing no-overrides copy.
# FILL IN: Reject attempts to inject or replace attach settings (AC1).
# Validate incompatible attach values on model construction as well.
```

**Why** — The model is the common merge boundary for caller overrides and trusted defaults.

### FILL IN checklist

- [ ] `toolkit_models.py` — Reject attempts to inject or replace attach settings (AC1).

## Acceptance Criteria

- [ ] AC1 — Default mode remains launch and rejects invalid literals. Attach requires Playwright Chrome and valid operator settings.
- [ ] AC1 — A scrape override cannot enable attachment or replace the trusted endpoint. A safe merge still returns a separate config.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_driver_context.py -q`

## Test Specification

- Default mode remains launch and rejects invalid literals. Attach requires Playwright Chrome and valid operator settings. A scrape override cannot enable attachment or replace the trusted endpoint. A safe merge still returns a separate config.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6810
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: e0219a4fd5437e182a11856d4939aa84e81f9a0e
- Closed at (UTC): 2026-12-27T02:25:34+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 250s · Tokens: n/a |
