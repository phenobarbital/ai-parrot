---
type: feature
base_branch: dev
tags: [sdd, vitest]
docs:
  policy: none
---
# Feature Specification: Recover missing Vitest in partially installed pool worktrees

**Feature ID**: FEAT-1080
**Status**: approved

## 1. Motivation

During FEAT-1077, TASK-6746 exhausted two attempts after the sandbox could not start Vitest. The worktree contained node_modules but lacked node_modules/.bin/vitest. The runner currently checks for the directory before choosing the existing offline install command. Ledger issue `issue:9e6dfdeb76cb`.

## 2. Architectural Design

VitestAdapter.invocation builds Invocation.argv. The containment refusal precedes the install decision. _INSTALL_SCRIPT handles offline provisioning. VitestAdapter.parse_report consumes launch output and exit status. There is no separate pool-specific Vitest installer in this path.

## 3. Module Breakdown

| File | Action | Purpose |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py` | MODIFY | Check the runner binary and preserve infrastructure evidence. |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py` | MODIFY | Exercise missing-binary recovery and failure with a local fake pnpm. |

### Interface Skeletons

Keep invocation and parse_report signatures unchanged. Reuse the current install wrapper and environment_error handling.

## 4. Test Specification

Use the existing fake pnpm fixture pattern to exercise actual argv execution and parse the failure report.

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_vitest.py
markers: none

## 5. Acceptance Criteria

- In a contained worktree with a pnpm lockfile and a missing Vitest binary, use the existing offline, frozen, script-disabled install once per invocation, even when node_modules exists. Then execute the selected tests with their original arguments.
- If provisioning fails or completes without supplying the binary, return a bounded actionable launch diagnostic and environment_error through the existing report path. Preserve the blocked infrastructure outcome without consuming a coder repair attempt.
- Preserve direct execution for an installed binary, existing containment checks, timeout precedence and genuine JUnit assertion failures. No network access or changes to shared dependencies.

## 6. Codebase Contract

VitestAdapter.invocation builds Invocation.argv. The containment refusal precedes the install decision. _INSTALL_SCRIPT handles offline provisioning. VitestAdapter.parse_report consumes launch output and exit status. There is no separate pool-specific Vitest installer in this path.

## 7. External Dependencies

Existing pnpm store and lockfile.

## 8. Worktree Strategy

One feature worktree based on origin/dev.
