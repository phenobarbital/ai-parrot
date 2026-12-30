# TASK-6823: Type Authenticate.custom_steps with the ActionList union

**Feature**: FEAT-1088 — Typed `Authenticate.custom_steps` in the Scraping Models
**Spec**: `sdd/specs/scraping-models-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:9e04199b55a8`

---

## Context

`Authenticate.custom_steps` is typed `Optional[List[BrowserAction]]`, so Pydantic parses dict steps as the base class,
drops the subclass fields and accepts any `action`. A loop nested in `custom_steps` then fails with `AttributeError`
on `start_index` before any step runs. Implements spec §3 Module 1.

---

## Scope

**Ladder**: R6 · reuses `ActionList` (`packages/ai-parrot-tools/src/parrot_tools/scraping/models.py:717`) · est. 1 LOC

- Change the `custom_steps` annotation to `Optional[List["ActionList"]]`.
- Add the regression tests from the blueprint to `test_session_actions_auth.py`.

**NOT in scope**: `ScrapingStep.from_dict`, `Loop`, `Conditional`, `lint_literal_credentials`, the executor, new validators.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/scraping/models.py` | MODIFY | Annotation of `Authenticate.custom_steps` |
| `packages/ai-parrot-tools/tests/scraping/test_session_actions_auth.py` | MODIFY | Regression tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pydantic import ValidationError
from parrot_tools.scraping.executor import _dispatch_step  # verified: executor.py:268
from parrot_tools.scraping.models import (  # verified: models.py:48,393,403,486,689,769,805
    Authenticate, BrowserActionTypeAdapter, Click, GetCookies, Loop, ScrapingStep, SetCookies,
)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/scraping/models.py
class Authenticate(BrowserAction):  # line 486
    custom_steps: Optional[List[BrowserAction]] = Field(...)  # line 514
ActionList = Annotated[Union[...], Field(discriminator="action")]  # line 717
Authenticate.model_rebuild()  # line 760 — resolves the forward reference
BrowserActionTypeAdapter: TypeAdapter[Any] = TypeAdapter(BrowserActionUnion)  # line 769

# packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py
async def _dispatch_step(driver, step, base_url, timeout, step_extracted, *, credential_resolver=None, channel=None) -> bool: ...  # line 268
```

### Does NOT Exist
- ~~a `field_validator` on `Authenticate.custom_steps`~~ — none exists; do not add one
- ~~`custom_steps` recursion in `ScrapingStep.from_dict`~~ — it only recurses for `loop`; the typed field makes it unnecessary

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/scraping/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/scraping/test_session_actions_auth.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/models.py#Authenticate"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep the quotes around `ActionList`, as `Loop.actions` does: the union is defined further down the module.
- Prefix test runs with `PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src`; otherwise the shared venv imports
  the main checkout.

### References in Codebase
- `packages/ai-parrot-tools/src/parrot_tools/scraping/models.py:689` — `Loop.actions`, the pattern to follow

---

## Implementation Blueprint

### Steps (in order)
1. Add the tests and run them — *why*: all seven new cases must fail on the old annotation.
2. Change the annotation and run them again — *why*: they must pass with no other source change.

### `packages/ai-parrot-tools/tests/scraping/test_session_actions_auth.py` (MODIFY — imports)
```python
# occurrences: 1 (verified: grep -c 'from parrot_tools.scraping.models import Authenticate, GetCookies, SetCookies')
# REPLACE that line (verified: test_session_actions_auth.py:9) with:
from pydantic import ValidationError

from parrot_tools.scraping.executor import _dispatch_step
from parrot_tools.scraping.models import (
    Authenticate,
    BrowserActionTypeAdapter,
    Click,
    GetCookies,
    Loop,
    ScrapingStep,
    SetCookies,
)
```

### `packages/ai-parrot-tools/tests/scraping/test_session_actions_auth.py` (MODIFY — tests)
```python
# occurrences: 1 (verified: grep -c '^class TestCookies:')
# BEFORE — insert above `class TestCookies:` (verified: test_session_actions_auth.py:107)
class TestCustomStepsTyping:
    """``Authenticate.custom_steps`` resolves dict steps to their concrete action (issue:9e04199b55a8)."""

    NESTED_LOOP = {
        "action": "loop",
        "iterations": 2,
        "start_index": 1,
        "actions": [{"action": "click", "selector": "#next"}],
    }

    @pytest.mark.parametrize(
        "parse",
        [
            lambda step: Authenticate(method="custom", custom_steps=[step]),
            lambda step: ScrapingStep.from_dict(
                {"action": "authenticate", "method": "custom", "custom_steps": [step]}
            ).action,
            lambda step: BrowserActionTypeAdapter.validate_python(
                {"action": "authenticate", "method": "custom", "custom_steps": [step]}
            ),
        ],
        ids=["constructor", "from_dict", "type_adapter"],
    )
    def test_nested_loop_keeps_subclass_fields(self, parse):
        loop = parse(self.NESTED_LOOP).custom_steps[0]
        assert isinstance(loop, Loop)
        assert loop.start_index == 1
        assert isinstance(loop.actions[0], Click)
        assert loop.actions[0].selector == "#next"

    @pytest.mark.parametrize(
        "bad_step",
        [{"action": "bogus"}, {"action": "click"}, {"selector": "#next"}],
        ids=["unknown_action", "missing_required_field", "missing_action"],
    )
    def test_invalid_custom_step_is_rejected(self, bad_step):
        with pytest.raises(ValidationError):
            Authenticate(method="custom", custom_steps=[bad_step])

    async def test_nested_loop_runs_through_dispatcher(self, mock_driver):
        step = ScrapingStep.from_dict(
            {"action": "authenticate", "method": "custom", "custom_steps": [self.NESTED_LOOP]}
        )
        assert await _dispatch_step(mock_driver, step, "", 10, {}) is True
        assert [call.args[0] for call in mock_driver.click.await_args_list] == ["#next", "#next"]
```
**Why**: covers the three dict entry points, the rejection of invalid steps, and a real dispatch of the nested loop.

### `packages/ai-parrot-tools/src/parrot_tools/scraping/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'custom_steps: Optional\[List\[BrowserAction\]\] = Field(')
# REPLACE `    custom_steps: Optional[List[BrowserAction]] = Field(` (verified: models.py:514) with:
    custom_steps: Optional[List["ActionList"]] = Field(
```
**Why**: the discriminated union picks the concrete class from `action`. The `default` and `description` lines stay as they are.

### FILL IN checklist
- None: the blocks are complete.

---

## Acceptance Criteria

- [ ] Dict steps in `custom_steps` become concrete actions with all fields (constructor, `from_dict`, type adapter)
- [ ] Invalid dict steps raise `pydantic.ValidationError`
- [ ] An `authenticate` step with a nested loop runs to completion through `_dispatch_step`
- [ ] The new tests fail before the annotation change and pass after it
- [ ] `ruff check` is clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/scraping/test_session_actions_auth.py -q`

---

## Test Specification

The complete tests are in the Implementation Blueprint.

---

## Agent Instructions

1. Work in the feature worktree, never on `dev`.
2. Verify the Codebase Contract before writing code.
3. Apply the blueprint and run the Validation Commands.
4. Commit only the two listed files, then close the task with `parrot sdd task close TASK-6823 scraping-models-fixes verified`.
5. Fill in the Completion Note.

---

## Completion Note


- Task: TASK-6823
- Feature: scraping-models-fixes
- Implementation SHA: b2e729443890e5e938356ceabc09fd40a1683c3f
- Closed at (UTC): 2026-12-27T01:55:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| residual_risk | Stored plans with invalid or unknown custom steps are now rejected at parse time; existing stored plans were not checked |
| reuse | R6, reuses ActionList (same pattern as Loop.actions); one-line annotation change |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 96.5s · Tokens: 81243 total (subagent report) |
