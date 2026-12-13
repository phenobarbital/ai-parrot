# TASK-6117: Module-level helpers `_invoke_content` and `_emit_terminal`

**Feature**: FEAT-971 — AfterInvokeEvent carries the turn's question and response
**Spec**: `sdd/specs/afterinvoke-event-response.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6114
**Assigned-to**: unassigned

---

## Context

Spec §2 value table, Text-answer capture, Terminal-event rule; Module 2 Interface Skeleton
(`_invoke_content`) and Module 5 "Terminal dispatch helper" (`_emit_terminal`,
`_TERMINAL_DISPATCHES`). This task adds the two pure, module-level building blocks to
`bots/base.py` and unit-tests them in isolation; TASK-6118 and TASK-6119 wire them into
`conversation`, `ask` and `ask_stream`.

---

## Scope

**Ladder**: R7 (M2) / R6 (M5) · reuses `EventRegistry.emit` (`navigator_eventbus/lifecycle/registry.py:318`), `asyncio.shield` / `asyncio.ensure_future` (stdlib) · est. ~45 LOC (part of M2 ~50 + M5 ~75)

- Add `_TERMINAL_DISPATCHES`, `async def _emit_terminal(events, event)` and
  `def _invoke_content(question, message, text=None, *, has_text=True)` at module level in
  `bots/base.py`, right after `_skill_direct_response` (line 169).
- Create `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` with the helper tests:
  `test_invoke_content_never_raises` (whole spec row), the helper halves of
  `test_structured_output_never_on_event` and `test_persisted_empty_text_is_authoritative`, and
  `test_emit_terminal_completes_dispatch_when_caller_cancelled`.

**NOT in scope**: calling either helper from the bot methods (TASK-6118 / TASK-6119); exporters.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | three module-level symbols after line 169 |
| `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` | CREATE | helper unit tests (TASK-6118/6119 extend it) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# already imported in packages/ai-parrot/src/parrot/bots/base.py
from typing import Optional, Union, Type, AsyncIterator, Any, List, NamedTuple, Sequence, Tuple  # verified: base.py:8
import asyncio                                                       # verified: base.py:18
from ..models import AIMessage, CompletionUsage, StructuredOutputConfig  # verified: base.py:23
from parrot.core.events.lifecycle.events import AfterInvokeEvent, InvokeFailedEvent  # verified: base.py:52-55
# tests
from parrot.bots.base import _invoke_content, _emit_terminal, _TERMINAL_DISPATCHES  # created here
from parrot.models import AIMessage, CompletionUsage                 # verified: base.py:23 (via ..models)
from navigator_eventbus.lifecycle.registry import EventRegistry      # verified: test_webhook_subscriber.py:18
from navigator_eventbus.lifecycle.trace import TraceContext          # verified: test_concrete_events.py:7
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/base.py
_skill_direct_response: ContextVar[Optional[str]] = ContextVar("_skill_direct_response", default=None)  # line 169

# packages/ai-parrot/src/parrot/models/responses.py
class AIMessage(BaseModel):                       # line 94
    response: Optional[str]                       # line 100
    # output: Any (str | dict | DataFrame | BaseModel ...); turn_id: Optional[str]
    @property
    def to_text(self) -> str:                     # line 263 — stringifies dict/DataFrame; NEVER call it here

# navigator_eventbus/lifecycle/registry.py (0.4.1)
class EventRegistry:
    async def emit(self, event: LifecycleEvent) -> None:   # line 318 — awaits subscribers one by one,
        # catches only Exception (lines 347-350); a CancelledError mid-dispatch truncates it
    def subscribe(self, event_type, callback, *, where=None, forward_to_bus=False, ...) -> str
```

### Does NOT Exist
- ~~`_invoke_content`~~, ~~`_emit_terminal`~~, ~~`_TERMINAL_DISPATCHES`~~ — created here.
- ~~cancellation-safe dispatch in `EventRegistry.emit`~~ — that is why `_emit_terminal` exists.
- ~~`AIMessage.text`~~ — use `.response` / `.output`, never `.to_text`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/responses.py#AIMessage"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `_invoke_content` never raises (G4/AC6): wrap every attribute read; never call `to_text`.
- `text` is authoritative whenever it is a `str`, including `""` (AC28, R3-5).
- `has_text=False` ⇒ `response=None` regardless of `text` (AC25, R3-1).
- `_emit_terminal` keeps a strong reference to the dispatch task until done (`add_done_callback(_TERMINAL_DISPATCHES.discard)`)
  and awaits it through `asyncio.shield` — a caller cancellation propagates immediately, the dispatch completes.
- **FEAT-973 runs in parallel** and edits `base.py` inside `ask_stream` (the inner `except Exception`
  capture at `base.py:2821`–`:2828`, re-raising a public error) and `bots/abstract.py`
  (`should_switch_on`). This task only inserts at module level after line 169 — far from both;
  keep the edit there so a rebase is trivial.

---

## Implementation Blueprint

### Steps (in order)
1. Insert the three symbols below `_skill_direct_response` — *why*: module-level pure helpers (spec §7 Patterns).
2. Create the test module with the helper tests — *why*: AC6, AC25, AC26 (helper level), AC28.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '_skill_direct_response: ContextVar\[Optional\[str\]\] = ContextVar("_skill_direct_response", default=None)' base.py)
# AFTER — insert below `_skill_direct_response: ContextVar[...] = ContextVar("_skill_direct_response", default=None)` (verified: base.py:169)

#: FEAT-971 — terminal invoke-event dispatches still running; holds a strong ref until each finishes.
_TERMINAL_DISPATCHES: set["asyncio.Task[None]"] = set()


async def _emit_terminal(events: Any, event: Any) -> None:
    """Dispatch a terminal invoke event to every subscriber even if the caller is cancelled (FEAT-971).

    Runs ``events.emit(event)`` as a task kept in ``_TERMINAL_DISPATCHES`` until done and awaits it
    through ``asyncio.shield``: a cancellation of the caller propagates at once, the dispatch
    completes. Never raises anything but the caller's own cancellation.
    """
    task = asyncio.ensure_future(events.emit(event))
    _TERMINAL_DISPATCHES.add(task)
    task.add_done_callback(_TERMINAL_DISPATCHES.discard)
    await asyncio.shield(task)


def _invoke_content(
    question: Any, message: Any, text: Optional[str] = None, *, has_text: bool = True
) -> dict[str, Optional[str]]:
    """Return the ``question``, ``response`` and ``turn_id`` fields for ``AfterInvokeEvent`` (FEAT-971).

    ``question`` is ``str(question)`` when ``question`` is not None, else None — it never depends
    on ``message``. ``response`` is None when ``has_text`` is False (the client returned no text
    answer before formatting), or when ``message.output`` is not a ``str`` and ``message.response``
    is not a non-empty ``str`` (structured output — never stringified). Otherwise it is ``text``
    whenever ``text`` is a ``str`` — the persisted answer, authoritative even when ``""`` — else
    ``message.response`` when a non-empty string, else ``message.output`` when a non-empty string,
    else None. ``message.to_text`` is never read. ``turn_id`` is ``str(message.turn_id)`` when set.
    Any attribute that is missing or raises yields None for that field; ``message=None`` yields
    ``response=text`` (when ``has_text`` and ``text`` is a ``str``, else None) and ``turn_id=None``
    and keeps ``question``. Never raises.
    """
    # FILL IN: implement the rule above exactly — bounded by spec §2 value table, AC6, AC21, AC25, AC28.
    #          Read message.output / message.response / message.turn_id through a small local
    #          `_attr(name)` that returns None on any Exception (a property may raise).
    #          Wrap str(question) in try/except too (AC6: never raises).
```
**Why this shape**: signatures and docstring are fixed by spec M2/M5 skeletons; placement is the
only module-level area of `base.py` (after the last module-level ContextVar, before `class BaseBot`).

### `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` (CREATE)
```python
"""FEAT-971 — AfterInvokeEvent / InvokeFailedEvent carry the turn's question, response and turn id.

TASK-6117 adds the helper tests; TASK-6118 (success paths) and TASK-6119 (failure paths) extend this
module with the bot-path tests driven by the ``make_bot`` fixture (tests/unit/bots/conftest.py:318).
"""
from __future__ import annotations

import asyncio
from typing import Any

import pytest

from navigator_eventbus.lifecycle.registry import EventRegistry
from navigator_eventbus.lifecycle.trace import TraceContext
from parrot.bots.base import _TERMINAL_DISPATCHES, _emit_terminal, _invoke_content
from parrot.core.events.lifecycle.events import AfterInvokeEvent
from parrot.models import AIMessage, CompletionUsage

_ASK_KWARGS = {"use_conversation_history": False, "use_tools": False, "use_vector_context": False}


def _msg(**kwargs: Any) -> AIMessage:
    """An AIMessage with the stub defaults the bot fixtures use."""
    base = {"input": "q", "output": "a", "model": "stub", "provider": "stub", "usage": CompletionUsage()}
    base.update(kwargs)
    return AIMessage(**base)


def test_invoke_content_never_raises() -> None:
    """AC6: unreadable attributes yield None; a None message keeps question; text wins over response."""
    # FILL IN: a stand-in object whose `response`/`output` properties raise → response None;
    #          _invoke_content("q", None) == {"question": "q", "response": None, "turn_id": None};
    #          _invoke_content(None, None) → three None; non-empty text beats message.response;
    #          AfterInvokeEvent(trace_context=TraceContext.new_root(), **_invoke_content("q", _msg(turn_id="t"))) builds.


def test_invoke_content_structured_output_is_none() -> None:
    """AC21/AC25 (helper half of test_structured_output_never_on_event)."""
    # FILL IN: _msg(output={"secret": "s3cr3t"}, response=None) → response None;
    #          a DataFrame-like object with to_string() as output → None;
    #          has_text=False with text="x" → None.


def test_invoke_content_empty_text_is_authoritative() -> None:
    """AC28 (helper half of test_persisted_empty_text_is_authoritative)."""
    assert _invoke_content("q", _msg(response="wrapper"), "")["response"] == ""


@pytest.mark.asyncio
async def test_emit_terminal_completes_dispatch_when_caller_cancelled() -> None:
    """AC26 (helper level): cancelling the caller does not truncate the dispatch."""
    # FILL IN: EventRegistry(forward_to_global=False); subscribe a blocking subscriber (awaits an
    #          asyncio.Event) and a recording one; run _emit_terminal in a task, cancel it while blocked,
    #          assert CancelledError in the caller; set the Event; await asyncio.gather(*_TERMINAL_DISPATCHES);
    #          the recording subscriber received the event exactly once.
```
**Why**: the helper rows of spec §4; bot-path rows are added by TASK-6118/6119 to this same file.

### FILL IN checklist
- [ ] `_invoke_content` body — spec §2 value table; AC6, AC21, AC25, AC28.
- [ ] four test bodies — AC6, AC21, AC25, AC26, AC28.

---

## Acceptance Criteria

- [ ] AC6 — `_invoke_content` never raises; `None` message keeps `question`.
- [ ] AC21/AC25 (helper) — structured output or `has_text=False` ⇒ `response=None`; `to_text` never read.
- [ ] AC28 (helper) — `text=""` is returned as `""`.
- [ ] AC26 (helper) — `_emit_terminal` completes the dispatch when its caller is cancelled; no task is left un-referenced.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py -q`

---

## Test Specification

See the blueprint block for `test_invoke_event_content.py`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug afterinvoke-event-response --feature-id FEAT-971`).
2. Read the spec. 3. TASK-6114 must be `done`. 4. Verify the Codebase Contract.
5. Mark `"in-progress"` in `sdd/tasks/index/afterinvoke-event-response.json`.
6. Implement from the blueprint. 7. Run the Validation Commands. 8. Commit only the listed files.
9. `parrot sdd task close TASK-6117 afterinvoke-event-response verified`. 10. Fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: Module-level helpers + 4 tests. Dispatch is concurrent in EventRegistry, so test gates both subscribers.

**Deviations from spec**: none
