# TASK-6078: Bedrock non-budgeted converse() honours the retry policy

**Feature**: FEAT-968 — Unified LLM resilience policy on AbstractBot (timeout, retry, fallback)
**Spec**: `sdd/specs/abstractbot-resilience-policy.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6074
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6. `BedrockConverseBase` (`bedrock.py:186`) uses botocore adaptive retries (`max_retries=4`). With
`self.retry_policy` set (TASK-6074), the non-budgeted `converse()` call runs inside
`self._retry_call` on the per-loop no-retry client (`_get_budgeted_client`), so botocore does not
retry underneath (G3, AC4).

---

## Scope

**Ladder**: M6 R2 · reuses `_retry_call` (TASK-6074), `_sdk_create` (`amazon/bedrock.py:682`), `_get_budgeted_client` (`:467`) · est. ~15 LOC

- `_sdk_create(payload, handle=None)`:
  - `handle` given (budgeted attempt): unchanged.
  - no handle + policy: `client = await self._get_budgeted_client()`; dispatch inside `self._retry_call`.
  - no handle + no policy: unchanged (shared adaptive-retry client).
- Add `test_bedrock_sdk_create_uses_policy` to `packages/ai-parrot/tests/clients/test_bedrock_errors.py`.

**NOT in scope**: `_sdk_stream` (`:687`); budgeted attempt paths (spec §8 Q1); ctor `max_retries`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py` | MODIFY | `_sdk_create` policy branch |
| `packages/ai-parrot/tests/clients/test_bedrock_errors.py` | MODIFY | Add the M6 test |

---

## Codebase Contract (Anti-Hallucination)

Verified against `046725e3ac`.

### Verified Imports
```python
from ..base import AbstractClient          # verified: bedrock.py:48
from typing import Any, AsyncIterator, Dict, List, Optional, Sequence, Union   # verified: bedrock.py:44
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py
    # __init__(..., max_retries: int = 4, read_timeout: int = 120, ...)          # :220-221
    async def _build_client(self, *, no_retry: bool = False) -> Any:            # :350
    def _is_capacity_error(self, error: Exception) -> bool:                     # :434 — Bedrock-specific (throttling)
    async def _get_budgeted_client(self) -> Any:                                # :467 — per-loop cached no-retry client
    async def _sdk_create(self, payload: dict, handle: Optional[_AttemptHandle] = None) -> Dict[str, Any]:  # :682
        # :684 client = handle.client if handle is not None else self.client
        # :685 return await client.converse(**payload)
```

### Does NOT Exist
- ~~a separate "no-retry" helper for non-budgeted calls~~ — reuse `_get_budgeted_client` (it is just the per-loop no-retry client)
- ~~`BedrockConverseBase._retry_strategy`~~ — OpenAI-only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/clients/test_bedrock_errors.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase._sdk_create",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase._get_budgeted_client"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Rewrite `_sdk_create`'s two-line body into the three branches — *why*: AC1 and AC4; the handle branch must stay byte-identical.
2. Add the test; run validation.

### `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def _sdk_create(self, payload: dict, handle: Optional\[_AttemptHandle\] = None) -> Dict\[str, Any\]:' → :682)
# REPLACE the body (:683-685) with:
        """Dispatch a non-streaming ``converse()`` call.

        ``handle`` given (budgeted attempt): unchanged. No handle and ``self.retry_policy`` set: the call
        runs inside ``self._retry_call`` on the per-loop no-retry client (``_get_budgeted_client``).
        No handle and no policy: unchanged (shared adaptive-retry client).
        """
        if handle is not None:
            return await handle.client.converse(**payload)
        if self.retry_policy is None:
            return await self.client.converse(**payload)
        client = await self._get_budgeted_client()
        return await self._retry_call(lambda: client.converse(**payload))
```
**Why**: `_retry_call` defaults to `self._is_capacity_error`, which Bedrock already overrides for throttling (`:434`).

### `packages/ai-parrot/tests/clients/test_bedrock_errors.py` (MODIFY)
```python
# APPEND
async def test_bedrock_sdk_create_uses_policy():
    """No handle + policy → no-retry client + _retry_call; handle → unchanged."""
    # FILL IN: follow the client-construction helpers already in this file; patch _get_budgeted_client
    #          to return a fake with converse(); assert self.client.converse untouched in the policy case
    #          and handle.client used in the handle case
```

### FILL IN checklist
- [ ] test body — no AWS calls

---

## Acceptance Criteria

- [ ] Handle branch and no-policy branch unchanged (AC1)
- [ ] Policy branch: ≤ `max_attempts` attempts on a no-retry client (AC4)
- [ ] `ruff check` clean on touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_bedrock_errors.py -q`

---

## Test Specification

Spec §4 row `test_bedrock_sdk_create_uses_policy`.

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug abstractbot-resilience-policy --feature-id FEAT-968`.
2. TASK-6074 must be `done`.
3. Verify, implement, validate, commit only listed files.
4. `parrot sdd task close TASK-6078 abstractbot-resilience-policy verified`; fill the Completion Note.

---

## Completion Note

Implemented per blueprint. test_bedrock_errors.py 10 passed. ruff: one pre-existing B904 at bedrock.py:2338 (out of scope). No ESCALATE.
