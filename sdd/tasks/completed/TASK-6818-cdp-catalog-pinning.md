# TASK-6818: Pin confirmed catalog actions to the selected capture

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6813, TASK-6816, TASK-6817
**Assigned-to**: unassigned

## Context

Spec §3 M4 · AC2, AC5, AC6. An action can expand while another caller switches tabs. Pin the capture after expansion and keep checking it through final extraction.

TASK-6813 supplies earlier browsing/models.py edits and live Page binding. TASK-6816 supplies execute_plan_steps guard propagation and final extraction check. TASK-6817 supplies selection guard, browsing/toolkit.py and shared unit file.

## Scope

**Ladder**: R7 · reuses Toolkit discovery, confirmations, run lock. Does NOT Exist `select_tab` (query: `rg 'def select_tab' packages/ai-parrot-tools`) · est. ~240 LOC

- Forward and pin capture across all entry points.
- Extend structured request.
- Race selection and catalog calls.

**NOT in scope**: WebTaskRequest has no capture_id on the base. No public guard API or attach-specific executor signature. Leave diagnostics separate.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py` | MODIFY | Forward and pin capture across all entry points |
| `packages/ai-parrot-tools/src/parrot_tools/browsing/models.py` | MODIFY | Extend structured request |
| `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` | MODIFY | Race selection and catalog calls |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Any, Dict, List, Optional, Union
from parrot_tools.scraping.executor import _CaptureViolation, execute_plan_steps
from .composer import ResolvedAction, expand_sequence
from .models import WebTaskRequest
import pytest
```

### Existing Signatures to Use

- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:384` · `WebBrowsingToolkit.run_site_action` — `async def run_site_action(self, site: str, action: str, params: Optional[Dict[str, Any]] = None, include_requires: bool = True, stop_on_error: bool = True) -> Dict[str, Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:422` · `WebBrowsingToolkit.run_site_sequence` — `async def run_site_sequence(self, site: str, plan: List[Union[str, Dict[str, Any]]], params: Optional[Dict[str, Any]] = None, include_requires: bool = True, stop_on_error: bool = True) -> Dict[str, Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:464` · `WebBrowsingToolkit.execute_web_task` — `async def execute_web_task(self, request: Dict[str, Any]) -> Dict[str, Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:587` · `WebBrowsingToolkit._run_resolved_sequence` — `async def _run_resolved_sequence(self, site: str, requested: List[str], sequence: List[ResolvedAction], *, stop_on_error: bool) -> Dict[str, Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:634` · `WebBrowsingToolkit._run_one` — `async def _run_one(self, driver: AbstractDriver, site_info: SiteInfo, resolved: ResolvedAction) -> ActionRunSummary:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/models.py:315` · `WebTaskRequest` — `class WebTaskRequest(BaseModel):`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/models.py:95` · `SiteInfo` — `class SiteInfo(BaseModel):`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/composer.py:29` · `ResolvedAction` — `class ResolvedAction:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/composer.py:157` · `expand_sequence` — `async def expand_sequence(catalog: ActionCatalog, site: str, plan: Sequence[Union[str, Dict[str, Any]]], shared_params: Optional[Dict[str, Any]] = None, *, include_requires: bool = True) -> List[ResolvedAction]:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/catalog.py:146` · `ActionCatalog.resolve_site` — `async def resolve_site(self, query: str) -> SiteInfo:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py:64` · `execute_plan_steps` — `async def execute_plan_steps(driver: AbstractDriver, plan: Optional[ScrapingPlan] = None, steps: Optional[List[Dict[str, Any]]] = None, selectors: Optional[List[Dict[str, Any]]] = None, config: Optional[DriverConfig] = None, base_url: Optional[str] = None, credential_resolver: Optional[CredentialResolverFn] = None, channel: Optional["HumanChannel"] = None) -> ScrapingResult:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py:268` · `_dispatch_step` — `async def _dispatch_step(driver: AbstractDriver, step: ScrapingStep, base_url: str, timeout: int, step_extracted: Dict[str, Any], *, credential_resolver: Optional[CredentialResolverFn] = None, channel: Optional["HumanChannel"] = None) -> bool:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/models.py:907` · `ScrapingResult` — `class ScrapingResult:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py:11` · `AbstractDriver` — `class AbstractDriver(ABC):`

Only existing signatures above are baseline references. Resolve new CDP imports from the listed producer tasks or the definitions in this blueprint. Verify each before use.

### Does NOT Exist

WebTaskRequest has no capture_id on the base. No public guard API or attach-specific executor signature. Leave diagnostics separate.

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
      "path": "packages/ai-parrot-tools/src/parrot_tools/browsing/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.run_site_action",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.run_site_sequence",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.execute_web_task",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit._run_resolved_sequence",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit._run_one",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/models.py#WebTaskRequest",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/models.py#SiteInfo",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/composer.py#ResolvedAction",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/composer.py#expand_sequence",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/catalog.py#ActionCatalog.resolve_site",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py#execute_plan_steps",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py#_dispatch_step",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/models.py#ScrapingResult",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py#AbstractDriver",
    "sym:packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py#test_attach_validation"
  ]
}
```

## Implementation Notes

Resolve SiteInfo.base_url against exact scheme, host and effective port. Domain aliases alone cannot authorize a different origin.

## Implementation Blueprint

### Steps (in order)

1. Thread optional capture_id through both catalog calls and WebTaskRequest into the private helper. Check after expansion under _run_lock because selection can change while resolving the site.
2. Require a nonempty allowlist, exact approved site and top-level origin, live Page identity and matching session/capture. Preflight incompatible steps including nested actions. Keep confirmations and reject connection overrides, target changes and disallowed destinations before effects.
3. Install the private synchronous driver guard only for this sequence. Check generation and origin on every dispatch and before final extraction. Invalidate immediately on violation, propagate past _run_one and remove the guard in finally. Never retry a mutation or replace the tab.
4. Preserve legacy launch successes and framework confirmation errors. Sanitize attach failures before logging and return one structured failure even for execute_web_task. Exercise delayed expansion, nested target changes, concurrent clear, reload, close and two clients.

### `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py` (MODIFY)

```python
# Edit the indicated members inside `class WebBrowsingToolkit(WebScrapingToolkit):` (verified: packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:64)
# occurrences: 1 (verified: grep -Fc 'class WebBrowsingToolkit(WebScrapingToolkit):' packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py)
# Update these existing methods in place, retaining launch behavior.
async def run_site_action(self, site: str, action: str, params: Optional[Dict[str, Any]] = None,
    include_requires: bool = True, stop_on_error: bool = True, capture_id: str | None = None) -> Dict[str, Any]:
    """Require a current capture and approved site in attach mode before any action."""
    # FILL IN: forward capture_id after expansion (AC6).
async def run_site_sequence(self, site: str, plan: List[Union[str, Dict[str, Any]]],
    params: Optional[Dict[str, Any]] = None, include_requires: bool = True,
    stop_on_error: bool = True, capture_id: str | None = None) -> Dict[str, Any]:
    """Pin the approved target across the entire expanded sequence or fail closed."""
    # FILL IN: forward capture_id with the plan (AC6).
async def execute_web_task(self, request: Dict[str, Any]) -> Dict[str, Any]:
    """Forward validated capture_id and preserve structured failure semantics."""
    # FILL IN: forward req.capture_id and preserve failures (AC6).

async def _run_resolved_sequence(
    self, site: str, requested: List[str], sequence: List[ResolvedAction],
    *, stop_on_error: bool, capture_id: str | None = None,
) -> Dict[str, Any]:
    """Pin one authorized page under the existing sequence lock."""
    # FILL IN: validate before effects, install driver._capture_guard and remove in finally (AC6).
    # Guard accepts ScrapingStep or None for extraction and raises _CaptureViolation.
    # In _run_one re-raise _CaptureViolation before the broad handler.
```

**Why** — The toolkit owns the session lock, tool discovery and approval policy across calls.

### `packages/ai-parrot-tools/src/parrot_tools/browsing/models.py` (MODIFY)

```python
# Update fields inside `class WebTaskRequest(BaseModel):` (verified: packages/ai-parrot-tools/src/parrot_tools/browsing/models.py:315)
# occurrences: 1 (verified: grep -Fc 'class WebTaskRequest(BaseModel):' packages/ai-parrot-tools/src/parrot_tools/browsing/models.py)
# Append after stop_on_error within WebTaskRequest. Keep _exactly_one_target unchanged.
capture_id: str | None = None
```

**Why** — Pydantic validates wire data before the toolkit can apply side effects.

### `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` (MODIFY)

```python
# Append after the complete definition beginning `async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:`
# Expected occurrences: 1 in TASK-6812 CREATE blueprint. File absent at planning.
# Verify before editing with grep -Fc 'async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:' packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py. Stop on drift.
@pytest.mark.asyncio
async def test_session_races(monkeypatch: pytest.MonkeyPatch) -> None:
    """Race selection with catalog expansion, reload, close and a second client."""
    # FILL IN: exercise session races and assert §4 outcomes (AC2, AC5, AC6).
```

**Why** — Synthetic inputs make failure ordering and negative effects observable without a real profile.

### FILL IN checklist

- [ ] `toolkit.py` — forward capture_id after expansion (AC6).
- [ ] `toolkit.py` — forward capture_id with the plan (AC6).
- [ ] `toolkit.py` — forward req.capture_id and preserve failures (AC6).
- [ ] `toolkit.py` — validate before effects, install driver._capture_guard and remove in finally (AC6).
- [ ] `test_browsing_cdp.py` — exercise session races and assert §4 outcomes (AC2, AC5, AC6).

## Acceptance Criteria

- [ ] AC2, AC5, AC6 — All three entry points reject stale, foreign or unauthorized targets before effects. Confirmations remain mandatory in attach.
- [ ] AC2, AC5, AC6 — Nested dispatch and final extraction fail closed even with stop_on_error=False. A competing tab switch cannot retarget execution or leave a guard installed.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py::test_session_races -q`

## Test Specification

- `test_session_races` — Race selection with catalog expansion, reload, close and a second client. Reject stale generations, cross-origin steps, disabled tools and confirmation bypass.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6818
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: 42f5dd924832c68cff42185446fbb64f77c55e52
- Closed at (UTC): 2026-12-27T03:33:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | packages/ai-parrot-tools/tests/scraping/test_browsing_screencast.py::test_real_playwright_session_produces_webm_recording :: command=pytest packages/ai-parrot-tools/tests/scraping/test_browsing_screencast.py :: prerequisite=launchable Chrome with a writable profile directory |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 297s · Tokens: 203898 |
