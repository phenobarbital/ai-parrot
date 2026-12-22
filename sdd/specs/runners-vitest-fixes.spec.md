---
type: feature
base_branch: dev
tags: [sdd, vitest, validation]
docs:
  policy: none
---
# Feature Specification: Vitest worktree validation without implicit installation

**Feature ID**: FEAT-1071
**Date**: 2026-12-21
**Author**: SDD fix
**Status**: approved

## 1. Motivation & Business Requirements

Ledger issue `issue:5d51d33a3f69` records correct FEAT-994 deliveries rejected when pnpm attempted a dependency install in a sandboxed sub-worktree. The resulting no_report verdict caused unnecessary retries.

### Goals
Run installed Vitest directly and classify unavailable tooling as an infrastructure failure with retained evidence.

### Non-Goals
FEAT-805 owns worktree dependency provisioning. Respect the prior decision against linking main-checkout node_modules. Keep normal test failure, baseline, timeout and recovery behavior.

## 2. Architectural Design

Reuse VitestAdapter, Invocation, RunReport.diagnostic, RunnerSummary, ValidationVerdict's existing blocked status and TaskResult's existing failed outcome. The selector executes argv at the runner cwd. A verified executable launch failure returns a distinct runner-level environment_error status, with a bounded missing-tool diagnostic. The overall verdict is blocked (timeout retains precedence). The consolidation boundary returns failed for the explicit environment error, retaining the existing infrastructure recovery path; all real failures keep existing handling.

## 3. Module Breakdown

### Module 1 — Scoped Vitest execution and terminal validation

| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py` | MODIFY | Use a worktree-contained absolute local binary and preserve arguments; classify only verified failure-to-start (exit 127 with launch evidence), including the missing report file path, as environment_error. Preserve timed_out precedence and JUnit parsing. Use bounded diagnostic. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py` | MODIFY | Use explicit environment_error to yield blocked before ordinary failure handling (except timeout precedence); retain the diagnostic and all summaries/failures. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | For explicit Vitest environment_error runner summary return existing TaskResult outcome failed with validation model and actionable diagnostics; do not record validation red. The existing terminal path and recovery classification preserve work as infrastructure. |
| `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py` | MODIFY | Disambiguate the first occurrence by following _run_in_worktree call inside the legacy run loop. Pass cwd=worktree / invocation.cwd for both run branches as appropriate; retain OSError reporting and non-green status. Verdict mode already passes cwd. |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py` | MODIFY | Update expected direct executable and add missing executable/exit 127, timeout and normal JUnit regressions. |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py` | MODIFY | Add explicit environment_error report tests, including mixed passing/failing runners, preserving evidence and diagnostics. |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` | MODIFY | Add explicit Vitest environment-error scenario with same-seat repair enabled. Assert one launch, failed terminal result, retained validation and no suspension; maintain the existing unavailable behavior for unrelated runners. |
| `tests/sdd_scripts/test_select_tests.py` | MODIFY | Add actual selector regressions for configured cwd and direct binary, fake executable or mocked subprocess, including missing binary and verdict mode. Verify report evidence and nonzero exit. |

### Interface Skeletons

Preserve existing signatures for VitestAdapter.invocation/parse_report, build_verdict, SddCoderEngine._consolidate_inner and select_tests.main. Reuse existing report and outcome fields, no new public APIs.

## 4. Test Specification

Extend existing pytest tests with local fake executable or controlled process mocks, JUnit fixtures and fake coder seats.

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py
- tests/sdd_scripts/test_select_tests.py
markers: none

## 5. Acceptance Criteria

- A scoped Vitest invocation executes the configured cwd's worktree-local node_modules/.bin/vitest directly, with sorted unique operands and unchanged JUnit arguments.
- Both selector execution paths honor the configured cwd. Missing or unstartable Vitest produces a non-green report with an actionable diagnostic, without invoking pnpm, corepack, or installing dependencies.
- Verified Vitest launch failures report runner status environment_error and an overall blocked verdict, preserving logs and any actual test failures in mixed runs. Timeouts and ordinary missing/malformed reports preserve their existing semantics.
- The coder treats this explicit environment failure as terminal infrastructure failure, retains the candidate and validation evidence, and performs no same-seat repair or seat escalation. Actual failing Vitest tests retain the usual repair behavior.
- Regression tests cover present/missing executable, normal JUnit failures, mixed verdicts, both execution paths, and no retry on environment failure.

## 6. Codebase Contract

Verified existing imports: Path, Invocation, RunReport, TestTarget, ScopePolicy, parse_junit_report in Vitest adapter; ValidationVerdict and RunnerSummary in verdict; TaskResult and ValidationVerdictModel in engine; existing _run_in_worktree accepts cwd. RunnerSummary status is str and ValidationVerdictModel supports blocked. No dedicated environment TaskOutcome currently exists.

### Edit Sites

| File | Anchor | Line |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py` | `argv = ("pnpm", "exec", "vitest", "run", "--reporter=junit", f"--outputFile={report_path}", *paths)` | 94 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py` | `if any(report.status == "timed_out" for report in reports):` | 153 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | `if verdict.status != "passed":` | 4342 |
| `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py` | `if adapter is not None:` | 635 |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py` | `def test_vitest_invocation_uses_spec_argv_and_configured_cwd(tmp_path: Path) -> None:` | 16 |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py` | `def test_build_verdict_status_rules_and_baseline_red_pass() -> None:` | 41 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` | `async def test_gate_unavailable_never_suspends(git_sandbox_feature):` | 492 |
| `tests/sdd_scripts/test_select_tests.py` | `def test_run_with_timeout_skips_non_pytest_runners(fixture_monorepo, monkeypatch):` | 455 |

## 7. External Dependencies

None.

## 8. Worktree Strategy

One feature worktree based on origin/dev. Implement in the task's isolated delivery and validate before merge.
