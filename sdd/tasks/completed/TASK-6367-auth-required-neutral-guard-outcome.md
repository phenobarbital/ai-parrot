# TASK-6367: Treat an authorization_required ToolResult as a neutral tool-loop guard outcome

**Feature**: FEAT-1013 — Client Tool-Loop Spiral Guards (core) & GoogleGenAIClient Streaming Parity
**Spec**: `sdd/specs/google-tool-loop-guards.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1-2h)
**Depends-on**: TASK-6362, TASK-6366
**Assigned-to**: agent:sdd-fix:e88eaf91
**Discovered-from**: `issue:c845211246b8`

---

## Context

`issue:c845211246b8` (minor bug, from `spec:FEAT-1013`, filed by the FEAT-1013 worker's review round):
`classify_tool_outcome` (`packages/ai-parrot/src/parrot/clients/tool_loop_guard.py`) unwraps `ToolResult.result`
for every non-error status, and `AbstractClient._execute_tool` (`base.py`) calls `guard.record_outcome` before its
`authorization_required` branch. A `ToolResult(status="authorization_required", result=None)` is therefore classed
`empty`: its signature is cached, so the retry after the user connects the account is refused as
`duplicate_blocked`, and it raises the tool's consecutive-failure streak toward exhaustion.

Owner decision (issue text): record it as neutral.

---

## Scope

- `tool_loop_guard.py`: a module constant `_NEUTRAL_TOOL_STATUSES = frozenset({"authorization_required"})`.
  `classify_tool_outcome` returns `(False, False, <status>)` for a `ToolResult` whose status is in it, before the
  unwrap. `record_outcome` neither caches the signature nor changes the streak (no increment, no reset) for a
  neutral outcome; the decision is still appended to the round.
- Regression tests in the two existing guard test files.
- One gotcha bullet in `wiki/clients/tool-loop-guards.md`.

**NOT in scope**: `base.py` (the record-then-branch order in `_execute_tool` stays; the classifier owns the rule);
the needs-auth message; dict results carrying a `status` key (only `ToolResult` statuses are neutral);
`issue:aa43b17797fc` (double logging of refusals).

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` | MODIFY |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` | MODIFY |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py` | MODIFY |
| `wiki/clients/tool-loop-guards.md` | MODIFY |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig, classify_tool_outcome  # tool_loop_guard.py
from parrot.tools.abstract import ToolResult  # abstract.py:391 — fields success, status, result, error, metadata
from parrot.tools.manager import ToolDefinition, ToolManager  # used by test_tool_loop_guard_wiring.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/clients/tool_loop_guard.py (feature tip 238a02d5ee)
def classify_tool_outcome(result: Any) -> Tuple[bool, bool, str]:  # line 64
class ToolLoopGuard:
    def check_blocked(self, tool_name: str, args: Mapping[str, Any]) -> Optional[Dict[str, Any]]:  # line 140
    def record_outcome(self, tool_name, args, result, *, was_blocked: bool = False) -> ToolGuardDecision:  # line 174
        # `elif not was_blocked: consecutive = 0` resets the streak on a non-failure

# packages/ai-parrot/src/parrot/clients/base.py
_NEEDS_AUTH_TOOL_MESSAGE  # line 117: "The user must connect their {provider} account before this tool can run. ..."
async def _execute_tool(self, tool_name, parameters, tool_context=None) -> Any:  # line 1850
    # line 1908 guard.record_outcome(tool_name, parameters, result); line 1916 authorization_required branch
```

### Does NOT Exist
- ~~A "neutral" field on `ToolGuardDecision`~~ — the reason string carries it.
- ~~`ToolResult.status` enum~~ — it is a free `str`.

---

## Acceptance Criteria

- [x] `classify_tool_outcome(ToolResult(status="authorization_required", result=None))` returns `(False, False, "authorization_required")`
- [x] A neutral outcome leaves the tool's consecutive-failure count unchanged (not raised, not reset) and is never refused as a duplicate
- [x] Through `_execute_tool`, three identical `authorization_required` calls all dispatch and each returns the needs-auth message
- [x] Both new tests fail on the feature tip without the fix
- [x] `ruff check` clean on the changed files; techwiki check passes

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_tool_loop_guard.py packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py -q`

Run with every `packages/*/src` of the worktree on `PYTHONPATH`.

---

## Test Specification

- `test_tool_loop_guard.py::test_authorization_required_is_neutral` — classifier result; after two empties, the
  neutral decision keeps `consecutive_failures == 2`, is not exhausted, the call is not blocked, and one more empty
  call exhausts the tool (threshold 3).
- `test_tool_loop_guard_wiring.py::test_execute_tool_authorization_required_is_not_a_failure` — threshold 2, three
  identical calls to a tool returning `authorization_required`: three dispatches, three needs-auth strings.

---

## Agent Instructions

Implemented by `/sdd-fix issue:c845211246b8` in a baseline tree at the FEAT-1013 tip, then fast-forwarded into
`.parrot/worktrees/feat-FEAT-1013-google-tool-loop-guards`.

---

## Completion Note

**Completed by**: agent:sdd-fix:e88eaf91 (`/sdd-fix issue:c845211246b8`)
**Date**: 2026-12-11
**Notes**:

Implementation commit `35c57e557a`, built in a baseline tree at the feature tip `238a02d5ee` and fast-forwarded
into the feature worktree.

- `classify_tool_outcome` returns `(False, False, "authorization_required")` before the `.result` unwrap;
  `record_outcome` skips the streak reset for a neutral reason. Non-failures already skip the signature cache.
- Mutation checks: with the old `tool_loop_guard.py` both new tests fail (the wiring test sees `duplicate_blocked`
  on the second call). With the classifier change alone and the old reset line, the unit test fails
  (`consecutive_failures` drops to 0), so the "unchanged streak" half is pinned.
- Feature test contract (6 files): 89 passed, 1 failed. The failure, `test_tool_loop_capability.py::
  test_flag_matches_resolved_ask[gemini]`, also fails on the unmodified tip; the FEAT-1013 worker reported it as
  failing on the base branch too.
- `ruff check` and `black --check -l 120` clean on the three Python files;
  `parrot sdd techwiki check --spec sdd/specs/google-tool-loop-guards.spec.md` → `Docs: required — ok`.
