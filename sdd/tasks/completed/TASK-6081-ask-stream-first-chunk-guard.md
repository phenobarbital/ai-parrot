# TASK-6081: ask_stream first-chunk deadline and pre-emission fallback

**Feature**: FEAT-968 — Unified LLM resilience policy on AbstractBot (timeout, retry, fallback)
**Spec**: `sdd/specs/abstractbot-resilience-policy.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6079
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 9 (G6, AC7). `BaseBot.ask_stream` iterates `client.ask_stream(...)` directly. A new
`AbstractBot.execute_llm_stream` waits for the first chunk under `resilience.timeout`; if that fails
before anything was yielded and a fallback client exists, it streams from the secondary instead.
After the first chunk it is a plain passthrough. Not delegation-eligible: generator cleanup
(`aclose`) and guardrail interplay at the call site need judgement.

---

## Scope

**Ladder**: M9 R7 · call site `bots/base.py:2774`; `asyncio.wait_for` + `anext` (stdlib) · est. ~60 LOC

- Add `AbstractBot.execute_llm_stream(client, **llm_kwargs) -> AsyncIterator[Any]`.
- Replace the one iteration at `bots/base.py:2774` with `self.execute_llm_stream(client, **llm_kwargs)`.
- Create `packages/ai-parrot/tests/bots/test_resilience_stream.py`.

**NOT in scope**: retry or resume after the first chunk (deferred); `StreamingRetryConfig` defaults
(deferred); the Anthropic "Streaming failed" text chunk (spec §7 gotcha — not an error, no fallback).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | new `execute_llm_stream` |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | call site `:2774` |
| `packages/ai-parrot/tests/bots/test_resilience_stream.py` | CREATE | M9 tests |

---

## Codebase Contract (Anti-Hallucination)

Verified against `046725e3ac`; `AbstractBot` resilience symbols come from TASK-6079.

### Verified Imports
```python
from typing import ..., AsyncIterator, ...   # verified: bots/abstract.py:6 already imports AsyncIterator
import asyncio                                # verified: bots/abstract.py:16
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/base.py
class BaseBot(AbstractBot):                                  # :172
    # ask_stream (:2354) — inside it, at :2773-2774:
    #     _last_call_cost.set(None)
    #     async for chunk in client.ask_stream(**llm_kwargs):
    #         if isinstance(chunk, AIMessage): ...  else: guardrail feed, may `break`

# packages/ai-parrot/src/parrot/bots/abstract.py (after TASK-6079)
    resilience: Optional[ResiliencePolicy]
    def should_switch_on(self, error: Exception) -> bool
    def _fallback_client(self) -> Optional[AbstractClient]
    def _client_label(client) -> str   # staticmethod, moved from the mixin
```

### Does NOT Exist
- ~~`AbstractBot.execute_llm_stream`~~ — this task adds it
- ~~retry inside a stream after the first chunk~~ — out of scope
- ~~`anext` default-sentinel tricks across Python versions~~ — Python ≥3.11 has builtin `anext`; use `await anext(it)` and catch `StopAsyncIteration`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_resilience_stream.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add `execute_llm_stream` right after `execute_llm_call` (and its helpers from TASK-6079) — *why*: same hook family.
2. Switch the call site — *why*: one-line change, guardrails untouched.
3. Write tests; run them.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# AFTER — insert below the last helper TASK-6079 added after execute_llm_call (re-locate with grep '_switch_to_secondary')
    async def execute_llm_stream(self, client: AbstractClient, **llm_kwargs: Any) -> AsyncIterator[Any]:
        """Yield the chunks of ``client.ask_stream(**llm_kwargs)``.

        No policy: plain passthrough. With a policy: the first chunk is awaited under ``policy.timeout``
        (when set). If that raises before anything was yielded, ``_fallback_client()`` is not None and
        ``should_switch_on(error)``: the primary stream is closed and the secondary's stream is yielded instead
        (first chunk under the deadline again; its failure raises the PRIMARY error). After the first chunk:
        passthrough, no deadline, no retry.
        """
        if self.resilience is None:
            async for chunk in client.ask_stream(**llm_kwargs):
                yield chunk
            return
        stream = client.ask_stream(**llm_kwargs)
        try:
            first = await self._first_chunk(stream)
        except StopAsyncIteration:
            return
        except Exception as primary_err:  # noqa: BLE001
            await self._close_stream(stream)
            secondary = self._fallback_client()
            if secondary is None or not self.should_switch_on(primary_err):
                raise
            # FILL IN: warning log; `async with secondary as s:` open s.ask_stream(**llm_kwargs), await its first
            #          chunk with _first_chunk; on failure close it and `raise primary_err from secondary_err`;
            #          then yield first + the rest. Emit the switch event (self._emit_switch_event) — bounded by AC7
            raise
        yield first
        async for chunk in stream:
            yield chunk

    async def _first_chunk(self, stream: AsyncIterator[Any]) -> Any:
        """``await anext(stream)`` under ``resilience.timeout`` when set."""
        # FILL IN: timeout None → await anext(stream); else asyncio.wait_for(anext(stream), timeout)

    @staticmethod
    async def _close_stream(stream: Any) -> None:
        """Best-effort ``aclose()`` of an async generator; never raises."""
        # FILL IN: aclose = getattr(stream, "aclose", None); await it inside contextlib.suppress(Exception)
```
**Why**: `CancelledError` is a `BaseException`, so `except Exception` never swallows it (AC8). `BudgetError` is excluded by
`should_switch_on`. The no-policy branch iterates the same object the call site iterated before (AC1).

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async for chunk in client.ask_stream(\*\*llm_kwargs):' base.py → :2774)
# REPLACE the line with:
                            async for chunk in self.execute_llm_stream(client, **llm_kwargs):
```
**Why**: the loop body (AIMessage capture, guardrail feed, `break`) is untouched. A `break` leaves the async generator
suspended — confirm the existing `try/finally` around the loop does not depend on the client generator being closed
synchronously; if it does, close it explicitly there (FILL IN, record in Completion Note).

### `packages/ai-parrot/tests/bots/test_resilience_stream.py` (CREATE)
```python
"""FEAT-968 M9: AbstractBot.execute_llm_stream."""
import asyncio

import pytest

from parrot.clients.models import ResiliencePolicy


# FILL IN: FakeClient with scripted ask_stream (yield list, hang forever, raise before/after first chunk)
#          and a flag recording aclose(); a real BasicBot with the fake injected.

async def test_stream_passthrough_without_policy(): ...       # FILL IN
async def test_stream_first_chunk_timeout_falls_back(): ...   # FILL IN: primary closed, secondary chunks
async def test_stream_no_fallback_after_first_chunk(): ...    # FILL IN: error propagates, secondary untouched
```

### FILL IN checklist
- [ ] secondary-stream branch (AC7, primary error chaining)
- [ ] `_first_chunk`, `_close_stream`
- [ ] call-site `break` interplay check
- [ ] test bodies

---

## Acceptance Criteria

- [ ] AC7: fallback only before the first chunk; nothing switched after a chunk was yielded
- [ ] No policy: passthrough, no wrapping task (AC1)
- [ ] `ruff check` clean on touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_resilience_stream.py -q`

---

## Test Specification

Spec §4 rows `test_stream_passthrough_without_policy`, `test_stream_first_chunk_timeout_falls_back`,
`test_stream_no_fallback_after_first_chunk`.

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug abstractbot-resilience-policy --feature-id FEAT-968`.
2. TASK-6079 must be `done` (same file `bots/abstract.py`).
3. Verify, implement, validate, commit only listed files.
4. `parrot sdd task close TASK-6081 abstractbot-resilience-policy verified`; fill the Completion Note.

---

## Completion Note

Implemented per blueprint. Call-site break interplay: a break in BaseBot.ask_stream leaves the wrapper generator suspended exactly as it previously left the client generator (no aclose before or after); the surrounding try/finally does not depend on a synchronous close, so no explicit close was added. _emit_switch_event on a stream switch receives the secondary client as served_by source (no AIMessage exists yet; provider/model resolved via getattr). tests: bots/test_resilience_stream.py 4 passed; unit/bots/test_turn_publish_after_save.py (includes stream paths) passed; ruff clean. No ESCALATE.
