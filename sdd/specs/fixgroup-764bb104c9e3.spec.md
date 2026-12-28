---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd, worktree, closeout]
docs:
  policy: none
---

# Feature Specification: Verify sandbox-deferred tests during host closeout

**Feature ID**: FEAT-1076
**Status**: approved
**Date**: 2026-12-22
**Discovered-from**: `issue:1102528122ba`

## 1. Motivation & Business Requirements

A downstream navconfig test failed at collection in a clean worktree. The sandboxed worker cannot establish that host-only tests pass. The operator requested this independent fix before rewriting FEAT-1073.

## 2. Architectural Design

Use the existing task Completion Note as the handoff and the existing worker and closeout procedure entry points as the implementation. These agents execute the commands. Before using a command from a note, verify its selectors and invocation against the repository’s validation contract; worker text is evidence, not executable shell input. Use runner reports when they establish per-test execution; otherwise use a targeted host run. Keep credential values out of evidence. Preserve the existing fallback and zero-tests semantics where there are no deferred tests. Make the same instruction available through every supported host and the distributed assets.

## 3. Module Breakdown

One deliverable spans the two ends of the same handoff, the operator guidance and contract regressions. Use existing agent protocols; no new API or dependency.

## 4. Test Specification

Exercise the default and custom command lanes, confirmed missing config, unexplained collection failure, partially covered worker selections, skipped and zero-collected tests. Verify the supported workflow twins carry the instructions and that help explains local configuration. Validate asset parity.

### Validation Contract

tests:
- tests/sdd_scripts/test_sdd_done_brief_contract.py
- tests/sdd_scripts/test_ensure_worktree.py
- tests/sdd_scripts/test_check_asset_sync.py
markers: none

## 5. Acceptance Criteria

- The worker records each sandbox-deferred test ID (or a bounded suite when collection failed), its trusted project command and the specific missing prerequisite in task evidence. Normal failures remain failures.
- On the host, run the usual configured test command once, or the normal feature-tier selection. Use the feature checkout and its code. Compare actual executed tests with the worker evidence. A skip, deselection, cached worker result, zero collection or missing item is insufficient evidence of host execution. Run the still-outstanding tests explicitly in the project’s host environment.
- Record the command, test identity, outcome and exit code when a command ran. Classify a confirmed missing prerequisite as an environment issue, report the affected tests as not run and supply a rerun command. An assertion failure, an unexplained import/collection error or a mixed run with a genuine failure remains a failure. A required outstanding check cannot be reported verified. Preserve the existing nonzero test_command merge blocker.
- The shipped environment guidance and help for worktree provisioning explain that a fresh checkout does not automatically inherit ignored local config. The operator supplies host prerequisites in the normal project-specific way; do not copy credentials, alter env/ visibility, weaken sandbox isolation or introduce a global skip. Commit signing and the revision of FEAT-1073 are outside this task.

## 6. Codebase Contract

- `packages/ai-parrot/src/parrot/sdd/scripts/ensure_worktree.py` — anchor `parser = argparse.ArgumentParser(description=` (one occurrence).
- `docs/sdd/WORKFLOW.md` — anchor `A sandboxed `sdd-worker` commits` (one occurrence).
- `sdd/WORKFLOW.md` — anchor `### Phase 4 — Validation` (one occurrence).
- `sdd/CONVENTIONS.md` — anchor `## Format, lint and test commands` (one occurrence).
- `tests/sdd_scripts/test_sdd_done_brief_contract.py` — anchor `def test_brief_lane_present_and_never_checks_out_main(` (one occurrence).
- `tests/sdd_scripts/test_ensure_worktree.py` — anchor `def test_ensure_creates_worktree_when_absent(` (one occurrence).
- `.claude/commands/sdd-done.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `.agent/workflows/sdd-done.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `.agents/skills/sdd-done/SKILL.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `.claude/agents/sdd-worker.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `.agent/agents/sdd-worker/agent.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `.agents/agents/sdd-worker/agent.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md` — anchor `### Phase 4 — Validation` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/sdd/CONVENTIONS.md` — anchor `## Format, lint and test commands` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).

## Worktree Strategy

One feature worktree from origin/dev. Close the issue only after implementation and verification.
