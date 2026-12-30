# TASK-6816: Propagate guard failures and protect final extraction

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6815
**Assigned-to**: unassigned

## Context

Spec §3 M4 · AC6. Step recovery currently logs ordinary exceptions and continues. Final extraction also awaits browser data outside dispatch.

TASK-6815 supplies private violation signal and earlier executor.py edit.

## Scope

**Ladder**: R7 · reuses Toolkit discovery, confirmations, run lock. Does NOT Exist `select_tab` (query: `rg 'def select_tab' packages/ai-parrot-tools`) · est. ~240 LOC

- Protect recovery and extraction.

**NOT in scope**: No attach-aware recovery on the base. Keep _dispatch_step, toolkit wiring and tests in separate tasks.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py` | MODIFY | Protect recovery and extraction |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports required.

### Existing Signatures to Use

- `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py:64` · `execute_plan_steps` — `async def execute_plan_steps(driver: AbstractDriver, plan: Optional[ScrapingPlan] = None, steps: Optional[List[Dict[str, Any]]] = None, selectors: Optional[List[Dict[str, Any]]] = None, config: Optional[DriverConfig] = None, base_url: Optional[str] = None, credential_resolver: Optional[CredentialResolverFn] = None, channel: Optional["HumanChannel"] = None) -> ScrapingResult:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py:11` · `AbstractDriver` — `class AbstractDriver(ABC):`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/models.py:907` · `ScrapingResult` — `class ScrapingResult:`

Only existing signatures above are baseline references. Resolve new CDP imports from the listed producer tasks or the definitions in this blueprint. Verify each before use.

### Does NOT Exist

No attach-aware recovery on the base. Keep _dispatch_step, toolkit wiring and tests in separate tasks.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py#execute_plan_steps",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py#AbstractDriver",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/models.py#ScrapingResult"
  ]
}
```

## Implementation Notes

Use _CaptureViolation from the dispatch task. Check _capture_guard(None) before any unguarded page access.

## Implementation Blueprint

### Steps (in order)

1. Re-raise the private violation before the broad per-step exception handler. Ordinary launch failures still use existing recovery. Keep the change local to execute_plan_steps (30 affected symbols).
2. Check the pinned driver before the final URL and page-source reads, after awaits and before releasing extracted data. Keep violations out of ordinary extraction error recovery and logs.
3. Exercise ordinary failure and extraction paths to preserve launch behavior. The catalog consumer tests denial with stop_on_error disabled.

### `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py` (MODIFY)

```python
# Update execute_plan_steps above `async def _dispatch_step(` (verified: packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py:268)
# occurrences: 1 (verified: grep -Fc 'async def _dispatch_step(' packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py)
# Edit async def execute_plan_steps( above the §6 dispatch anchor.
# occurrences: 1 (verified: grep -Fc 'async def execute_plan_steps(' packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py) at line 64
# Before the existing broad handler in the step loop:
except _CaptureViolation:
    raise

# Outside ordinary extraction recovery, immediately before browser reads:
guard = getattr(driver, "_capture_guard", None)
if guard is not None:
    guard(None)
# FILL IN: fence every await and release point without swallowing violations (AC6).
```

**Why** — The executor sees nested steps and page reads that an outer catalog check cannot observe.

### FILL IN checklist

- [ ] `executor.py` — fence every await and release point without swallowing violations (AC6).

## Acceptance Criteria

- [ ] AC6 — A capture violation escapes even when the ordinary step would recover. No later steps, extraction or raw exception logging occur.
- [ ] AC6 — The guard also protects empty plans and final extraction. Ordinary drivers retain existing behavior.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_executor.py::TestExecutePlanSteps -q`

## Test Specification

The executor suite runs at task scope. The five-file §4 regression contract covers the catalog callers separately. Verify an invalidated guard prevents the page-source read after awaiting the URL.

- A capture violation escapes even when the ordinary step would recover. No later steps, extraction or raw exception logging occur. The guard also protects empty plans and final extraction. Ordinary drivers retain existing behavior.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6816
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: 488c1f1fa317003de72d19534a09bb880ba8f3b4
- Closed at (UTC): 2026-12-27T02:25:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 105s · Tokens: n/a |
