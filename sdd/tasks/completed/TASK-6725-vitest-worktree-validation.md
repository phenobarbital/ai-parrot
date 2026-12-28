# TASK-6725: Vitest worktree validation without implicit installation

**Feature**: FEAT-1071 — Vitest worktree validation without implicit installation
**Spec**: `sdd/specs/runners-vitest-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:5d51d33a3f69`

## Context

FEAT-994 TASK-6258 exposed pnpm's implicit install when node_modules is absent in a new sub-worktree, wasting coder attempts. Implement the full scoped runner and terminal infrastructure behavior from spec §3.

## Scope

- A scoped Vitest invocation executes the configured cwd's worktree-local node_modules/.bin/vitest directly, with sorted unique operands and unchanged JUnit arguments.
- Both selector execution paths honor the configured cwd. Missing or unstartable Vitest produces a non-green report with an actionable diagnostic, without invoking pnpm, corepack, or installing dependencies.
- Verified Vitest launch failures report runner status environment_error and an overall blocked verdict, preserving logs and any actual test failures in mixed runs. Timeouts and ordinary missing/malformed reports preserve their existing semantics.
- The coder treats this explicit environment failure as terminal infrastructure failure, retains the candidate and validation evidence, and performs no same-seat repair or seat escalation. Actual failing Vitest tests retain the usual repair behavior.
- Regression tests cover present/missing executable, normal JUnit failures, mixed verdicts, both execution paths, and no retry on environment failure.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py` | MODIFY | Use a worktree-contained absolute local binary and preserve arguments; classify only verified failure-to-start (exit 127 with launch evidence), including the missing report file path, as environment_error. Preserve timed_out precedence and JUnit parsing. Use bounded diagnostic. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py` | MODIFY | Use explicit environment_error to yield blocked before ordinary failure handling (except timeout precedence); retain the diagnostic and all summaries/failures. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | For explicit Vitest environment_error runner summary return existing TaskResult outcome failed with validation model and actionable diagnostics; do not record validation red. The existing terminal path and recovery classification preserve work as infrastructure. |
| `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py` | MODIFY | Disambiguate the first occurrence by following _run_in_worktree call inside the legacy run loop. Pass cwd=worktree / invocation.cwd for both run branches as appropriate; retain OSError reporting and non-green status. Verdict mode already passes cwd. |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py` | MODIFY | Update expected direct executable and add missing executable/exit 127, timeout and normal JUnit regressions. |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py` | MODIFY | Add explicit environment_error report tests, including mixed passing/failing runners, preserving evidence and diagnostics. |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` | MODIFY | Add explicit Vitest environment-error scenario with same-seat repair enabled. Assert one launch, failed terminal result, retained validation and no suspension; maintain the existing unavailable behavior for unrelated runners. |
| `tests/sdd_scripts/test_select_tests.py` | MODIFY | Add actual selector regressions for configured cwd and direct binary, fake executable or mocked subprocess, including missing binary and verdict mode. Verify report evidence and nonzero exit. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `pathlib.Path`, existing `Invocation`, `RunReport`, `TestTarget`, `ScopePolicy` and `parse_junit_report` in VitestAdapter.
- Existing `ValidationVerdict`, `RunnerSummary` in verdict; `TaskResult`, `ValidationVerdictModel` in engine.
- Existing pytest and fake seats/fixtures in the four test modules.

### Existing Signatures to Use

- `VitestAdapter.invocation(self, targets, *, distribution, worktree, settings, policy, report_path) -> Invocation`
- `VitestAdapter.parse_report(self, *, report_path, exit_code, stdout, stderr, duration_s, timed_out, suite) -> RunReport`
- `build_verdict(*, tier, reports, baseline=(), cached=(), notes=(), evidence=()) -> ValidationVerdict`
- `_run_in_worktree(argv, worktree, *, cwd=None, **kwargs)`
- `SddCoderEngine._consolidate_inner` returns TaskResult. Its wrapper settles unaccepted attempts and labels outcome failed as infrastructure.

### Does NOT Exist

No environment-specific TaskOutcome literal; use failed. No worktree-local dependency setup contract in this adapter. No new dependency or link to main checkout.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_select_tests.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py#VitestAdapter.invocation",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py#VitestAdapter.parse_report",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py#build_verdict",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._consolidate_inner",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py#_run_verdict_mode",
    "sym:packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py#test_vitest_invocation_uses_spec_argv_and_configured_cwd",
    "sym:packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py#test_build_verdict_status_rules_and_baseline_red_pass",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py#test_gate_unavailable_never_suspends",
    "sym:tests/sdd_scripts/test_select_tests.py#test_run_with_timeout_skips_non_pytest_runners"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Change Vitest argv and report classification because pnpm can install implicitly.
2. Propagate the explicit environment report through the verdict and both selector execution paths to keep validation fail-closed.
3. Return terminal infrastructure failure in consolidation because a correct candidate cannot repair unavailable tooling.
4. Update tests and validate all four modules.

### `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py:94; occurrences: 1
# Anchor: argv = ("pnpm", "exec", "vitest", "run", "--reporter=junit", f"--outputFile={report_path}", *paths)
# FILL IN: Use a worktree-contained absolute local binary and preserve arguments; classify only verified failure-to-start (exit 127 with launch evidence), including the missing report file path, as environment_error. Preserve timed_out precedence and JUnit parsing. Use bounded diagnostic.
```

**Why** — Use a worktree-contained absolute local binary and preserve arguments; classify only verified failure-to-start (exit 127 with launch evidence), including the missing report file path, as environment_error. Preserve timed_out precedence and JUnit parsing. Use bounded diagnostic.

### `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py:153; occurrences: 1
# Anchor: if any(report.status == "timed_out" for report in reports):
# FILL IN: Use explicit environment_error to yield blocked before ordinary failure handling (except timeout precedence); retain the diagnostic and all summaries/failures.
```

**Why** — Use explicit environment_error to yield blocked before ordinary failure handling (except timeout precedence); retain the diagnostic and all summaries/failures.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4342; occurrences: 1
# Anchor: if verdict.status != "passed":
# FILL IN: For explicit Vitest environment_error runner summary return existing TaskResult outcome failed with validation model and actionable diagnostics; do not record validation red. The existing terminal path and recovery classification preserve work as infrastructure.
```

**Why** — For explicit Vitest environment_error runner summary return existing TaskResult outcome failed with validation model and actionable diagnostics; do not record validation red. The existing terminal path and recovery classification preserve work as infrastructure.

### `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py:635; occurrences: 2
# Anchor: if adapter is not None:
# FILL IN: Disambiguate the first occurrence by following _run_in_worktree call inside the legacy run loop. Pass cwd=worktree / invocation.cwd for both run branches as appropriate; retain OSError reporting and non-green status. Verdict mode already passes cwd.
```

**Why** — Disambiguate the first occurrence by following _run_in_worktree call inside the legacy run loop. Pass cwd=worktree / invocation.cwd for both run branches as appropriate; retain OSError reporting and non-green status. Verdict mode already passes cwd.

### `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py` (MODIFY)

```python
# packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py:16; occurrences: 1
# Anchor: def test_vitest_invocation_uses_spec_argv_and_configured_cwd(tmp_path: Path) -> None:
# FILL IN: Update expected direct executable and add missing executable/exit 127, timeout and normal JUnit regressions.
```

**Why** — Update expected direct executable and add missing executable/exit 127, timeout and normal JUnit regressions.

### `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py` (MODIFY)

```python
# packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py:41; occurrences: 1
# Anchor: def test_build_verdict_status_rules_and_baseline_red_pass() -> None:
# FILL IN: Add explicit environment_error report tests, including mixed passing/failing runners, preserving evidence and diagnostics.
```

**Why** — Add explicit environment_error report tests, including mixed passing/failing runners, preserving evidence and diagnostics.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` (MODIFY)

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:492; occurrences: 1
# Anchor: async def test_gate_unavailable_never_suspends(git_sandbox_feature):
# FILL IN: Add explicit Vitest environment-error scenario with same-seat repair enabled. Assert one launch, failed terminal result, retained validation and no suspension; maintain the existing unavailable behavior for unrelated runners.
```

**Why** — Add explicit Vitest environment-error scenario with same-seat repair enabled. Assert one launch, failed terminal result, retained validation and no suspension; maintain the existing unavailable behavior for unrelated runners.

### `tests/sdd_scripts/test_select_tests.py` (MODIFY)

```python
# tests/sdd_scripts/test_select_tests.py:455; occurrences: 1
# Anchor: def test_run_with_timeout_skips_non_pytest_runners(fixture_monorepo, monkeypatch):
# FILL IN: Add actual selector regressions for configured cwd and direct binary, fake executable or mocked subprocess, including missing binary and verdict mode. Verify report evidence and nonzero exit.
```

**Why** — Add actual selector regressions for configured cwd and direct binary, fake executable or mocked subprocess, including missing binary and verdict mode. Verify report evidence and nonzero exit.

### FILL IN checklist

- Verify executable path containment, deterministic argv, report file absent versus malformed, and timeout precedence.
- Maintain terminal recovery and evidence on environment failure, including when a previous attempt was red.
- Add regression coverage with no network or dependency installation.

## Acceptance Criteria

- A scoped Vitest invocation executes the configured cwd's worktree-local node_modules/.bin/vitest directly, with sorted unique operands and unchanged JUnit arguments.
- Both selector execution paths honor the configured cwd. Missing or unstartable Vitest produces a non-green report with an actionable diagnostic, without invoking pnpm, corepack, or installing dependencies.
- Verified Vitest launch failures report runner status environment_error and an overall blocked verdict, preserving logs and any actual test failures in mixed runs. Timeouts and ordinary missing/malformed reports preserve their existing semantics.
- The coder treats this explicit environment failure as terminal infrastructure failure, retains the candidate and validation evidence, and performs no same-seat repair or seat escalation. Actual failing Vitest tests retain the usual repair behavior.
- Regression tests cover present/missing executable, normal JUnit failures, mixed verdicts, both execution paths, and no retry on environment failure.

## Validation Commands
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py -q`
- `pytest tests/sdd_scripts/test_select_tests.py -q`

## Test Specification

Use temporary worktrees, existing JUnit fixtures, mocked subprocess calls, and fake coder seats. Assert blocked evidence and one launch for the infrastructure scenario and normal validation_failed for genuine test failures.

## Agent Instructions

Implement only declared files. Run validation commands using the worktree source and shared environment. Keep the claim for sdd-done to close after verified merge.

## Completion Note

- Task: TASK-6725
- Feature: runners-vitest-fixes
- Implementation SHA: e169c8e9907ed61dd0bff35cd72ec4aa1b36cd64
- Closed at (UTC): 2026-12-21T20:30:20+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 442s · Tokens: n/a |

**Post-review correction** (after the feature code review): `e6b85ce6c4` requires a `blocked` verdict before the engine
treats a Vitest environment error as terminal, and keeps the Vitest note in mixed-run diagnostics. Merge-tier validation
passed on that commit. Feedback: `coder-feedback:16f3a82493b8ff767c8d180c`.
`97ae19dde6` then fixed `issue:7e3359535102` (major): a binary resolving outside the worktree is never run and reports
`environment_error`; close that issue once merged. Deferred: `issue:56726cdc4a7b`, `issue:0d5fe4a7c9b3` (minor).
