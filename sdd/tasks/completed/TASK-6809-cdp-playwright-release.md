# TASK-6809: Coordinate Playwright 1.60.0 with QuerySource

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Spec §3 M8 · AC12. Playwright 1.52.0 lacks the required attach contract. The current lock selects QuerySource 5.3.0 (§7).

Exclusive access to both package manifests, uv.lock and dependency resolution. Schedule first. A compatible published QuerySource release is an external prerequisite.

## Scope

**Ladder**: R5 · reuses Playwright `chromium.connect_over_cdp` — `packages/ai-parrot/pyproject.toml:471` and `packages/ai-parrot-tools/pyproject.toml:74` · est. ~0 LOC

- Pin the agents extra.
- Raise the standalone scraping floor.
- Resolve both published packages.

**NOT in scope**: No verified compatible QuerySource version in this lock. No workspace override, simulated metadata, compatibility shim or QuerySource repository changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/pyproject.toml` | MODIFY | Pin the agents extra |
| `packages/ai-parrot-tools/pyproject.toml` | MODIFY | Raise the standalone scraping floor |
| `uv.lock` | MODIFY | Resolve both published packages |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports required.

### Existing Signatures to Use

- `packages/ai-parrot/pyproject.toml:239,728` and `packages/ai-parrot-tools/pyproject.toml:78` require `querysource>=5.3.0`.
- `uv.lock:10577–10578` selects playwright 1.52.0 and `uv.lock:12550–12551` selects querysource 5.3.0.

### Does NOT Exist

No verified compatible QuerySource version in this lock. No workspace override, simulated metadata, compatibility shim or QuerySource repository changes.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "uv.lock",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Read §7 before changing files. The dependency pair, browser image and lock must remain consistent.

## Implementation Blueprint

### Steps (in order)

1. Inspect published QuerySource metadata within >=5.3.0 and its browser service for removed expose_binding(handle=...) usage first. The pinned 5.3.0 release conflicts. If the prerequisite is missing, leave the task pending and all three files unchanged.
2. Apply both constraints together and run `uv lock --upgrade-package querysource --upgrade-package playwright` then `uv lock --check`. Review unrelated churn because the workspace also installs the aggregate extra.
3. Use isolated environments for standalone scraping and aggregate installs on Python 3.11–3.13. Refresh matching Chromium in clean CI and smoke test QuerySource, installed Chrome, recording and Obscura. Preserve the shared editable venv. Roll back the pins, lock and browser image together on regression.

### `packages/ai-parrot/pyproject.toml` (MODIFY)

```toml
# Replace the agents entry `    "playwright==1.52.0",` (verified: packages/ai-parrot/pyproject.toml:471)
# occurrences: 1 (verified: grep -Fc '    "playwright==1.52.0",' packages/ai-parrot/pyproject.toml)
    "playwright==1.60.0",
```

**Why** — The aggregate environment resolves the exact agents pin.

### `packages/ai-parrot-tools/pyproject.toml` (MODIFY)

```toml
# Replace the scraping entry `scraping = ["selenium>=4.35", "undetected-chromedriver>=3.5", "webdriver-manager>=4.0", "playwright>=1.52", "rapidfuzz>=3.0"]` (verified: packages/ai-parrot-tools/pyproject.toml:74)
# occurrences: 1 (verified: grep -Fc 'scraping = ["selenium>=4.35", "undetected-chromedriver>=3.5", "webdriver-manager>=4.0", "playwright>=1.52", "rapidfuzz>=3.0"]' packages/ai-parrot-tools/pyproject.toml)
scraping = ["selenium>=4.35", "undetected-chromedriver>=3.5", "webdriver-manager>=4.0", "playwright>=1.60.0", "rapidfuzz>=3.0"]
```

**Why** — Standalone installs also need the new connection option.

### `uv.lock` (MODIFY)

```bash
# Locate generated package `version = "1.52.0"` (verified: uv.lock:10578)
# occurrences: 1 (verified: grep -Fc 'version = "1.52.0"' uv.lock)
# Locate the playwright package. Regenerate using uv only.
# FILL IN: Verify selected versions, artifacts and dependency edges against published metadata (AC12).
uv lock --upgrade-package querysource --upgrade-package playwright
uv lock --check
```

**Why** — Only real resolution can establish compatibility with the published QuerySource release.

### FILL IN checklist

- [ ] `uv.lock` — Verify selected versions, artifacts and dependency edges against published metadata (AC12).

## Acceptance Criteria

- [ ] AC12 — Published QuerySource accepts 1.60.0 with no override, synthetic metadata or incompatible browser binding. Both extras resolve and uv lock --check succeeds.
- [ ] AC12 — Document real install and smoke-test results and defer attachment-specific evidence to the browser scenarios.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_playwright_driver.py -q`

## Test Specification

- Published QuerySource accepts 1.60.0 with no override, synthetic metadata or incompatible browser binding. Both extras resolve and uv lock --check succeeds. Document real install and smoke-test results and defer attachment-specific evidence to the browser scenarios.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note

Done 2026-12-27 from a host session. Implementation: `65168357fd30008cba5967b3d89825ffeea56fdf`.

- `ai-parrot[agents]` pins `playwright==1.60.0`; `ai-parrot-tools[scraping]` requires `playwright>=1.60.0`.
- `uv.lock` selects playwright 1.60.0 and the published querysource 5.3.2 (requires `playwright>=1.60.0`).
  No override or shim. `uv lock --check` passes.
- Isolated installs on Python 3.11, 3.12 and 3.13 succeeded for both extras. The standalone scraping
  install resolves the newest allowed Playwright (1.66.1); the aggregate install resolves 1.60.0.
- Smoke (all six environments): QuerySource PlaywrightService page load, Chromium and installed Chrome
  launch, `connect_over_cdp(no_defaults=True)` with the external Chrome surviving close, video recording.
  Obscura attach passed on 1.60.0 and 1.66.1 (Python 3.12).
- Tests: task validation 78 passed; the five contract files 120 passed on playwright 1.60.0.
- Logs: `artifacts/logs/FEAT-1087/TASK-6809-*` (git-ignored, this worktree only).
- Attachment-specific evidence is deferred to the browser scenarios.
- No CI workflow or Dockerfile in this repository pins a Playwright browser image, so none changed.

**Upstream defect (present in querysource 5.3.0 and 5.3.2):** `querysource.interfaces.playwright_service`
imports `NotSupported`, `TimeOutError` and `ComponentError`, which `querysource.exceptions` does not define.
The module cannot be imported as published. The smoke script injected stand-in classes to exercise it.
