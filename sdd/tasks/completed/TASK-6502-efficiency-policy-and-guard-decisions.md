# TASK-6502: ToolEfficiencyPolicy, request efficiency state and should_synthesize

**Feature**: FEAT-1036 — Adaptive Tool Execution Efficiency
**Spec**: `sdd/specs/adaptive-tool-execution-efficiency.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Every other task in FEAT-1036 builds on this one (spec §2 "Overview", §3 Module 1 and Module 2). The per-request
`ToolLoopGuard` (FEAT-1013) is already bound to every guarded client call through a ContextVar, and a guard
already bound in the caller's context is reused instead of being replaced (`tool_loop_guard_entry._guard_for`).
FEAT-1036 uses that guard instance to hold the request-local efficiency state: the validated policy, the
effective round ceiling, the trusted coverage callback, the bounded success memo and the current round's trusted
results. That way no shared client or manager field changes (spec §3 M2 "Bind without changing shared client fields").

Both M1 and M2 edit `clients/tool_loop_guard.py` (spec "Worktree Strategy → Shared files"). This task makes
every edit to that file, so later tasks only consume what it adds.

---

## Scope

**Ladder**: R7 · reuses ToolLoopGuard.record_outcome (tool_loop_guard.py:182) and PromptLayer (layers.py:56) · est. 120 LOC (M1 policy) + the guard part of M2's 175 LOC

- Add the public `ToolEfficiencyPolicy` Pydantic v2 model: frozen, `extra="forbid"`, `mode: Literal["fast","balanced","thorough"]="balanced"`, `max_tool_rounds: int | None` (1–50 when supplied), `prefer_specialized_tools: bool = True`.
- Add a private profile map: `fast` 2, `balanced` 5, `thorough` 10 rounds, and the private helper `_policy_round_target(policy)`. A positive `max_tool_rounds` overrides the profile.
- Add the private request state `_EfficiencyState` (dataclass) and its attachment to a `ToolLoopGuard`: `_attach_efficiency(policy, *, max_rounds, coverage)`.
- Add a bounded success memo on the state: at most 16 entries, each a deep-copied `ToolResult` whose `result` serializes to at most 32 KiB of JSON. An oversized or unserializable value is not stored. Expose it as `_memo_get(key)`, `_memo_put(key, result) -> bool` and `_memo_invalidate()`.
- Add per-round trusted-result recording: `_record_round_result(tool, result)` and `_close_efficiency_round() -> tuple[bool, bool]`, which returns `(complete, pending_required)` and clears the round.
- Add the public `ToolLoopGuard.should_synthesize(*, round_number, complete, pending_required) -> bool`.
- Add a module-private ContextVar exposing the active efficiency guard to `ToolManager`: `_bind_active_guard(guard) -> Token`, `_reset_active_guard(token)` and `_active_efficiency_guard() -> Optional[ToolLoopGuard]`.
- Write the guard-level unit tests in `test_tool_loop_guard.py`.

**NOT in scope**: tool flags on `AbstractTool` and the ToolManager memo lookup (TASK-6503); the prompt layer and bot settings (TASK-6504); any client loop change (TASK-6506).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` | MODIFY | Policy model, request efficiency state, memo, round coverage, `should_synthesize`, active-guard ContextVar |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` | MODIFY | Policy validation, memo bounds, round coverage and `should_synthesize` tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig  # verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:27,121
from parrot.tools.abstract import ToolResult  # verified: packages/ai-parrot/src/parrot/tools/abstract.py:392 (already imported at tool_loop_guard.py:19)
# Already imported at the top of tool_loop_guard.py (lines 8-19): functools, inspect, json, logging, dataclass,
# Any, Callable, Dict, List, Literal, Mapping, Optional, Sequence, Set, Tuple, BaseModel, ConfigDict, Field.
# NEW stdlib imports this task adds: `import copy`, `from collections import OrderedDict`,
# `from contextvars import ContextVar, Token`, `from dataclasses import field`, `from pydantic import field_validator`.
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/clients/tool_loop_guard.py
class ToolLoopGuardConfig(BaseModel):  # line 27 — model_config = ConfigDict(extra="forbid")
class ToolLoopGuard:  # line 121
    def __init__(self, config: Optional[ToolLoopGuardConfig] = None) -> None:  # line 124; last line `self._round: List[ToolGuardDecision] = []` at 132
    @property
    def enabled(self) -> bool:  # line 135 — config.enabled and not self._suspended
    def drain_round_decisions(self) -> List[ToolGuardDecision]:  # line 229
    def should_halt_tools(self, round_decisions: Sequence[ToolGuardDecision]) -> bool:  # line 234
def canonical_call_signature(tool_name: str, args: Mapping[str, Any]) -> str:  # line 62
_NEUTRAL_TOOL_STATUSES: frozenset[str] = frozenset({"authorization_required"})  # line 23

# packages/ai-parrot/src/parrot/tools/abstract.py:392
class ToolResult(BaseModel):
    success: bool; status: str; result: Any; error: Optional[str]; metadata: Dict[str, Any]
    files: Optional[list]; images: Optional[list]
```

### Does NOT Exist
- ~~`ToolEfficiencyPolicy`~~: created here (`rg -n ToolEfficiencyPolicy packages/*/src` returns nothing today)
- ~~`ToolLoopGuard.should_synthesize`~~: created here
- ~~`ToolLoopGuard.policy` / `ToolLoopGuard.efficiency`~~: public attributes are not part of the design. The state lives in the private `_efficiency`.
- ~~`ToolLoopGuardConfig.max_tool_rounds`~~: the round ceiling is NOT a guard config field. It lives in `_EfficiencyState.max_rounds`.
- ~~`AbstractTool.result_sufficient_for_answer`~~: TASK-6503 adds it. Read it here only through `getattr(tool, "result_sufficient_for_answer", False)`.
- Never `import parrot.clients.base` in this module (module docstring: `base` imports this module).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/clients/tool_loop_guard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/clients/test_tool_loop_guard.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#ToolLoopGuard",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#ToolLoopGuardConfig",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#canonical_call_signature",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#ToolResult"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The guard stays a pure, synchronous state machine: no I/O and no awaits.
- A guard with no attached efficiency state, a disabled guard or a suspended guard behaves exactly as before. `should_synthesize` returns False, `_memo_get` returns None and `_close_efficiency_round` returns `(False, False)`. AC1 requires that disabled paths be byte-identical.
- Coverage fails closed: a coverage callback exception, a missing callback, an empty round or any non-trusted record means `complete=False`.
- Pending required work (`authorization_required`, `pending` status) always wins over completion and over the ceiling (AC2: approvals are never skipped).

### References in Codebase
- `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:229` — `drain_round_decisions` is the per-round drain pattern to mirror.

---

## Implementation Blueprint

### Steps (in order)
1. Add the new stdlib/pydantic imports — *why*: the memo needs `OrderedDict`/`copy`, and the active-guard handoff needs `ContextVar`.
2. Add `ToolEfficiencyPolicy`, `_PROFILE_ROUNDS` and `_policy_round_target` below `ToolLoopGuardConfig`. *Why*: TASK-6504 imports the policy from here (spec §3 M1 skeleton places it in `clients/tool_loop_guard.py`).
3. Add `_EfficiencyState` and the memo size constants, and initialize `self._efficiency = None` in `ToolLoopGuard.__init__`. *Why*: the state belongs to the request and is discarded with the guard.
4. Add the private methods and `should_synthesize` after `should_halt_tools`. *Why*: the client loops call them right after the existing halt check.
5. Add the active-guard ContextVar helpers at module level, after `take_round_decision`. *Why*: ToolManager cannot see the client's guard ContextVar.
6. Write the tests, then run the Validation Commands.

### `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` (MODIFY) — policy
```python
# occurrences: 1 (verified: grep -c '    extra_loop_hint: Optional[str] = Field(default=None, description="Domain-specific suffix for notes and prompts.")' tool_loop_guard.py)
# AFTER — insert below that line (verified: tool_loop_guard.py:44), i.e. after ToolLoopGuardConfig


_PROFILE_ROUNDS: Dict[str, int] = {"fast": 2, "balanced": 5, "thorough": 10}
_MEMO_MAX_ENTRIES = 16
_MEMO_MAX_BYTES = 32 * 1024


class ToolEfficiencyPolicy(BaseModel):
    """Validated, immutable tool-efficiency settings (FEAT-1036). Invalid settings fail at configuration time."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["fast", "balanced", "thorough"] = "balanced"
    max_tool_rounds: Optional[int] = Field(default=None, ge=1, le=50)
    prefer_specialized_tools: bool = True


def _policy_round_target(policy: ToolEfficiencyPolicy) -> int:
    """Return the policy's round target: an explicit ``max_tool_rounds`` wins over the profile default."""
    return policy.max_tool_rounds if policy.max_tool_rounds is not None else _PROFILE_ROUNDS[policy.mode]


@dataclass
class _EfficiencyState:
    """Request-local efficiency state owned by one ToolLoopGuard; never shared between requests."""

    policy: ToolEfficiencyPolicy
    max_rounds: int
    coverage: Optional[Callable[[Sequence[Tuple[Any, ToolResult]]], bool]]
    memo: "OrderedDict[str, ToolResult]" = field(default_factory=OrderedDict)
    round_records: List[Tuple[Any, Optional[ToolResult]]] = field(default_factory=list)
```
**Why this shape**: the spec fixes the three fields and the 1–50 bound (§2 Data Models). `frozen=True` together with `extra="forbid"` means a caller can neither mutate the policy nor smuggle extra flags into it. Pydantic `Field(ge=1, le=50)` already rejects 0 and negative values, so no custom validator is needed.

### `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` (MODIFY) — guard state and decisions
```python
# occurrences: 1 (verified: grep -c '        self._round: List[ToolGuardDecision] = []' tool_loop_guard.py)
# AFTER — insert below that line (verified: tool_loop_guard.py:132)
        self._efficiency: Optional[_EfficiencyState] = None

# occurrences: 1 (verified: grep -c '    def should_halt_tools(self, round_decisions: Sequence[ToolGuardDecision]) -> bool:' tool_loop_guard.py)
# AFTER — insert as new methods directly after should_halt_tools' return statement (verified: tool_loop_guard.py:234-241)
    def _attach_efficiency(
        self,
        policy: ToolEfficiencyPolicy,
        *,
        max_rounds: int,
        coverage: Optional[Callable[[Sequence[Tuple[Any, ToolResult]]], bool]],
    ) -> None:
        """Attach request-local efficiency state; ``max_rounds`` is already the minimum of every ceiling."""
        self._efficiency = _EfficiencyState(policy=policy, max_rounds=max(1, max_rounds), coverage=coverage)

    def _memo_get(self, key: str) -> Optional[ToolResult]:
        """Return a deep copy of a stored successful read, or ``None`` (no state, disabled, or miss)."""
        # FILL IN: return None unless self.enabled and self._efficiency; deep-copy on hit (model_copy(deep=True)) — bounded by AC3

    def _memo_put(self, key: str, result: ToolResult) -> bool:
        """Store a qualifying result; return ``False`` when it is not stored (unsafe, oversized or unserializable)."""
        # FILL IN: require success and status == "success" and error is None and no files/images; json.dumps(result.result)
        #          without default= (TypeError/ValueError -> False); reject > _MEMO_MAX_BYTES; evict oldest beyond
        #          _MEMO_MAX_ENTRIES — bounded by spec §2 Data Models (16 entries, 32 KiB safe JSON)

    def _memo_invalidate(self) -> None:
        """Drop every stored read (a mutation, manifest or scope change happened)."""
        if self._efficiency is not None:
            self._efficiency.memo.clear()

    def _record_round_result(self, tool: Any, result: Any) -> None:
        """Record one dispatch of the current round; a non-ToolResult is recorded as untrusted (``None``)."""
        if self._efficiency is not None:
            self._efficiency.round_records.append((tool, result if isinstance(result, ToolResult) else None))

    def _close_efficiency_round(self) -> Tuple[bool, bool]:
        """Return ``(complete, pending_required)`` for the round just executed and start a new round."""
        # FILL IN: drain round_records; pending_required = any record whose status is in
        #          _NEUTRAL_TOOL_STATUSES or == "pending"; complete only when not pending, every record is a trusted
        #          success, at least one record's tool has getattr(tool, "result_sufficient_for_answer", False) is True,
        #          and coverage(records) returns True. Catch coverage exceptions -> False and log at debug.
        #          Fail closed on anything else — bounded by AC4 and the `synthesis-after-coverage` decision

    def should_synthesize(self, *, round_number: int, complete: bool, pending_required: bool) -> bool:
        """Return ``True`` when tools must be disabled for one final synthesis generation.

        Honors stricter ceilings and pending actions. Never converts a refusal or a pending approval into success.
        """
        if not self.enabled or self._efficiency is None or pending_required:
            return False
        return complete or round_number >= self._efficiency.max_rounds
```
**Why**: `should_synthesize` follows the skeleton exactly. A pending action blocks both completion and the ceiling, so the client's own `max_iterations` remains the last resort (spec §2: "Preserve pause and resume behavior"). The memo stores deep copies, which keeps a stored result immutable even if a caller later mutates the object it received.

### `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` (MODIFY) — active-guard handoff
```python
# occurrences: 1 (verified: grep -c 'def tool_loop_guard_entry(method: Callable) -> Callable:' tool_loop_guard.py)
# BEFORE — insert directly above `def tool_loop_guard_entry(method: Callable) -> Callable:` (verified: tool_loop_guard.py:341)
_ACTIVE_EFFICIENCY_GUARD: ContextVar[Optional["ToolLoopGuard"]] = ContextVar(
    "parrot_active_efficiency_guard", default=None
)


def _bind_active_guard(guard: Optional[ToolLoopGuard]) -> Token:
    """Expose ``guard`` to ToolManager for one dispatch; return the reset token."""
    return _ACTIVE_EFFICIENCY_GUARD.set(guard)


def _reset_active_guard(token: Token) -> None:
    """Restore the previous active guard; tolerate a token from another context."""
    # FILL IN: _ACTIVE_EFFICIENCY_GUARD.reset(token); on ValueError set token.old_value (Token.MISSING -> None),
    #          mirroring AbstractClient.reset_tool_loop_guard (clients/base.py:1945) — bounded by AC3 (no state sharing)


def _active_efficiency_guard() -> Optional[ToolLoopGuard]:
    """Return the guard of the current dispatch only when it carries enabled efficiency state."""
    guard = _ACTIVE_EFFICIENCY_GUARD.get()
    if guard is None or not guard.enabled or guard._efficiency is None:
        return None
    return guard
```
**Why**: ToolManager is shared between requests and cannot import the client. A per-dispatch ContextVar is the only request-local handoff that does not change the shared `execute_tool` signature.

### `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_config_validation_bounds_and_extra_forbid() -> None:' test_tool_loop_guard.py)
# Add to the existing `from parrot.clients.tool_loop_guard import (...)` block: ToolEfficiencyPolicy
# APPEND at end of file:


def test_policy_profiles_and_limits() -> None:
    """Profiles map to 2/5/10 rounds, explicit max wins, invalid limits and extra keys are rejected."""
    # FILL IN: assert _policy_round_target for each mode; ValidationError for 0, 51, extra key; frozen mutation raises


def test_should_synthesize_requires_trusted_coverage() -> None:
    """Disabled/unattached guards never synthesize; pending wins; complete or ceiling triggers synthesis."""
    # FILL IN: guard without state -> False; attach max_rounds=2; complete -> True; pending_required -> False;
    #          round 2 at ceiling -> True; suspended guard -> False — AC2, AC4


def test_close_round_fails_closed() -> None:
    """Missing coverage, raising coverage, untrusted record or no sufficient tool all yield complete=False."""
    # FILL IN — AC4 (compound/ambiguous requests cannot stop prematurely)


def test_success_memo_bounds_and_copies() -> None:
    """Memo keeps 16 entries, rejects >32 KiB / unserializable / file results, and returns deep copies."""
    # FILL IN — spec §2 Data Models
```

### FILL IN checklist
- [ ] `_memo_get` / `_memo_put` — qualification and bounds; bounded by spec §2 Data Models and AC3
- [ ] `_close_efficiency_round` — fail-closed coverage; bounded by AC4
- [ ] `_reset_active_guard` — cross-context reset; bounded by AC3
- [ ] four test bodies

---

## Acceptance Criteria

- [ ] `ToolEfficiencyPolicy` validates profiles, the 1–50 limit and forbids extras; it is frozen.
- [ ] A guard without efficiency state is unchanged: every existing test in `test_tool_loop_guard.py` still passes (AC1/AC6).
- [ ] `should_synthesize` honors pending work, completion and the ceiling (AC2, AC4).
- [ ] The memo enforces the 16-entry and 32 KiB bounds and returns copies (AC3).
- [ ] `ruff check packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` is clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_tool_loop_guard.py -q`

---

## Test Specification

See the test stubs in the blueprint above. Use `ToolResult(success=True, status="success", result={...})` and a `SimpleNamespace(name="t", result_sufficient_for_answer=True)` stand-in for tools: the flag on `AbstractTool` arrives in TASK-6503.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug adaptive-tool-execution-efficiency --feature-id FEAT-1036`).
2. Read the spec. Verify the Codebase Contract. Set this task `in-progress` in `sdd/tasks/index/adaptive-tool-execution-efficiency.json`.
3. Implement from the blueprint, complete every `FILL IN`, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; close with `parrot sdd task close TASK-6502 adaptive-tool-execution-efficiency verified`; fill in the Completion Note.

---

## Completion Note


- Task: TASK-6502
- Feature: adaptive-tool-execution-efficiency
- Implementation SHA: ebf6b9b5db4c6a80fe9748693b42546379a2c5d1
- Closed at (UTC): 2026-12-16T02:35:16+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 190.5s · Tokens: 711767 in / 8174 out |
