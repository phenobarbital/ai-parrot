# TASK-6649: Google invoke tool loop ensures its client; policy retry delay keeps fractions and jitter

**Feature**: FEAT-1051 — google-client tech debt
**Spec**: `sdd/specs/google-client-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6648
**Assigned-to**: unassigned
**Discovered-from**: `issue:d8f9498aaaec`
**Discovered-from**: `issue:3dd817d3ae2e`
**Discovered-from**: `issue:0854c3ad2148`

---

## Context

Spec §1 P3 / P4 and §2 M3.

- **P3** (`issue:d8f9498aaaec`, `issue:3dd817d3ae2e` part 3): `test_every_async_method_ensures_its_client_first` is red on
  `origin/dev` @ `548a164d2d`: "client.py::_run_invoke_tool_loop — self.client at line 6979, no _ensure_client".
  `_run_invoke_tool_loop` was split out of `invoke()` by `f482ddcdc7` (TASK-5843) after the contract test existed. Its only
  caller, `_invoke_with_request_tools`, awaits `self._ensure_client(model=resolved_model)` (:7110) before both calls
  (:7142, :7182), so production is safe today, but the helper breaks the per-loop-cache rule. **The fix belongs in the
  code**; an `ALLOWED` entry in the test is rejected (spec P3).
- **P4** (`issue:0854c3ad2148`): under a policy `_retry_delay_from_error` returns
  `int(min(base_delay * backoff_factor ** (n - 1), max_delay))`, so `base_delay=0.5` becomes 0 s, and `policy.jitter` is
  ignored, contradicting `LLMRetryPolicy` ("randomized to 50-100% when jitter", `clients/models.py:8-15`), which
  `AbstractClient._wait_with_backoff` (`clients/base.py:3259`) implements.

Depends on TASK-6648 (same Google `client.py`).

---

## Scope

**Ladder**: R6 · reuses `GoogleGenAIClient._ensure_client` (google `client.py:1000`) and the backoff formula of
`AbstractClient._wait_with_backoff` (`clients/base.py:3261-3265`) · est. ~15 LOC

- `_run_invoke_tool_loop`: first statement `client = await self._ensure_client(model=model)`, then
  `chat = client.aio.chats.create(model=model)`. Nothing else changes. The lifecycle test turns green with no edit to it.
- `_retry_delay_from_error(...) -> float`:
  - no policy: `float(min(2 ** max(retry_count, 1), 60))` (values unchanged);
  - policy: `delay = min(base_delay * backoff_factor ** (max(retry_count, 1) - 1), max_delay)`, then
    `delay *= 0.5 + random.random() * 0.5` when `policy.jitter`;
  - a `retryDelay ... <N>s` hint keeps `max(delay, float(N + 1))` and is never jittered.
  The four callers (:3060, :4412, :4437, :6902) are unchanged. Add `import random` (the module has none today).
- `tests/clients/test_google_fallback.py` (repo-root `tests/` tree): `test_google_ask_attempts_from_policy` builds its policy
  with `jitter=False` so its exact values still hold (as floats); add the three tests of the Test Specification.

**NOT in scope**: the lifecycle test file (no `ALLOWED` / `SYNC_GAPS` edit); making synchronous helpers async; the callers of
`_retry_delay_from_error`; the efficiency helper (TASK-6648).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | ensure the client in `_run_invoke_tool_loop`; float, jittered policy delay |
| `tests/clients/test_google_fallback.py` | MODIFY | `jitter=False` on the exact-value test + 3 new tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# tests/clients/test_google_fallback.py:1-2
import pytest
from parrot.clients.google.client import GoogleGenAIClient
# inside test_google_ask_attempts_from_policy (:110): from parrot.clients.models import LLMRetryPolicy
# google client.py:3-18 imports base64, contextlib, copy, difflib, json, re, asyncio, inspect, logging, time, io, uuid — no random
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py — GoogleGenAIClient (:112)
async def _ensure_client(self, model: str = None, **hints: Any) -> genai.Client: ...            # :1000
def _retry_delay_from_error(self, retry_count: int, error: Union[Exception, str]) -> int: ...   # :1208-1223
async def _run_invoke_tool_loop(self, *, model: str, prompt: str, gen_config: GenerateContentConfig,
                                raise_on_exhaustion: bool) -> Any: ...                          # :6964; self.client at :6979
# packages/ai-parrot/src/parrot/clients/models.py:8
class LLMRetryPolicy(BaseModel):  # max_attempts: int=3, base_delay: float=1.0, max_delay: float=60.0,
                                  # backoff_factor: float=2.0 (ge=1.0), jitter: bool=True; extra="forbid"
# tests/clients/test_google_fallback.py
def _make_google_client(**attrs): ...                                                           # :5
def test_google_ask_attempts_from_policy(): ...                                                  # :107-123
```

### Does NOT Exist
- No `import random` in google `client.py`.
- No `test_google_retry_delay_keeps_fractional_base`, `test_google_retry_delay_applies_policy_jitter`,
  `test_google_retry_delay_hint_beats_jitter`.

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
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._ensure_client",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._retry_delay_from_error",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._run_invoke_tool_loop",
    "sym:packages/ai-parrot/src/parrot/clients/models.py#LLMRetryPolicy",
    "sym:tests/clients/test_google_fallback.py#test_google_ask_attempts_from_policy"
  ]
}
```

---

## Implementation Notes

- `_ensure_client` returns the per-loop cached client for the same model class, so the extra call costs one cache lookup.
- Float delays are safe for every caller: they only `asyncio.sleep` on the value or log it.
- `tests/clients/test_google_fallback.py` lives in the repo-root `tests/` tree; run it by path.

---

## Implementation Blueprint

### Steps (in order)
1. Ensure the client in `_run_invoke_tool_loop` — *why*: P3 (the red lifecycle test).
2. Rewrite `_retry_delay_from_error` — *why*: P4.
3. Update and extend `test_google_fallback.py`.

### `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        chat = self.client.aio.chats.create(model=model)') — :6979. REPLACE with:
        client = await self._ensure_client(model=model)
        chat = client.aio.chats.create(model=model)

# occurrences: 1 — :1208-1223 REPLACE the method with:
    def _retry_delay_from_error(self, retry_count: int, error: Union[Exception, str]) -> float:
        """Return the seconds to wait before the next attempt.

        Without a retry policy: the legacy ``min(2 ** n, 60)``. With one: the ``LLMRetryPolicy`` backoff (the formula of
        ``AbstractClient._wait_with_backoff``), randomized to 50-100% when ``policy.jitter``. A server ``retryDelay`` hint
        is a floor that is never jittered.
        """
        error_text = str(error)
        policy = self.retry_policy
        attempt = max(retry_count, 1)
        if policy is None:
            delay = float(min(2**attempt, 60))
        else:
            delay = min(policy.base_delay * policy.backoff_factor ** (attempt - 1), policy.max_delay)
            if policy.jitter:
                delay *= 0.5 + random.random() * 0.5
        try:
            match = re.search(r"retryDelay.*?(\d+)s", error_text, re.IGNORECASE)
            if match:
                delay = max(delay, float(int(match.group(1)) + 1))
        except Exception:
            pass
        return delay

# imports (:6-18): INSERT "import random" next to the other stdlib imports
```

### `tests/clients/test_google_fallback.py` (MODIFY)
```python
# occurrences: 1 — :117 REPLACE with
    policy = LLMRetryPolicy(max_attempts=4, base_delay=3, backoff_factor=2, max_delay=10, jitter=False)
# the existing integer assertions (:113-123) keep passing: 3 == 3.0 in Python
```

---

## Acceptance Criteria

- [ ] AC1 (spec AC3) `test_every_async_method_ensures_its_client_first` passes with
      `test_client_lifecycle_contract.py` unchanged (no `ALLOWED` entry).
- [ ] AC2 (spec AC4) `_retry_delay_from_error` returns a float: the policy path keeps fractional seconds, applies 50-100 %
      jitter when `policy.jitter`, keeps `retryDelay` hints as an unjittered floor; the no-policy values are unchanged.
- [ ] AC3 Every Validation Command passes; `ruff check` is clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_client_lifecycle_contract.py -q`
- `pytest tests/clients/test_google_fallback.py -q`

---

## Test Specification

```python
# tests/clients/test_google_fallback.py
def test_google_retry_delay_keeps_fractional_base():
    """base_delay=0.5 without jitter waits 0.5 s, then 1.0 s (no int truncation)."""
    from parrot.clients.models import LLMRetryPolicy

    client = _make_google_client(retry_policy=LLMRetryPolicy(base_delay=0.5, backoff_factor=2, jitter=False))
    assert client._retry_delay_from_error(1, "boom") == 0.5
    assert client._retry_delay_from_error(2, "boom") == 1.0


def test_google_retry_delay_applies_policy_jitter():
    """With jitter the delay is 50 % (random 0.0) to 100 % (random 1.0) of the backoff."""
    from unittest.mock import patch

    from parrot.clients.models import LLMRetryPolicy

    client = _make_google_client(retry_policy=LLMRetryPolicy(base_delay=4, backoff_factor=2, max_delay=60))
    with patch("parrot.clients.google.client.random.random", return_value=0.0):
        assert client._retry_delay_from_error(1, "boom") == 2.0
    with patch("parrot.clients.google.client.random.random", return_value=1.0):
        assert client._retry_delay_from_error(1, "boom") == 4.0


def test_google_retry_delay_hint_beats_jitter():
    """A retryDelay hint is an unjittered floor: '30s' gives 31.0 whatever the jitter draws."""
    from unittest.mock import patch

    from parrot.clients.models import LLMRetryPolicy

    client = _make_google_client(retry_policy=LLMRetryPolicy(base_delay=3, backoff_factor=2, max_delay=10))
    with patch("parrot.clients.google.client.random.random", return_value=0.0):
        assert client._retry_delay_from_error(1, "RESOURCE_EXHAUSTED retryDelay: '30s'") == 31.0
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug google-client-tech-debt --feature-id FEAT-1051`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/google-client-tech-debt.json`
4. **Verify the Codebase Contract** before writing ANY code; if anything changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `# FILL IN:` marker, never change a
   signature or path the blueprint fixes
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH` naming every changed
   `packages/*/src`; collect client-package tests from their package directory (spec §4 Validation Notes)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6649 google-client-tech-debt verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6649
- Feature: google-client-tech-debt
- Implementation SHA: 7175949ae5852ada241ea85980ec85b349d74128
- Closed at (UTC): 2026-12-20T18:21:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 181.3s · Tokens: n/a |
