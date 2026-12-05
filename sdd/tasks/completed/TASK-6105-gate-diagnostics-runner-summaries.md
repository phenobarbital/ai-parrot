# TASK-6105: Task-tier `validation_failed` diagnostics show runner summaries instead of "0 failure(s)"

**Feature**: FEAT-974 — sdd-coder engine fixes 6 (cancelled attempts are recorded; a runner error is not a silent test failure)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-6.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6103
**Assigned-to**: unassigned

**Discovered-from**: `issue:df61dfc19c1e`

---

## Context

Spec §1 Problem B and §2 Module 3. When the engine's task-tier gate returns a non-passed verdict, the
`validation_failed` `TaskResult` diagnostics show the verdict's notes when it has no failures, and otherwise
`"{n} failure(s)"`. A verdict with no failures and no notes therefore reads `task-tier validation failed: 0 failure(s)`,
which is what FEAT-917 / TASK-5792 hit (`issue:df61dfc19c1e`). TASK-6104 makes the kernel add a runner-error note.
This task makes the engine fall back to per-runner summaries when a verdict carries neither failures nor notes, for
example a verdict from an older kernel or another producer.

---

## Scope

- Add the private static method `SddCoderEngine._gate_diagnostics(verdict: ValidationVerdict) -> str` with the
  three-way choice of spec §2 Module 3:
  1. notes, when there are no failures;
  2. runner summaries, when there are no failures and no notes;
  3. the failure count otherwise.
- Use it for the `diagnostics=` of the task-tier gate's `validation_failed` `TaskResult` (`engine.py:3324-3328`).
- Add `test_noteless_failure_less_verdict_diagnostics_show_runner_summaries`.

**NOT in scope**:
- The kernel (`test_scope/`, TASK-6104).
- The cancellation path (TASK-6103).
- Other `validation_failed` producers (same-seat repair diagnostics at `engine.py:4526`).
- The retry ladder.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `_gate_diagnostics`; use it in the gate's TaskResult |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` | MODIFY | runners-only supervisor + one test |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `d7770aaab5`. TASK-6103 lands first and shifts `engine.py` line numbers below
> `_run_attempt`. Both anchors here sit ABOVE `_run_attempt` (:1605, :3324), so they do not move. Re-check them
> with `grep -cF` anyway.

### Verified Imports
```python
from parrot.flows.dev_loop.test_scope.datatypes import AttemptContext, ValidationVerdict  # engine.py:77 (already imported)
# test_engine_validation_gate.py:15 today:
from parrot.flows.dev_loop.test_scope.datatypes import Failure, ValidationVerdict
# change it to:
from parrot.flows.dev_loop.test_scope.datatypes import Failure, RunnerSummary, ValidationVerdict  # RunnerSummary: datatypes.py:189
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
@staticmethod
def SddCoderEngine._gate_unavailable(note: str) -> ValidationVerdict  # :1604-1609
async def SddCoderEngine.record_native_observation(...)  # :1611 (next method; insert the helper above it)
# gate consumer, :3316-3329:
#            return TaskResult(task_id=..., outcome="validation_failed", branch=..., worktree_path=..., lint=...,
#                validation=ValidationVerdictModel.from_kernel(verdict),
#                diagnostics=(
#                    f"task-tier validation {verdict.status}: " + "; ".join(verdict.notes)
#                    if not verdict.failures and verdict.notes
#                    else f"task-tier validation {verdict.status}: {len(verdict.failures)} failure(s)"
#                ),
#            )
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py
@dataclass(frozen=True)
class RunnerSummary:  # :189 — runner, suite, tests, passed, failed, errors, skipped, cached, duration_s, exit_code, status
@dataclass(frozen=True)
class ValidationVerdict:  # schema, status, tier, runners, failures, cached=(), notes=(), evidence
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py
class FakeSupervisor  # :24 — start(**kwargs), wait_verdict(execution_id, handle, timeout_s)
def _engine(base_path, builder, supervisor, *, repair=True, roster=None)  # :44
async def _run_one(engine, worktree)  # :80
class _NotesOnlySupervisor(FakeSupervisor)  # :137-148 — the pattern to copy
async def test_failure_less_verdict_diagnostics_show_notes(git_sandbox_feature)  # :151 — must keep passing unchanged
```

### Does NOT Exist
- No `_gate_diagnostics` helper; the diagnostics expression is inline.
- No runners-only supervisor in the test module.
- `ValidationVerdict` has no `summary()` / `describe()` method. Build the string in the helper.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._gate_unavailable",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py#RunnerSummary",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py#ValidationVerdict"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Cases 1 and 3 must produce exactly today's strings. `test_failure_less_verdict_diagnostics_show_notes` asserts
  case 1 verbatim, and other gate tests read case 3.
- Case 2 format, exactly: `f"{r.suite}: {r.status}, exit {r.exit_code}, {r.passed} passed"`, joined with `"; "`,
  after the `task-tier validation {status}: ` prefix.
- This task depends on TASK-6103 only because both edit `engine.py`. It uses nothing TASK-6103 creates.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_gate_diagnostics` above `record_native_observation`, next to the other gate verdict helper
   (`_gate_unavailable`).
2. Replace the inline `diagnostics=(...)` expression with `diagnostics=self._gate_diagnostics(verdict),`.
3. Add the runners-only supervisor and the test, then run the Validation Command and `ruff check`.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY): helper
```python
# occurrences: 1 (verified: grep -cF '    async def record_native_observation(' engine.py)
# BEFORE — insert above `    async def record_native_observation(` (verified: engine.py:1611)
    @staticmethod
    def _gate_diagnostics(verdict: ValidationVerdict) -> str:
        """Explain a non-passed task-tier verdict: notes, else runner summaries, else the failure count.

        A verdict without failures used to read "0 failure(s)" whenever it also carried no notes
        (issue:df61dfc19c1e); the per-runner status, exit code and passed count say what actually happened.

        Args:
            verdict: The non-passed verdict returned by `_task_tier_gate`.

        Returns:
            The ``TaskResult.diagnostics`` text.
        """
        prefix = f"task-tier validation {verdict.status}: "
        if not verdict.failures and verdict.notes:
            return prefix + "; ".join(verdict.notes)
        if not verdict.failures and verdict.runners:
            # FILL IN: return prefix + "; ".join(f"{r.suite}: {r.status}, exit {r.exit_code}, {r.passed} passed"
            #          for r in verdict.runners) — bounded by spec §2 M3 case 2
            ...
        return prefix + f"{len(verdict.failures)} failure(s)"
```
**Why**: as a static helper the three cases can be tested and read in one place; cases 1 and 3 keep today's text.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY): consumer
```python
# occurrences: 1 (verified: grep -cF '                    f"task-tier validation {verdict.status}: " + "; ".join(verdict.notes)' engine.py)
# REPLACE the five lines at engine.py:3324-3328 (`                diagnostics=(` … `                ),`) with:
                diagnostics=self._gate_diagnostics(verdict),
```
**Why**: no behaviour change for verdicts with notes or failures.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from parrot.flows.dev_loop.test_scope.datatypes import Failure, ValidationVerdict' test_engine_validation_gate.py)
# REPLACE that import (:15) with:
from parrot.flows.dev_loop.test_scope.datatypes import Failure, RunnerSummary, ValidationVerdict

# END OF FILE — append:
class _RunnersOnlySupervisor(FakeSupervisor):
    """A non-passed verdict with runner summaries but neither failures nor notes (issue:df61dfc19c1e)."""

    async def wait_verdict(self, execution_id, handle, timeout_s):
        # FILL IN: ValidationVerdict(schema=1, status="failed", tier="task", failures=(), notes=(), runners=(
        #   RunnerSummary("pytest", "ai-parrot", 19, 19, 0, 0, 0, 0, 1.0, 1, "failed"),
        #   RunnerSummary("pytest", "ai-parrot[contract]", 0, 0, 0, 0, 0, 0, 0.5, 3, "no_report")))
        ...


async def test_noteless_failure_less_verdict_diagnostics_show_runner_summaries(git_sandbox_feature):
    """No more "0 failure(s)" without notes: the runner summaries explain the red gate (issue:df61dfc19c1e)."""
    worktree, _feature_branch, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, fake_builder_factory({}), _RunnersOnlySupervisor([]), repair=False)
    task = await _run_one(engine, worktree)

    assert task.outcome == "validation_failed", task.diagnostics
    assert task.diagnostics == (
        "task-tier validation failed: ai-parrot: failed, exit 1, 19 passed; "
        "ai-parrot[contract]: no_report, exit 3, 0 passed"
    )
```

### FILL IN checklist
- [ ] Case 2 return in `_gate_diagnostics`.
- [ ] `_RunnersOnlySupervisor.wait_verdict` body.

---

## Acceptance Criteria

- [ ] `_gate_diagnostics` exists and the gate's `validation_failed` TaskResult uses it.
- [ ] A verdict with no failures and no notes yields the runner-summary diagnostics in the exact format above. The
      notes case and the failure-count case are unchanged.
- [ ] The new test fails on `dev` (it yields `0 failure(s)`) and passes with the fix. Every existing test in
      `test_engine_validation_gate.py` still passes.
- [ ] `ruff check` is clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py -q`

---

## Test Specification

See the END OF FILE block above and spec §4 (rows for Module 3).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree**, never on `base_branch`
   (`parrot sdd worktree ensure --slug sdd-coder-engine-fixes-6 --feature-id FEAT-974`).
2. **Read the spec** at the path listed above.
3. **Check dependencies**: TASK-6103 must be `"done"` in the per-spec index.
4. **Verify the Codebase Contract** before writing code; the anchors are re-checked with `grep -cF`.
5. **Update status** in `sdd/tasks/index/sdd-coder-engine-fixes-6.json` to `"in-progress"`.
6. **Implement** from the blueprint; complete every `FILL IN`.
7. **Verify**: run the Validation Command with `PYTHONPATH=packages/ai-parrot/src`.
8. **Commit the code**: stage only the two files above.
9. **Close the task**: `parrot sdd task close TASK-6105 sdd-coder-engine-fixes-6 verified`.
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6105
- Feature: sdd-coder-engine-fixes-6
- Implementation SHA: 22393a4be71dd4d2ea3d40d6239d93faf80bdbcd
- Closed at (UTC): 2026-12-05T02:29:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 315s · Tokens: n/a |
