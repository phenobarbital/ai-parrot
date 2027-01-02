# TASK-7050: Default GPT-5.6 reasoning effort for function tools

**Feature**: FEAT-1112 — GPT-5.6 function tools on Chat Completions
**Spec**: `sdd/specs/openai-client-fixes-2.spec.md`
**Discovered-from**: `issue:c3384ec7665d`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

All 28 GPT-5.6 benchmark requests with function tools failed before any tool ran. The HTTP 400
identifies the implicit reasoning effort and permits the string `"none"` for this combination on
Chat Completions. See spec §§1–3. The existing dispatch hook receives the actual tools for each call.

## Scope

**Ladder**: R6 · reuses `OpenAIBaseClient._adapt_completion_params` at `packages/ai-parrot/src/parrot/clients/openai_base.py:290` · est. 12 LOC

Add the conditional default in the provider and cover the public chat paths with offline tests.
Keep explicit effort intact. Leave shared code, request routing, other models, benchmarks and public signatures unchanged.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-openai/src/parrot/clients/openai/client.py` | MODIFY | Override the inherited hook for this provider |
| `packages/ai-parrot-client-openai/tests/unit/test_openai_completion_params.py` | MODIFY | Add hook and SDK request regression tests |

## Codebase Contract

### Verified Imports

Reuse the existing imports in client.py (lines 2, 22 and 31–37) and the test module (lines 8–14).
No new dependencies.

```python
from typing import Any
from .models import OpenAIModel
from ..openai_base import OpenAIBaseClient
```

```python
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.clients.openai import OpenAIClient
from parrot.clients.openai_base import OpenAIBaseClient
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/clients/openai_base.py:290` defines
  `_adapt_completion_params(self, model: str, kwargs: dict[str, Any]) -> dict[str, Any]`.
  `_chat_completion` calls it at line 373 before budget and SDK dispatch.
- `client.py:74,684,1020` defines OpenAIClient, async ask and async generator ask_stream.
  Both take prompt, model, use_tools, max_tokens and temperature. `models.py:21` defines `OpenAIModel.GPT5_6`.
- `packages/ai-parrot/src/parrot/clients/base.py:1835,2048` provides synchronous
  `_prepare_tools(self, filter_names: Optional[List[str]] = None) -> List[Dict[str, Any]]`
  and `_current_request_tools(self) -> Dict[str, Any]`.
- `test_openai_completion_params.py:17,21,46` defines `_WireCaptured`,
  `_fake_sdk(captured: list[dict[str, Any]], *, raise_after: bool) -> MagicMock`
  and `async def _client(sdk: MagicMock) -> OpenAIClient`.

### Does NOT Exist

No local override of the hook exists in OpenAIClient. No public effort kwarg exists on ask.
Passing tools to ask alone does not populate the prepared payload.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-openai/src/parrot/clients/openai/client.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-openai/tests/unit/test_openai_completion_params.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-openai/src/parrot/clients/openai/client.py#OpenAIClient",
    "sym:packages/ai-parrot-client-openai/src/parrot/clients/openai/client.py#OpenAIClient.ask",
    "sym:packages/ai-parrot-client-openai/src/parrot/clients/openai/client.py#OpenAIClient.ask_stream",
    "sym:packages/ai-parrot-client-openai/tests/unit/test_openai_completion_params.py#_fake_sdk",
    "sym:packages/ai-parrot-client-openai/tests/unit/test_openai_completion_params.py#_client",
    "sym:packages/ai-parrot-client-openai/tests/unit/test_openai_completion_params.py#_WireCaptured",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient._chat_completion",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient._adapt_completion_params",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._prepare_tools",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._current_request_tools",
    "sym:packages/ai-parrot-client-openai/src/parrot/clients/openai/models.py#OpenAIModel"
  ]
}
```

## Implementation Notes

Check the top-level type on prepared dictionaries. A dispatch flag alone can be true with no schemas.
Use the superclass result to retain the cap conversion and fixed temperature behavior.

## Implementation Blueprint

### Steps (in order)

1. Capture the two public requests with the existing fake SDK to demonstrate the missing field before the fix.
2. Add the narrow override at the verified anchor so retries and later rounds share the same rule.
3. Exercise explicit and negative cases, including reusing the original dict on a different model to detect leakage.

### `packages/ai-parrot-client-openai/src/parrot/clients/openai/client.py` (MODIFY)

```python
# BEFORE `    def _apply_cache_hints(` (verified: packages/ai-parrot-client-openai/src/parrot/clients/openai/client.py:149)
# occurrences: 1 (verified: grep -Fxc '    def _apply_cache_hints(' packages/ai-parrot-client-openai/src/parrot/clients/openai/client.py)
    def _adapt_completion_params(self, model: str, kwargs: dict[str, Any]) -> dict[str, Any]:
        """Apply the GPT-5.6 function tool default to a fresh chat request."""
        adapted = super()._adapt_completion_params(model, kwargs)
        # FILL IN: AC1–AC2. Match OpenAIModel.GPT5_6.value exactly and inspect adapted.get("tools") or [].
        # For any function dictionary, default only an absent reasoning_effort to the string "none".
        return adapted
```

**Why**: The parent returns a fresh dictionary. This prevents a model-specific setting from leaking into fallback requests.

### `packages/ai-parrot-client-openai/tests/unit/test_openai_completion_params.py` (MODIFY)

```python
# AFTER `# ---------------------------------------------------------------- wire tests` (verified: packages/ai-parrot-client-openai/tests/unit/test_openai_completion_params.py:108)
# occurrences: 1 (verified: grep -Fxc '# ---------------------------------------------------------------- wire tests' packages/ai-parrot-client-openai/tests/unit/test_openai_completion_params.py)
def test_gpt56_function_defaults() -> None:
    """Check exact model and tool matching and preserve the original request."""
    client = OpenAIClient(api_key="fake-key")
    # FILL IN: AC1–AC2. Use the matrix under Test Specification and compare the entire input after reuse.


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_gpt56_function_wire(monkeypatch: pytest.MonkeyPatch, stream: bool) -> None:
    """Validate the first GPT-5.6 chat request before any tool execution."""
    captured: list[dict[str, Any]] = []
    sdk = _fake_sdk(captured, raise_after=True)
    client = await _client(sdk)
    # FILL IN: AC3. Mock _current_request_tools as nonempty and _prepare_tools with a function schema.
    # Drive ask or anext(ask_stream(...)) under pytest.raises(_WireCaptured) and inspect captured[0].
```

**Why**: Both paths use the real adapter with the fake SDK. Streaming checks tool availability before preparing schemas.

### FILL IN checklist

- [ ] Apply only the absent-key default with a safe function dictionary check (AC1, AC2).
- [ ] Add positive, negative, fallback reuse and captured request assertions (AC1–AC3).

## Acceptance Criteria

Covers: AC1, AC2, AC3

- [ ] The provider sends `reasoning_effort="none"` on the first GPT-5.6 function request with no explicit effort.
- [ ] The existing cap, temperature, explicit effort and isolation rules pass the test matrix.
- [ ] Both public chat paths exercise `chat.completions.create` offline and preserve model and tool definitions.

## Validation Commands

- `pytest packages/ai-parrot-client-openai/tests/unit/test_openai_completion_params.py -q`

## Test Specification

Check a mixed list with a function in second position, explicit effort, missing tools, None, empty list,
non-function only, GPT-5.4 and GPT-5.6 sol/terra/luna. Confirm the shared base stays inert. Use a valid
function schema for both public paths, with use_tools=True, max_tokens=128 and temperature=0.4.
Assert one SDK create attempt with the requested model, preserved tools, correct effort, max_completion_tokens=128,
no max_tokens or temperature, and stream=True for the streaming case.

## Agent Instructions

Work in the FEAT-1112 worktree. Check the spec, contract and index before editing. Set the task in progress
and commit its index separately. Run tests with both package source roots on PYTHONPATH. Commit only declared
changes and finalize with `parrot sdd task finalize` using real evidence and the implementation HEAD.
Record the issue resolution for closeout and leave integration to the operator.

## Completion Note

- Task: TASK-7050
- Feature: openai-client-fixes-2
- Implementation SHA: 66f69b41c531b3c4bf6bb5a673dfb7f5f772e45d
- Closed at (UTC): 2027-01-02T12:12:43+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 74s · Tokens: 92939 total |
