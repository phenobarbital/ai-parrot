# TASK-6011: _propagate_output_verdict — record a wrapper BLOCK and keep the wrapper run's FLAG reports

**Feature**: FEAT-957 — AbstractBot fixes: terminal invalid-index hydration and a visible wrapper BLOCK
**Spec**: `sdd/specs/bots-abstract-fixes-2.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6010
**Assigned-to**: unassigned
**Discovered-from**: `issue:eabc58316d0a`

---

## Context

Spec §3 Module 3. When the OUTPUT pipeline is run a second time on a distinct presentation wrapper in
`response.response` and BLOCKs it, the wrapper is replaced by the answer that passed. That fallback is
deliberate (FEAT-894) and stays. What is missing is any trace: no metadata, no log, and the wrapper run's FLAG
reports are dropped.

---

## Scope

**Ladder**: R6 · reuses `PipelineOutcome.flag_reports` / `.reason` (`packages/ai-parrot/src/parrot/bots/guardrails/pipeline.py:62`) · est. 10 LOC

- In the wrapper-scan branch of `AbstractBot._propagate_output_verdict`: merge `wrapped.flag_reports` into
  `response.metadata["guardrails"]`; on `wrapped.blocked` set `metadata["output_wrapper_blocked"] = True`,
  `metadata["block_reason"]` when `wrapped.reason` is set, and log one WARNING.
- Update the method docstring.
- Extend one test and add one in `test_finalize_persist_turn.py`.

**NOT in scope**: `metadata["error"]` must NOT be set on a wrapper BLOCK; `_run_output_pipeline`,
`_apply_verdict_beside_structured_output`, `_stored_turn_text` and `bots/data.py` are unchanged.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | wrapper-scan branch + docstring |
| `packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py` | MODIFY | extend one test, add one |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# test file, already imported inline by the neighbouring test (test_finalize_persist_turn.py:349)
from parrot.bots.guardrails.base import Guardrail, GuardrailAction, GuardrailResult, GuardrailStage
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/abstract.py
    async def _propagate_output_verdict(self, response, original, pipeline, ctx, blocked_text=None) -> None:  # line 3536
        alias = getattr(response, "response", None)
        if not isinstance(alias, str) or not alias or alias == response.output:
            return
        if blocked_text is not None:
            response.response = blocked_text
        elif alias == original:
            response.response = response.output
        else:
            wrapped = await pipeline.run(alias, ctx)           # line 3562
            if wrapped.blocked:                                # line 3563
                response.response = response.output
            else:
                response.response = wrapped.content if wrapped.content is not None else alias
    # the output run's reports are merged by the caller with this idiom (abstract.py:3498-3499):
    #     response.metadata.setdefault("guardrails", {}).update(outcome.flag_reports)

# packages/ai-parrot/src/parrot/bots/guardrails/pipeline.py:62
class PipelineOutcome(BaseModel):
    content: Optional[str]; blocked: bool; reason: Optional[str]; flag_reports: dict   # keyed by guardrail name

# packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py
def _passing_message(response: str) -> AIMessage:                       # line 316 — output "reply", given wrapper
async def test_a_blocked_wrapper_falls_back_to_the_passing_output():    # line 347 — BlockDiv guardrail, reason "div"
# `_bot` comes from .test_turn_publish_after_save (line 24)
```

### Does NOT Exist
- ~~`metadata["error"] = "security_block"` for a wrapper BLOCK~~ — never set it here.
- ~~`PipelineOutcome.reports`~~ / ~~`.flags`~~ — the field is `flag_reports`.
- ~~`GuardrailAction.WARN`~~ — check `GuardrailAction` members in `parrot/bots/guardrails/base.py` before
  writing the FLAG guardrail; the FLAG result carries its report in the field that file defines.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._propagate_output_verdict",
    "sym:packages/ai-parrot/src/parrot/bots/guardrails/pipeline.py#PipelineOutcome"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The WARNING carries the reason label only, never `alias` or any response text.
- Merge the reports before the `blocked` check so a blocked run's reports are kept too.

---

## Implementation Blueprint

### Steps (in order)
1. Replace the wrapper-scan `else:` body — *why*: one place sees the wrapper run's outcome.
2. Replace the docstring sentence "(its report is discarded, only the rewritten text is used)" with the text
   of the spec skeleton — *why*: the docstring stated the dropped reports as intended.
3. Extend / add the tests; run the validation command.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'wrapped = await pipeline.run(alias, ctx)' packages/ai-parrot/src/parrot/bots/abstract.py)
# REPLACE — the five lines from `wrapped = await pipeline.run(alias, ctx)` (verified: abstract.py:3562) to the end of the method
            wrapped = await pipeline.run(alias, ctx)
            if wrapped.flag_reports:
                response.metadata.setdefault("guardrails", {}).update(wrapped.flag_reports)
            if wrapped.blocked:
                # The answer itself passed: serve it without the wrapper, and leave a trace (issue:eabc58316d0a).
                response.response = response.output
                response.metadata["output_wrapper_blocked"] = True
                if wrapped.reason:
                    response.metadata["block_reason"] = wrapped.reason
                self.logger.warning(
                    "OUTPUT guardrails blocked the presentation wrapper (reason=%s); serving the answer that passed",
                    wrapped.reason,
                )
            else:
                response.response = wrapped.content if wrapped.content is not None else alias
```
**Why**: the response stays un-blocked (FEAT-894, pinned by test); the marker, reason and log make the BLOCK
observable. `_run_output_pipeline` merges the `output` run's reports afterwards, so those win on a name clash.

### `packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py` (MODIFY)
```python
# occurrences: 1 (anchor `async def test_a_blocked_wrapper_falls_back_to_the_passing_output():`, line 347)
# append to that test, after `assert "error" not in response.metadata`:
    assert response.metadata["output_wrapper_blocked"] is True
    assert response.metadata["block_reason"] == "div"


# insert after that test:
async def test_wrapper_flag_reports_reach_metadata():
    # FILL IN: a Guardrail on GuardrailStage.OUTPUT that FLAGs (with a report) only when "<div>" is in the
    # content and PASSes otherwise; run `bot._run_output_pipeline(_passing_message("<div>reply</div>"), "ask")`;
    # assert the guardrail's name is a key of response.metadata["guardrails"], the wrapper is delivered
    # unchanged, and "output_wrapper_blocked" is not in metadata — bounded by AC7
```

### FILL IN checklist
- [ ] `test_wrapper_flag_reports_reach_metadata` — body, using the FLAG action and report field that
      `parrot/bots/guardrails/base.py` defines; bounded by AC7

---

## Acceptance Criteria

- [ ] Blocked wrapper: `response.response == response.output`, no `metadata["error"]`, `output_wrapper_blocked is True`, `block_reason == "div"` (AC6)
- [ ] FLAG reports of the wrapper run are in `metadata["guardrails"]` (AC7)
- [ ] `ruff check` clean on both files
- [ ] The validation command passes

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py -q`

---

## Test Specification

See the blueprint block for the test file.

---

## Agent Instructions

1. Work in the feature worktree; TASK-6010 must be `done` (same file, serialized).
2. Verify the Codebase Contract (line numbers move after TASK-6010).
3. Implement, run the validation command with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the two files listed above.

---

## Completion Note

Done in `cc90c75873`. The wrapper run's `flag_reports` are merged into `metadata['guardrails']`; a wrapper BLOCK sets `output_wrapper_blocked` and `block_reason`, logs a WARNING, and still serves the passing answer without `metadata['error']`. Tests: `test_finalize_persist_turn.py`, one extended and one new (`test_wrapper_flag_reports_reach_metadata`). No deviation.

Validation contract run in the worktree (2026-12-04): 88 passed, 12 skipped.
