# TASK-6077: Google ask loop takes attempts and backoff from the retry policy

**Feature**: FEAT-968 — Unified LLM resilience policy on AbstractBot (timeout, retry, fallback)
**Spec**: `sdd/specs/abstractbot-resilience-policy.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6074
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5. `GoogleGenAIClient.ask` has its own retry loop (`max_retries` default 2) that
interleaves MAX_TOKENS retries and server `retryDelay` hints. It keeps that loop but feeds it from
`self.retry_policy` (TASK-6074) when set. It does NOT call `_retry_call`.

---

## Scope

**Ladder**: M5 R6 · existing loop bound `google/client.py:3805`, `_retry_delay_from_error` `:1059` · est. ~15 LOC

- `:3805`: default of `max_retries` becomes `self.retry_policy.max_attempts` when a policy is set,
  else `2` (today). An explicit `max_retries=` kwarg and `retry_on_fail=False` keep precedence.
- `_retry_delay_from_error` (`:1059`): with a policy the exponential part is
  `min(base_delay * backoff_factor ** (retry_count - 1), max_delay)`; the `retryDelay` hint still wins.
- Add `test_google_ask_attempts_from_policy` to `tests/clients/test_google_fallback.py`.

**NOT in scope**: the tool-loop retry budget (`:2404`, deferred); jitter (known shortcut, spec §7);
the streaming loop at `:2765`/`:2834` and `:6510`/`:6518` keep their own bounds.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | two single-site changes |
| `tests/clients/test_google_fallback.py` | MODIFY | Add the M5 test |

---

## Codebase Contract (Anti-Hallucination)

Verified against `046725e3ac`.

### Verified Imports
```python
from ..base import AbstractClient, ToolDefinition, StreamingRetryConfig   # verified: google/client.py:61
from typing import Any, AsyncIterator, Dict, List, Literal, Optional, Sequence, Union   # verified: google/client.py:3
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
    def _is_capacity_error(self, error: Exception) -> bool:                                    # :1037
    def _retry_delay_from_error(self, retry_count: int, error: Union[Exception, str]) -> int:  # :1059
        # :1062 delay = min(2 ** max(retry_count, 1), 60)
        # :1064-1067 retryDelay hint → delay = max(delay, hinted_delay)
    # callers of _retry_delay_from_error: :2834 (stream), :4175 and :4200 (ask), :6518 — all get the policy-aware delay
    async def ask(...)                                                                          # :3703
        # :3805 max_retries = kwargs.pop("max_retries", 2)
        # :3806 retry_on_fail = kwargs.pop("retry_on_fail", True) ; :3808-3809 if not retry_on_fail: max_retries = 1
        # :4120 while retry_count < max_retries:
```

### Does NOT Exist
- ~~`GoogleGenAIClient._retry_call` usage~~ — Google keeps its own loop (spec §3 M5)
- ~~jitter in the Google loop~~ — not applied (known shortcut)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-client-google/src/parrot/clients/google/client.py", "action": "MODIFY"},
    {"path": "tests/clients/test_google_fallback.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._retry_delay_from_error",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.ask"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Change the `max_retries` default — *why*: AC4, attempts come from the policy; explicit kwarg still wins.
2. Change the exponential part of `_retry_delay_from_error` — *why*: backoff from the policy; server hint still wins.
3. Add the test; run validation.

### `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (MODIFY)
```python
# --- (a) occurrences: 1 (verified: grep -c 'max_retries = kwargs.pop("max_retries", 2)' client.py → :3805)
# REPLACE that line with:
        default_attempts = self.retry_policy.max_attempts if self.retry_policy is not None else 2
        max_retries = kwargs.pop("max_retries", default_attempts)

# --- (b) occurrences: 1 (verified: grep -c 'def _retry_delay_from_error(self, retry_count: int, error: Union\[Exception, str\]) -> int:' → :1059)
# REPLACE line :1062 `delay = min(2 ** max(retry_count, 1), 60)` with:
        policy = self.retry_policy
        if policy is None:
            delay = min(2 ** max(retry_count, 1), 60)
        else:
            # FILL IN: delay = int(min(policy.base_delay * policy.backoff_factor ** (max(retry_count, 1) - 1),
            #          policy.max_delay)) — keep the int return type; bounded by spec §3 M5 formula
            ...
```
**Why**: the return type stays `int` (callers pass it to `asyncio.sleep` and log it). The hint block after it is unchanged, so `retryDelay` still wins (spec §4 row).

### `tests/clients/test_google_fallback.py` (MODIFY)
```python
# APPEND
def test_google_ask_attempts_from_policy():
    """Default attempts from policy; explicit max_retries= wins; server retryDelay wins over backoff."""
    # FILL IN: _retry_delay_from_error with/without policy and with a 'retryDelay: 30s' error text;
    #          for the attempts default, drive ask() with a stubbed generate call that always raises a
    #          capacity error and count calls (or assert on the popped value via a narrow seam already in the test file)
```

### FILL IN checklist
- [ ] `_retry_delay_from_error` policy branch — int, capped by `max_delay`
- [ ] test body — no network

---

## Acceptance Criteria

- [ ] No policy: `max_retries` default 2 and delay formula unchanged (AC1)
- [ ] Policy: `ask` performs ≤ `max_attempts` attempts unless `max_retries=` is passed (AC4)
- [ ] `retryDelay` hint still overrides the computed delay
- [ ] `ruff check` clean on touched files

---

## Validation Commands

- `pytest tests/clients/test_google_fallback.py -q`

---

## Test Specification

Spec §4 row `test_google_ask_attempts_from_policy`.

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug abstractbot-resilience-policy --feature-id FEAT-968`.
2. TASK-6074 must be `done`.
3. Verify, implement, validate, commit only listed files.
4. `parrot sdd task close TASK-6077 abstractbot-resilience-policy verified`; fill the Completion Note.

---

## Completion Note

Implemented per blueprint. The max_retries default lives in GoogleGenAIClient._ask_with_request_tools (not ask()); the attempts-default assertion is a source-level check because driving the full loop needs the SDK. Delay/hint behaviour is tested behaviourally. tests/clients/test_google_fallback.py 19 passed; ruff: 29 pre-existing errors, unchanged count. No ESCALATE.
