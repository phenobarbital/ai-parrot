# TASK-5844: Google client — schema-strategy gate for Gemini 3.7/3.8 Flash

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5843
**Assigned-to**: unassigned

---

## Context

Spec G1 and Module 1; decision `google-38-flash-split-and-prompt-schema`. Sending a server-side
`response_schema` to `gemini-3.8-flash` / `gemini-3.7-flash` stalls 27–40 s before the first token. This task
(a) removes both models from the combined tools+schema whitelist so tool turns take the inline-JSON fast path,
(b) adds a prompt-schema gate so their tool-less structured calls use JSON mode plus a schema instruction in
the prompt, and (c) moves the reformat model to `gemini-3.6-flash`.

---

## Scope

- Remove `"gemini-3.8-flash"` and `"gemini-3.7-flash"` from `_default_combined_call_prefixes`.
- Add `_default_prompt_schema_prefixes`, the `prompt_schema_prefixes` constructor kwarg,
  `_uses_prompt_json_schema()` and `_build_prompt_schema_instruction()`.
- `_apply_structured_output_schema()`: for gated models set `response_mime_type="application/json"`, do NOT
  set `response_schema`, still return the schema dict.
- Callers that pass `model=` on a tool-less structured call append the instruction to the system instruction.
- Tool-less `ask()` and `invoke()`: a raw-string parse result triggers recovery or an explicit failure.
- `_default_reformat_model = GoogleModel.GEMINI_3_6_FLASH.value`.
- New `test_google_schema_latency_gate.py`.

**NOT in scope**: the split-`invoke()` loop (TASK-5843, already done); `PandasAgent` changes (TASK-5849);
removing the `combined_call_prefixes` kwarg (spec Non-Goal).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | Prefix defaults, prompt-schema gate, reformat model |
| `packages/ai-parrot-client-google/tests/unit/test_google_schema_latency_gate.py` | CREATE | Gate + recovery tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.google.client import GoogleGenAIClient  # verified: google/client.py:124
from parrot.clients.google.models import GoogleModel  # verified: google/models.py — GEMINI_3_8_FLASH:24, GEMINI_3_7_FLASH:26, GEMINI_3_6_FLASH:28, GEMINI_3_5_FLASH:29
from parrot.models.outputs import StructuredOutputConfig  # verified: imported in packages/ai-parrot/src/parrot/bots/data.py:36
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
_default_combined_call_prefixes: tuple[str, ...] = (  # line 152 — 11 entries incl. "gemini-3.8-flash", "gemini-3.7-flash"
_default_reformat_model: str = GoogleModel.GEMINI_3_5_FLASH.value  # line 175
def __init__(self, vertexai=False, model_garden=False, reformat_model=None,
             combined_call_prefixes: Optional[tuple[str, ...]] = None, generation_budget=None,
             thinking_level=None, **kwargs): ...  # line 181
    # lines 217-221: self._combined_call_prefixes = tuple(combined_call_prefixes) if ... else self._default_combined_call_prefixes
def _supports_combined_tools_and_schema(model, prefixes) -> bool: ...  # staticmethod, line 547 — the pattern to copy
def _as_model_str(model) -> str: ...  # staticmethod, line 573
def _apply_structured_output_schema(self, generation_config: Dict[str, Any],
        output_config: Optional[StructuredOutputConfig], *, model: Any = None) -> Optional[Dict[str, Any]]: ...  # line 1477
    # line 1494: raw_schema = output_config.get_schema()
    # line 1500: generation_config["response_mime_type"] = "application/json"
    # line 1501: if self._is_gemini4_model(model): ... response_json_schema
    # line 1513: generation_config["response_schema"] = fixed_schema
# call sites that pass model= : client.py:3931 (ask, combined), 3942 (ask, no tools), 4815 (ask_stream), 6444 (invoke single call)
# call sites WITHOUT model= (gate never fires there — leave untouched): 1559, 4282, 5074, 5219, 5780, 5784, 6081
```

### Does NOT Exist
- ~~`GoogleGenAIClient._default_prompt_schema_prefixes`~~ / ~~`_prompt_schema_prefixes`~~ / ~~`_uses_prompt_json_schema`~~ / ~~`_build_prompt_schema_instruction`~~ — created by this task.
- ~~`GoogleModel.GEMINI_3_6_FLASH_PREVIEW`~~ — use `GoogleModel.GEMINI_3_6_FLASH`.
- ~~`StructuredOutputConfig.to_prompt()`~~ — render the instruction from `output_config.get_schema()`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-client-google/src/parrot/clients/google/client.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-client-google/tests/unit/test_google_schema_latency_gate.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._apply_structured_output_schema",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._supports_combined_tools_and_schema",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._as_model_str",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.__init__"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `_apply_structured_output_schema()` keeps its `Optional[Dict[str, Any]]` return contract.
- Read the prefixes with `getattr(self, "_prompt_schema_prefixes", self._default_prompt_schema_prefixes)`:
  some tests build the client with `__new__` and never run `__init__`.
- The gate is checked BEFORE the Gemini-4 branch is irrelevant (no 4.x model is in the default prefixes) but
  an operator may add one — check the gate first so the kwarg is always honoured.
- Operators can undo everything without a code change via `combined_call_prefixes=` / `prompt_schema_prefixes=`.

---

## Implementation Blueprint

### Steps (in order)
1. Edit the three class attributes — *why*: defaults drive every code path below.
2. Add the kwarg and the two helpers — *why*: the gate must be configurable per instance.
3. Gate `_apply_structured_output_schema` — *why*: this is the single place `response_schema` is set.
4. Append the instruction at the model-aware call sites and add no-tool validation recovery.
5. Write the tests; run the two existing Google suites as regression.

### `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '_default_combined_call_prefixes: tuple[str, ...] = (' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# REPLACE the tuple that starts at `_default_combined_call_prefixes: tuple[str, ...] = (` (verified: client.py:152-164) with:
    _default_combined_call_prefixes: tuple[str, ...] = (
        "gemini-4-neon",
        "gemini-4-argon",
        "gemini-4-carbon",
        "gemini-4-hydrogen",
        "gemini-3.6-flash",
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-pro",
        "gemini-3.1-flash-lite",
    )
    # FEAT-931: models where even a tool-less server-side response_schema stalls TTFT (27-40s measured on
    # 3.7/3.8 Flash). They get response_mime_type="application/json" plus a schema instruction in the prompt.
    # Override per instance via the ``prompt_schema_prefixes`` constructor kwarg; ``()`` disables the gate.
    _default_prompt_schema_prefixes: tuple[str, ...] = (
        "gemini-3.8-flash",
        "gemini-3.7-flash",
    )

# occurrences: 1 (verified: grep -c -F '_default_reformat_model: str = GoogleModel.GEMINI_3_5_FLASH.value' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# REPLACE that line (verified: client.py:175) with:
    _default_reformat_model: str = GoogleModel.GEMINI_3_6_FLASH.value
```
```python
# occurrences: 1 (verified: grep -c -F 'combined_call_prefixes: Optional[tuple[str, ...]] = None,' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# AFTER — insert below `combined_call_prefixes: Optional[tuple[str, ...]] = None,` in __init__ (verified: client.py:186)
        prompt_schema_prefixes: Optional[tuple[str, ...]] = None,
# and, right after the `self._combined_call_prefixes: tuple[str, ...] = (...)` assignment (client.py:217-221):
        self._prompt_schema_prefixes: tuple[str, ...] = (
            tuple(prompt_schema_prefixes)
            if prompt_schema_prefixes is not None
            else self._default_prompt_schema_prefixes
        )
```
```python
# occurrences: 1 (verified: grep -c -F 'def _supports_combined_tools_and_schema(' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# BEFORE — insert above the `@staticmethod` that decorates `def _supports_combined_tools_and_schema(` (verified: client.py:546-547)
    @staticmethod
    def _uses_prompt_json_schema(
        model: "str | GoogleModel | None",
        prefixes: "tuple[str, ...]",
    ) -> bool:
        """Return True when ``model`` should use JSON mode + prompt schema instead of server-side response_schema."""
        model = GoogleGenAIClient._as_model_str(model)
        if not model or not prefixes:
            return False
        return any(model.startswith(p) for p in prefixes)

    def _build_prompt_schema_instruction(self, output_config: StructuredOutputConfig) -> Optional[str]:
        """Render a concise JSON schema instruction block for prompt-guided JSON mode."""
        # FILL IN: json.dumps(output_config.get_schema(), separators=(",", ":")) inside a short imperative
        # block ("Respond with a single JSON object that validates against this JSON Schema: ..."); return
        # None when get_schema() raises (log at error) — bounded by spec M1 "compact JSON schema instruction".
```
```python
# occurrences: 1 (verified: grep -c -F 'generation_config["response_mime_type"] = "application/json"' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# AFTER — insert below `generation_config["response_mime_type"] = "application/json"` (verified: client.py:1500)
        if self._uses_prompt_json_schema(
            model, getattr(self, "_prompt_schema_prefixes", self._default_prompt_schema_prefixes)
        ):
            # JSON mode only: the schema travels in the prompt (see _build_prompt_schema_instruction).
            return raw_schema
```
**Why**: returning before both the Gemini-4 and the `response_schema` branches guarantees a gated model never
receives a server-side constrained schema, while callers still get the schema dict they expect.

- FILL IN (call sites `client.py:3942` ask no-tool, `4815` ask_stream, `6444` invoke single call): when the
  gate is true for the resolved model and the call sends no tools, append
  `self._build_prompt_schema_instruction(output_config)` to that call's system instruction (never duplicate it;
  skip when it is `None`). Bounded by spec M1 "callers append a compact JSON schema instruction to `system_instruction`".
- FILL IN (no-tool `ask()` parse site): if parsing the response against the requested Pydantic model returns
  a raw string, recover once with `_reformat_to_structured()` and, if that still is a string, raise or return an
  explicit failure — never hand back raw text as if it were the model. `invoke()` already does this
  (client.py:6536-6553); confirm it still triggers for gated models. Bounded by `test_prompt_schema_validation_recovery`.
- FILL IN: update the stale comments that name `gemini-3.5-flash` as the reformat default (`client.py:166-174`, `4285`).

### `packages/ai-parrot-client-google/tests/unit/test_google_schema_latency_gate.py` (CREATE)
```python
"""Schema-strategy gate for Gemini 3.7/3.8 Flash (FEAT-931). Provider calls are mocked."""
from __future__ import annotations

import pytest
from pydantic import BaseModel

from parrot.clients.google.client import GoogleGenAIClient
from parrot.clients.google.models import GoogleModel
from parrot.models.outputs import StructuredOutputConfig


class _Answer(BaseModel):
    """Tiny schema used by every test in this module."""

    value: int


def test_combined_call_prefixes_excludes_3_7_and_3_8_flash() -> None:
    """3.8/3.7 Flash are not whitelisted; 3.6-flash, gemini-4-* and 3.1-pro still are."""
    prefixes = GoogleGenAIClient._default_combined_call_prefixes
    assert "gemini-3.8-flash" not in prefixes and "gemini-3.7-flash" not in prefixes
    for model in ("gemini-3.6-flash", "gemini-4-argon", "gemini-3.1-pro"):
        assert GoogleGenAIClient._supports_combined_tools_and_schema(model, prefixes) is True


def test_reformat_model_default_is_3_6_flash() -> None:
    """The reformat default is the non-deprecated, fast 3.6 Flash."""
    assert GoogleGenAIClient._default_reformat_model == GoogleModel.GEMINI_3_6_FLASH.value


@pytest.mark.parametrize("model", ["gemini-3.8-flash", "gemini-3.7-flash"])
def test_prompt_schema_prefixes_uses_json_mode_without_response_schema(model: str) -> None:
    """Gated models get response_mime_type=application/json and NO response_schema; the schema dict is returned.
    gemini-3.6-flash keeps response_schema."""
    # FILL IN


def test_prompt_schema_prefixes_kwarg_overrides_default() -> None:
    """prompt_schema_prefixes=() disables the gate; a custom tuple enables it for another model."""
    # FILL IN


def test_build_prompt_schema_instruction_contains_schema() -> None:
    """The instruction embeds the JSON schema of the requested output type."""
    # FILL IN


@pytest.mark.asyncio
async def test_prompt_schema_validation_recovery() -> None:
    """Invalid tool-less JSON for ask() and invoke() triggers recovery or an explicit failure; the requested
    Pydantic output is never silently replaced by raw text."""
    # FILL IN
```

### FILL IN checklist
- [ ] `_build_prompt_schema_instruction` body
- [ ] Instruction appended at the three model-aware call sites
- [ ] No-tool `ask()` validation recovery
- [ ] Stale reformat-model comments
- [ ] Four test bodies

---

## Acceptance Criteria

- [ ] `gemini-3.8-flash` / `gemini-3.7-flash` are absent from `_default_combined_call_prefixes`
- [ ] For those models, tool-less structured calls send `response_mime_type="application/json"`, no `response_schema`, and a schema instruction in the prompt
- [ ] `_default_reformat_model == "gemini-3.6-flash"`
- [ ] Tool-less `ask()` / `invoke()` never return raw text as the requested Pydantic model
- [ ] `prompt_schema_prefixes` and `combined_call_prefixes` kwargs restore the old behaviour
- [ ] Existing Google suites pass unchanged

---

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_google_schema_latency_gate.py -q`
- `pytest packages/ai-parrot-client-google/tests/unit/test_google_client_fixes.py -q`

---

## Test Specification

See the CREATE block. Provider responses mocked; no credentials.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`. Confirm TASK-5843 is `done`.
2. Verify the Codebase Contract — two earlier tasks edited this file; re-locate anchors by text.
3. Mark `in-progress`, implement, complete every `FILL IN`, run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-google/src`.
4. Commit only this task's files; close with `parrot sdd task close TASK-5844 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note


- Task: TASK-5844
- Feature: pandas-agent-latency-and-dataset-router
- Implementation SHA: 6069f6b1fca06ac553cc9fe98a00da9cdaa54e55
- Closed at (UTC): 2026-12-01T22:53:20+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: n/a · Tokens: n/a |
