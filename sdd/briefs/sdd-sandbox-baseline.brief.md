---
kind: brief
slug: sdd-sandbox-baseline
key: sdd-sandbox-baseline
base_branch: main
source:
  type: text
  ref: "FEAT-1033 worker report: merge validation failed without a baseline verdict; baseline checkout could not be created in sandbox"
  url: null
jira_issue_key: null
ledger_issue: null
ledger_issues: []
claim_actor: null
created: "2026-12-16"
---

# Brief: Make SDD baseline comparisons work in worker sandboxes

## Problem

The FEAT-1033 worker reported a failed TASK-6499 merge-tier validation, with no baseline verdict, and said it could not build a baseline because `.git/worktrees` was read-only. Consequently it could not establish whether the failing handler and filesystem tests predated the feature. TASK-6500 was compared by swapping source files, which is not an equivalent base checkout. The operator asks to fix sandbox/baseline integration.

## Root cause

The baseline classifier creates a detached linked worktree using `git worktree add` (`packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/baseline.py:80`, `:90`). Git must write shared worktree administration metadata, and the checkout needs its native artifacts. Sandbox policies permit some Git writes while protecting other worktrees' admin directories (`packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:376`, `:395-399`, `:623-657`). The reported permission failure is consistent with a mismatch between this lifecycle and the effective sandbox boundary, but the precise denied path, backend, and cause of the missing printed verdict have not been independently reproduced. Verify them before selecting a design; do not assume `.git/worktrees` is universally read-only.

## Research findings

- `classify_failures` classifies only failed pytest node IDs and returns `unknown` when baseline creation fails (`baseline.py:215-250`). Both normal and normalized verdict paths call it from `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py:433-439,710-739`.
- `parrot sdd worktree baseline create/remove` shares the same checkout lifecycle (`packages/ai-parrot/src/parrot/sdd/scripts/worktree_baseline.py:55-90`). A working solution must cover both this command and automatic classification or explain a safe shared alternative.
- Native sandbox explicitly denies pre-existing sibling admin directories; legacy Bubblewrap binds the common Git directory (`packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:501-502`). Do not weaken sibling, hook, config, or shared environment protection to make the test pass.
- The worker's completion report is recorded in `artifacts/logs/sdd-coder-usage/finalize_task/agent-datasets-yaml/TASK-6499.json` when present. Its 31 passing task tests do not establish baseline status. Existing ledger context returned `issue:32af43882efd` concerning hook lazy-import protection; avoid expanding its attack surface.
- Existing tests: `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_baseline.py`, `test_native_claude_sandbox.py`, `test_native_claude_sandbox_live.py`, and `test_worktree_environment.py`.

## Assumptions

- Use the configured hotfix base `main` for this free-text brief. Compare against current `dev` when integrating if the relevant sandbox code has diverged.
- Preserve fail-closed `unknown` on unavailable baseline; do not silently classify failures as pre-existing. No unsandboxed worker commands, shared Git permission broadening, or network access are required.
- Task finalization policy and unrelated test fixture failures are outside this brief.

## Fix plan

- **HOTFIX-sdd-sandbox-baseline-1:** reproduce the effective boundary and implement a safe, lifecycle-managed baseline mechanism for native and legacy workers, including the manual baseline CLI and actionable failure reporting. Document any host capability that cannot be exercised locally.

## Validation commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_baseline.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_select_tests_base_ref.py -q`
- Run the focused live sandbox integration test when the host supports it; report a skip as unverified, not passed.
