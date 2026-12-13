# TASK-6108: ask_stream re-raises public errors after the partial save (M6)

**Feature**: FEAT-973 — AgentTalk stream failure contract — typed errors and turns that outlive the client
**Spec**: `sdd/specs/agenttalk-stream-failure-contract.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6107
**Assigned-to**: unassigned

---

## Context

Spec §2 "Inside the model stream", §3 Module 6, Q3 and Q5 (both accepted). Today `BaseBot.ask_stream`
catches every exception from `execute_llm_stream` in an inner `except Exception as exc:`
(`base.py:2821`), stores it as `stream_error` and yields a fallback `AIMessage`
(`finish_reason="error"`). A `PublicAgentError` raised there reaches the client as `message` + `done`
with no code. This task makes the inner capture re-raise a public error (after saving the partial
turn once), so the outer `except Exception` (`base.py:2971`) emits `InvokeFailedEvent` and re-raises
to AgentTalk.

---

## Scope

**Ladder**: R6 · reuses the inner capture `base.py:2821-2828`, `_save_stream_turn` `base.py:2713`, the outer re-raise `base.py:2971`, `find_public_error` (TASK-6107) · est. ~8 LOC

- At the top of the inner `except Exception as exc:` of `ask_stream`: when `find_public_error(exc)` is
  not None, save the partial turn exactly once and `raise`.
- Ordinary exceptions and `typed_reply_errors()` instances wrapping a public error keep today's
  capture + fallback (`find_public_error` returns None for the latter).
- Write the M6 core tests on a REAL `BaseBot`.

**NOT in scope**: AgentTalk frames (TASK-6110), model fallback (TASK-6109), the handler-level test
`test_sse_ordinary_model_error_keeps_fallback` (TASK-6110).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | guarded re-raise in the inner capture of `ask_stream` |
| `packages/ai-parrot/tests/bots/test_ask_stream_public_error.py` | CREATE | M6 tests on a real `BaseBot` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.exceptions import find_public_error        # created by TASK-6107 (packages/ai-parrot/src/parrot/exceptions.py)
from parrot.exceptions import PublicAgentError         # created by TASK-6107 (tests)
# test harness (pattern verified in packages/ai-parrot/tests/unit/bots/test_entry_points_budget.py:11-18)
from parrot.bots.base import BaseBot
from parrot.clients.base import AbstractClient
from parrot.memory import InMemoryConversation
from parrot.models import AIMessage
from parrot.models.responses import CompletionUsage
from parrot.memory.hydration import SessionDeletedError, HydrationUnavailableError   # verified: memory/hydration.py:34, :19
```
Check how `base.py` already imports from `parrot.exceptions` / `..exceptions` (grep) and add
`find_public_error` to that import; if there is none, add `from ..exceptions import find_public_error`
next to `from ..core.exceptions import BudgetExhausted` (`base.py:24`).

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/base.py — BaseBot.ask_stream               # def at line 2354
async def _save_stream_turn(error_text: Optional[str], commit: Any = None) -> None:   # line 2713 (closure; saves at most once via _stream_saved)
# inner try around `async for chunk in self.execute_llm_stream(client, **llm_kwargs)`  # ~2768
except (asyncio.CancelledError, GeneratorExit):                                 # line 2814 (partial save, unchanged)
except Exception as exc:                                                        # line 2821  ← edit here
    # Capture so the partial text already yielded to the caller ...
    stream_error = exc                                                          # line 2824
    self.logger.error("ask_stream: client stream raised after %d chars; ...")
# after the try: the save condition used by the fallback path
if (use_conversation_history and memory or self._publishes_turns(user_id, session_id)) and full_response:   # ~2833
    ... await _save_stream_turn(str(stream_error) if stream_error else None, commit)                         # line 2842
except Exception as e:                                                          # line 2971 OUTER: emits InvokeFailedEvent, `raise`
```

### Does NOT Exist
- ~~a re-raise in the inner capture today~~ — every exception becomes `stream_error` (fallback).
- ~~`InvokeFailedEvent` emission in the inner capture~~ — only the outer `except Exception` (line 2971) emits it; do not emit it twice.
- ~~a stub-generator replacement of `ask_stream` in the M6 tests~~ — the spec requires driving `BaseBot.ask_stream` itself.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_ask_stream_public_error.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
The real-bot harness in `packages/ai-parrot/tests/unit/bots/test_entry_points_budget.py:21-128`
(`_RecordingClient`, `_FailingStreamClient`, `_SpyMemory`, `_make_bot`) and its
`test_ask_stream_partial_save_no_commit` (line 192). Copy the minimal pieces into the new test file
(do not import across test packages). A client whose `ask_stream` yields then raises reaches the
inner capture through `execute_llm_stream` (no resilience policy → passthrough).

### Key Constraints
- The partial save happens at most once (`_save_stream_turn` already guards) and only under the
  fallback path's condition; `_complete_agent_memory` is NOT called for a public error.
- `InvokeFailedEvent` must still be emitted (by the outer handler) — the test asserts it.

---

## Implementation Blueprint

### Steps (in order)
1. Import `find_public_error` in `base.py` — *why*: the one chain walk (TASK-6107).
2. Add the guarded block at the top of the inner `except Exception as exc:` — *why*: Q3 — public errors leave `ask_stream`; Q5 — typed wrappers keep the fallback because `find_public_error` returns None for them.
3. Write the tests — *why*: AC19, AC23.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '                        stream_error = exc' packages/ai-parrot/src/parrot/bots/base.py)
# 'except Exception as exc:' at this indentation is also unique: grep -c '                    except Exception as exc:' → 1 (line 2821)
# INSIDE — first statements of `                    except Exception as exc:` (verified: base.py:2821), before the comment + `stream_error = exc` (base.py:2824)
                        if find_public_error(exc) is not None:
                            # FEAT-973 M6: a public error leaves ask_stream (no fallback AIMessage);
                            # the partial turn is still saved once, exactly as the fallback path would.
                            if (
                                use_conversation_history and memory or self._publishes_turns(user_id, session_id)
                            ) and full_response:
                                await _save_stream_turn(str(exc))
                            raise
```
**Why**: the condition is copied from the fallback save (≈ line 2833) so persistence behaviour is
identical; `raise` hands the exception to the outer `except Exception` (line 2971), which emits
`InvokeFailedEvent` and re-raises. Do not touch the `GeneratorExit` branch.

### `packages/ai-parrot/tests/bots/test_ask_stream_public_error.py` (CREATE)
```python
"""FEAT-973 M6 — BaseBot.ask_stream lets a PublicAgentError out of the model stream."""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

import pytest

from parrot.bots.base import BaseBot
from parrot.clients.base import AbstractClient
from parrot.exceptions import PublicAgentError, typed_reply_errors
from parrot.memory import InMemoryConversation
from parrot.models import AIMessage
from parrot.models.responses import CompletionUsage


class _RaisingStreamClient(AbstractClient):
    """Offline client: ask_stream yields "par", "tial", then raises ``self.error``."""

    client_type = "stub"
    supported_models = ["stub"]

    def __init__(self, error: BaseException, **kwargs: Any) -> None:
        kwargs.setdefault("model", "stub")
        super().__init__(**kwargs)
        self.error = error

    async def get_client(self) -> "_RaisingStreamClient":
        return self

    async def _ensure_client(self) -> "_RaisingStreamClient":
        return self

    async def ask_stream(self, prompt: str, **kwargs: Any):
        yield "par"
        yield "tial"
        raise self.error

    async def ask(self, *a: Any, **kw: Any):  # pragma: no cover
        raise NotImplementedError

    async def resume(self, *a: Any, **kw: Any):  # pragma: no cover
        raise NotImplementedError

    async def invoke(self, *a: Any, **kw: Any):  # pragma: no cover
        raise NotImplementedError


class _SpyMemory(InMemoryConversation):
    """Records add_turn calls (pattern: tests/unit/bots/test_entry_points_budget.py:89)."""

    def __init__(self) -> None:
        super().__init__()
        self.add_turn_calls: List[Dict[str, Any]] = []

    async def add_turn(self, user_id, session_id, turn, chatbot_id=None, *, compaction=None):
        self.add_turn_calls.append({"turn": turn, "compaction": compaction})
        await super().add_turn(user_id, session_id, turn, chatbot_id=chatbot_id, compaction=compaction)


async def _make_bot(client: AbstractClient, memory: Optional[InMemoryConversation] = None) -> BaseBot:
    bot = BaseBot(name="public-error-probe", llm=client, memory_type="memory", injection_detection=False)
    await bot.configure()
    bot.conversation_memory = memory if memory is not None else InMemoryConversation()
    bot._register_recovery_tool()
    return bot


async def test_ask_stream_public_error_propagates():
    err = PublicAgentError("Quota exhausted", code="quota_exhausted", status=429)
    bot = await _make_bot(_RaisingStreamClient(err))
    # FILL IN: subscribe/patch bot.events.emit to record InvokeFailedEvent; collect chunks inside
    #          pytest.raises(PublicAgentError) — chunks == ["par", "tial"], no AIMessage yielded,
    #          the raised object `is err`, one InvokeFailedEvent recorded — bounded by AC19


async def test_ask_stream_public_error_saves_partial_turn():
    # FILL IN: _SpyMemory; drive with user_id/session_id; after the raise exactly ONE add_turn call whose
    #          turn.assistant_response == "partial" and turn.error == "Quota exhausted" — bounded by AC19 (saved once)
    ...


@pytest.mark.parametrize("index", range(5))
async def test_ask_stream_typed_error_wrapping_public_keeps_fallback(index):
    # FILL IN: typed = typed_reply_errors()[index]; build an instance with its REAL constructor (read its
    #          __init__), raise it `from` a PublicAgentError inside the client; ask_stream must NOT raise and must
    #          yield a final AIMessage with finish_reason == "error" — bounded by AC23 / Q5
    ...


async def test_ask_stream_ordinary_error_fallback_unchanged():
    bot = await _make_bot(_RaisingStreamClient(RuntimeError("stream died")))
    items = [item async for item in bot.ask_stream("q", user_id="u", session_id="s")]
    assert isinstance(items[-1], AIMessage)
    assert items[-1].finish_reason == "error"
```
**Why this shape**: the client mirrors `_FailingStreamClient` (`test_entry_points_budget.py:73`), so
the exception enters `ask_stream` through the real `execute_llm_stream` path. Use `uuid`,
`CompletionUsage` only if your FILL INs need them; remove unused imports before ruff.

### FILL IN checklist
- [ ] base.py guarded re-raise — AC19 (code above is complete; verify indentation matches line 2821's body)
- [ ] the three test bodies marked FILL IN

---

## Acceptance Criteria

- [ ] AC19 — a `PublicAgentError` from `execute_llm_stream` leaves `ask_stream` as that exception, after one partial save and one `InvokeFailedEvent`; other exceptions keep the fallback.
- [ ] AC23 — a `typed_reply_errors()` instance wrapping a public error keeps the fallback `AIMessage`.
- [ ] Existing test `packages/ai-parrot/tests/unit/bots/test_entry_points_budget.py::test_ask_stream_partial_save_no_commit` still passes.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ask_stream_public_error.py -q`

Also run the entry-point size guard (outside the spec's Validation Contract; `base.py` must stay within its budget): packages/ai-parrot/tests/unit/bots/test_entry_points_budget.py

---

## Test Specification

See the CREATE block: `test_ask_stream_public_error_propagates`, `test_ask_stream_public_error_saves_partial_turn`,
`test_ask_stream_typed_error_wrapping_public_keeps_fallback`, `test_ask_stream_ordinary_error_fallback_unchanged` (spec §4, M6).

---

## Agent Instructions

1. Work in the feature worktree, never on `dev`. TASK-6107 must be `done` in the index.
2. Verify the Codebase Contract (line numbers may shift by a few lines) before editing.
3. Implement from the blueprint; complete every `FILL IN`.
4. Run the Validation Commands; commit only the listed files.
5. Close with `parrot sdd task close TASK-6108 agenttalk-stream-failure-contract verified`; fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: Guarded re-raise in ask_stream inner capture + 9 tests; entry-points budget test green.

**Deviations from spec**: none
