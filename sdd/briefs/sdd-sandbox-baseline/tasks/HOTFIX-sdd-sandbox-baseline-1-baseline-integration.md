# HOTFIX-sdd-sandbox-baseline-1: Make sandboxed baseline comparisons reliable

**Feature**: BRIEF-sdd-sandbox-baseline
**Spec**: `sdd/briefs/sdd-sandbox-baseline.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: L
**Depends-on**: none
**Assigned-to**: unassigned

## Context

A worker failed to classify merge-test failures because its reported baseline checkout could not be created under sandbox restrictions. Establish the exact failure before changing policy; baseline creation and cleanup use shared Git administration and native extensions.

## Scope

1. Reproduce automatic classification and explicit baseline create/remove in the actual native and legacy sandbox launch paths using a temporary Git repository with a sibling worktree. Record effective permissions, denied operation and error. Distinguish an unavailable runtime from a passing test.
2. Implement a shared lifecycle that provides a runnable checkout of the exact resolved base commit and native artifacts without letting a worker mutate sibling worktree metadata, hooks, Git configuration, shared environments, or other protected paths. Choose the narrowest safe design supported by the reproduction. Handle concurrent runs, collisions, cleanup after failure and interruption, and paths with spaces. Never change the primary checkout or use an unsandboxed fallback.
3. Ensure automatic classification and the `parrot sdd worktree baseline` CLI use the supported lifecycle. Preserve failed-node-only execution, correct `new_red`/`baseline_red` classification, and `unknown` plus a concrete actionable cause when checkout, import, test execution, or cleanup cannot be trusted. Verify both regular and normalized verdict output expose the result.
4. Add focused automated coverage including a real temporary Git repository and executable sandbox integration when supported. Cover baseline-red and new-red, unavailable permissions, native artifact availability, cleanup, concurrency, and denied writes to a pre-existing sibling's HEAD/config/hooks and shared Git config/hooks. Tests must not depend on FEAT-1033 or a network connection.
5. Update the worker guidance and packaged copies if the supported workflow or diagnostics change. Explain host prerequisites without prescribing permission escalation.

**NOT in scope**: changing task-finalization semantics, repairing unrelated test fixtures, disabling baseline classification, or widening sandbox access to the whole Git metadata tree.

## Files to Create / Modify

The exact implementation targets depend on the reproduced boundary; verify and document the chosen design before editing. Expected touch points are `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/baseline.py`, `packages/ai-parrot/src/parrot/sdd/scripts/worktree_baseline.py`, `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py`, `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py`, `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py`, their focused tests, and worker guidance/assets only if needed. Avoid unrelated files.

## Codebase Contract

- `prepare_baseline_checkout(*, worktree: Path, base_ref: str, scratch: Path) -> Path` and `classify_failures(*, worktree, base_ref, failed_nodeids, timeout_s, scratch=None, runner_of=None)` are in `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/baseline.py:80,215`.
- `native_sandbox_settings` and `_denied_write_paths` are in `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:610,376`.
- `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py:433,710` invokes classification; `packages/ai-parrot/src/parrot/sdd/scripts/worktree_baseline.py:66` provides the manual command.

## Acceptance Criteria

- Both supported sandbox modes can create, execute, and clean a baseline for a test repository when their runtime prerequisites exist. The resolved commit and copied native artifacts are verified.
- A failure present at base is `baseline_red`; a branch-only failure is `new_red`; inability to compare is `unknown` and blocks the validation gate with a useful reason.
- A concurrent run cannot corrupt or delete another run's checkout. Existing sibling worktree metadata, shared config/hooks, and shared environments remain protected; negative tests exercise these boundaries.
- Automatic merge-tier and manual baseline paths are exercised end to end; a failing sandbox prerequisite is explicitly reported, never called a pass.
- Relevant focused tests pass and live integration evidence or its precise limitation is documented.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_baseline.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_select_tests_base_ref.py -q`

## Completion Note
