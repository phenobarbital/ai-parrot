# TASK-6389: Expose the thinking controls on `GoogleGenAIClient.question()`

**Feature**: FEAT-1012 — GoogleGenAIClient Bounded Thinking Budget Policy
**Spec**: `sdd/specs/google-thinking-budget-policy.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

PR #2359 made `question()` bounded by default, but did not add the per-call controls that spec goal G1 and AC1
promise. Today `client.question("hi", thinking_budget=1024)` raises `TypeError`, while `ask()`, `ask_stream()` and
`invoke()` accept the same argument. This task closes residual **R1** (spec §3 "Delivery Status").

---

## Scope

**Ladder**: R6 · reuses `GoogleGenAIClient._build_thinking_config` (`packages/ai-parrot-client-google/src/parrot/clients/google/client.py:384`) · est. 12 LOC

- Add `use_thinking`, `thinking_level` and `thinking_budget` (all optional, default `None`) to
  `GoogleGenAIClient.question()`, **after** `use_internal_tools`.
- Forward the three values to the existing `_build_thinking_config()` call inside `question()`.
- Document the three arguments and the `ValueError` in the `question()` docstring.
- Add unit tests for the forwarding, the defaults and the rejection cases.

**NOT in scope**: changing `_build_thinking_config`, `_validate_thinking_budget` or `_resolve_thinking_overrides`;
`GeminiClient` (`gemini4.py`); `resume()` (it has no per-call controls by design, spec §3 M2); the `ask`/`ask_stream`/
`invoke`/reformat tests (TASK-6390); the documentation page (TASK-6391); the 30 existing `ruff` findings in `client.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | Three optional parameters on `question()`, forwarded to `_build_thinking_config` |
| `packages/ai-parrot-client-google/tests/unit/test_google_aliases_and_thinking_policy.py` | MODIFY | Tests for the new parameters |

---

## Codebase Contract (Anti-Hallucination)

Verified against `cd106a0163` on 2026-12-12.

### Verified Imports
```python
# Already imported by the test module — add nothing:
import pytest  # test_google_aliases_and_thinking_policy.py:9
from google.genai import types  # test_google_aliases_and_thinking_policy.py:10
from parrot.clients.google import GeminiOpenAICompatClient, GoogleGenAIClient, GoogleModel  # :12
```
`Optional`, `Union` and `Any` are already imported in `client.py`.

### Existing Signatures to Use
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):
    _default_thinking_budget: int = 8192  # line 191

    def _build_thinking_config(  # line 384
        self,
        model: Any,
        *,
        use_thinking: Optional[bool] = None,
        use_tools: bool = False,
        thinking_level: Optional[Union[str, Any]] = None,
        thinking_budget: Optional[int] = None,
    ) -> "Optional[ThinkingConfig]": ...

    async def question(  # line 6517
        self,
        prompt: str,
        model: Union[str, GoogleModel] = GoogleModel.GEMINI_3_8_FLASH,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        files: Optional[List[Union[str, Path]]] = None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        system_prompt: Optional[str] = None,
        structured_output: Union[type, StructuredOutputConfig] = None,
        use_internal_tools: bool = False,  # New parameter to control internal tools
    ) -> AIMessage: ...

# packages/ai-parrot-client-google/tests/unit/test_google_aliases_and_thinking_policy.py
def _mock_google_client(**kwargs) -> tuple[GoogleGenAIClient, MagicMock, MagicMock]: ...  # (client, sdk, chat)
class TestBoundedThinkingConfigPolicy: ...  # holds the tests this task extends
```
`question()` sends its request with `sdk.aio.models.generate_content(..., config=<GenerateContentConfig>)`, so a test
reads the result from `sdk.aio.models.generate_content.call_args.kwargs["config"].thinking_config`.

Error messages raised by the existing helpers:
- both overrides on one call: `"Cannot specify both thinking_level and thinking_budget on the same call."`
- budget on Gemini 4.x: `"thinking_budget is not supported for Gemini 4.x model ..."`
- `0` on a zero-rejecting model: `"thinking_budget=0 is rejected by model ..."`

### Does NOT Exist
- ~~`GoogleGenAIClient._normalize_thinking_budget`~~ — the shipped validator is `_validate_thinking_budget` (line 306).
- ~~`**kwargs` on `question()`~~ — an unknown keyword raises `TypeError`.
- ~~An override of `question()` in `gemini4.py`~~ — it is defined once, in `client.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-google/src/parrot/clients/google/client.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-google/tests/unit/test_google_aliases_and_thinking_policy.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.question",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._build_thinking_config"
  ]
}
```

---

## Implementation Notes

- The new parameters go last because `question()` accepts positional arguments: inserting them earlier would break
  callers that pass `use_internal_tools` positionally (AC9).
- Do not validate anything in `question()` itself. `_build_thinking_config()` already resolves precedence and raises
  `ValueError`, and it runs before `generate_content`, which satisfies AC2.
- `client.py` is about 7,000 lines: read only the `question()` range.

---

## Implementation Blueprint

### Steps (in order)
1. Add the three parameters to the signature — *why*: AC1 requires the same controls on every text entry point.
2. Extend the docstring `Args` and add `Raises` — *why*: the behaviour on Gemini 4.x is not guessable from the types.
3. Forward them in the existing call — *why*: one shared policy method is the point of the feature (G5).
4. Add the tests, run the validation commands.

### `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'use_internal_tools: bool = False,  # New parameter to control internal tools' client.py)
# AFTER — insert below `use_internal_tools: bool = False,  # New parameter to control internal tools` (verified: client.py:6528)
        use_thinking: Optional[bool] = None,
        thinking_level: Optional[Union[str, Any]] = None,
        thinking_budget: Optional[int] = None,
```
```python
# occurrences: 1 (verified: grep -cF 'will be made available to the model. Defaults to False.' client.py)
# AFTER — insert below `will be made available to the model. Defaults to False.` (verified: client.py:6545)
            use_thinking (Optional[bool]): If True, request thoughts with a bounded budget.
            thinking_level (Optional[Union[str, Any]]): Per-call reasoning level. Excludes ``thinking_budget``.
            thinking_budget (Optional[int]): Per-call reasoning token budget (Gemini 2.5/3.x only).

        Raises:
            ValueError: If ``thinking_level`` and ``thinking_budget`` are both given, or if the
                model does not support the requested value.
```
```python
# occurrences: 1 (verified: grep -cF 'thinking_config = self._build_thinking_config(model, use_tools=use_internal_tools)' client.py)
# REPLACE `thinking_config = self._build_thinking_config(model, use_tools=use_internal_tools)` (verified: client.py:6572)
        thinking_config = self._build_thinking_config(
            model,
            use_thinking=use_thinking,
            use_tools=use_internal_tools,
            thinking_level=thinking_level,
            thinking_budget=thinking_budget,
        )
```
**Why this shape**: the parameter names, order and defaults are fixed by the spec's M2 skeleton. The lines that follow
(`if thinking_config is not None: ...`) already attach the result and must not change.

### `packages/ai-parrot-client-google/tests/unit/test_google_aliases_and_thinking_policy.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'assert client._invoke_thinking_config("gemini-4-neon", structured=False) is None' <file>)
# AFTER — insert below `assert client._invoke_thinking_config("gemini-4-neon", structured=False) is None` (verified: :216)

    @pytest.mark.asyncio
    async def test_question_forwards_per_call_thinking_controls(self) -> None:
        """question() accepts the same thinking controls as ask()."""
        client, sdk, _chat = _mock_google_client()

        await client.question("hi", model="gemini-3.6-flash", thinking_budget=1024)
        cfg = sdk.aio.models.generate_content.call_args.kwargs["config"].thinking_config
        assert cfg.thinking_budget == 1024
        assert cfg.include_thoughts is False

        # FILL IN: repeat for thinking_level="LOW" (level set, budget None) and for use_thinking=True
        # (budget == GoogleGenAIClient._default_thinking_budget, include_thoughts True) — bounded by AC1, AC3

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("model", "kwargs", "match"),
        [
            ("gemini-3.6-flash", {"thinking_level": "LOW", "thinking_budget": 1024}, "Cannot specify both"),
            ("gemini-4-neon", {"thinking_budget": 1024}, "not supported for Gemini 4.x"),
            ("gemini-3.5-flash-lite", {"thinking_budget": 0}, "thinking_budget=0 is rejected"),
        ],
    )
    async def test_question_rejects_invalid_thinking_controls(self, model: str, kwargs: dict, match: str) -> None:
        """Invalid combinations fail before the SDK is called."""
        client, sdk, _chat = _mock_google_client()
        # FILL IN: assert pytest.raises(ValueError, match=match) around question(), then that
        # sdk.aio.models.generate_content was not awaited — bounded by AC2
```
**Why**: the anchor sits inside `TestBoundedThinkingConfigPolicy` and away from the end of the file, so a parallel
branch that appends tests does not conflict.

### FILL IN checklist
- [ ] `test_question_forwards_per_call_thinking_controls` — the `thinking_level` and `use_thinking` cases; bounded by AC1, AC3
- [ ] `test_question_rejects_invalid_thinking_controls` — body; bounded by AC2

---

## Acceptance Criteria

- [ ] `question()` accepts `use_thinking`, `thinking_level` and `thinking_budget`, all defaulting to `None` (AC1)
- [ ] Invalid combinations raise `ValueError` and `generate_content` is never awaited (AC2)
- [ ] `question()` without the new arguments behaves as before: the existing
      `test_question_and_resume_apply_thinking_config` passes unchanged (AC9)
- [ ] `ruff check packages/ai-parrot-client-google/src/parrot/clients/google/client.py` reports no more than the 30
      findings already on `dev`, and the test file is clean

---

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_google_aliases_and_thinking_policy.py -q`

Run with `PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src`.

---

## Test Specification

See the second blueprint file: one forwarding test with three cases and one parametrized rejection test with three rows.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug google-thinking-budget-policy --feature-id FEAT-1012`).
2. Re-verify the three `client.py` anchors with `grep -nF` before editing.
3. Implement from the blueprint and complete every `# FILL IN:` marker.
4. Commit only the two files listed above, then close the task with
   `parrot sdd task close TASK-6389 google-thinking-budget-policy verified`.

---

## Completion Note


- Task: TASK-6389
- Feature: google-thinking-budget-policy
- Implementation SHA: 15830e984dce2fb604592bf8857ff3abfeed73b1
- Closed at (UTC): 2026-12-12T00:53:10+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: 121.4s · Tokens: 2811262 in / 4580 out |
