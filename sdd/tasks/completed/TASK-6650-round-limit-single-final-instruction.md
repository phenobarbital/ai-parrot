# TASK-6650: Round-limit request denied by the budget finalizes with one final-answer instruction

**Feature**: FEAT-1051 — google-client tech debt
**Spec**: `sdd/specs/google-client-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:1e2c23da4d8a`

---

## Context

Spec §1 P5 and §2 M4 (`issue:1e2c23da4d8a`). In `OpenAIBaseClient._run_tool_call_loop` the terminal request goes through
`_round_limit_request` (`openai_base.py:177`), which appends `{"role": "user", "content": ROUND_LIMIT_INSTRUCTION}` to
`messages` in place. When that request raises `BudgetExhausted`, the `except BudgetExhausted:` branch (:841) hands the same
list to `_finalize_budgeted_chat`; `MantleBudgetAdapter.prepare_finalization` then merges `FINALIZATION_INSTRUCTION` (the
same sentence) into that trailing user message.

Reproduced on `origin/dev` code 2026-12-19 (probe driving `_OfflineClient` of the test file below, `max_iterations=1`, the
third completion denied): for both `ask` and `resume` the messages handed to finalization hold one
`ROUND_LIMIT_INSTRUCTION` message, and `prepare_finalization` on them yields the sentence **twice**. The captured messages
are JSON-serializable. The issue also asks to document why `resume()` sets `_BUDGET_CALL_CTX` before its first completion.

---

## Scope

**Ladder**: R6 · reuses `_round_limit_request` (`openai_base.py:177`) and `MantleBudgetAdapter.prepare_finalization`
(`packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget.py:396`) unchanged · est. ~6 LOC

- In the first `except BudgetExhausted:` of `_run_tool_call_loop`, before anything else: when `terminal_request` is true and
  `messages[-1] == {"role": "user", "content": ROUND_LIMIT_INSTRUCTION}`, pop it (comment: finalization owns the
  final-answer instruction).
- `resume()`: a comment at its `_BUDGET_CALL_CTX.set({"call_id": …, "round_number": 1, "phase": "work"})` line saying it is
  set before the first completion on purpose, so the resumed call's first wire request is round 1 of a budgeted call.
- New parametrized test (`ask` / `resume`) in `test_openai_base_max_iterations.py`.

**NOT in scope**: the amazon adapter's merge behaviour; `ROUND_LIMIT_INSTRUCTION` / `FINALIZATION_INSTRUCTION` texts; the
other `except BudgetExhausted:` branches (:1026, :1507, :1806).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/openai_base.py` | MODIFY | guarded pop in the loop's budget branch; comment in `resume()` |
| `packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py` | MODIFY | `test_mantle_round_limit_denial_finalizes_with_one_instruction` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py:5-17 (already present)
import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from parrot.clients.openai_base import ROUND_LIMIT_INSTRUCTION, OpenAIBaseClient
from parrot.core.exceptions import BudgetExhausted
# to add (module verified: budget.py:32 FINALIZATION_INSTRUCTION, :289 class MantleBudgetAdapter)
from parrot.clients.amazon.budget import FINALIZATION_INSTRUCTION, MantleBudgetAdapter
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/clients/openai_base.py
ROUND_LIMIT_INSTRUCTION: str = "Answer from the information already available. Do not request tools."   # :71
class OpenAIBaseClient(AbstractClient):                                                                    # :77
    @staticmethod
    def _round_limit_request(messages: list[dict[str, Any]], args: dict[str, Any]) -> dict[str, Any]: ...  # :177 (appends at :188)
    async def _finalize_budgeted_chat(self, messages, *, model_str, args, all_tool_calls, pending_tool_calls,
                                      partial_text, stream) -> Any: ...                                    # :400
    async def _run_tool_call_loop(...)                                                                     # :584
        # :694 terminal_request = resolved_max_iterations is not None and executed_tool_rounds == resolved_max_iterations
        # :841 except BudgetExhausted:   (first one in this method; :843-854 build partial_text, call _finalize_budgeted_chat)
    async def resume(self, session_id: str, user_input: str, state: dict[str, Any], tools: list | None = None) -> AIMessage: ...  # :1205
        # :1241 _BUDGET_CALL_CTX.set({"call_id": str(uuid.uuid4()), "round_number": 1, "phase": "work"})
# packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget.py
FINALIZATION_INSTRUCTION = "Answer from the information already available. Do not request tools."   # :32
class MantleBudgetAdapter:
    def __init__(self, *, counter: Optional[TokenCounter] = None, method: Optional[str] = None) -> None: ...  # :295
    def prepare_finalization(self, frame: dict[str, Any]) -> dict[str, Any]: ...   # :396; frame keys payload/completed_tool_calls/pending_tool_calls/answer_text
# packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py
class _OfflineClient(OpenAIBaseClient): ...      # :63 (completion factory lambda number, kwargs)
def _response(number, *, tool_calls=..., content=...): ...   # :28
class _LedgerDouble: ...                          # :126
async def test_mantle_synthesis_budget_denial_finalizes(method_name: str) -> None: ...   # :410 (same arrange)
```

### Does NOT Exist
- No `test_mantle_round_limit_denial_finalizes_with_one_instruction`.
- No code today removes the round-limit message before finalization.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/clients/openai_base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient._round_limit_request",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient._finalize_budgeted_chat",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient._run_tool_call_loop",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient.resume",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget.py#MantleBudgetAdapter.prepare_finalization",
    "sym:packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py#test_mantle_synthesis_budget_denial_finalizes"
  ]
}
```

---

## Implementation Notes

- The pop changes only what finalization sees after a denial; a terminal request that the budget allows keeps its
  instruction (that request already went out).
- The captured messages must be deep-copied at call time (the loop mutates `messages` afterwards).
- `prepare_finalization` turns string contents into `[{"type": "text", "text": …}]` lists and merges the instruction into a
  trailing user message, so count occurrences across both shapes.

---

## Implementation Blueprint

### Steps (in order)
1. Add the guarded pop — *why*: P5 double instruction.
2. Add the `resume()` comment — *why*: the issue asks for it.
3. Add the test (it fails before step 1: two occurrences).

### `packages/ai-parrot/src/parrot/clients/openai_base.py` (MODIFY)
```python
# :841 inside _run_tool_call_loop — INSERT as the first statements of "except BudgetExhausted:"
            except BudgetExhausted:
                # Finalization owns the final-answer instruction: drop the round-limit one this request
                # appended, so the final request carries the sentence once (FEAT-1051 P5).
                if terminal_request and messages and messages[-1] == {"role": "user", "content": ROUND_LIMIT_INSTRUCTION}:
                    messages.pop()
                # Collect partial text from messages            (existing code continues unchanged)

# occurrences: 1 (verified: grep -c '        _BUDGET_CALL_CTX.set({"call_id": str(uuid.uuid4()), "round_number": 1, "phase": "work"})') — :1241.
# INSERT above it:
        # Set before the first completion on purpose: the resumed call's first wire request is round 1 of a
        # budgeted call, the same frame ask() sets before its first request.
```

---

## Acceptance Criteria

- [ ] AC1 (spec AC10) A round-limit request denied with `BudgetExhausted` hands `_finalize_budgeted_chat` messages without
      the round-limit instruction; after `MantleBudgetAdapter.prepare_finalization` the sentence occurs once (`ask` and
      `resume`).
- [ ] AC2 (spec AC11) `resume()` documents why it sets `_BUDGET_CALL_CTX` before the first completion.
- [ ] AC3 The existing tests of the file stay green; `ruff check` is clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py -q`

---

## Test Specification

```python
def _instruction_count(messages: list[dict[str, Any]]) -> int:
    """Count FINALIZATION_INSTRUCTION across string and text-block contents."""
    total = 0
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            total += content.count(FINALIZATION_INSTRUCTION)
        elif isinstance(content, list):
            total += sum(
                str(block.get("text", "")).count(FINALIZATION_INSTRUCTION) for block in content if isinstance(block, dict)
            )
    return total


@pytest.mark.asyncio
@pytest.mark.parametrize("method_name", ["ask", "resume"])
async def test_mantle_round_limit_denial_finalizes_with_one_instruction(method_name: str) -> None:
    """A denied round-limit request hands finalization no round-limit message; the final request says it once."""
    client = _OfflineClient(
        lambda number, kwargs: (
            BudgetExhausted("synthesis denied") if number == 3 else _response(number, tool_calls=True)
        ),
        max_iterations=1,
    )
    final_response = _response(4, tool_calls=False, content="budget final")
    captured: list[list[dict[str, Any]]] = []

    async def _capture(messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        captured.append(copy.deepcopy(messages))
        return final_response

    scope = SimpleNamespace(ledger=_LedgerDouble())
    with (
        patch.object(client, "_finalize_budgeted_chat", _capture),
        patch("parrot.clients.openai_base.current_budget_scope", return_value=scope),
    ):
        # FILL IN: the same ask / resume calls as test_mantle_synthesis_budget_denial_finalizes (:422-433)
        ...

    assert len(captured) == 1
    assert all(message.get("content") != ROUND_LIMIT_INSTRUCTION for message in captured[0])
    frame = {
        "payload": {"model": "offline-model", "messages": captured[0]},
        "completed_tool_calls": [],
        "pending_tool_calls": [],
        "answer_text": "",
    }
    final_payload = MantleBudgetAdapter().prepare_finalization(frame)
    assert _instruction_count(final_payload["messages"]) == 1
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
9. **Close the task** with `parrot sdd task close TASK-6650 google-client-tech-debt verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6650
- Feature: google-client-tech-debt
- Implementation SHA: 47c1aead542cd246f591da62d1202248d64906ea
- Closed at (UTC): 2026-12-20T18:21:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
