# TASK-6076: Anthropic non-streaming wire call honours the retry policy

**Feature**: FEAT-968 — Unified LLM resilience policy on AbstractBot (timeout, retry, fallback)
**Spec**: `sdd/specs/abstractbot-resilience-policy.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6074
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4. `AnthropicClient` relies on the SDK's `max_retries=2` (`backends.py:84`). With
`self.retry_policy` set, the non-streaming Messages call must run inside `self._retry_call`
(TASK-6074) on an SDK view with `max_retries=0` (G3, AC4).

---

## Scope

**Ladder**: M4 R2 · reuses `_retry_call` (TASK-6074), `_sdk_create` (`anthropic/client.py:466`), `AsyncAnthropic.with_options` (SDK 2.14.0) · est. ~15 LOC

- Add keyword-only `client: Any = None` to `_messages_resource` (`:429`); when given it replaces
  `self.client` for resource selection.
- `_sdk_create` (`:466`): with a policy, dispatch inside `self._retry_call(...)` on
  `self.client.with_options(max_retries=0)`; without a policy, unchanged.
- Add `test_anthropic_sdk_create_uses_policy` to `tests/clients/test_anthropic_fallback.py`.

**NOT in scope**: `_sdk_stream` (`:474`) is not touched; budget-enforced attempt paths stay as they
are (spec §8 Q1); `backends.py` unchanged.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `_messages_resource(client=)`, `_sdk_create` policy branch |
| `tests/clients/test_anthropic_fallback.py` | MODIFY | Add the M4 test |

---

## Codebase Contract (Anti-Hallucination)

Verified against `046725e3ac`.

### Verified Imports
```python
from ..base import AbstractClient, BatchRequest, StreamingRetryConfig   # verified: anthropic/client.py:18
from typing import ... Any ...                                          # verified: anthropic/client.py:3
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py
    def _is_capacity_error(self, error: Exception) -> bool:     # :320 — Anthropic-specific, used by _retry_call default
    def _messages_resource(self, payload: dict) -> Any:         # :429 — beta = getattr(self.client, "beta", None); returns beta.messages or self.client.messages
    async def _sdk_create(self, payload: dict) -> Any:          # :466
        # :468-471 copy/refusal-fallbacks/sanitize payload
        # :472 return await self._messages_resource(payload).create(**payload)
    def _sdk_stream(self, payload: dict) -> Any:                # :474 — NOT touched
# backends.py:84 — AsyncAnthropic(api_key=self.api_key, max_retries=2)

# packages/ai-parrot/src/parrot/clients/base.py (after TASK-6074)
    retry_policy: Optional["LLMRetryPolicy"] = None
    async def _retry_call(self, call, *, retry_on=None) -> Any
```

### Does NOT Exist
- ~~per-request `max_retries=` argument on `messages.create`~~ — unverified; use the `with_options(max_retries=0)` view
- ~~`AnthropicClient._retry_strategy`~~ — that is OpenAI-only (TASK-6075)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py", "action": "MODIFY"},
    {"path": "tests/clients/test_anthropic_fallback.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._sdk_create",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._messages_resource"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add the `client` kwarg to `_messages_resource` — *why*: the no-retry view must be the object whose `.messages` / `.beta.messages` is used.
2. Branch `_sdk_create` on `self.retry_policy` — *why*: AC1 (no policy = one plain dispatch) and AC4.
3. Add the test; run validation.

### `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` (MODIFY)
```python
# --- (a) occurrences: 1 (verified: grep -c 'def _messages_resource(' client.py → :429)
# REPLACE signature and the two `self.client` reads inside the method:
    def _messages_resource(self, payload: dict, *, client: Any = None) -> Any:
        """Select a Messages resource and remove unsupported beta-only keys.

        ``client`` overrides ``self.client`` (used to pass the no-retry SDK view).
        """
        sdk = client if client is not None else self.client
        # FILL IN: replace `self.client` with `sdk` in `getattr(self.client, "beta", None)` and
        #          `return self.client.messages`; leave the beta-key dropping logic unchanged

# --- (b) occurrences: 1 (verified: grep -c 'async def _sdk_create(self, payload: dict) -> Any:' client.py → :466)
# REPLACE the final `return await self._messages_resource(payload).create(**payload)` (:472) with:
        if self.retry_policy is None:
            return await self._messages_resource(payload).create(**payload)
        view = self.client.with_options(max_retries=0)
        resource = self._messages_resource(payload, client=view)
        return await self._retry_call(lambda: resource.create(**payload))
```
**Why**: resource selection mutates `payload` (drops beta keys) — do it ONCE outside the retried lambda so every attempt sends the same body. Update the docstring of `_sdk_create` with the spec skeleton text.

### `tests/clients/test_anthropic_fallback.py` (MODIFY)
```python
# APPEND
async def test_anthropic_sdk_create_uses_policy():
    """With policy: no-retry view + _retry_call; without: one plain dispatch."""
    # FILL IN: fake self.client exposing with_options(...) and messages.create (records calls);
    #          case 1 no policy → with_options never called, create called once;
    #          case 2 LLMRetryPolicy(max_attempts=3, base_delay=0, jitter=False) + create raising a
    #          capacity error twice then succeeding → 3 calls on the view
```

### FILL IN checklist
- [ ] `_messages_resource` — swap the two reads; bounded by: beta logic unchanged
- [ ] test body — no network

---

## Acceptance Criteria

- [ ] No policy: identical single dispatch (AC1)
- [ ] Policy: ≤ `max_attempts` physical attempts, SDK retries off (AC4)
- [ ] `_sdk_stream` untouched
- [ ] `ruff check` clean on touched files

---

## Validation Commands

- `pytest tests/clients/test_anthropic_fallback.py -q`

---

## Test Specification

Spec §4 row `test_anthropic_sdk_create_uses_policy`.

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug abstractbot-resilience-policy --feature-id FEAT-968`.
2. TASK-6074 must be `done`.
3. Verify the contract, implement, validate, commit only listed files.
4. `parrot sdd task close TASK-6076 abstractbot-resilience-policy verified`; fill the Completion Note.

---

## Completion Note

Implemented per blueprint. Test stubs the loop-local `client` property via PropertyMock (direct assignment is rejected by AbstractClient). tests/clients/test_anthropic_fallback.py 17 passed; ruff clean. No ESCALATE.
