# TASK-5803: PandasAgent persists every ask() return; single-writer test on the FEAT-886 layout; shielded memory completion

**Feature**: FEAT-921 — bots-base-fixes
**Spec**: `sdd/specs/bots-base-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:8c0bd89928bc`, `issue:d55f57be4ae6`, `issue:f36630fccd91`

---

## Context

Spec §2 M1 + M2. `PandasAgent.ask` (`bots/data.py:1481`) has five early returns (`:2190`, `:2213`, `:2226`, `:2238`,
`:2253`) that return `await self._guard_answer(response, data_response)` and skip the finalization tail
(`:2396-2465`): no AnswerMemory record, no conversation turn, no bus event, no agent-memory completion
(`issue:8c0bd89928bc`). `test_single_writer_only_save_conversation_turn_persists` fails on dev because FEAT-886 moved the
`save_conversation_turn` call out of `base.py` (`issue:d55f57be4ae6`). Finding (i) of `issue:f36630fccd91`:
`BaseBot._complete_agent_memory` (`bots/base.py:209`) runs unshielded after the shielded save.

---

## Scope

- Add `PandasAgent._finalize_answered_turn(...)`: the tail of `ask()` moved verbatim (guard → AnswerMemory → stored text
  → `_persist_finalized_turn` → `_complete_agent_memory`, inside the existing try/except → schedule `_on_post_ask`);
  it returns the guarded response.
- The formatter path calls it after the markdown-table repair; the five early returns call it instead of `_guard_answer`.
- `BaseBot._complete_agent_memory` awaits a shielded `_complete_agent_memory_unit` (same body as today) with a
  done-callback that logs a failure by type name.
- Rewrite `test_single_writer_only_save_conversation_turn_persists` per spec §2 M2.
- New tests for the five early returns; one cancellation test for the shielded completion.

**NOT in scope**: changing what `_guard_answer` judges; the streaming path; `invoke()` (it delegates to `ask`); any
other `BaseBot` entry point.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `_finalize_answered_turn`; five early returns + tail call it |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | shielded `_complete_agent_memory` |
| `packages/ai-parrot/tests/tools/working_memory/task_memory/test_bot_task_context.py` | MODIFY | single-writer test on base.py + abstract.py |
| `packages/ai-parrot/tests/unit/bots/test_pandasagent_early_return_persist.py` | CREATE | five early-return persistence tests |
| `packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py` | MODIFY | cancelled caller still completes memory |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.data import PandasAgent  # verified: tests/unit/bots/test_pandasagent_output_guardrails.py:14
from .test_finalize_persist_turn import _pandas, _PandasClient  # (tests/unit/bots) verified: test_pandasagent_output_guardrails.py:26
from parrot.bots.abstract import AbstractBot  # verified: test_bot_task_context.py (AbstractBot.observed_tool_invocations)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/data.py
class PandasAgent(IntentRouterMixin, BasicAgent):  # line 417
    async def ask(self, question, session_id=None, user_id=None, use_conversation_history=True, memory=None, ...)  # line 1481
    # in scope at every early return: question, user_id, session_id, turn_id (:1529), _memory_scope (:1536),
    #   memory / rendered_history / compaction_result (:1561-1573), system_prompt (:1668), data_response, response
    def _extract_last_infographic_result(self, tool_calls)  # used at :2153
    def _extract_last_interactive_result(self, tool_calls)  # used at :2216
    async def _guard_answer(self, response, data_response)  # called at :2190/:2213/:2226/:2238/:2253/:2398
# packages/ai-parrot/src/parrot/bots/base.py
    async def _complete_agent_memory(self, *, scope, question, response_text) -> None:  # line 209 (body :216-231)
# packages/ai-parrot/src/parrot/bots/abstract.py
    async def _save_or_snapshot_turn(...)  # line 2822; calls self.save_conversation_turn at :2844
    async def _persist_finalized_turn(...)  # line 2853
    async def _persist_turn_unit(...)  # line 2907 — shield + done-callback pattern to copy (:2922-2941)
    async def save_conversation_turn(...)  # line 2943; conversation_memory.add_turn at :3028
# packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py
class _PandasClient: ...  # line 171 (ask returns output="ok", response="ok")
def _pandas(use_source: bool = True) -> PandasAgent:  # line 192 (InMemoryConversation + RecordingPublisher)
# packages/ai-parrot/tests/tools/working_memory/task_memory/test_bot_task_context.py
async def test_single_writer_only_save_conversation_turn_persists() -> None:  # line 330 (BASE_PY module constant)
```

### Does NOT Exist
- ~~`PandasAgent._finalize_answered_turn`~~, ~~`BaseBot._complete_agent_memory_unit`~~ — this task creates them.
- ~~a `_guard_answer` variant that persists~~ — keep `_guard_answer` unchanged.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/data.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/tools/working_memory/task_memory/test_bot_task_context.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_pandasagent_early_return_persist.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot._complete_agent_memory",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._persist_finalized_turn",
    "sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_bot_task_context.py#test_single_writer_only_save_conversation_turn_persists"
  ]
}
```

---

## Implementation Notes

- Move the tail verbatim; do not reorder guard → AnswerMemory → persist → completion → post-ask.
- The persisted text is `response.response or response.content` after the guard (explanation / A2UI placeholder),
  never the HTML in `response.output`.
- Shield pattern: `unit = asyncio.ensure_future(...)`; `unit.add_done_callback(_log)`; `await asyncio.shield(unit)`.
  `flush_tool_events` mutates the capture object it reads from the ContextVar; the copied task context sees the same object.

---

## Implementation Blueprint

1. `data.py`: add `async def _finalize_answered_turn(self, response, data_response, *, question, user_id, session_id,
   turn_id, use_history, compaction_result, rendered_history, system_prompt, memory_scope) -> AIMessage` holding
   `:2396-2465`; replace that block with one call; replace the five early `return await self._guard_answer(...)`.
2. `base.py`: split `_complete_agent_memory` into the shielded wrapper + `_complete_agent_memory_unit`.
3. Tests (below).

---

## Acceptance Criteria

- [ ] Each early return (infographic A2UI/HTML, interactive A2UI/HTML, inline A2UI) stores exactly one conversation turn,
      one bus event and one AnswerMemory record, whose text is the guarded explanation (or A2UI placeholder), not HTML.
- [ ] The formatter path behaves as before (`test_finalize_persist_turn.py`, `test_pandasagent_output_guardrails.py` green).
- [ ] A caller cancelled while `complete_memory` runs does not cancel it; the event is recorded.
- [ ] `test_single_writer_only_save_conversation_turn_persists` passes.
- [ ] `ruff check` passes on the changed Python files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_pandasagent_early_return_persist.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_pandasagent_output_guardrails.py -q`
- `pytest packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py -q`
- `pytest packages/ai-parrot/tests/tools/working_memory/task_memory/test_bot_task_context.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/unit/bots/test_pandasagent_early_return_persist.py (new)
@pytest.mark.parametrize("lane", ["infographic-a2ui", "infographic-html", "interactive-a2ui", "interactive-html", "inline-a2ui"])
async def test_early_return_persists_the_turn(lane: str) -> None:
    """One turn in memory, one bus event, one AnswerMemory record; stored text is the explanation, not HTML."""

# packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py (append)
async def test_cancelled_caller_still_completes_agent_memory() -> None:
    """Cancelling the awaiting caller mid-completion leaves the completion running to the end."""
```

---

## Agent Instructions

Work in `feat-FEAT-921-bots-base-fixes`. Verify the contract, implement, run the Validation Commands with
`PYTHONPATH=packages/ai-parrot/src`, commit only the listed files, close with `scripts/sdd/close_task.sh`.

---

## Completion Note

**Completed**: 2026-12-01 · **Commit**: `634ed58b93` · **Verification**: verified

- `PandasAgent._finalize_answered_turn` holds the old tail verbatim (guard → AnswerMemory → stored text →
  `_persist_finalized_turn` → `_complete_agent_memory` → `_on_post_ask`). A local `_finalize` closure, defined right
  after `data_response` is known, feeds it the call's state; the formatter path and the five early returns all
  `return await _finalize(response)` (`issue:8c0bd89928bc`).
- `BaseBot._complete_agent_memory` awaits `asyncio.shield(ensure_future(_complete_agent_memory_unit(...)))` with a
  done-callback that logs the exception type (`issue:f36630fccd91` finding i).
- `test_single_writer_only_save_conversation_turn_persists` now checks base.py (persist entry points only, no raw
  writes) and abstract.py (raw writes only inside `save_conversation_turn`; `_persist_finalized_turn` →
  `_persist_turn_unit` → `_save_or_snapshot_turn` → `save_conversation_turn`) (`issue:d55f57be4ae6`).
- Tests: `test_pandasagent_early_return_persist.py` (5 lanes + guarded text) and
  `test_cancelled_caller_still_completes_agent_memory`. Mutation-checked: with the early returns routed back to
  `_guard_answer` all 6 new early-return tests fail; with `await unit` instead of the shield the cancellation test fails.
- Validation (PYTHONPATH=packages/ai-parrot/src): the five Validation Commands → 60 passed, 2 failed. The 2 failures
  (`test_pandasagent_output_guardrails.py::test_structured_answer_is_judged_once_per_distinct_text`,
  `::test_transform_does_not_rescan_a_text_the_pipeline_already_judged`) fail identically on the untouched base
  `dd93d114ab` (baseline run before any edit): both extra scans happen inside ONE `_guard_answer` call (traced), a
  pre-existing dedupe defect in `_guard_answer`, outside this task.
