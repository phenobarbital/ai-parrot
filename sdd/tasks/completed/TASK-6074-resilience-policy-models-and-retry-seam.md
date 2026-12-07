# TASK-6074: Policy models and AbstractClient retry seam

**Feature**: FEAT-968 — Unified LLM resilience policy on AbstractBot (timeout, retry, fallback)
**Spec**: `sdd/specs/abstractbot-resilience-policy.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Modules 1 and 2. Every other task of FEAT-968 consumes what this one creates:
the two Pydantic models (`LLMRetryPolicy`, `ResiliencePolicy`) and the client-side seam
(`AbstractClient.retry_policy` + `AbstractClient._retry_call`). M1 and M2 are merged into
one task because M2 cannot be tested without M1 and both are small (~80 LOC).

---

## Scope

**Ladder**: M1 R7 · Pydantic `BaseModel` in existing `clients/models.py` · est. ~35 LOC; M2 R7 · reuses `_wait_with_backoff` (`clients/base.py:3026`), `_is_capacity_error` (`:1274`), kwarg-pop pattern (`:560`) · est. ~45 LOC

- Add `LLMRetryPolicy` and `ResiliencePolicy` to `parrot/clients/models.py` with the exact fields,
  bounds and defaults of spec §2 Data Models.
- Add `retry_policy: Optional["LLMRetryPolicy"] = None` class attribute on `AbstractClient`
  next to `_fallback_model`.
- In `AbstractClient.__init__`, pop `retry_policy` only when present (dict → validated into
  `LLMRetryPolicy`), next to the `fallback_model` pop.
- Add `AbstractClient._retry_call(call, *, retry_on=None)`.
- Widen the annotation of `_wait_with_backoff` to accept `LLMRetryPolicy` (body unchanged).
- Write `packages/ai-parrot/tests/clients/test_retry_policy.py`.

**NOT in scope**: any provider client (TASK-6075..6078), anything in `bots/` (TASK-6079+),
docs (TASK-6082). No new request timeout on `AbstractClient`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/models.py` | MODIFY | Add `LLMRetryPolicy`, `ResiliencePolicy` |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `retry_policy` attr, ctor pop, `_retry_call`, widened `_wait_with_backoff` annotation |
| `packages/ai-parrot/tests/clients/test_retry_policy.py` | CREATE | Unit tests for M1 + M2 |

---

## Codebase Contract (Anti-Hallucination)

Verified against `046725e3ac` (dev, 2026-12-04).

### Verified Imports
```python
from parrot.clients.base import AbstractClient, StreamingRetryConfig   # verified: clients/__init__.py:14
from parrot.clients.models import LLMConfig                            # verified: clients/models.py:8
from parrot.core.exceptions import BudgetError                         # verified: core/exceptions.py:40
from pydantic import BaseModel, ConfigDict, Field                      # pydantic v2 (base.py:44 imports BaseModel)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/clients/models.py
from __future__ import annotations                 # :1
from typing import Any, Dict, Optional, Type       # :2
from .base import AbstractClient                   # :4  ← models imports base: base must NOT import models at module level
@dataclass
class LLMConfig:                                   # :8

# packages/ai-parrot/src/parrot/clients/base.py
from __future__ import annotations                 # :1
import random                                      # :31
import asyncio                                     # :36
from pydantic import BaseModel, ValidationError, TypeAdapter   # :44
from ..core.exceptions import BudgetUnsupported    # :64   (BudgetError NOT imported here today)
class StreamingRetryConfig:                        # :233 — max_retries, base_delay, max_delay, backoff_factor, jitter
class AbstractClient(EventEmitterMixin, ABC):      # :302
    _fallback_model: Optional[str] = None          # :410
    # __init__: `if "fallback_model" in kwargs:` :560 / `self._fallback_model = kwargs.pop("fallback_model")` :561
    def _is_capacity_error(self, error: Exception) -> bool:                       # :1274
    async def _wait_with_backoff(self, retry_count: int, config: StreamingRetryConfig) -> None:  # :3026
        # delay = min(base_delay * backoff_factor ** (retry_count - 1), max_delay); jitter → *= 0.5 + random()*0.5
```

### Does NOT Exist
- ~~`parrot.clients.models.ResiliencePolicy`~~, ~~`LLMRetryPolicy`~~ — this task adds them
- ~~`AbstractClient.retry_policy`~~, ~~`AbstractClient._retry_call`~~ — this task adds them; the name `retry_policy` exists only as a local tenacity variable in `clients/openai_base.py:313`, `:425`
- ~~`parrot/models/resilience.py`~~, ~~`parrot/bots/resilience.py`~~ — no such files; models go in `clients/models.py`
- ~~`parrot.bots.flows.plan.models.RetryPolicy`~~ as the LLM retry model — it is the per-node plan retry; never import it into clients
- ~~`LLMTimeoutError`~~ — no custom timeout exception
- ~~a request timeout on `AbstractClient`~~ — none; do not add one

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/clients/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/clients/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/clients/test_retry_policy.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/clients/models.py#LLMConfig",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._wait_with_backoff",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._is_capacity_error",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#StreamingRetryConfig"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add the two models to `clients/models.py` after the imports, before `LLMConfig` — *why*: spec M1 fixes the module; `models.py` already imports `AbstractClient`, so the models must live here and `base.py` must import them lazily.
2. Add the `retry_policy` class attribute and the ctor pop to `AbstractClient` — *why*: G3/AC1; popping only when present keeps subclass class-level defaults (FEAT-438 G5 pattern).
3. Add `_retry_call` right after `_wait_with_backoff` — *why*: AC3, it is the only new retry loop and reuses the existing backoff.
4. Widen the `_wait_with_backoff` annotation only — *why*: field names match on purpose (spec §2), the body already works for both.
5. Write the tests and run them.

### `packages/ai-parrot/src/parrot/clients/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class LLMConfig:' packages/ai-parrot/src/parrot/clients/models.py)
# 1) EDIT imports — line 2 `from typing import Any, Dict, Optional, Type` stays; ADD below line 3:
from pydantic import BaseModel, ConfigDict, Field

# 2) BEFORE — insert above `@dataclass` that precedes `class LLMConfig:` (verified: models.py:7-8)
class LLMRetryPolicy(BaseModel):
    """Retry and exponential-backoff settings a client applies to its non-streaming wire call.

    ``max_attempts`` counts the first attempt. Wait before attempt n+1 is
    ``min(base_delay * backoff_factor ** (n - 1), max_delay)``, randomized to 50-100% when ``jitter``.
    Field names match :class:`~parrot.clients.base.StreamingRetryConfig` so
    ``AbstractClient._wait_with_backoff`` serves both.
    """

    model_config = ConfigDict(extra="forbid")

    max_attempts: int = Field(3, ge=1, le=10)
    base_delay: float = Field(1.0, ge=0.0)
    max_delay: float = Field(60.0, ge=0.0)
    backoff_factor: float = Field(2.0, ge=1.0)
    jitter: bool = True


class ResiliencePolicy(BaseModel):
    """What a bot declares about timeout, retry and fallback of its LLM calls. All parts optional."""

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    timeout: Optional[float] = Field(None, gt=0)
    retry: Optional[LLMRetryPolicy] = None
    fallback_model: Optional[str] = None
    secondary_llm: Any = None
```
**Why this shape**: fields, bounds and defaults are fixed by spec §2 Data Models and §8 Q3 — do not change them. `extra="forbid"` makes an invalid dict fail at construction (AC2).

### `packages/ai-parrot/src/parrot/clients/base.py` (MODIFY)
```python
# --- (a) occurrences: 1 (verified: grep -c '    _fallback_model: Optional\[str\] = None' base.py)
# AFTER — insert below `    _fallback_model: Optional[str] = None` (verified: base.py:410)
    # FEAT-968: common retry model handed down by the bot; None = the client keeps its own retries.
    retry_policy: Optional["LLMRetryPolicy"] = None

# --- (b) occurrences: 1 (verified: grep -c '        if "fallback_model" in kwargs:' base.py)
# AFTER — insert below `            self._fallback_model = kwargs.pop("fallback_model")` (verified: base.py:561)
        if "retry_policy" in kwargs:
            from .models import LLMRetryPolicy  # lazy: clients/models.py imports this module

            policy = kwargs.pop("retry_policy")
            self.retry_policy = LLMRetryPolicy.model_validate(policy) if isinstance(policy, dict) else policy

# --- (c) TYPE_CHECKING import — add inside the existing `if TYPE_CHECKING:` block (verified: base.py:22)
    from .models import LLMRetryPolicy

# --- (d) occurrences: 1 (verified: grep -c 'async def _wait_with_backoff(self, retry_count: int, config: StreamingRetryConfig) -> None:' base.py)
# REPLACE the signature line at base.py:3026 with:
    async def _wait_with_backoff(
        self, retry_count: int, config: Union[StreamingRetryConfig, "LLMRetryPolicy"]
    ) -> None:

# --- (e) AFTER the end of `_wait_with_backoff` (the `await asyncio.sleep(delay)` line, base.py:3034)
    async def _retry_call(
        self,
        call: Callable[[], Awaitable[Any]],
        *,
        retry_on: Optional[Callable[[Exception], bool]] = None,
    ) -> Any:
        """Run ``call`` under ``self.retry_policy``.

        With no policy: awaits ``call()`` once. With a policy: up to ``max_attempts`` attempts,
        waiting with ``_wait_with_backoff`` between them. An error is retried only when
        ``retry_on(error)`` is true (default ``self._is_capacity_error``). Never retries
        ``asyncio.CancelledError`` or ``BudgetError``. Re-raises the last error unchanged.
        """
        from ..core.exceptions import BudgetError

        policy = self.retry_policy
        if policy is None:
            return await call()
        should_retry = retry_on or self._is_capacity_error
        attempt = 1
        while True:
            try:
                return await call()
            except (asyncio.CancelledError, BudgetError):
                raise
            except Exception as exc:  # noqa: BLE001 — classified below, re-raised unchanged
                # FILL IN: re-raise when attempt >= policy.max_attempts or not should_retry(exc);
                #          otherwise log at WARNING via self.logger (attempt n/N, exc type), then
                #          await self._wait_with_backoff(attempt, policy) and attempt += 1 — bounded by AC3/AC8
                raise
```
**Why**: (b) mirrors the `fallback_model` pop so an absent kwarg never shadows a subclass default. (e) is the only new retry loop (AC3); `BudgetError` is imported lazily to keep the import graph of `base.py` unchanged. Confirm `Callable`, `Awaitable`, `Union` are in the `typing` import block at `base.py:4`; add the missing ones there, nowhere else.

### `packages/ai-parrot/tests/clients/test_retry_policy.py` (CREATE)
```python
"""FEAT-968 M1/M2: LLMRetryPolicy, ResiliencePolicy and AbstractClient._retry_call."""
import asyncio

import pytest
from pydantic import ValidationError

from parrot.clients.models import LLMRetryPolicy, ResiliencePolicy
from parrot.core.exceptions import BudgetError


# FILL IN: a minimal concrete AbstractClient subclass (or reuse a lightweight existing
#          client double from packages/ai-parrot/tests/clients/) — no network, no SDK.


@pytest.mark.parametrize("bad", [{"max_attempts": 0}, {"base_delay": -1}, {"backoff_factor": 0.5}, {"nope": 1}])
def test_retry_policy_bounds(bad):
    with pytest.raises(ValidationError):
        LLMRetryPolicy(**bad)


def test_resilience_policy_from_dict():
    """Nested dict validates; default policy is all None."""
    # FILL IN


async def test_retry_call_no_policy_single_attempt(): ...      # FILL IN: one call, error propagates
async def test_retry_call_retries_capacity_error(): ...       # FILL IN: max_attempts calls, last error re-raised
async def test_retry_call_skips_non_retryable(): ...          # FILL IN: retry_on False, CancelledError, BudgetError
async def test_retry_call_backoff_sequence(monkeypatch): ...  # FILL IN: patch asyncio.sleep, jitter=False, assert 1,2,4 capped
def test_client_ctor_pops_retry_policy(): ...                 # FILL IN: kwarg, dict validated, absence = class default None
```

### FILL IN checklist
- [ ] `base.py::_retry_call` — retry decision + backoff call; bounded by AC3, AC8
- [ ] test client double — no network; bounded by spec §4 Test Data
- [ ] every test body above

---

## Acceptance Criteria

- [ ] `LLMRetryPolicy` / `ResiliencePolicy` match spec §2 exactly (fields, bounds, defaults, `extra="forbid"`)
- [ ] `AbstractClient(...)` without `retry_policy` leaves `retry_policy is None` (no instance attribute)
- [ ] `_retry_call` with no policy awaits once (AC3); never retries `CancelledError`/`BudgetError` (AC8)
- [ ] `import parrot.clients.base` and `import parrot.clients.models` succeed (no import cycle)
- [ ] `ruff check` clean on the touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_retry_policy.py -q`
- `pytest tests/clients/test_base_fallback.py -q`
- `pytest tests/clients/test_fallback_model_shadowing.py -q`

---

## Test Specification

See the CREATE block above — spec §4 rows `test_retry_policy_bounds`, `test_resilience_policy_from_dict`,
`test_retry_call_*`, `test_client_ctor_pops_retry_policy`.

---

## Agent Instructions

1. Work in the feature worktree: `parrot sdd worktree ensure --slug abstractbot-resilience-policy --feature-id FEAT-968`.
2. Read the spec; verify every Codebase Contract entry before writing code.
3. Set this task `in-progress` in `sdd/tasks/index/abstractbot-resilience-policy.json`.
4. Implement from the blueprint; complete every `FILL IN`; never change a fixed signature or path.
5. Run the Validation Commands; commit only the listed files.
6. Close with `parrot sdd task close TASK-6074 abstractbot-resilience-policy verified` and fill the Completion Note.

---

## Completion Note

Implemented per blueprint; _retry_call FILL IN done (log WARNING, backoff, bounded by max_attempts). Added `Awaitable` to typing import. Tests: test_retry_policy.py 10 passed; tests/clients/test_base_fallback.py + test_fallback_model_shadowing.py 27 passed. ruff: only pre-existing PIE794 (_default_max_tokens duplicate) in base.py, out of scope. No ESCALATE.
