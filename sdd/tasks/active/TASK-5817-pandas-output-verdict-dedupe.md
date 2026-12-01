# TASK-5817: Reuse PandasAgent output verdicts across answer slots

**Feature**: FEAT-923 — Reuse PandasAgent output guardrail verdicts
**Spec**: `sdd/specs/bots-data-fixes-3.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:83c615380308`

## Context

The shared pipeline now scans structured response text and PASS wrappers. `_guard_answer` seeds only
transformed plain-output wrappers, causing both reported dedupe tests to fail. Implement spec sections 2–5.

## Scope

Seed the local verdict cache from every response text already evaluated by the shared pipeline;
cache transformed results of additional explanation slots. Add focused regressions without altering
existing failing assertions. No AbstractBot changes, dependencies, persistence changes or unrelated lint repairs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Seed and extend local verdict cache |
| `packages/ai-parrot/tests/unit/bots/test_pandasagent_output_guardrails.py` | MODIFY | PASS/TRANSFORM and call-isolation regressions |

## Codebase Contract

Verified imports already in tests:
```python
from parrot.bots.data import PandasAgent, PandasAgentResponse
from parrot.models import AIMessage
```

Existing symbols:
- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._guard_answer`
  has signature `(self, response: AIMessage, data_response: Optional[PandasAgentResponse] = None, method: str = "ask") -> AIMessage` at line 1371.
- `sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._run_output_pipeline`
  has signature `(self, response: AIMessage, method: str) -> AIMessage` at line 3396.
  Judges structured response.response or plain output and its distinct wrapper on PASS and TRANSFORM.
- `sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._propagate_output_verdict`
  at line 3511 propagates aliases and scans distinct wrappers.
- Existing test helpers `_agent`, `_TextSecretClient`, `_CountingGuardrail`, `_RecordingRedactor`,
  `_usage`, `SECRET_TEXT` support direct `_guard_answer` tests with no new imports.

Does NOT Exist: no public helper enumerating all already-judged answer slots. Keep caching local.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/data.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_pandasagent_output_guardrails.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._guard_answer",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._run_output_pipeline",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._propagate_output_verdict"
  ]
}
```

## Implementation Blueprint

1. Reproduce the two reported failures with existing tests.
2. Seed response.response independently of plain output transformation: the shared pipeline now judges it on PASS and structured paths too.
3. Cache the result of an additional slot so a later copy of that judged result is reused.
4. Add direct regressions and run the validation commands plus lint.

### data.py (MODIFY)

Anchor `        judged: Dict[str, str] = {}` occurs once, verified at line 1447.
Replace its seeding block with plain-output original/result entries followed by independently guarded
non-empty original response.response/result entries. Preserve existing BLOCK return before this block.

```python
# Existing exact anchor, occurrences: 1
        judged: Dict[str, str] = {}
# FILL IN: seed original/result texts for output and independently for response.response (AC1–AC3).
```

After `judged[text] = outcome.content if outcome.content is not None else text` (one occurrence),
record its result as judged too. This avoids applying a non-idempotent transform twice to later slots.

### test_pandasagent_output_guardrails.py (MODIFY)

Insert direct helper tests before `async def test_no_guardrails_leaves_the_answer_untouched():`
(one occurrence, verified at line 273). Reuse current fake client and recording guardrails.

```python
async def test_pass_wrapper_is_judged_once() -> None:
    """A distinct PASS wrapper reuses the verdict reached by the shared pipeline."""
    # FILL IN: construct response with distinct plain output/wrapper, call guard, assert exact seen list.
```

Add structured TRANSFORM alias coverage, additional distinct explanations, transformed-result reuse,
and repeat-call coverage. Every test must assert the actual observed texts and caller-visible result.

### FILL IN checklist

- [ ] Seed current-call response and output verdicts without skipping additional text.
- [ ] Cache transformed slot results.
- [ ] Exercise PASS/TRANSFORM, extra slots and independent calls.

## Acceptance Criteria

- [ ] Both original failing tests pass unchanged.
- [ ] PASS and TRANSFORM wrappers and structured explanations are judged once per call.
- [ ] New explanation text is evaluated and later transformed copies reuse the verdict.
- [ ] Repeated calls evaluate again; BLOCK/no-guardrail/persistence regressions pass.
- [ ] No new lint findings and no new dependencies.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_pandasagent_output_guardrails.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py -q`

## Agent Instructions

Implement only in the feature worktree. Record the base commit, run validation with worktree PYTHONPATH,
commit implementation, finalize using real TaskCompletionEvidence, and retain independent review evidence.
