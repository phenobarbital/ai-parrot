# TASK-5817: Reuse PandasAgent output verdicts across answer slots

**Feature**: FEAT-923 — Reuse PandasAgent output guardrail verdicts
**Spec**: `sdd/specs/bots-data-fixes-3.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:83c615380308`

## Context

The shared pipeline now scans structured response text and PASS wrappers. `_guard_answer` seeds only
transformed plain-output wrappers, causing both reported dedupe tests to fail. Implement spec sections 2–5.

## Scope

Use one local verdict cache while evaluating all answer slots directly through the OUTPUT pipeline;
cache transformed results and persist the already-judged answer without another scan. Add focused regressions without altering
existing failing assertions. No AbstractBot changes, dependencies, persistence storage changes or unrelated lint repairs.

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

1. Replace the initial shared-pipeline call and cache seeding with one slot loop: plain output first,
   then response.response, structured explanations and metadata explanation. This retains actual
   BLOCK/FLAG outcomes rather than inferring them from rewritten strings.
2. Reuse the existing GuardrailContext, `_block` and `_merge_guardrail_reports` logic. Cache both
   original and resulting text; do not cache across calls.
3. In `_finalize_answered_turn`, persist `str(answer_text) if answer_text else None` directly:
   `_guard_answer` has already judged it, while `_stored_turn_text` would scan a wrapper again.
4. Exercise direct helper cases and both existing modules. Supply required AIMessage fields
   `input`, `model`, `provider`, `usage` in new tests, as the existing clients do.

### data.py (MODIFY)

Verified anchors, one occurrence each: `        before_output = response.output if isinstance(response.output, str) else None`
at 1409, `        slots: List[Tuple[Any, str]] = [(response, "response")]` at 1414,
`        judged: Dict[str, str] = {}` at 1447, and `            _stored_text = await self._stored_turn_text(`
in `_finalize_answered_turn` at 1541. Remove pre-scan and inferred cache seeding; prepend the output slot
only when it is a string. Keep existing no-guardrail and metadata BLOCK handling.

```python
# Existing exact anchor, occurrences: 1
        judged: Dict[str, str] = {}
# FILL IN: keep the existing loop and cache original/result texts after each non-blocked outcome.
```

### test_pandasagent_output_guardrails.py (MODIFY)

Insert direct helper tests before `async def test_no_guardrails_leaves_the_answer_untouched():`
(one occurrence, originally line 273). Reuse current fake client and recording guardrails.

```python
async def test_pass_wrapper_is_judged_once() -> None:
    """A distinct PASS wrapper receives one verdict across all answer slots."""
    # FILL IN: construct response with required AIMessage fields and assert exact seen list.
```

Add structured TRANSFORM alias coverage, additional distinct explanations, transformed-result reuse,
repeat-call coverage and wrapper BLOCK/FLAG coverage. Assert actual observed texts and caller-visible result.

### FILL IN checklist

- [ ] Evaluate each answer text once and retain BLOCK/FLAG outcomes.
- [ ] Reuse transformed slot results and persist the already-judged text.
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

## Verified Implementation Research

`_finalize_answered_turn` calls `_stored_turn_text` at data.py:1541; the latter caches only the primary
output verdict, not distinct wrappers. The task therefore removes this redundant rescan within data.py.
`AIMessage` requires input/model/provider/usage (models/responses.py:98,141-144).
`GuardrailPipeline.run(content, ctx)` and `_merge_guardrail_reports(response, reports)` already appear
in the existing `_guard_answer` loop and remain its only guardrail execution/report interfaces.

## Completion Note

- Task: TASK-5817
- Feature: bots-data-fixes-3
- Implementation SHA: ba83186e8a01dd42c7dd38c3d668455a6acd9f7c
- Closed at (UTC): 2026-12-01T02:52:18+00:00
- Fix commits: ba83186e8a01dd42c7dd38c3d668455a6acd9f7c

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| behavior | One OUTPUT verdict per distinct answer text per call; preserve BLOCK/FLAG and empty transformations; persistence reuses judged answer |
| compaction | unsupported_host; verified neutral checkpoint used |
| lint | Black and Ruff passed on both changed files |
| resolved_issue | issue:83c615380308 |
| review | Independent review finding confirmed and fixed; fresh final review has no actionable findings |
| tests | 49 passed; original baseline 2 failed / 10 passed |
