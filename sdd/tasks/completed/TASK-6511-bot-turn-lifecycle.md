# TASK-6511: Bot turn lifecycle — opt-in flag, hook and direct/stream binding

**Feature**: FEAT-1037 — Agent Turn Performance Metrics
**Spec**: `sdd/specs/agent-turn-performance-metrics.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6509, TASK-6510
**Assigned-to**: unassigned

---

## Context

Spec §2 Overview ("record one logical operation at the outermost participating entry … for direct
calls start at entry to ask or consumption of ask_stream") and §3 Module 2. Adds the opt-in
`collect_turn_performance` flag (default `False`, resolved open question), the `on_turn_performance`
hook, and binds a turn recorder around `BaseBot.ask/ask_stream` and `PandasAgent.ask/ask_stream`.
On terminal state it emits once: a structured log under `performance`, the hook, and a
`TurnPerformanceEvent`.

---

## Scope

**Ladder**: R7 · reuses terminal emission `_emit_terminal` (`bots/base.py:180`) and the step-scoped stream pattern of `PandasAgent.ask_stream` (`bots/data.py:1926`) · est. 85 LOC (M2 bot share)

- On `AbstractBot`: add `collect_turn_performance: bool = False`, `on_turn_performance()`
  (default: `self.logger.info(..., extra={"performance": ...})`), and the private
  `_emit_turn_performance(summary)` (log → hook → `TurnPerformanceEvent`; a hook/sink failure is
  logged and contained, never replayed, never replaces the response or hides cancellation).
- Add the module-level decorator `measured_turn(*, streaming: bool)` in `abstract.py`:
  - disabled (`collect_turn_performance` false) → a direct pass-through, no recorder (AC1);
  - coroutine form: `with capture_turn_performance(boundary="direct", streaming=False)`;
  - async-generator form: create the recorder lazily at first `__anext__`, bind/reset the
    ContextVar around EACH step (never across a `yield`), record `first_chunk_ms` on the first
    nonempty `str` chunk, finish on exhaustion/error/`aclose()` (`closed`)/cancellation.
  - only the OWNER of the recorder emits (a nested `ask` borrows and emits nothing).
- Decorate `BaseBot.ask`, `BaseBot.ask_stream`, `PandasAgent.ask`, `PandasAgent.ask_stream`.
- Add `test_turn_scope` (direct parts) tests.

**NOT in scope**: the AgentTalk boundary and `Server-Timing` (TASK-6512); provider/tool counters
(TASK-6513/6514); `conversation()`/`invoke()` paths (not named by the spec).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | Flag, hook, `_emit_turn_performance`, `measured_turn` |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | Decorate `ask` / `ask_stream` |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Decorate `PandasAgent.ask` / `ask_stream` |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | MODIFY | `test_turn_scope` direct cases |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.abstract import AbstractBot  # verified: packages/ai-parrot/src/parrot/bots/abstract.py:325
from parrot.bots.base import BaseBot  # verified: packages/ai-parrot/src/parrot/bots/base.py:249
from parrot.core.events.lifecycle import TraceContext  # verified: packages/ai-parrot/src/parrot/bots/base.py:52
from parrot.core.events.lifecycle.events import TurnPerformanceEvent  # created by TASK-6510
from parrot.observability.turn import TurnPerformanceMetrics, TurnPerformanceRecorder, capture_turn_performance, current_turn_recorder  # created by TASK-6509
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):  # line 325 (occurrences: 1)
    finish_turn_on_disconnect: bool = False   # line 340 — class-flag style to copy (attribute + docstring line)
# abstract.py does NOT import functools or inspect (verified: grep -nE '^import (functools|inspect)' abstract.py → none); add both.
# BaseBot.ask / PandasAgent.ask are coroutine functions; BaseBot.ask_stream / PandasAgent.ask_stream are async generator functions (verified with inspect).

# packages/ai-parrot/src/parrot/bots/base.py
async def _emit_terminal(events: Any, event: Any) -> None:   # line 180 — shielded dispatch; reuse via lazy import
class BaseBot(AbstractBot):                                     # line 249
    async def ask(self, question: str, session_id=None, user_id=None, ..., **kwargs) -> AIMessage:  # line 1440 (anchor '    async def ask(' occurrences: 1)
    async def ask_stream(self, question: str, ..., **kwargs) -> AsyncIterator[Union[str, AIMessage]]:  # line 2425 (anchor '    async def ask_stream(' occurrences: 1)

# packages/ai-parrot/src/parrot/bots/data.py
class PandasAgent(IntentRouterMixin, BasicAgent):               # line 520
    @functools.wraps(BasicAgent.ask_stream)                     # line 1925
    async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:  # line 1926 (occurrences: 1)
    async def ask(self, question: str, ..., **kwargs) -> AIMessage:  # line 2285 (occurrences: 1)

# packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py
class _StubBot(AbstractBot)-style stub at lines 20-40 with async ask/ask_stream/conversation stubs
async def test_build_order_clone_override_first(stub_bot_factory):  # line 90 (occurrences: 1)
```

### Does NOT Exist
- ~~`AbstractBot.collect_turn_performance`~~, ~~`AbstractBot.on_turn_performance`~~, ~~`measured_turn`~~ — not defined yet.
- ~~`AbstractBot.last_turn_performance`~~ — must NOT be created: spec §7 "No mutable last-turn field on shared bots".
- ~~`parrot.bots.abstract._emit_terminal`~~ — it lives in `base.py`; import it lazily inside the method (base imports abstract, so a top-level import would cycle).
- ~~`PandasAgent.ask` calling `super().ask`~~ — it is a full override, so decorate it too; the nested-borrow rule keeps the count single when one decorated method calls another.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/data.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#_emit_terminal",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask_stream"
  ]
}
```

---

## Implementation Notes

- Decorating instead of re-indenting the huge `ask` bodies keeps the diff small and the existing
  lifecycle events (`BeforeInvokeEvent`/`AfterInvokeEvent`) in their current order (spec §2).
- Streams: follow the step-scoped pattern already used by `PandasAgent.ask_stream` (data.py:1926-1960):
  bind the ContextVar only while one step runs, reset it in the same task, so a stream closed from
  another task never leaks context.
- A paused (HITL) turn finishes with `status="paused"`; a resumed request starts a new measurement (spec §2).

---

## Implementation Blueprint

### Steps (in order)
1. Add flag, hook, emitter and decorator to `abstract.py` — *why*: one implementation shared by all bots and by AgentTalk (TASK-6512 calls `_emit_turn_performance`).
2. Decorate the four methods — *why*: these are the direct entry points the spec names.
3. Write the tests — *why*: `test_turn_scope` direct cases (AC1/AC2).

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# (a) module level, after the existing imports — add:
from parrot.observability.turn import (
    TurnPerformanceMetrics,
    TurnPerformanceRecorder,
    capture_turn_performance,
    current_turn_recorder,
)


def measured_turn(*, streaming: bool):
    """Bind one per-turn recorder around a bot entry point when ``collect_turn_performance`` is on (FEAT-1037)."""

    def decorator(func):
        if inspect.isasyncgenfunction(func):
            @functools.wraps(func)
            async def stream_wrapper(self, *args, **kwargs):
                if not getattr(self, "collect_turn_performance", False) or current_turn_recorder() is not None:
                    async for item in func(self, *args, **kwargs):
                        yield item
                    return
                # FILL IN: own a TurnPerformanceRecorder(boundary="direct", streaming=True); drive
                # func(...) step by step, binding/resetting the recorder ContextVar around each __anext__
                # (copy data.py:1926 pattern); first nonempty str chunk -> add("first_chunk_ms", ...);
                # finish with success / failed / cancelled / closed (GeneratorExit) and then
                # await self._emit_turn_performance(summary) — bounded by AC1 (exactly once) and AC2
                raise NotImplementedError
            return stream_wrapper

        @functools.wraps(func)
        async def wrapper(self, *args, **kwargs):
            if not getattr(self, "collect_turn_performance", False) or current_turn_recorder() is not None:
                return await func(self, *args, **kwargs)  # disabled or nested: no new recorder (AC1)
            recorder = None
            try:
                with capture_turn_performance(boundary="direct", streaming=False) as recorder:
                    return await func(self, *args, **kwargs)
            finally:
                if recorder is not None and recorder.summary is not None:
                    await self._emit_turn_performance(recorder.summary)
        return wrapper

    return decorator


# (b) class body — occurrences: 1 (verified: grep -cF 'class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):' abstract.py)
#     AFTER — insert below the `finish_turn_on_disconnect` flag and its docstring line (abstract.py:340-341)
    collect_turn_performance: bool = False
    """True emits one sanitized performance summary per turn: log, ``on_turn_performance`` and TurnPerformanceEvent (FEAT-1037)."""

# (c) methods on AbstractBot (place near other lifecycle helpers):
    def on_turn_performance(self, performance: TurnPerformanceMetrics) -> None:
        """Receive one sanitized terminal value. Log locally by default. Contain callback failures without replay."""
        self.logger.info(
            "turn performance", extra={"performance": performance.model_dump(exclude_none=True)}
        )

    async def _emit_turn_performance(self, performance: TurnPerformanceMetrics) -> None:
        """Emit the terminal summary once: hook, then TurnPerformanceEvent. Never raises except cancellation."""
        from parrot.core.events.lifecycle import TraceContext
        from parrot.core.events.lifecycle.events import TurnPerformanceEvent
        from .base import _emit_terminal  # lazy: base imports abstract

        try:
            self.on_turn_performance(performance)
        except Exception as exc:  # noqa: BLE001 — a sink failure must not change the response
            self.logger.warning("on_turn_performance failed: %s", type(exc).__name__)
        # FILL IN: build TurnPerformanceEvent(trace_context=TraceContext.new_root(), agent_name=self.name,
        # source_type="agent", source_name=self.name, performance=performance.model_dump()) and
        # await _emit_terminal(self.events, event); log-and-contain non-cancellation errors — bounded by AC5
```
**Why**: `measured_turn` is the single owner of the direct boundary; the "nested → pass-through"
check is what keeps one emission per turn (AC1). `_emit_turn_performance` reuses the shielded
`_emit_terminal` dispatch so a cancelled caller still delivers the event (spec §2).

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)
```python
# import: add `from .abstract import AbstractBot, measured_turn` (the line `from .abstract import AbstractBot` exists at base.py:31)
# occurrences: 1 (verified: grep -cF '    async def ask(' base.py) — line 1440
    @measured_turn(streaming=False)
    async def ask(
# occurrences: 1 (verified: grep -cF '    async def ask_stream(' base.py) — line 2425
    @measured_turn(streaming=True)
    async def ask_stream(
```

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)
```python
# import: extend the existing line `from .abstract import _OUTPUT_BLOCKED_TEXT` (data.py:38) to `from .abstract import _OUTPUT_BLOCKED_TEXT, measured_turn`
# occurrences: 1 (verified: grep -cF '    async def ask_stream(' data.py) — line 1926; keep functools.wraps OUTERMOST:
    @functools.wraps(BasicAgent.ask_stream)
    @measured_turn(streaming=True)
    async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
# occurrences: 1 (verified: grep -cF '    async def ask(' data.py) — line 2285
    @measured_turn(streaming=False)
    async def ask(
```
**Why**: when `PandasAgent.ask_stream` delegates to `super().ask_stream`, the outer decorator owns
the recorder and the inner one passes through, so the turn is counted once.

### `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'async def test_build_order_clone_override_first(stub_bot_factory):' test_scoped_bot_lifecycle.py)
# APPEND at end of file
from parrot.bots.abstract import measured_turn  # noqa: E402


class TestTurnScopeDirect:
    """FEAT-1037 test_turn_scope — direct and stream paths."""

    @pytest.mark.asyncio
    async def test_disabled_emits_nothing(self):
        # FILL IN: stub bot with collect_turn_performance False and a @measured_turn ask -> hook never called
        ...

    @pytest.mark.asyncio
    async def test_two_users_on_one_bot_are_independent(self):
        # FILL IN: two concurrent asks on the same bot -> two summaries, no shared counters
        ...

    @pytest.mark.asyncio
    async def test_nested_ask_emits_once(self):
        # FILL IN: decorated ask calling another decorated method -> one emission
        ...

    @pytest.mark.asyncio
    async def test_stream_close_from_other_task_and_first_chunk(self):
        # FILL IN: aclose() from another task -> status "closed"; first_chunk_ms set; exactly one emission
        ...

    @pytest.mark.asyncio
    async def test_thrown_sink_preserves_response(self):
        # FILL IN: on_turn_performance raises -> ask still returns its value; error preserved on failure path
        ...
```

### FILL IN checklist
- [ ] `measured_turn` stream path — per-step binding, first chunk, terminal status; AC1/AC2
- [ ] `_emit_turn_performance` event emission; AC5
- [ ] paused status for HITL pauses (detect the existing pause signal in `ask`'s return/exception path); spec §2
- [ ] all `TestTurnScopeDirect` bodies

---

## Acceptance Criteria

- [ ] Disabled: no recorder, no log/hook/event (AC1)
- [ ] Enabled direct and stream paths emit exactly once on success, error or cancellation (AC1)
- [ ] Repeated close / detached tasks do not mutate a finished turn; no identity in the summary (AC2)
- [ ] A hook failure preserves the original outcome (AC5)
- [ ] `ruff check` clean; existing tests in the file still pass

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py -q`

---

## Test Specification

See `TestTurnScopeDirect` above.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6509 and TASK-6510 are `done`.
2. Verify the contract (re-grep every anchor); mark in-progress in the per-spec index.
3. Implement; run validation with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`.
4. Commit only the listed files; `parrot sdd task close TASK-6511 agent-turn-performance-metrics verified`.

---

## Completion Note


- Task: TASK-6511
- Feature: agent-turn-performance-metrics
- Implementation SHA: acc1d6f1419c8f6f95d1fa6be5020cf965716dc4
- Closed at (UTC): 2026-12-17T00:12:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 297s · Tokens: 2572173/15206 (salvaged) |
