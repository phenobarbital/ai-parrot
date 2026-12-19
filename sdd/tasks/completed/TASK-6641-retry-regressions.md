# TASK-6641: Exercise admission races and cross-kind retry ownership

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6630, TASK-6638
**Assigned-to**: unassigned

## Context

Admission races and retries require real engine state across reservations. See §3 M2 routing and §5 AC3–5.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276`, §6 gap `preferred_labels` (rg preferred_labels) · est. 245 LOC across M2 routing · policy, assignment, retry transitions · AC3–5

Use fake dispatchers, deterministic barriers and sandbox branches. Simulate a busy cheap reservation, fallback model substitution, both kind changes, duplicate callbacks, missing plain capacity, validation red and re-merge.

**NOT in scope**: Adding classifications, changing the shipped defaults or enabling utility operations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` | MODIFY | Use the fake dispatcher to record backend, effective effort, predecessor, ordering and total launches. |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` | MODIFY | Compare full and compact plan models and engine ownership before and after branch reuse and re-merge. |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py` | MODIFY | Drive dispatched/finished evidence and conflicting replay against an issued reservation. Assert one row and no early release. |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` | MODIFY | Simulate validation failure and same-seat repair enabled. Compare new and legacy launch budgets. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py:10` — `import pytest`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py:14` — `from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py:15` — `from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat, TaskResult`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py:16` — `from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityPolicy, StrongModelIdentity`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py:9` — `import pytest`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py:11` — `from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py:12` — `from parrot.flows.dev_loop.sdd_coder.models import PlannedTask, RosterConfig, RosterSeat`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py:14` — `from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityAssessment, ComplexityContract, ComplexityTarget`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py:15` — `import pytest`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py:17` — `from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py:18` — `from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:10` — `import pytest`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:12` — `from parrot.flows.dev_loop.sdd_coder import engine as engine_mod`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:13` — `from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:14` — `from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat, RunnerConfig`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5839` — `async def run_chunk( self, feature: str, worktree: str, task_ids: List[str], execution_id: Optional[str] = None, ) -> CoderJob:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2682` — `async def prepare_native( self, feature: str, worktree: str, task_id: str, execution_id: Optional[str] = None ) -> NativePrep:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3912` — `async def merge(self, feature: str, worktree: str, task_id: str, execution_id: Optional[str] = None) -> TaskResult:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5497` — `async def _run_task_attempts( self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *, job_id: str, execution_id: Optional[str] = None, pool: Optional["ExecutionPool"] = None, ) -> TaskResult:`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py:128` — `async def test_engine_attempt_cwd_is_task_branch(git_sandbox_feature, noop_probe):`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py:35` — `async def test_engine_plan_from_real_index(git_sandbox_feature, explicit_model_roster, noop_probe):`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py:48` — `async def test_observation_does_not_settle_attempt(tmp_path: Path, git_sandbox_feature, noop_probe) -> None:`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:86` — `async def test_gate_runs_after_lint_and_banned_imports_before_merge_lock(git_sandbox_feature, monkeypatch):`

### Does NOT Exist

No valid fourth launch or synthetic merge success.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.merge",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_task_attempts",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py#test_engine_attempt_cwd_is_task_branch",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_plan_from_real_index",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py#test_observation_does_not_settle_attempt",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py#test_gate_runs_after_lint_and_banned_imports_before_merge_lock"
  ]
}
```

## Implementation Notes

TASK-6630 supplies test_native_observations.py. TASK-6638 supplies compact projections and native retry tool. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Use fake dispatchers, deterministic barriers and sandbox branches. Simulate a busy cheap reservation, fallback model substitution, both kind changes, duplicate callbacks, missing plain capacity, validation red and re-merge. Admission races and retries require real engine state across reservations.
3. Drive real worktree ownership using fake dispatch and validation responses. Use events for deterministic races rather than sleeps.
4. Exercise the cases below to catch regressions in AC3–5.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `async def test_engine_attempt_cwd_is_task_branch(git_sandbox_feature, noop_probe):` packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py)
# MODIFY — `async def test_engine_attempt_cwd_is_task_branch(git_sandbox_feature, noop_probe):` (verified: packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py:128)
# Scope: test_engine_attempt_cwd_is_task_branch at 128
# Extend coverage beside async def test_engine_attempt_cwd_is_task_branch(git_sandbox_feature, noop_probe):
# FILL IN: Use the fake dispatcher to record backend, effective effort, predecessor, ordering and total launches.
```

**Why**: Admission races and retries require real engine state across reservations. Use the fake dispatcher to record backend, effective effort, predecessor, ordering and total launches.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `async def test_engine_plan_from_real_index(git_sandbox_feature, explicit_model_roster, noop_probe):` packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py)
# MODIFY — `async def test_engine_plan_from_real_index(git_sandbox_feature, explicit_model_roster, noop_probe):` (verified: packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py:35)
# Scope: test_engine_plan_from_real_index at 35
# Extend coverage beside async def test_engine_plan_from_real_index(git_sandbox_feature, explicit_model_roster, noop_probe):
# FILL IN: Compare full and compact plan models and engine ownership before and after branch reuse and re-merge.
```

**Why**: Admission races and retries require real engine state across reservations. Compare full and compact plan models and engine ownership before and after branch reuse and re-merge.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `async def test_observation_does_not_settle_attempt(tmp_path: Path, git_sandbox_feature, noop_probe) -> None:` packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py)
# MODIFY — `async def test_observation_does_not_settle_attempt(tmp_path: Path, git_sandbox_feature, noop_probe) -> None:` (verified: packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py:48)
# Scope: test_observation_does_not_settle_attempt at 48
# Extend coverage beside async def test_observation_does_not_settle_attempt(tmp_path: Path, git_sandbox_feature, noop_probe) -> None:
# FILL IN: Drive dispatched/finished evidence and conflicting replay against an issued reservation. Assert one row and no early release.
```

**Why**: Admission races and retries require real engine state across reservations. Drive dispatched/finished evidence and conflicting replay against an issued reservation. Assert one row and no early release.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `async def test_gate_runs_after_lint_and_banned_imports_before_merge_lock(git_sandbox_feature, monkeypatch):` packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py)
# MODIFY — `async def test_gate_runs_after_lint_and_banned_imports_before_merge_lock(git_sandbox_feature, monkeypatch):` (verified: packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:86)
# Scope: test_gate_runs_after_lint_and_banned_imports_before_merge_lock at 86
# Extend coverage beside async def test_gate_runs_after_lint_and_banned_imports_before_merge_lock(git_sandbox_feature, monkeypatch):
# FILL IN: Simulate validation failure and same-seat repair enabled. Compare new and legacy launch budgets.
```

**Why**: Admission races and retries require real engine state across reservations. Simulate validation failure and same-seat repair enabled. Compare new and legacy launch budgets.

### FILL IN checklist

- [ ] Assert UID ownership, efforts, previous labels, three-launch cap, stale rejection, repeated result equality, one release, no cancellation retry, no merge-conflict retry, unchanged FEAT-1040 behavior and compact/full band parity.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Assert UID ownership, efforts, previous labels, three-launch cap, stale rejection, repeated result equality, one release, no cancellation retry, no merge-conflict retry, unchanged FEAT-1040 behavior and compact/full band parity.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py -q`

## Test Specification

- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` — Use the fake dispatcher to record backend, effective effort, predecessor, ordering and total launches.
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` — Compare full and compact plan models and engine ownership before and after branch reuse and re-merge.
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py` — Drive dispatched/finished evidence and conflicting replay against an issued reservation. Assert one row and no early release.
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` — Simulate validation failure and same-seat repair enabled. Compare new and legacy launch budgets.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6641
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: 45cba49c98153744d985b1660121347a8640665a
- Closed at (UTC): 2026-12-19T06:38:27+00:00
- Fix commits: 45cba49c98153744d985b1660121347a8640665a

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: glm5 · Backend: nova · Model: zai.glm-5 · Attempts: 3 · Duration: 2469 · Tokens: 9604670 in / 33962 out |
