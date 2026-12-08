# TASK-6212: Engine admission and warnings for standard tasks on strong seats

**Feature**: FEAT-987 — Strong models are strong-only in the sdd-coder roster
**Spec**: `sdd/specs/strong-only-seats.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6210, TASK-6211
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3. TASK-6211 made the planner exclude strong seats from `standard` tasks. The engine has its own
admission checks at dispatch time, and the two must agree: otherwise a retry or a stale plan can still put a
standard task on a strong seat. This task adds the standard-task checks and the reporting.

---

## Scope

**Ladder**: R7 · reuses the `plan` block branch (`sdd_coder/engine.py:2077`), `_eligible_retry_labels` (`:2296`), `_run_attempt` admission (`:3951`), `prepare_native` (`:2504`), `_roster_warnings` (`sdd_coder/pool.py:299`) · est. 40 LOC

- `plan()`: an empty eligible set for a `standard` task emits code `standard_seat_unavailable`.
- `_eligible_retry_labels()`: restrict standard tasks to plain seats when `strong_models` is non-empty.
- `_run_attempt()`: refuse a `standard` task on a strong seat with `standard_seat_unavailable`.
- `prepare_native()`: the same refusal for a native strong seat, before `manager.create()`.
- `ExecutionPool._roster_warnings()`: warn when `strong_models` is non-empty and no seat is plain.
- Tests for each of the five.

**NOT in scope**: `roster.py` (TASK-6211); the error-code sets (TASK-6210); the existing inline `strong_keys`
checks at `engine.py:3952` and `:4115`, which stay as they are; `ChunkAssigner`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | four admission / reporting sites |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py` | MODIFY | one more roster warning |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` | MODIFY | plan, retry and admission tests |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py` | MODIFY | warning tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# engine.py:135 — extend this existing import with is_strong_seat (created by TASK-6211)
from parrot.flows.dev_loop.sdd_coder.roster import ChunkAssigner, RosterProbe, available_seats, eligible_seats
# pool.py:28 — extend this existing import with is_strong_seat
from parrot.flows.dev_loop.sdd_coder.roster import ChunkAssigner, eligible_seats
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py   (after TASK-6211)
def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
class CoderFailure(Exception):                                   # line 174
    def __init__(self, code: str, message: str, **details: Any) -> None

class SddCoderEngine:                                            # line 492
    # self.roster: RosterConfig ; self.roster.complexity: ComplexityPolicy
    async def plan(...)                                          # line 1972
        # line 2077:
        #     eligible = eligible_seats(assessment, seats, self.roster.complexity)
        #     if eligible: ...
        #     else:
        #         blocked_task_ids.add(task_ref.id)
        #         routing_blocks.append(
        #             ComplexityBlock(
        #                 task_id=task_ref.id,
        #                 assessment_id=assessment.assessment_id,
        #                 code="complex_model_unavailable",                      # line 2091
        #                 message=f"No eligible seats available for {assessment.classification} task {task_ref.id}",
        #                 details={"classification": ..., "required_models": [...]},
        #             )
        #         )
    async def _eligible_retry_labels(self, ctx, task, *, execution_id=None) -> Optional[Set[str]]   # line 2296
        # line 2321:
        #     if assessment.classification not in ("complex", "unknown"):
        #         return None
        #     seats = self._executions[execution_id]._seats if execution_id in self._executions else self.seats
        #     return {s.label for s in eligible_seats(assessment, seats, self.roster.complexity)}
    async def prepare_native(...)                                # line 2504
        # seat = next(seat for seat in self.roster.seats if seat.label == planned.seat_label)
        # if assessment.classification in ("complex", "unknown"):
        #     ...
        #     model = seat.model
        # else:
        #     model = seat.model or "haiku"                      # line 2549
    async def _run_attempt(...)                                  # line 3824
        # line 3951:
        #     if assessment is not None and assessment.classification in ("complex", "unknown"):
        #         strong_keys = {(sm.backend, sm.model) for sm in self.roster.complexity.strong_models}
        #         if (seat.backend, seat.model or "") not in strong_keys:
        #             raise CoderFailure("complex_model_unavailable", ..., task_id=task.task_id)

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py
class ExecutionPool:                                             # line 91
    def _roster_warnings(self) -> List[str]:                     # line 299
        if not self._complexity.strong_models:
            return ["Roster has no strong models; every complex/unknown task will block at admission."]
        restricted_assessment = ComplexityAssessment.model_construct(classification="complex")
        restricted_seats = eligible_seats(restricted_assessment, self._seats, self._complexity)
        retry_capable_seats = [seat for seat in restricted_seats if seat.kind != "native"]
        if len(retry_capable_seats) < 2:
            return ["Roster has fewer than two MCP retry-capable strong seats; a failed complex/unknown "
                    "attempt has no MCP seat to retry on."]
        return []

# tests
# test_engine_dispatch.py: class TestComplexityDispatchAdmission (line 656), _force_classification (line 647),
#   fixtures git_sandbox_feature (conftest.py:141) and noop_probe (test_engine_dispatch.py:122)
# test_execution_pool_integration.py: helper _pool_for_roster_warning(tmp_path, roster) and the existing
#   roster-warning tests around lines 1404-1445
```

### Does NOT Exist
- ~~`SddCoderEngine._is_strong()`~~, ~~`SddCoderEngine._admit_standard()`~~ — no such helpers; call
  `is_strong_seat` inline. Do not add engine methods.
- ~~`RosterSeat.strong_only`~~ — not an attribute.
- ~~a `standard_model_unavailable` code~~ — the code is `standard_seat_unavailable` (TASK-6210).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.plan",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool._roster_warnings",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#is_strong_seat"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `_eligible_retry_labels` returns `None` for "unrestricted". Return a label set for a standard task **only** when
  `self.roster.complexity.strong_models` is non-empty; otherwise keep returning `None` (spec AC3).
- Both admission refusals must run before any worktree or dispatcher is created, like the complex checks next to
  them.
- Existing warning tests assert `roster_warnings == [...]` with exactly one entry for rosters that have plain
  seats; the new warning must not appear for them.

---

## Implementation Blueprint

### Steps (in order)
1. Extend the two `roster` imports with `is_strong_seat` — *why*: the only new name this task uses.
2. `plan()`: choose the block code by classification — *why*: a standard task blocked for lack of a plain seat is
   not a "complex model unavailable" condition.
3. `_eligible_retry_labels()`: restrict standard retries — *why*: `None` lets the retry ladder pick any seat,
   including a strong one.
4. `_run_attempt()` and `prepare_native()`: refuse standard on a strong seat — *why*: defends against a plan /
   seat mismatch, same role as the complex check beside each.
5. `_roster_warnings()`: add the "only strong seats" advisory.
6. Add the tests.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '                            code="complex_model_unavailable",' engine.py)
# REPLACE that line (engine.py:2091, inside plan()'s ComplexityBlock) WITH
                            code=(
                                "standard_seat_unavailable"
                                if assessment.classification == "standard"
                                else "complex_model_unavailable"
                            ),
```

```python
# occurrences: 1 (verified: grep -c '        if assessment.classification not in ("complex", "unknown"):' engine.py)
# REPLACE the two lines at engine.py:2321-2322
#         if assessment.classification not in ("complex", "unknown"):
#             return None
# WITH
        if assessment.classification not in ("complex", "unknown") and not self.roster.complexity.strong_models:
            return None
```

```python
# occurrences: 1 (verified: grep -c '            model = seat.model or "haiku"' engine.py)
# BEFORE — insert above `            model = seat.model or "haiku"` (verified: engine.py:2549), inside the `else:` branch
            if is_strong_seat(seat, self.roster.complexity):
                raise CoderFailure(
                    "standard_seat_unavailable",
                    f"native seat {seat.label!r} is a strong seat and cannot serve standard task {task_id}",
                    task_id=task_id,
                    assessment_id=assessment_id,
                )
```

```python
# occurrences: 1 (verified: grep -c '            if assessment is not None and assessment.classification in ("complex", "unknown"):' engine.py)
# AFTER the whole `if assessment is not None and assessment.classification in ("complex", "unknown"):` block
#   (engine.py:3951-3959, ends with the closing `)` of its `raise CoderFailure(`), at the same indentation as that `if`:
            if (
                assessment is not None
                and assessment.classification == "standard"
                and is_strong_seat(seat, self.roster.complexity)
            ):
                raise CoderFailure(
                    "standard_seat_unavailable",
                    f"seat {seat.label!r} (backend={seat.backend!r}, model={seat.model!r}) is a strong seat "
                    f"and cannot serve standard task {task.task_id}",
                    task_id=task.task_id,
                )
```
**Why this shape**: each edit sits next to the complex-task check it mirrors, so planner and dispatch stay in
step. In `plan()`, also FILL IN the block's `message` / `details` if the existing text reads wrongly for a
standard task: keep `"classification"` in `details`; `"required_models"` may stay.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    def _roster_warnings(self) -> List\[str\]:' pool.py)
# REPLACE the body after the `if not self._complexity.strong_models:` early return (keep that return) WITH
        warnings: List[str] = []
        restricted_assessment = ComplexityAssessment.model_construct(classification="complex")
        restricted_seats = eligible_seats(restricted_assessment, self._seats, self._complexity)
        retry_capable_seats = [seat for seat in restricted_seats if seat.kind != "native"]
        if len(retry_capable_seats) < 2:
            warnings.append(
                "Roster has fewer than two MCP retry-capable strong seats; a failed complex/unknown "
                "attempt has no MCP seat to retry on."
            )
        if not any(not is_strong_seat(seat, self._complexity) for seat in self._seats):
            warnings.append("Roster has only strong seats; every standard task will block at admission.")
        return warnings
```
**Why**: the empty-`strong_models` early return stays because in that case no seat is strong. The existing
message text is unchanged, so the current warning tests keep passing.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` (MODIFY)
```python
# Add to class TestComplexityDispatchAdmission (line 656). Follow the engine/roster construction the
# neighbouring tests in that class use.
    async def test_plan_blocks_standard_when_only_strong_seats(self, git_sandbox_feature, noop_probe):
        """FEAT-987 AC6: a standard task with no plain seat gets standard_seat_unavailable."""
        # FILL IN: roster where every seat is strong; plan; assert the routing block for the standard task has
        #   code == "standard_seat_unavailable" and that no chunk contains the task. Bounded by spec AC6.

    async def test_plan_never_assigns_standard_to_strong_seat(self, git_sandbox_feature, noop_probe):
        """FEAT-987 AC5: in a mixed roster a standard task lands on a plain seat."""
        # FILL IN: one strong seat + one plain seat; plan; assert every planned standard task's seat_label is
        #   the plain seat's label. Bounded by spec AC5.

    async def test_retry_labels_standard_excludes_strong_seats(self, git_sandbox_feature, noop_probe):
        """FEAT-987 AC7: standard retries are restricted to plain seats; None without strong models."""
        # FILL IN: call engine._eligible_retry_labels for a planned standard task (a) with strong_models set ->
        #   the returned set equals the plain seat labels; (b) with an empty ComplexityPolicy -> None.

    async def test_run_attempt_refuses_standard_on_strong_seat(self, git_sandbox_feature, noop_probe):
        """FEAT-987 AC8: dispatch admission refuses a standard task on a strong seat."""
        # FILL IN: plan a task as complex on the strong seat, then use _force_classification(plan, task_id,
        #   "standard") on the cached plan (the mirror of what the two FEAT-588 tests do) and dispatch; assert the
        #   recorded error class / CoderFailure code is "standard_seat_unavailable" and no sub-worktree was created.

    async def test_prepare_native_refuses_standard_on_strong_seat(self, git_sandbox_feature, noop_probe):
        """FEAT-987 AC8: native preparation refuses a standard task on a native strong seat."""
        # FILL IN: same idea with a native strong seat and engine.prepare_native(...); assert CoderFailure with
        #   code "standard_seat_unavailable" is raised before any worktree is allocated.
```

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py` (MODIFY)
```python
# Add next to `test_two_mcp_strong_seats_produce_no_warning` (around line 1430), reusing `_pool_for_roster_warning`.
def test_only_strong_seats_produce_standard_warning(tmp_path: Path) -> None:
    """FEAT-987 AC9: a roster with no plain seat warns that standard tasks will block."""
    # FILL IN: build a roster of two MCP strong seats and NO plain seat, the way the neighbouring test builds
    #   its roster; assert "Roster has only strong seats; every standard task will block at admission." is in
    #   view().roster_warnings.


def test_plain_seat_suppresses_standard_warning(tmp_path: Path) -> None:
    """FEAT-987 AC9: one plain seat is enough to suppress the warning."""
    # FILL IN: same roster plus one plain seat; assert the message is NOT in view().roster_warnings.
```
**Why**: `test_two_mcp_strong_seats_produce_no_warning` asserts `roster_warnings == []`. Read its roster first: if
it contains no plain seat it now gets the new warning, so add a plain seat to that roster (the test is about the
retry warning, not about standard capacity) rather than changing its assertion.

### FILL IN checklist
- [ ] `engine.py::plan` block `message` — wording for a standard task; bounded by "keep `classification` in details".
- [ ] `test_engine_dispatch.py` — five test bodies; bounded by spec AC5–AC8.
- [ ] `test_execution_pool_integration.py` — two test bodies; bounded by spec AC9.
- [ ] `test_two_mcp_strong_seats_produce_no_warning` — add a plain seat if its roster has none.

---

## Acceptance Criteria

- [ ] `plan()` never assigns a `standard` task to a strong seat, and blocks it with `standard_seat_unavailable`
      when no plain seat is available while a `complex` task in the same wave is still planned (spec AC5, AC6).
- [ ] A failed `standard` attempt is never retried on a strong seat (spec AC7).
- [ ] `_run_attempt` and `prepare_native` refuse a `standard` task on a strong seat before allocating a worktree
      (spec AC8).
- [ ] The "only strong seats" warning appears exactly when `strong_models` is non-empty and no seat is plain
      (spec AC9).
- [ ] With an empty `strong_models`, `_eligible_retry_labels` still returns `None` for standard tasks (spec AC3).
- [ ] Both validation commands pass; `ruff check` is clean on the four files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py -q`

---

## Test Specification

The seven test stubs in the blueprint; each must contain real assertions.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug strong-only-seats --feature-id FEAT-987`).
2. Confirm TASK-6210 and TASK-6211 are `done` in `sdd/tasks/index/strong-only-seats.json`.
3. Verify the Codebase Contract: re-run each `grep -c` in the blueprint; line numbers may have moved.
4. Implement from the blueprint; complete every FILL IN marker.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
6. Commit only the files this task lists.

---

## Completion Note


- Task: TASK-6212
- Feature: strong-only-seats
- Implementation SHA: c0cba4df394e19be68f784f77ff213a1e328547e
- Closed at (UTC): 2026-12-08T01:16:53+00:00
- Fix commits: c0cba4df394e19be68f784f77ff213a1e328547e

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:63bfb5e490567929968022fb (stale docstring/comment, fixed in c0cba4df39) |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 2 (attempt 1 on kimi-k3 failed: model not found, 404) · Duration: 444.3s · Tokens: 155062/26273 |
