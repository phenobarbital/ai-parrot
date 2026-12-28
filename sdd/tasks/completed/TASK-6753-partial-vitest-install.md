# TASK-6753: Recover missing Vitest in partially installed pool worktrees

**Feature**: FEAT-1080 - Recover missing Vitest in partially installed pool worktrees
**Spec**: `sdd/specs/fixgroup-cff9057403a4.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Discovered-from**: `issue:9e6dfdeb76cb`

## Context

During FEAT-1077, TASK-6746 exhausted two attempts after the sandbox could not start Vitest. The worktree contained node_modules but lacked node_modules/.bin/vitest. The runner currently checks for the directory before choosing the existing offline install command.

## Scope

Use the existing adapter and regression suite to recover a missing worktree-local runner when the dependency directory already exists. The ledger issue carries no file edges. These paths were verified from source for implementation. Closeout must verify its evidence separately.

## Files to Create / Modify

| File | Action | Purpose |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py` | MODIFY | Check the runner binary and preserve infrastructure evidence. |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py` | MODIFY | Exercise missing-binary recovery and failure with a local fake pnpm. |

## Codebase Contract

VitestAdapter.invocation builds Invocation.argv. The containment refusal precedes the install decision. _INSTALL_SCRIPT handles offline provisioning. VitestAdapter.parse_report consumes launch output and exit status. There is no separate pool-specific Vitest installer in this path. Verified imports already in the test module include subprocess, pytest and Path.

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
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py#VitestAdapter.invocation",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py#VitestAdapter.parse_report",
    "sym:packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py#test_vitest_installs_from_the_local_store_when_node_modules_is_missing"
  ]
}
```

## Implementation Blueprint

1. In `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py` locate the unique guard `elif (cwd / "pnpm-lock.yaml").is_file() and not (cwd / "node_modules").exists():`. Base recovery on the missing executable. Keep the refusal before provisioning. Verify the wrapper reports failed provisioning and missing executable after successful install with diagnostic and exit 127, including a silent package-manager failure. Retain the existing classification of ordinary test results.
2. In `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py` locate the unique function `test_vitest_installs_from_the_local_store_when_node_modules_is_missing`. Exercise both an absent dependency directory and an existing partial one. Run the constructed argv against fake pnpm, verify flags and test invocation. Exercise install failure and verify parse_report records infrastructure failure. Preserve coverage for a present runner and escaping links.

## Acceptance Criteria

- In a contained worktree with a pnpm lockfile and a missing Vitest binary, use the existing offline, frozen, script-disabled install once per invocation, even when node_modules exists. Then execute the selected tests with their original arguments.
- If provisioning fails or completes without supplying the binary, return a bounded actionable launch diagnostic and environment_error through the existing report path. Preserve the blocked infrastructure outcome without consuming a coder repair attempt.
- Preserve direct execution for an installed binary, existing containment checks, timeout precedence and genuine JUnit assertion failures. No network access or changes to shared dependencies.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py -q`

## Test Specification

Use temporary worktrees and local fake executables. Verify status, output and install call count.

## Completion Note

- Task: TASK-6753
- Feature: fixgroup-cff9057403a4
- Implementation SHA: 3c3fa959e429488f97b9270234a40f6b7cfe7ac7
- Closed at (UTC): 2026-12-22T16:24:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| reuse | Decision R6: existing _INSTALL_SCRIPT and invocation guard reused; single-site edit, parse_report unchanged. Residual risk: real pnpm was not exercised (tests use a local fake); a real partial install may end as environment_error. |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 107s · Tokens: n/a |
