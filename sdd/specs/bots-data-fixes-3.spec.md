---
type: feature
base_branch: dev
projects: []
tags: [guardrails, pandas-agent]
e2e:
  policy: none
  scenario_ids: []
docs:
  policy: none
---

# Feature Specification: Reuse PandasAgent output guardrail verdicts

**Feature ID**: FEAT-923
**Date**: 2026-12-01
**Author**: Codex
**Status**: approved

## 1. Motivation & Business Requirements

Issue `issue:83c615380308` reports duplicate guardrail evaluations in two existing tests.
The shared output pipeline now evaluates response.response beside structured output and propagates
PASS verdicts to distinct wrappers, but PandasAgent's cache still assumes only transformed plain output
can have judged a wrapper. Reuse those verdicts within the call without dropping any answer coverage.

Non-goals: changing AbstractBot, provider APIs, guardrail policy, persistence storage semantics, or unrelated lint debt.

## 2. Architectural Design

Use one local `judged: Dict[str, str]` loop over plain output, response.response, structured
explanations and metadata explanation. Run the existing OUTPUT GuardrailPipeline directly with the
existing context and report handling. Do not call `_run_output_pipeline` first: it does not expose
all wrapper outcomes, so inferring cache entries from rewritten strings loses BLOCK/FLAG information.
Cache each original/result text pair, preserve the current global block helper, and leave non-text
payloads intact. `_finalize_answered_turn` must persist the already-judged answer directly instead
of calling `_stored_turn_text`, which otherwise re-evaluates wrappers. No cache survives the call.

No new public interfaces, dependencies or models.

## 3. Module Breakdown

One task modifies `packages/ai-parrot/src/parrot/bots/data.py` and
`packages/ai-parrot/tests/unit/bots/test_pandasagent_output_guardrails.py`.
The existing interface remains:

```python
async def _guard_answer(
    self,
    response: AIMessage,
    data_response: Optional[PandasAgentResponse] = None,
    method: str = "ask",
) -> AIMessage:
    """Give every returned answer text one OUTPUT verdict per distinct text per call."""
```

Delegation eligibility: no packet; regression cases require evaluating alias and transform semantics.

## 4. Test Specification

Run the existing failing ask() tests unchanged. Add direct helper coverage for PASS on distinct wrappers,
structured TRANSFORM with duplicate explanation slots, transformed text reused by a later slot,
new distinct explanation text, and repeated invocations (no cross-call caching).
Existing tests retain BLOCK, no-guardrail, AnswerMemory and persistence coverage.

### Validation Contract

tests:
- packages/ai-parrot/tests/unit/bots/test_pandasagent_output_guardrails.py
- packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py
markers: none

## 5. Acceptance Criteria

- Both reported tests pass unchanged.
- Each distinct original or already-transformed answer text is judged once per invocation.
- Additional unjudged explanation text is still evaluated; no cache survives into another invocation.
- Existing redaction, BLOCK, no-guardrail and persistence tests pass.
- No new lint findings; no public API or dependency changes.

## 6. Codebase Contract

Verified on dev, 2026-12-01:
- `data.py:1371`: `PandasAgent._guard_answer(response, data_response=None, method="ask") -> AIMessage`.
- `data.py:1447`: local `judged: Dict[str, str] = {}`.
- `abstract.py:3396`: `_run_output_pipeline(self, response: AIMessage, method: str) -> AIMessage`.
  Evaluates response.response for structured output and calls `_propagate_output_verdict` on every
  unblocked plain output run, including PASS.
- `abstract.py:3511`: `_propagate_output_verdict` evaluates a distinct wrapper or reuses its output alias.
- Existing tests import `PandasAgent`, `PandasAgentResponse`, `AIMessage`, and define `_agent`,
  `_CountingGuardrail`, `_RecordingRedactor`, `_TextSecretClient`, `_usage`, and `SECRET_TEXT`.
- `from typing import Any, List` and the existing model/guardrail imports suffice for tests.

Does NOT Exist: no public API returning all judged output-slot verdicts. Use the existing pipeline directly.

### Edit Sites

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `        judged: Dict[str, str] = {}` | 1447 | 1 |
| `packages/ai-parrot/tests/unit/bots/test_pandasagent_output_guardrails.py` | MODIFY | `async def test_no_guardrails_leaves_the_answer_untouched():` | 273 | 1 |

## 7. Implementation Notes & Constraints

Only the two declared files change in the implementation. Preserve the shared guardrail behavior,
including global BLOCK propagation across answer slots. Use existing fixtures, no live model calls. Format added code with
Black, lint both files, and compare any pre-existing residuals against base.

## 8. Open Questions

None. This is the bounded repair authorized by `$sdd-fix issue:83c615380308`.

## 9. Design Research Cross-Check

Skipped: localized regression with existing failing tests and verified shared-pipeline semantics.
Independent implementation review remains required at closeout.

## 10. Documentation

Policy: none. Existing private helper contract already promises one verdict per distinct text.

## Worktree Strategy

Provision `feat-923-bots-data-fixes-3` from origin/dev through `parrot sdd worktree ensure`.
Run tests with `PYTHONPATH=packages/ai-parrot/src` and the shared venv, without syncing dependencies.

## Implementation Research Update

Worktree validation found `_finalize_answered_turn` calls `_stored_turn_text` after `_guard_answer`,
causing another wrapper scan. The shared wrapper helper discards BLOCK/FLAG outcomes; a cache inferred
from its resulting strings cannot safely preserve all existing PandasAgent behavior. The revised local
loop addresses both duplicate paths within the original two-file scope.
