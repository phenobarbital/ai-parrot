# TASK-7033: BaseBot reads the HITL journal through its property; stream data collision is logged by cause

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:20263198e8c3`
**Discovered-from**: `issue:89f737c9e7c9`

---

## Context

Two small leftovers around `BaseBot` and the AgentTalk stream envelope.

**`issue:20263198e8c3`** (low, FEAT-1058 review), two items:

1. `BaseBot.conversation`, `BaseBot.ask` and `BaseBot.ask_stream` read
   `getattr(self, "_hitl_journal", None)` (`packages/ai-parrot/src/parrot/bots/base.py:546`,
   `:1635`, `:2635`) although the class has a read-only `hitl_journal` property (`base.py:279`)
   that does exactly that.
2. `_stream_data_payload` (`packages/ai-parrot-server/src/parrot/handlers/agent.py:175`) omits a
   DataFrame whose column labels collide after string normalization (for example `1` and `"1"`)
   and returns the reason `"not_serializable"`. The caller then logs "is not serializable"
   (`agent.py:4285`), which hides the real cause: the value was serializable, the labels collided.

**`issue:89f737c9e7c9`** (minor, found during FEAT-1056): the test
`packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py::test_stream_aclose_emits_failed_once`
failed on `dev` at the time (no terminal invoke event after `ask_stream` `aclose()`). It is
**already fixed on dev**: at `24c1eed180` the whole file passes (41 tests, three runs in a row).
The `GeneratorExit` branch of `ask_stream` (`base.py:3335-3358`) emits
`InvokeFailedEvent(error_type="GeneratorExit")` when `_invoke_open` is set; the last changes to
that flag's handling are `82b70c33f7` and `6e2d2c3dfb` (FEAT-1056, merged in PR #2440). No code
change is needed for it. This task edits `ask_stream` (item 1 above), so it runs that test file as
its validation and records the result as the closing evidence for the issue.

Implements spec §3 Module 4.

---

## Scope

**Ladder**: R6 · reuses `BaseBot.hitl_journal` (verified: `packages/ai-parrot/src/parrot/bots/base.py:279`) and the module-logger pattern of `_public_error` (verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:226`) · est. 8 LOC

- Replace the three `getattr(self, "_hitl_journal", None)` reads in `BaseBot.conversation`, `ask`
  and `ask_stream` with `self.hitl_journal`.
- In `_stream_data_payload`, log one warning that names the collision (number of columns and
  number of distinct labels; never the labels or the data) before returning.
- Tests for both, and run `test_invoke_event_content.py` as evidence for `issue:89f737c9e7c9`.

**NOT in scope**:
- The wire value: `data_omitted` stays `"not_serializable"` for a collision (documented in
  `wiki/server/agenttalk-streaming.md` and pinned by `test_stream_unserializable_data_is_omitted`).
- The same `getattr` read in `packages/ai-parrot/src/parrot/bots/data.py:2824` and
  `packages/ai-parrot/src/parrot/bots/voice.py:565`, `:855` — the issue names `bots/base.py` only.
- The `GeneratorExit` branch of `ask_stream` — already correct; do not edit it.
- The caller's warning at `agent.py:4285` — unchanged.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | Three journal reads go through the `hitl_journal` property |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_stream_data_payload` logs the column-label collision |
| `packages/ai-parrot/tests/unit/bots/test_hitl_journal_property.py` | CREATE | Property is the single read path |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | One test for the collision log |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.base import BaseBot  # verified: packages/ai-parrot/src/parrot/bots/base.py:250 (class BaseBot(AbstractBot))
import logging  # already imported in packages/ai-parrot-server/src/parrot/handlers/agent.py (used at agent.py:226 as logging.getLogger(__name__))
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/base.py
class BaseBot(AbstractBot):  # line 250
    def bind_hitl_journal(self, journal: HitlEventJournal) -> None:  # line 269 — sets self._hitl_journal
    @property
    def hitl_journal(self) -> Optional[HitlEventJournal]:  # line 279 — `return getattr(self, "_hitl_journal", None)` (line 285)
    async def conversation(...)  # line 470; line 546: `        journal = getattr(self, "_hitl_journal", None)`
    async def ask(...)           # line 1543; line 1635: same line
    async def ask_stream(...)    # line 2570; line 2635: same line

# packages/ai-parrot-server/src/parrot/handlers/agent.py
def _stream_data_payload(message: Any) -> tuple[Any, Optional[str]]:  # line 175
    # lines 191-197:
    #     if isinstance(data, pd.DataFrame):
    #         # Normalize column labels to strings, detecting collisions
    #         original_columns = list(data.columns)
    #         string_columns = [str(c) for c in original_columns]
    #         if len(string_columns) != len(set(string_columns)):
    #             # Collision detected: omit data to prevent loss
    #             return None, "not_serializable"

# packages/ai-parrot/tests/unit/bots/conftest.py
@pytest.fixture
def make_bot():  # line 317 — factory: make_bot(**kwargs) -> BaseBot (stub client, in-memory conversation)

# packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
agent_module = pytest.importorskip("parrot.handlers.agent")  # line 29
def _message(data: Any = None) -> AIMessage:  # line 81
async def test_stream_unserializable_data_is_omitted(monkeypatch: pytest.MonkeyPatch) -> None:  # line 1140
```

### Does NOT Exist
- ~~`BaseBot.get_hitl_journal()`~~ — the accessor is the property `hitl_journal`
- ~~`data_omitted: "duplicate_columns"`~~ — no such wire value; do not add one
- ~~a module-level `logger` in `handlers/agent.py`~~ for module functions — they call `logging.getLogger(__name__)` inline (`agent.py:226`, `:322`)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_hitl_journal_property.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.conversation",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.hitl_journal",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#_stream_data_payload"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- In `base.py` change only the right-hand side of the three assignments; the variable name
  `journal` and the following `if journal is not None and current_hitl_message() is None:` stay.
- Keep line 285 (the property body) as it is: it is the one remaining `getattr`.
- `_stream_data_payload` "Never raises": the new log call sits inside the existing `try`.
- The log line carries counts only. Column labels can be data; never log them.

### References in Codebase
- `packages/ai-parrot-server/src/parrot/handlers/agent.py:226` — module function logging with `logging.getLogger(__name__).warning(...)`

---

## Implementation Blueprint

### Steps (in order)
1. Edit the three reads in `base.py` — *why*: one read path for the journal.
2. Add the warning in `_stream_data_payload` — *why*: the operator must see "labels collided", not "not serializable".
3. Write the two tests.
4. Run the Validation Commands and `ruff check` on the four files. Copy the pass count of
   `test_invoke_event_content.py` into the Completion Note as evidence for `issue:89f737c9e7c9`.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)
```python
# occurrences: 3 (verified: grep -c -F '        journal = getattr(self, "_hitl_journal", None)' packages/ai-parrot/src/parrot/bots/base.py)
# Ambiguous by design: replace ALL THREE (verified: base.py:546 in conversation, :1635 in ask, :2635 in ask_stream) with:
        journal = self.hitl_journal
```
**Why**: the property is the documented accessor and returns `None` for an unbound bot, exactly
like the `getattr`. After the edit `grep -c 'getattr(self, "_hitl_journal", None)' base.py` is 1.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F '                return None, "not_serializable"' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# BEFORE — insert above `                return None, "not_serializable"` (verified: agent.py:197), below the
# `# Collision detected: omit data to prevent loss` comment:
                logging.getLogger(__name__).warning(
                    "AgentTalk stream: DataFrame column labels collide after string normalization "
                    "(%d columns, %d distinct); data omitted",
                    len(string_columns),
                    len(set(string_columns)),
                )
```
**Why**: the returned reason and the wire value do not change (clients and the wiki depend on
`"not_serializable"`); only the log now states the cause.

### `packages/ai-parrot/tests/unit/bots/test_hitl_journal_property.py` (CREATE)
```python
"""FEAT-1106: BaseBot reads the HITL journal only through its ``hitl_journal`` property."""
from __future__ import annotations

import inspect
from typing import Any

from parrot.bots.base import BaseBot


def test_journal_is_read_through_the_property_only() -> None:
    """Only the property body reads the private attribute; the three entry points use the property."""
    source = inspect.getsource(BaseBot)
    assert source.count('getattr(self, "_hitl_journal", None)') == 1
    for method in (BaseBot.conversation, BaseBot.ask, BaseBot.ask_stream):
        assert "journal = self.hitl_journal" in inspect.getsource(method)


def test_property_returns_the_bound_journal(make_bot: Any) -> None:
    """Unbound bots return None; a bound journal is returned as is."""
    bot = make_bot()
    assert bot.hitl_journal is None
    journal = object()
    bot.bind_hitl_journal(journal)
    assert bot.hitl_journal is journal
```
**Why this shape**: the change is behaviour-neutral, so the first test pins the source and the
second the property contract. If `inspect.getsource(BaseBot.ask)` returns a decorator wrapper
instead of the method body, use `inspect.unwrap(method)` first.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'async def test_stream_unserializable_data_is_omitted(monkeypatch: pytest.MonkeyPatch) -> None:' packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py)
# BEFORE — insert above the `@pytest.mark.asyncio` decorator of that test (test_agenttalk_sse_stream.py:1139-1140):
def test_stream_data_collision_is_logged_by_cause() -> None:
    """Colliding column labels keep the wire reason and log the collision, never the labels."""
    import pandas as pd

    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    module_logger = logging.getLogger(agent_module.__name__)
    handler = _Capture(level=logging.WARNING)
    module_logger.addHandler(handler)
    try:
        payload, reason = agent_module._stream_data_payload(_message(pd.DataFrame({1: [1], "1": ["x"]})))
    finally:
        module_logger.removeHandler(handler)
    # FILL IN: assert (payload, reason) == (None, "not_serializable"); exactly one record whose
    #   getMessage() contains "collide" and "2 columns, 1 distinct"; the message does not
    #   contain "not serializable" — bounded by AC30
```
**Why**: a handler attached to the module logger works whether or not the logger propagates
(navconfig configures logging in this repo), so the test does not depend on `caplog`. If the
record list is empty because the logger's effective level is above WARNING in the test
environment, set it for the test with `monkeypatch.setattr(module_logger, "level", logging.WARNING)`.

### FILL IN checklist
- [ ] `test_agenttalk_sse_stream.py::test_stream_data_collision_is_logged_by_cause` — the asserts; bounded by AC30

---

## Acceptance Criteria

Covers: AC29, AC30, AC32

- [ ] `grep -c 'getattr(self, "_hitl_journal", None)' packages/ai-parrot/src/parrot/bots/base.py` prints `1`
- [ ] A DataFrame with colliding column labels yields `(None, "not_serializable")` and one warning that says the labels collide, with counts only
- [ ] `test_invoke_event_content.py` passes, including `test_stream_aclose_emits_failed_once`; the pass count is in the Completion Note
- [ ] `ruff check` is clean on the four files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_hitl_journal_property.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

---

## Test Specification

New: the two tests of `test_hitl_journal_property.py` and
`test_stream_data_collision_is_logged_by_cause`. Existing, must pass unchanged:
`test_invoke_event_content.py` (41 tests at `24c1eed180`) and
`test_stream_unserializable_data_is_omitted`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/handlers-agent-fixes-5.json`
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7033 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered. Include the pass
count of `test_invoke_event_content.py` (evidence for `issue:89f737c9e7c9`, fixed on dev before this
task by FEAT-1056: `82b70c33f7`, `6e2d2c3dfb`).

**Deviations from spec**: none | describe if any
