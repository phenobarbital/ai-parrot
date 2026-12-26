# TASK-6815: Guard every recursive executor dispatch

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Spec §3 M4 · AC6. Checking only the outer sequence leaves loop, conditional and nested dispatch exposed to a changed target.

The optional driver guard is inert on the base. This task owns only _dispatch_step and the private violation signal in executor.py.

## Scope

**Ladder**: R7 · reuses Toolkit discovery, confirmations, run lock. Does NOT Exist `select_tab` (query: `rg 'def select_tab' packages/ai-parrot-tools`) · est. ~240 LOC

- Check each nested action.

**NOT in scope**: No existing scoped capture guard. Leave execute_plan_steps, the toolkit consumer and adversarial tests to later tasks.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py` | MODIFY | Check each nested action |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports required.

### Existing Signatures to Use

- `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py:268` · `_dispatch_step` — `async def _dispatch_step(driver: AbstractDriver, step: ScrapingStep, base_url: str, timeout: int, step_extracted: Dict[str, Any], *, credential_resolver: Optional[CredentialResolverFn] = None, channel: Optional["HumanChannel"] = None) -> bool:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py:11` · `AbstractDriver` — `class AbstractDriver(ABC):`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/models.py:805` · `ScrapingStep` — `class ScrapingStep:`

### Does NOT Exist

No existing scoped capture guard. Leave execute_plan_steps, the toolkit consumer and adversarial tests to later tasks.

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
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py#_dispatch_step",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py#AbstractDriver",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/models.py#ScrapingStep"
  ]
}
```

## Implementation Notes

Use the private driver attribute _capture_guard with one step argument, or None for extraction. Keep the public executor API unchanged.

## Implementation Blueprint

### Steps (in order)

1. Define a private exception in executor.py so guard failures have an unambiguous recovery path. Limit this task to _dispatch_step (31 affected symbols) and its private signal.
2. Invoke the optional synchronous driver guard at the dispatch boundary before action access. Pass the step so a denied action cannot execute. Keep recursive calls routed through the same check and propagate the signal unchanged.
3. Run existing dispatch tests with unguarded drivers, including mocks. The extraction task handles top-level recovery and the catalog task supplies nested denial cases.

### `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py` (MODIFY)

```python
# Insert signal before and guard inside `async def _dispatch_step(` (verified: packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py:268)
# occurrences: 1 (verified: grep -Fc 'async def _dispatch_step(' packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py)
# Insert a private signal above _dispatch_step.
class _CaptureViolation(Exception):
    """Stop catalog execution immediately when the pinned target is invalid."""

# Inside _dispatch_step before the first action, retaining its signature:
guard = getattr(driver, "_capture_guard", None)
if guard is not None:
    guard(step)
# FILL IN: verify all recursive dispatch paths propagate _CaptureViolation (AC6).
```

**Why** — The executor sees nested steps and page reads that an outer catalog check cannot observe.

### FILL IN checklist

- [ ] `executor.py` — verify all recursive dispatch paths propagate _CaptureViolation (AC6).

## Acceptance Criteria

- [ ] AC6 — Each invocation checks the optional guard once before effects, including loop and conditional children. A denied child does no work.
- [ ] AC6 — Unguarded dispatch retains signatures and ordinary outcomes.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_executor.py::TestDispatchStep -q`

## Test Specification

The executor suite runs at task scope. The five-file §4 regression contract covers the catalog callers separately. Verify a spy guard rejects a child before driver invocation and receives the exact nested step.

- Each invocation checks the optional guard once before effects, including loop and conditional children. A denied child does no work. Unguarded dispatch retains signatures and ordinary outcomes.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6815
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: 81f2e4b259db0dbda5fc827a42c98fab5617a820
- Closed at (UTC): 2026-12-26T20:07:53+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: unknown · Tokens: n/a |
