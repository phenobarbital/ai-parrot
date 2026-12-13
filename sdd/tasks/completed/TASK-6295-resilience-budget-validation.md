# TASK-6295: Preserve secondary budget failures and validate resilience inputs

**Feature**: FEAT-1001 — AbstractBot tenant isolation and resilience corrections
**Spec**: `sdd/specs/bots-abstract-tech-debt-3.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6294
**Assigned-to**: unassigned
**Discovered-from**: `issue:1958245eeb41`
**Claim actor**: `agent:sdd-fix:c96cfeed`

## Context

Implements M2 of FEAT-1001. `_switch_to_secondary` currently catches BudgetError as an ordinary
secondary failure and re-raises the primary error. Construction accepts any non-dict resilience
value, so a bad value fails later at `.timeout`. TASK-6294 precedes this task because both modify
`packages/ai-parrot/src/parrot/bots/abstract.py`; no semantic dependency is implied.

## Scope

**Ladder**: R6 · reuses ResiliencePolicy (clients/models.py:26) and FakeClient harness · est. 8 LOC.

- Validate every explicit non-None resilience value during construction with the existing model.
- Preserve explicit None opt-out, inherited policy on omission, and model instance identity.
- Re-raise secondary budget errors and cancellation unchanged; retain ordinary failure chaining.
- Update the fallback method docstring and add focused regressions.

Not in scope: stream fallback changes, retry redesign, client base edits, new exception classes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | Existing constructor and fallback exception clauses |
| `packages/ai-parrot/tests/bots/test_resilience_policy.py` | MODIFY | Invalid input and secondary budget/cancellation regressions |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import asyncio
import pytest
from pydantic import ValidationError
from parrot.bots.basic import BasicBot
from parrot.clients.models import ResiliencePolicy
from parrot.core.exceptions import BudgetError, BudgetExhausted, BudgetUnsupported
```

Pydantic v2 is installed and declared; no new dependencies. AbstractBot already imports asyncio,
ResiliencePolicy and BudgetError. BudgetError and subclasses exist in core/exceptions.py:40–101.

Verified symbols:
- `sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.__init__`, resilience block :716.
- `sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._switch_to_secondary`, :1560:
  `async def _switch_to_secondary(self, secondary: AbstractClient, client: AbstractClient,
  method: str, primary_err: Exception, **llm_kwargs: Any) -> Any`.
- `sym:packages/ai-parrot/src/parrot/clients/models.py#ResiliencePolicy`, :26, Pydantic BaseModel
  with `extra="forbid"`, arbitrary_types_allowed, timeout/retry/fallback_model/secondary_llm.
- `sym:packages/ai-parrot/src/parrot/core/exceptions.py#BudgetError`, :40, base for BudgetExhausted
  and BudgetUnsupported; both accept a message.

Existing test `FakeClient(script=None, label="fake", **kwargs)` raises supplied BaseException steps;
`async def _bot(primary: FakeClient, **kw: Any) -> BasicBot` configures it without live providers.

### Does NOT Exist

- `parrot.models.resilience.ResiliencePolicy` does not exist; use clients.models.
- There is no separate secondary budget exception; preserve the existing BudgetError subclasses.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_resilience_policy.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.__init__",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._switch_to_secondary",
    "sym:packages/ai-parrot/src/parrot/clients/models.py#ResiliencePolicy",
    "sym:packages/ai-parrot/src/parrot/core/exceptions.py#BudgetError"
  ]
}
```

## Implementation Blueprint

1. Validate the explicit kwarg at its existing assignment — fail early without affecting class defaults.
2. Exempt budget/cancellation from generic secondary error handling — callers need the original control-flow error.
3. Keep the existing ordinary secondary-error handler — its primary error/cause contract already has a regression.
4. Extend the fake-client harness tests — verify errors without providers or sleeps.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)

Anchor `        if "resilience" in kwargs:` occurs once, verified at :716. Replace its body:

```python
        if "resilience" in kwargs:
            _res = kwargs.get("resilience")
            self.resilience = None if _res is None else ResiliencePolicy.model_validate(_res)
```

Anchor `    async def _switch_to_secondary(` occurs once, verified at :1560.
Within that method only, insert this clause before `except Exception as secondary_err`:

```python
        except (asyncio.CancelledError, BudgetError):
            raise
```

The existing try covers secondary context-manager entry, invocation and exit. Update the docstring
to document this exception to primary-error chaining. Preserve ordinary error logging and cause.

### `packages/ai-parrot/tests/bots/test_resilience_policy.py` (MODIFY)

Anchors `def test_resilience_kwarg_overrides_class_attr():` (:87) and
`async def test_secondary_failure_raises_primary_error():` (:157) each occur once.
Extend the constructor tests near the first and add this behavior near the second:

```python
@pytest.mark.parametrize("error_type", [BudgetExhausted, BudgetUnsupported])
async def test_secondary_budget_error_propagates(error_type: type[BudgetError]) -> None:
    """Secondary budget failures reach callers without primary-error masking."""
    error = error_type("secondary budget")
    primary = FakeClient([RuntimeError("primary down")])
    secondary = FakeClient([error])
    bot = await _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    with pytest.raises(error_type) as caught:
        await bot.execute_llm_call(primary, "ask", prompt="q")
    assert caught.value is error
    assert len(primary.asks) == len(secondary.asks) == 1
```

FILL IN checklist, bounded by spec AC6–AC9:
- [ ] Add BudgetError/BudgetUnsupported and ValidationError to the test imports.
- [ ] Parameterize rejected resilience values: string, integer, list, object, invalid dictionary.
      Assert ValidationError during BasicBot construction, before configure/client invocation.
- [ ] Assert omitted class declaration is retained, explicit None disables it, and an existing
      ResiliencePolicy object is retained by identity; keep valid dictionary conversion coverage.
- [ ] Raise a BudgetError during secondary context entry and assert it propagates unchanged.
- [ ] Assert secondary CancelledError propagates with no extra provider attempts.
- [ ] Preserve and run the existing ordinary-error chaining regression.

## Acceptance Criteria

- [ ] Spec AC6–AC9 pass with construction-time validation and identity-preserving budget propagation.
- [ ] Primary budget behavior and ordinary secondary error cause remain unchanged.
- [ ] No client/base.py edits, dependency changes, or stream implementation changes.
- [ ] Changed Python files pass black and ruff checks.

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_resilience_policy.py -q`

## Implementation Notes

Work in the feature worktree after TASK-6294. Activate the shared venv and set
`PYTHONPATH=packages/ai-parrot/src`; never sync/install dependencies in it.
Logs belong to the main checkout's `artifacts/logs/FEAT-1001/`.
Use `parrot sdd task finalize` with real evidence and implementation HEAD; leave ledger closure
to `$sdd-done FEAT-1001` with actor `agent:sdd-fix:c96cfeed`.

## Completion Note

- Task: TASK-6295
- Feature: bots-abstract-tech-debt-3
- Implementation SHA: 427eaceb66a92e141d5a1c4669d33221fc75dc5e
- Closed at (UTC): 2026-12-09T17:41:33+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 153.26s · Tokens: 440020 in / 4492 out |
