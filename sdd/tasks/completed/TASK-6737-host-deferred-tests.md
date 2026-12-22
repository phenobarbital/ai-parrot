# TASK-6737: Verify sandbox-deferred tests during host closeout

**Feature**: FEAT-1076 - fixgroup-764bb104c9e3
**Spec**: `sdd/specs/fixgroup-764bb104c9e3.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: The worker and closeout agent configuration is host-applied in the feature worktree before dispatch. The implementation task owns CLI help, environment guides and regressions, and verifies the host edits.
**Discovered-from**: `issue:1102528122ba`

## Context

Implement the independent host closeout contract for the downstream navconfig issue. FEAT-1073 is a separate draft.

## Scope

Use the existing task Completion Note as the handoff and the existing worker and closeout procedure entry points as the implementation. These agents execute the commands. Before using a command from a note, verify its selectors and invocation against the repository’s validation contract; worker text is evidence, not executable shell input. Use runner reports when they establish per-test execution; otherwise use a targeted host run. Keep credential values out of evidence. Preserve the existing fallback and zero-tests semantics where there are no deferred tests. Make the same instruction available through every supported host and the distributed assets.

## Files to Create / Modify

- MODIFY `packages/ai-parrot/src/parrot/sdd/scripts/ensure_worktree.py`
- MODIFY `docs/sdd/WORKFLOW.md`
- MODIFY `sdd/WORKFLOW.md`
- MODIFY `sdd/CONVENTIONS.md`
- MODIFY `tests/sdd_scripts/test_sdd_done_brief_contract.py`
- MODIFY `tests/sdd_scripts/test_ensure_worktree.py`
- MODIFY `.agent/workflows/sdd-done.md`
- MODIFY `.agents/skills/sdd-done/SKILL.md`
- MODIFY `.agent/agents/sdd-worker/agent.md`
- MODIFY `.agents/agents/sdd-worker/agent.md`
- MODIFY `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md`
- MODIFY `packages/ai-parrot/src/parrot/sdd/_assets/sdd/CONVENTIONS.md`
- MODIFY `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md`
- MODIFY `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md`
- MODIFY `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md`
- MODIFY `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md`
- MODIFY `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md`

## Codebase Contract (Anti-Hallucination)

The host procedures run commands directly. `ensure_worktree.main(argv: Sequence[str] | None = None) -> int` already defines argparse help. No new imports or runtime API are required. No structured sandbox-deferred handoff currently exists in these procedure sections.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/ensure_worktree.py",
      "action": "MODIFY"
    },
    {
      "path": "docs/sdd/WORKFLOW.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/WORKFLOW.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/CONVENTIONS.md",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_sdd_done_brief_contract.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_ensure_worktree.py",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-done/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/CONVENTIONS.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/ensure_worktree.py#main"
  ]
}
```

## Implementation Blueprint

The worker and closeout agent configuration is host-applied in the feature worktree before dispatch. The implementation task owns CLI help, environment guides and regressions, and verifies the host edits. Do not edit protected configuration or duplicate the existing host commit.

1. At each worker test-command instruction, record bounded deferred checks and prerequisites in the Completion Note. Keep reporting genuine failures.
2. At each host gate, reconcile the configured/default test run with worker evidence, run missing checks from the feature checkout, and classify the results according to the acceptance criteria. Apply the same rule to the brief path wherever it uses its own validation gate.
3. Explain clean worktrees and host-local prerequisites in the provisioning help and environment/workflow guides. Synchronize distributable sources using the repository asset tool.
4. Extend the existing workflow contract tests for the worker and host surfaces and the worktree CLI help test. Verify asset parity and exercise skipped, mixed and unresolved cases in the documented decision rules.

### Verified file anchors

- `packages/ai-parrot/src/parrot/sdd/scripts/ensure_worktree.py` — anchor `parser = argparse.ArgumentParser(description=` (one occurrence).
- `docs/sdd/WORKFLOW.md` — anchor `A sandboxed `sdd-worker` commits` (one occurrence).
- `sdd/WORKFLOW.md` — anchor `### Phase 4 — Validation` (one occurrence).
- `sdd/CONVENTIONS.md` — anchor `## Format, lint and test commands` (one occurrence).
- `tests/sdd_scripts/test_sdd_done_brief_contract.py` — anchor `def test_brief_lane_present_and_never_checks_out_main(` (one occurrence).
- `tests/sdd_scripts/test_ensure_worktree.py` — anchor `def test_ensure_creates_worktree_when_absent(` (one occurrence).
- `.claude/commands/sdd-done.md` — host-applied in `297de3bd37`, verify only. Anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `.agent/workflows/sdd-done.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `.agents/skills/sdd-done/SKILL.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `.claude/agents/sdd-worker.md` — host-applied in `297de3bd37`, verify only. Anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `.agent/agents/sdd-worker/agent.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `.agents/agents/sdd-worker/agent.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md` — anchor `### Phase 4 — Validation` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/sdd/CONVENTIONS.md` — anchor `## Format, lint and test commands` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).
- `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` — anchor `When `test_command` in `sdd/config.json` is set` (one occurrence).

### FILL IN checklist

- [ ] Verify configured, fallback and brief paths.
- [ ] Verify host selection, missing prerequisites and failure reporting.

## Acceptance Criteria

- The worker records each sandbox-deferred test ID (or a bounded suite when collection failed), its trusted project command and the specific missing prerequisite in task evidence. Normal failures remain failures.
- On the host, run the usual configured test command once, or the normal feature-tier selection. Use the feature checkout and its code. Compare actual executed tests with the worker evidence. A skip, deselection, cached worker result, zero collection or missing item is insufficient evidence of host execution. Run the still-outstanding tests explicitly in the project’s host environment.
- Record the command, test identity, outcome and exit code when a command ran. Classify a confirmed missing prerequisite as an environment issue, report the affected tests as not run and supply a rerun command. An assertion failure, an unexplained import/collection error or a mixed run with a genuine failure remains a failure. A required outstanding check cannot be reported verified. Preserve the existing nonzero test_command merge blocker.
- The shipped environment guidance and help for worktree provisioning explain that a fresh checkout does not automatically inherit ignored local config. The operator supplies host prerequisites in the normal project-specific way; do not copy credentials, alter env/ visibility, weaken sandbox isolation or introduce a global skip. Commit signing and the revision of FEAT-1073 are outside this task.

## Validation Commands

- `pytest tests/sdd_scripts/test_sdd_done_brief_contract.py -q`
- `pytest tests/sdd_scripts/test_ensure_worktree.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

## Agent Instructions

Keep existing sandbox and credential access unchanged. Use project-owned setup; never execute arbitrary command strings from a worker note. Run asset parity checks before finalizing.

## Completion Note


- Task: TASK-6737
- Feature: fixgroup-764bb104c9e3
- Implementation SHA: b156f589c07bbace166e44d45c933178bece4623
- Closed at (UTC): 2026-12-22T01:25:19+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| close | Unverified: the skipped, mixed and unresolved decision rules are checked as wording only, with no live /sdd-done or worker run. Residual risk: agent adherence to prose rules |
| decision | R6: ensure_worktree.main parser, the three guides, two existing test modules; host-applied procedure text (297de3bd37) already covers configured, fallback and brief lanes |
| reuse_assessment | deferred-test handoff and guidance: existing Completion Note, worker and sdd-done procedures, argparse help, asset sync script. Limits: prose-only rules; CONVENTIONS.md is a seed, so existing installs are not updated |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 158s · Tokens: 103291 (subagent total) |
| validation | merge tier, 102 passed, exit 0 (asset sync, ensure_worktree, sdd-done brief contract) |
