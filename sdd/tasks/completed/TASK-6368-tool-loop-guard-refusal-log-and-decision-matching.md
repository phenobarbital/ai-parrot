# TASK-6368: Single refusal log and per-call decision matching for the tool-loop guard

**Feature**: FEAT-1013 — Client Tool-Loop Spiral Guards (core) & GoogleGenAIClient Streaming Parity
**Spec**: `sdd/specs/google-tool-loop-guards.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6362, TASK-6363, TASK-6364, TASK-6367
**Assigned-to**: unassigned
**Discovered-from**: `issue:aa43b17797fc`

---

## Context

Follow-up to the FEAT-1013 worker's own review (ledger `issue:aa43b17797fc`, low, tech_debt). Three defects in code
this feature added:

1. Every refusal is logged twice: `ToolLoopGuard.check_blocked` logs it at `debug` and
   `AbstractClient._execute_tool` logs the same refusal at `info`.
2. `GoogleGenAIClient` `ask()` and `ask_stream()` pick the decision for each call's `loop_note` by tool name only
   (`next(d for d in reversed(round_decisions) if d.tool_name == ...)`). Decisions are recorded in completion order,
   so two parallel calls to the same tool both get the last-recorded decision: a successful call can carry the
   failure note of its sibling.
3. A comment in `_handle_multiturn_function_calls` cites a stale line number for `_execute_tool`.

---

## Scope

- Remove the `debug` log from `ToolLoopGuard.check_blocked`; `_execute_tool`'s `info` log is the single record.
- Add `call_signature: str = ""` to `ToolGuardDecision`; `record_outcome` stamps
  `canonical_call_signature(tool_name, args)` on both its decision paths (and reuses it for the failure cache).
- Add `take_round_decision(pending, tool_name, args)` to `tool_loop_guard.py`: removes and returns the first decision
  whose signature matches the call; otherwise returns the tool's latest decision without removing it, or `None`.
- Use it in both Google loops on a per-round copy of `round_decisions`.
- Drop the line number from the computer-use comment.
- Document the single log and `take_round_decision` in `wiki/clients/tool-loop-guards.md`.

**NOT in scope**:
- `base.py` (its `info` log stays as is).
- `classify_tool_outcome` / `authorization_required` handling (`issue:c845211246b8`, TASK-6367). Its
  `_NEUTRAL_TOOL_STATUSES` streak condition in `record_outcome` stays as TASK-6367 wrote it.
- The pre-existing `test_flag_matches_resolved_ask[gemini]` failure (`GeminiClient` in `gemini4.py`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` | MODIFY | `call_signature` field, single log, `take_round_decision` |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | Per-call decision matching in `ask()` / `ask_stream()`, comment fix |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` | MODIFY | Signature, matching and no-log unit tests |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py` | MODIFY | Refusal logged exactly once through `_execute_tool` |
| `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py` | MODIFY | Parallel same-tool calls get their own `loop_note` (ask + stream) |
| `wiki/clients/tool-loop-guards.md` | MODIFY | Single refusal log, `take_round_decision` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.tool_loop_guard import (  # packages/ai-parrot/src/parrot/clients/tool_loop_guard.py
    ToolGuardDecision, ToolLoopGuard, ToolLoopGuardConfig, canonical_call_signature,
)
from ..tool_loop_guard import ToolGuardDecision, ToolLoopGuard  # google/client.py:62
```

### Existing Signatures to Use
```python
# tool_loop_guard.py
@dataclass(frozen=True)
class ToolGuardDecision:  # line 49 — tool_name, is_error, is_empty, duplicate_blocked, consecutive_failures, exhausted, reason
def canonical_call_signature(tool_name: str, args: Mapping[str, Any]) -> str:  # line 61
class ToolLoopGuard:
    def check_blocked(self, tool_name: str, args: Mapping[str, Any]) -> Optional[Dict[str, Any]]:  # line 147
        self.logger.debug("tool-loop guard refused %s: %s", tool_name, refusal["status"])  # line 177 (count 1)
    def record_outcome(self, tool_name, args, result, *, was_blocked=False) -> ToolGuardDecision:  # line 181
    def drain_round_decisions(self) -> List[ToolGuardDecision]:  # line 225

# base.py — AbstractClient._execute_tool, unchanged
self.logger.info("Tool-loop guard refused %s (%s) without dispatch", tool_name, refusal.get("status"))  # line 1879
guard.record_outcome(tool_name, parameters, result)  # line 1908 — records the args _execute_tool received

# google/client.py — GoogleGenAIClient
async def _execute_tool(self, tool_name, parameters, tool_context=None):  # line 2544 — maps sanitized names first
guard.suspend()  # computer-use calls go through _execute_tool (line 2484) and repeat legitimately  # line 2642
decision = next((d for d in reversed(round_decisions) if d.tool_name == name_map.get(fc.name, fc.name)), None)
    # ask(): line 2889-2892 · ask_stream(): line 5403-5406
```

### Does NOT Exist
- ~~`ToolGuardDecision.call_id`~~ / ~~`ToolGuardDecision.args`~~ — decisions carried no per-call identity before this task.
- ~~a second caller of `check_blocked`~~ — `AbstractClient._execute_tool` is the only one.

---

## Implementation Notes

- The Google loops pass the same argument expression they dispatched with
  (`dict(fc.args) if hasattr(fc.args, "items") else fc.args`) and the unsanitized name
  (`name_map.get(fc.name, fc.name)`), which is what `_execute_tool` handed to `record_outcome`.
- Without an exact signature match (computer-use argument adaptation; the guard is suspended there anyway) the old
  by-name behaviour is kept as the fallback.

---

## Acceptance Criteria

- [ ] A refused call produces exactly one log record, at `info`.
- [ ] Each of two parallel calls to one tool carries its own decision's `loop_note`, in `ask()` and `ask_stream()`.
- [ ] No stale line number in the computer-use comment.
- [ ] `ruff check` reports nothing new on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_tool_loop_guard.py packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py -q`
- `pytest packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py -q`

---

## Test Specification

- `test_check_blocked_leaves_refusal_logging_to_caller`, `test_record_outcome_carries_call_signature`,
  `test_take_round_decision_matches_each_parallel_call`, `test_take_round_decision_falls_back_to_tool_name`
  (`test_tool_loop_guard.py`).
- `test_execute_tool_logs_refusal_once` (`test_tool_loop_guard_wiring.py`).
- `test_ask_parallel_same_tool_calls_get_their_own_loop_note`,
  `test_ask_stream_parallel_same_tool_calls_get_their_own_loop_note` (`test_google_tool_loop_guard.py`).

---

## Agent Instructions

Implemented by a `/sdd-fix` session folding `issue:aa43b17797fc` into FEAT-1013; close with
`scripts/sdd/close_task.sh TASK-6368 google-tool-loop-guards verified`.

---

## Completion Note

- Task: TASK-6368
- Feature: google-tool-loop-guards
- Implementation SHA: 1479d78296e1d7e8289cd4c0fb188362d77580a0
- Closed at (UTC): 2026-12-11T20:46:32+00:00
- Fix commits: none
- Resolves: `issue:aa43b17797fc` (filed by the FEAT-1013 worker during its TASK-6364 review)

Implemented by a `/sdd-fix` session in a baseline tree, first at 238a02d5ee and then re-applied on 1fe4e508d5
(TASK-6367). The single conflict, in `ToolLoopGuard.record_outcome`, was resolved by keeping TASK-6367's
`_NEUTRAL_TOOL_STATUSES` streak condition and this task's reuse of `signature` for the failure cache.

Mutation check: before the source change, `test_execute_tool_logs_refusal_once` failed (2 refusal records) and both
Google tests failed (the successful `known` call carried the empty call's `loop_note`). All pass after it.

Validation on 1fe4e508d5 + this task, `PYTHONPATH` = every `packages/*/src` of the tree: the feature test contract
(6 files) gives 96 passed, 1 failed. The failure, `test_tool_loop_capability.py::test_flag_matches_resolved_ask[gemini]`
(`GeminiClient` in `gemini4.py`), already fails at 238a02d5ee and at 1fe4e508d5 and is outside this task.
`ruff check` reports no new findings: `google/client.py` has the same 30 pre-existing findings as before, and the
other four files pass. `black -l 120 --check` passes for every changed file except `google/client.py`, which black
already wanted to reformat before this task; none of its proposed hunks touch the lines changed here.

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 0 |
| seat_summary | Seat: host /sdd-fix session · Model: claude-opus-5-5 · Attempts: 1 |
