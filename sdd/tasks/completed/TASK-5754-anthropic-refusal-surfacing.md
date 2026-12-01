# TASK-5754: Surface refused responses and preserve typed invoke errors

**Feature**: FEAT-911 — Anthropic SDK upgrade and Claude Fable 5.2 in AnthropicClient
**Spec**: `sdd/specs/anthropic-upgrade.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5753
**Assigned-to**: unassigned

## Context

Implement spec §3 M5. HTTP 200 refusal responses must be explicit to callers instead of silently appearing as empty successful output.

## Scope

- Add ResponseRefusedError(InvokeError) with keyword-only category, explanation and model attributes.
- Detect refusals from SDK objects and dumped dicts, tolerating absent/None stop_details.
- Return refusal metadata plus one warning for plain ask/ask_stream; raise the typed error before parsing for structured ask and all invoke calls.
- Never retry a refused stream for token limits. Preserve stop_reason and existing exception identity.

**NOT in scope**: Other FEAT-911 modules, shared AbstractClient changes, unrelated refactors, live provider tests, or default-model changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/exceptions.py` | MODIFY | Typed refusal exception |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | Refusal helpers and three public call paths |
| `packages/ai-parrot-client-anthropic/tests/unit/test_refusal_handling.py` | CREATE | Offline refusal behavior and error tests |

## Codebase Contract (Anti-Hallucination)

Verified against `2d4165d9cc` on `dev`, 2026-11-30. Refresh locations/anchors after dependency tasks land;
preserve their changes. Existing references below are read-only unless listed in the target table.

### Verified Imports

```python
from typing import Any, AsyncIterator, Dict, List, Literal, Optional, Sequence, Union  # stdlib; client.py:3
from types import SimpleNamespace  # stdlib; verified import
from unittest.mock import AsyncMock, MagicMock  # stdlib; existing multiround tests:16
import pytest  # existing multiround tests:15
from parrot.clients.anthropic import AnthropicClient  # package __init__.py:1
from parrot.clients.anthropic.models import ClaudeModel  # models.py:4
from parrot.models.responses import AIMessage  # responses.py:94
```
```python
from parrot.exceptions import InvokeError  # exceptions.py:61
from pydantic import BaseModel  # client.py:14; existing dependency
```
Planned import after creating the class in this task: `from parrot.exceptions import ResponseRefusedError`; inside client.py extend `from ...exceptions import InvokeError` with that class.

### Existing Signatures to Use

`packages/ai-parrot/src/parrot/exceptions.py:61,88`: `InvokeError` and `TruncatedResponseError`; subclass constructors forward *args/**kwargs and store keyword attributes.
`packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:754`: structured ask calls `_raise_if_truncated`; `:762` already re-raises InvokeError. `ask` factory call begins :771. Stream stop branch :1114 and final factory :1188. Invoke create :2075 and except InvokeError :2108 preserve typed errors.
`packages/ai-parrot/src/parrot/models/responses.py:619`: `AIMessageFactory.from_claude(response, input_text, model, user_id=None, session_id=None, turn_id=None, structured_output=None, tool_calls=None) -> AIMessage`; sets stop_reason/finish_reason but accepts model as a separate argument.

Reuse the SDK mocking shape from `packages/ai-parrot-client-anthropic/tests/unit/test_claude_multiround_usage.py:51`: replace the backend build_client with AsyncMock and translate_model with identity, so _ensure_client does not create a real transport. Use SimpleNamespace(beta=None, messages=...) for the missing-beta case; an unconstrained MagicMock invents a beta attribute. Mock stream context managers, text_stream and get_final_message; no network, sleep or real_llm tests.

### Does NOT Exist

- ResponseRefusedError, _refusal_details, _raise_if_refused and REFUSAL_STOP_REASON do not exist at baseline.
- No change to the shared AbstractClient parser/error policy is needed.

### Exact Contract Symbols

- `sym:packages/ai-parrot/src/parrot/exceptions.py#InvokeError`
- `sym:packages/ai-parrot/src/parrot/exceptions.py#TruncatedResponseError`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient.ask`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient.ask_stream`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient.invoke`
- `sym:packages/ai-parrot/src/parrot/models/responses.py#AIMessageFactory.from_claude`

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/exceptions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-anthropic/tests/unit/test_refusal_handling.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/exceptions.py#InvokeError",
    "sym:packages/ai-parrot/src/parrot/exceptions.py#TruncatedResponseError",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient.ask",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient.ask_stream",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient.invoke",
    "sym:packages/ai-parrot/src/parrot/models/responses.py#AIMessageFactory.from_claude"
  ]
}
```

## Implementation Notes

**Parallelism**: TASK-5753 owns preceding client.py edits and creates beta-aware _messages_resource dispatch. Preserve that file before adding refusal call sites.

Use the shared main-checkout virtualenv without modifying it. In the feature worktree, set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-anthropic/src:packages/ai-parrot-client-amazon/src`
before validation so changed namespace packages resolve from the worktree. Keep logs under `artifacts/logs/`.
Format changed Python with black (120 columns), lint with ruff, and keep every completed file free of blueprint placeholders.
Blueprint fragments are scoped edits, not replacements for the rest of an existing file.

## Implementation Blueprint

### Steps (in order)

1. Add the exception following TruncatedResponseError — inherited InvokeError handling already preserves its concrete type.
2. Implement object/dict refusal extraction before wiring calls — both stable and beta SDK messages must produce identical metadata.
3. Guard structured ask and invoke before any parser; annotate plain ask after its factory call — parsed-result promises cannot be satisfied by an empty refusal.
4. Annotate the final stream AIMessage without throwing into retry handlers — a refusal is terminal and must not trigger token-limit or generic-error retries.
5. Add tests for parser non-invocation, missing details, one warning and one SDK request — observable behavior is the contract.

### `packages/ai-parrot/src/parrot/exceptions.py` (MODIFY)

- `class TruncatedResponseError(InvokeError):` — `packages/ai-parrot/src/parrot/exceptions.py:88`; occurrences: 1 (`grep -F -c`).

```python
# APPEND a sibling class after the full TruncatedResponseError definition:
class ResponseRefusedError(InvokeError):
    """Raised when a provider refuses a request instead of returning a parsed result.

    Attributes:
        category: Provider refusal category, when supplied.
        explanation: Provider explanation text, when supplied.
        model: Model identifier used for the call, when supplied.
    """
    def __init__(
        self, message: str, *args: Any, category: Optional[str] = None,
        explanation: Optional[str] = None, model: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(message, *args, **kwargs)
        self.category = category
        self.explanation = explanation
        self.model = model
```

**Why**: The existing InvokeError except clauses preserve this new subtype; no base-client modification is required.

### `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` (MODIFY)

- `from ...exceptions import InvokeError` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:61`; occurrences: 1 (`grep -F -c`).
- `self._raise_if_truncated(result.get("stop_reason"))` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:754`; occurrences: 1 (`grep -F -c`).
- `if stop_reason == "max_tokens":` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:1114`; occurrences: 1 (`grep -F -c`).
- `response = await self._sdk_create(kwargs)` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:2075`; occurrences: 1 (`grep -F -c`).
- `        # Create AIMessage using factory` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:770`; occurrences: 4 (`grep -F -c`).
- `        # Yield final AIMessage with full metadata` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:1186`; occurrences: 1 (`grep -F -c`).

```python
# EXTEND existing exception import with the class created in this task:
from ...exceptions import InvokeError, ResponseRefusedError

# INSERT helpers on AnthropicClient near model/payload helpers:
REFUSAL_STOP_REASON: str = "refusal"

@staticmethod
def _refusal_details(response: Any) -> Optional[Dict[str, Optional[str]]]:
    """Return category/explanation for a refused SDK object or dumped dict."""
    # FILL IN: distinguish object/dict and None details; non-refusal returns None (AC-1).

def _raise_if_refused(self, response: Any, *, model: Optional[str] = None) -> None:
    """Raise the typed refusal before a structured output parser can run."""
    # FILL IN: raise with category, explanation and supplied/resolved model (AC-2).

# In ask's structured try block immediately BEFORE the truncation guard:
self._raise_if_refused(result, model=payload["model"])
# In invoke immediately AFTER response = await self._sdk_create(kwargs):
self._raise_if_refused(response, model=resolved_model)
# After plain ask's AIMessageFactory call and after ask_stream's final factory:
# FILL IN: metadata["refusal"] = details; WARNING once with model/category (AC-3).
# At stream stop handling, ensure refusal is terminal with max_tokens_reached False.
# Do not raise a refusal through the streaming exception/retry handlers.
```

**Why**: Refusal metadata must be visible while typed output paths fail explicitly; log only model/category, never request content.

### `packages/ai-parrot-client-anthropic/tests/unit/test_refusal_handling.py` (CREATE)

Verified absent at planning time; create this file.

```python
"""Offline refused-response contracts for ask, invoke and streaming."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from typing import Any
import pytest
from pydantic import BaseModel
from parrot.clients.anthropic import AnthropicClient
from parrot.exceptions import ResponseRefusedError
from parrot.models.responses import AIMessage

REFUSED: dict[str, Any] = {
    "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-fable-5-2",
    "content": [], "stop_reason": "refusal",
    "stop_details": {"type": "refusal", "category": "cyber", "explanation": "declined"},
    "usage": {"input_tokens": 10, "output_tokens": 0},
}

class ParsedAnswer(BaseModel):
    """Minimal structured-result promise for parser bypass assertions."""
    answer: str

def test_refusal_details_from_object_and_dict() -> None:
    """Object and dump extraction agree, including absent details."""
    # FILL IN: object/dict, absent/None details and non-refusal cases (AC-1).

@pytest.mark.asyncio
async def test_ask_refusal_sets_metadata() -> None:
    """A plain ask returns a flagged message and one warning."""
    # FILL IN: SDK/backend mocks and metadata/stop_reason/log assertions (AC-3).

@pytest.mark.asyncio
async def test_ask_structured_refusal_raises() -> None:
    """A refusal never reaches structured output parsing."""
    # FILL IN: typed exception attributes and parser-not-called assertion (AC-2).

@pytest.mark.asyncio
async def test_invoke_refusal_raises() -> None:
    """Invoke preserves ResponseRefusedError instead of wrapping it."""
    # FILL IN: exercise configured and unconfigured parsed-output calls (AC-2).

@pytest.mark.asyncio
async def test_ask_stream_refusal_no_retry() -> None:
    """A refused stream ends after one request with a flagged AIMessage."""
    # FILL IN: async stream fake; assert one request, metadata and warning (AC-3).
```

**Why**: Public-path tests catch silent empty outputs, accidental wrapping and retry loops that helper-only tests cannot detect.

### FILL IN checklist

- [ ] Implement robust detail extraction and typed raising (AC-1–2).
- [ ] Wire plain/structured/streaming paths, exactly-once logging, and mock coverage (AC-2–3).

## Acceptance Criteria

- [ ] **AC-1**: Refusal extraction supports SDK objects/dicts and missing/None stop_details; both metadata keys are always present and non-refusals return None.
- [ ] **AC-2**: ResponseRefusedError inherits InvokeError with category/explanation/model; structured ask and every invoke refusal raise it before parsing, without generic wrapping.
- [ ] **AC-3**: Plain ask and final stream AIMessage preserve refusal stop_reason and metadata, warn once with model/category, and a refused stream makes exactly one SDK request.
- [ ] **AC-4**: Non-refusal and truncation behavior, token usage, tool content replay and beta dispatch are preserved; no base.py changes.

## Validation Commands

- `pytest packages/ai-parrot-client-anthropic/tests/unit/test_refusal_handling.py -q`


## Test Specification

Complete the five named tests plus exception-attribute inheritance, no-details refusal, normal success and structured parser non-invocation. Use the existing SDK/backend mocking pattern; exercise streaming with retry enabled.

## Agent Instructions

1. Use `$sdd-start TASK-5754` in the feature worktree; verify dependencies are done in the per-spec index.
2. Read the spec and refresh this task's contracts against dependency commits before editing.
3. Implement only declared targets, completing all blueprint checklist items and preserving other writers' changes.
4. Run declared validation and every additional acceptance gate; inspect formatting/lint results for changed files.
5. Commit only scoped implementation files. Use `parrot sdd task finalize` with real TaskCompletionEvidence and
   the exact implementation HEAD; let it own the Completion Note and active-to-completed move.
6. Commit finalized SDD state. Do not manually move this task or use legacy close_task.sh.

## Completion Note


- Task: TASK-5754
- Feature: anthropic-upgrade
- Implementation SHA: 1b3ed918c6e8a98b459357cc3fcd9bb2983bf7f4
- Closed at (UTC): 2026-12-01T00:20:34+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 373.3s · Tokens: n/a |
