# TASK-6075: OpenAI-compatible funnels derive tenacity stop/wait from the retry policy

**Feature**: FEAT-968 — Unified LLM resilience policy on AbstractBot (timeout, retry, fallback)
**Spec**: `sdd/specs/abstractbot-resilience-policy.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6074
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3. `OpenAIBaseClient` retries with tenacity hard-coded to 3 attempts, 2–10 s, in
both completion funnels. With `self.retry_policy` set (TASK-6074) both funnels must take their
stop/wait from the policy, and the non-budgeted funnel must disable the SDK's own retries so
attempts never multiply (G3, AC4).

---

## Scope

**Ladder**: M3 R5 · tenacity already a core dependency (`packages/ai-parrot/pyproject.toml:46`), used at `openai_base.py:313` · est. ~25 LOC

- Add `OpenAIBaseClient._retry_strategy(self) -> tuple[Any, Any]` returning tenacity `(stop, wait)`.
- Non-budgeted funnel (`_chat_completion`, `:271`): use `_retry_strategy()`; when a policy is set,
  dispatch on `self.client.with_options(max_retries=0)`.
- Budgeted funnel (`:424`): `ctx["single_attempt"]` still wins (`stop_after_attempt(1)`); otherwise
  use `_retry_strategy()`.
- Add the M3 tests to `tests/clients/test_openai_fallback.py`.

**NOT in scope**: the exception-type filter (`APIConnectionError`, `RateLimitError`, `APIError`) stays;
no change to the observe/enforce `view` selection in the budgeted funnel; no `_retry_call` use here.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/openai_base.py` | MODIFY | `_retry_strategy`, two call-site changes |
| `tests/clients/test_openai_fallback.py` | MODIFY | Add `test_openai_retry_strategy_default_and_policy` |

---

## Codebase Contract (Anti-Hallucination)

Verified against `046725e3ac`.

### Verified Imports
```python
from tenacity import stop_after_attempt, wait_exponential, retry_if_exception_type   # verified: openai_base.py:33 (multi-line import)
# wait_random: tenacity public API — confirm it is in the :33 import block, add it there if missing
from parrot.clients.models import LLMRetryPolicy   # created by TASK-6074 (tests only)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/clients/openai_base.py
    async def _chat_completion(self, model, messages, use_tools=False, stream=False, **kwargs) -> Any:  # :271
        # :311 `from openai import APIConnectionError, APIError, RateLimitError`
        # :313-318 retry_policy = AsyncRetrying(retry=..., wait=wait_exponential(multiplier=1, min=2, max=10),
        #                                       stop=stop_after_attempt(3), reraise=True)
        # :319-322 method = self.client.chat.completions.create / .parse
    # budgeted funnel (second `async def _chat_completion...` match at :378):
        # :404-410 view = self.client if observe else self.client.with_options(max_retries=0)
        # :424 stop_strategy = stop_after_attempt(1) if ctx.get("single_attempt") else stop_after_attempt(3)
        # :425-430 AsyncRetrying(..., wait=wait_exponential(multiplier=1, min=2, max=10), stop=stop_strategy, ...)

# packages/ai-parrot/src/parrot/clients/base.py (after TASK-6074)
    retry_policy: Optional["LLMRetryPolicy"] = None
```

### Does NOT Exist
- ~~`OpenAIBaseClient._retry_strategy`~~ — this task adds it
- ~~`AbstractClient._retry_call` use in OpenAI clients~~ — OpenAI-compatible clients stay on tenacity (spec §7 "Retry classification differs per client")
- ~~a per-request `max_retries=` kwarg to `chat.completions.create`~~ — use `with_options(max_retries=0)`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/clients/openai_base.py", "action": "MODIFY"},
    {"path": "tests/clients/test_openai_fallback.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient._chat_completion"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add `_retry_strategy` as a method of `OpenAIBaseClient` just above `_chat_completion` (`:271`) — *why*: both funnels share it.
2. In the non-budgeted funnel replace `wait=`/`stop=` with the strategy and pick a no-retry view when a policy is set — *why*: AC4, SDK retries must not multiply policy attempts.
3. In the budgeted funnel replace `stop_strategy` and `wait=` — *why*: `single_attempt` must still win.
4. Add the test; run validation.

### `packages/ai-parrot/src/parrot/clients/openai_base.py` (MODIFY)
```python
# --- (a) new method, insert above `    async def _chat_completion(` first occurrence (verified: openai_base.py:271; 2 matches of the def prefix — use the one at :271)
    def _retry_strategy(self) -> tuple[Any, Any]:
        """Return tenacity ``(stop, wait)``.

        No policy: ``(stop_after_attempt(3), wait_exponential(multiplier=1, min=2, max=10))`` — today's values.
        With a policy: ``stop_after_attempt(max_attempts)`` and
        ``wait_exponential(multiplier=base_delay, exp_base=backoff_factor, max=max_delay)``,
        plus ``wait_random(0, base_delay)`` when ``jitter``.
        """
        policy = self.retry_policy
        if policy is None:
            return stop_after_attempt(3), wait_exponential(multiplier=1, min=2, max=10)
        wait = wait_exponential(multiplier=policy.base_delay, exp_base=policy.backoff_factor, max=policy.max_delay)
        if policy.jitter:
            wait = wait + wait_random(0, policy.base_delay)
        return stop_after_attempt(policy.max_attempts), wait

# --- (b) occurrences: 1 (verified: grep -c '            stop=stop_after_attempt(3),' openai_base.py → :317)
# REPLACE lines :313-318 with:
        stop, wait = self._retry_strategy()
        retry_policy = AsyncRetrying(
            retry=retry_if_exception_type((APIConnectionError, RateLimitError, APIError)),
            wait=wait,
            stop=stop,
            reraise=True,
        )
        sdk = self.client if self.retry_policy is None else self.client.with_options(max_retries=0)
# and in :319-322 use `sdk.chat.completions` instead of `self.client.chat.completions` (both branches)

# --- (c) occurrences: 1 (verified: grep -c 'stop_strategy = stop_after_attempt(1) if ctx.get("single_attempt") else stop_after_attempt(3)' → :424)
# REPLACE :424-430 with:
        stop, wait = self._retry_strategy()
        stop_strategy = stop_after_attempt(1) if ctx.get("single_attempt") else stop
        retry_policy = AsyncRetrying(
            retry=retry_if_exception_type((APIConnectionError, RateLimitError, APIError)),
            wait=wait,
            stop=stop_strategy,
            reraise=True,
        )
```
**Why**: the no-policy return values are byte-for-byte today's (AC1). `with_options(max_retries=0)` is request-local and shares the transport (same pattern as `:404-410`); never close it. The budgeted funnel's `view` selection is untouched.

### `tests/clients/test_openai_fallback.py` (MODIFY)
```python
# APPEND at end of file
def test_openai_retry_strategy_default_and_policy():
    """No policy → today's stop/wait; policy → derived values; single_attempt still wins."""
    # FILL IN: build with _make_openai_client(...) (verified: test_openai_fallback.py:6); assert
    #          stop.max_attempt_number / wait attributes for both cases (tenacity objects expose them)
```

### FILL IN checklist
- [ ] the test body — introspect tenacity objects, no network

---

## Acceptance Criteria

- [ ] No policy: both funnels build exactly today's `AsyncRetrying` (AC1)
- [ ] Policy: at most `max_attempts` physical attempts; SDK retries off on the non-budgeted funnel (AC4)
- [ ] `ctx["single_attempt"]` still forces one attempt
- [ ] `ruff check` clean on touched files

---

## Validation Commands

- `pytest tests/clients/test_openai_fallback.py -q`

---

## Test Specification

Spec §4 row `test_openai_retry_strategy_default_and_policy`.

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug abstractbot-resilience-policy --feature-id FEAT-968`.
2. TASK-6074 must be `done` in `sdd/tasks/index/abstractbot-resilience-policy.json`.
3. Verify the contract, implement, run validation, commit only listed files.
4. `parrot sdd task close TASK-6075 abstractbot-resilience-policy verified`; fill the Completion Note.

---

## Completion Note

Implemented per blueprint. tests/clients/test_openai_fallback.py 14 passed; ruff clean. No ESCALATE.
