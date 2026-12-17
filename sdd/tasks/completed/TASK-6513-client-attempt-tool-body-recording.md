# TASK-6513: Provider-attempt and tool-body recording hooks

**Feature**: FEAT-1037 — Agent Turn Performance Metrics
**Spec**: `sdd/specs/agent-turn-performance-metrics.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6509
**Assigned-to**: unassigned

---

## Context

Spec §2 ("Record direct counters at execution boundaries … Measure tool bodies at the existing
execution observer boundary. Distinguish refusals, cached replies and attempted dispatch from
actual work") and §3 Module 3. Adds the two narrow recording entry points that providers and the
ToolManager call: `AbstractClient._record_provider_attempt` and `ToolManager._record_tool_execution`.
Google-specific send-site wiring is TASK-6514.

---

## Scope

**Ladder**: R7 · reuses round emission `_emit_round_event` (`clients/base.py:782`) and the tool body boundary `ToolManager._observed` (`tools/manager.py:1917`) · est. 60 LOC (M3 base share)

- `AbstractClient._record_provider_attempt(*, role, elapsed_ms, retry)`: no-op when no recorder is
  active; `role` ∈ {`primary`, `auxiliary`, `repair`} (unknown role → `mark_partial`, nothing counted).
  `primary`: `provider_attempts += 1`, `llm_duration_ms += elapsed_ms`, `retries += 1` if `retry`.
  `auxiliary` → `auxiliary_calls += 1`; `repair` → `repair_calls += 1` (both still add to `llm_duration_ms`).
  It NEVER changes `llm_rounds`/`tool_rounds` — those are counted at round boundaries (TASK-6514).
- `ToolManager._record_tool_execution(*, elapsed_ms, failed)`: `tool_calls += 1`,
  `tool_duration_ms += elapsed_ms`, `tool_failures += 1` if failed. Called ONLY from `_observed`
  (the single place a tool body runs, after every guard) — a refused dispatch never records a body.
- In `ToolManager._observed`: count `tool_dispatches += 1` on entry; time the body call; record in
  a `finally` (cancellation counts as failed, then re-raises). Never inspect parameters/results.
- Add `test_provider_roles` cases to `test_emit_round_event.py` for the base hook, including:
  token totals / `ClientRoundEvent` unchanged with the recorder active.

**NOT in scope**: Google send sites (TASK-6514); other providers (spec §7 Known Shortcut — they
contribute what they can prove; unknown stays null).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `_record_provider_attempt` |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `_record_tool_execution` + `_observed` timing |
| `packages/ai-parrot/tests/unit/clients/test_emit_round_event.py` | MODIFY | `test_provider_roles` base cases |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.base import AbstractClient  # verified: packages/ai-parrot/src/parrot/clients/base.py:356
from parrot.tools.manager import ToolManager  # verified: packages/ai-parrot/src/parrot/tools/manager.py:304
from parrot.core.events.lifecycle.events import ClientRoundEvent  # verified: test_emit_round_event.py:13
from parrot.observability.turn import current_turn_recorder, capture_turn_performance  # created by TASK-6509
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/clients/base.py
class AbstractClient(EventEmitterMixin, ABC):   # line 356
    def _emit_round_event(self, tc: "TraceContext", *, client_name: str, model: str, round_number: int, usage: "Optional[CompletionUsage]", raw_usage: "Optional[dict]", tool_calls: "Sequence[str]", duration_ms: float) -> None:  # line 782 (anchor '    def _emit_round_event(' occurrences: 1)

# packages/ai-parrot/src/parrot/tools/manager.py
class ToolManager(MCPToolManagerMixin):          # line 304
    async def _observed(self, observation: Optional["_Observation"], tool_name: str, call: Any, *, sync: bool = False, gated: bool = False) -> Any:  # line 1917 (anchor '    async def _observed(' occurrences: 1)
        # body: tracker = current_turn_tracker(); ...; observer begin; try: result = call() if sync else await call()
        # except CancelledError: ... raise; except BaseException as exc: ... raise; then observer.finish + capture_tool_attempt; return result
    async def execute_tool(self, tool_name: str, parameters: Dict[str, Any], permission_context=None, *, return_tool_result: bool = False, request_tools=None) -> Any:  # line 1993 (occurrences: 1) — NOT modified; refusals return before _observed

# packages/ai-parrot/tests/unit/clients/test_emit_round_event.py
def _make_stub_client():   # line 19 — stub AbstractClient subclass
class TestEmitRoundEvent:  # line 63 (occurrences: 1)
```

### Does NOT Exist
- ~~`_record_provider_attempt`~~, ~~`_record_tool_execution`~~ — not defined anywhere (verified `rg`).
- ~~`parrot.auth.retry_safety.current_turn_tracker` as the performance recorder~~ — it is the retry-safety tracker; leave its `mark_dispatch`/`mark_body_started` calls untouched and do not read it.
- ~~`ToolManager.execute_tool` recording a body~~ — refusals/policy denials return before `_observed`; do not record there.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/clients/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/clients/test_emit_round_event.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._emit_round_event",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._observed",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add `_record_provider_attempt` to `AbstractClient` — *why*: TASK-6514 and future providers call it.
2. Add `_record_tool_execution` and wire `_observed` — *why*: the only post-guard body boundary (AC4: refusals ≠ execution).
3. Tests — *why*: `test_provider_roles` (AC3/AC4) and unchanged token accounting.

### `packages/ai-parrot/src/parrot/clients/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    def _emit_round_event(' clients/base.py)
# BEFORE — insert above `    def _emit_round_event(` (verified: clients/base.py:782)
    _PROVIDER_ATTEMPT_ROLES = frozenset({"primary", "auxiliary", "repair"})

    def _record_provider_attempt(self, *, role: str, elapsed_ms: float, retry: bool) -> None:
        """Accept bounded role labels. # shortcut: exact Google chat coverage, expand after provider trace tests."""
        from parrot.observability.turn import current_turn_recorder

        recorder = current_turn_recorder()
        if recorder is None:
            return
        if role not in self._PROVIDER_ATTEMPT_ROLES:
            recorder.mark_partial()
            return
        recorder.add("llm_duration_ms", elapsed_ms)
        # FILL IN: primary -> provider_attempts (+ retries when retry); auxiliary -> auxiliary_calls;
        # repair -> repair_calls — bounded by spec §2 "A retry stays in the same logical generation" (never llm_rounds here)
```
**Why**: role-labelled counting keeps retries, repairs and auxiliary work distinct (AC4); the
lazy import keeps `clients/base.py`'s import graph unchanged and the disabled path at one ContextVar read.

### `packages/ai-parrot/src/parrot/tools/manager.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    async def _observed(' tools/manager.py) — line 1917
# (a) BEFORE `    async def _observed(` insert:
    def _record_tool_execution(self, *, elapsed_ms: float, failed: bool) -> None:
        """Record completed body timing only. Preserve execution exceptions and never inspect payloads."""
        from parrot.observability.turn import current_turn_recorder

        recorder = current_turn_recorder()
        if recorder is None:
            return
        recorder.add("tool_calls", 1)
        recorder.add("tool_duration_ms", elapsed_ms)
        if failed:
            recorder.add("tool_failures", 1)

# (b) inside _observed, around the existing body call:
#   - at entry (next to `tracker = current_turn_tracker()`): count tool_dispatches on the active recorder
#   - `_body_started = time.perf_counter()` immediately before `result = call() if sync else await call()`
#   - record in the existing except/normal paths:
#       CancelledError / BaseException -> self._record_tool_execution(elapsed_ms=..., failed=True) then re-raise unchanged
#       normal -> self._record_tool_execution(elapsed_ms=..., failed=False)
# FILL IN: place the three record calls so no existing statement order changes (observer.finish,
# capture_tool_attempt stay where they are); manager.py does NOT import `time` (verified: grep -cE '^import time' → 0) — add `import time` — bounded by AC4
```
**Why**: `_observed` is documented as "the ONLY place a tool body is invoked, and it sits after
every guard" — measuring there guarantees a denied operation never records a body (spec §2 table).
Note on `tool_dispatches`: the spec counts *attempted dispatch*; dispatches refused before
`_observed` are counted by TASK-6514's round wiring only if observable — otherwise they stay as
today (FILL IN: confirm with the `execute_tool` early returns whether to count dispatch at
`execute_tool` entry instead; keep refusals out of `tool_calls` either way).

### `packages/ai-parrot/tests/unit/clients/test_emit_round_event.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'class TestEmitRoundEvent:' test_emit_round_event.py)
# APPEND at end of file
from parrot.observability.turn import capture_turn_performance  # noqa: E402


class TestProviderRoles:
    """FEAT-1037 test_provider_roles — base hook semantics."""

    def test_disabled_is_noop(self):
        # FILL IN: no active recorder -> _record_provider_attempt does nothing, raises nothing
        ...

    def test_primary_retry_auxiliary_repair_are_distinct(self):
        # FILL IN: inside capture: primary, primary(retry=True), auxiliary, repair ->
        # provider_attempts 2, retries 1, auxiliary_calls 1, repair_calls 1, llm_rounds None
        ...

    def test_unknown_role_marks_partial(self):
        ...

    @pytest.mark.asyncio
    async def test_round_event_and_tokens_unchanged_with_recorder(self):
        # FILL IN: same assertions as the existing round-event test, but inside capture_turn_performance
        ...
```

### FILL IN checklist
- [ ] role → counter mapping — spec §2
- [ ] `_observed` record placement without reordering — AC4
- [ ] `tool_dispatches` counting point — spec §2 "attempted dispatch"
- [ ] test bodies (ToolManager refusal case may live here or be covered by TASK-6514's fixtures)

---

## Acceptance Criteria

- [ ] Retries, repairs, auxiliary and primary attempts counted distinctly (AC4)
- [ ] A refused tool call never increments `tool_calls` (AC4)
- [ ] Token totals and `ClientRoundEvent` unchanged (AC4)
- [ ] Disabled path: no recorder access beyond one ContextVar read (AC1)
- [ ] `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/clients/test_emit_round_event.py -q`

---

## Test Specification

See `TestProviderRoles` above.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6509 is `done`.
2. Verify the contract; mark in-progress in the per-spec index.
3. Implement; validate with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; `parrot sdd task close TASK-6513 agent-turn-performance-metrics verified`.

---

## Completion Note


- Task: TASK-6513
- Feature: agent-turn-performance-metrics
- Implementation SHA: a17c6bbbf7a47c24db1dbc6fcb4099ba4ca305bc
- Closed at (UTC): 2026-12-17T00:01:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
