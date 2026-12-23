# HOTFIX-77608d953504-1: Align worker startup reads with the active gate

**Feature**: BRIEF-77608d953504
**Spec**: `sdd/briefs/worker-startup-gate.brief.md`
**Status**: pending
**Priority**: low
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

## Context and scope

When preflight reports reachable, the worker must still resolve its feature or brief before the engine responds. Replace the incompatible metadata recipes in startup steps 0, 1 and the brief review-profile read with instructions supported by the existing gate. Carry returned values across tool calls in worker context. Locate the index before reading metadata if the spec path is not yet known. Use the host lane for the protected prompt. Keep the two distributed copies identical.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/agents/sdd-worker.md` | MODIFY | Canonical startup instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | Installed prompt |
| `packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py` | MODIFY | Contract test against prompt content |

## Codebase contract

Use the existing gate_decision(payload, *, environ) entry point for the active hook. Compare metadata handling with the repository’s sdd_meta parser and existing startup precedence rules. Reuse fixtures in the gate test module.

## Complexity Contract

```json
{"schema_version":1,"targets":[{"path":".claude/agents/sdd-worker.md","action":"MODIFY"},{"path":"packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md","action":"MODIFY"},{"path":"packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py","action":"MODIFY"}],"contract_symbols":["sym:packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py#gate_decision"]}
```

## Acceptance criteria

- A worker can obtain type, base branch, current worktree status and index from a cold start. Preserve default and invalid-base behavior, feature matching precedence, no-match handling and the brief worktree requirement.
- A brief's review profile retains the existing fallback and single-task rules.
- With reachable preflight and no engine mark, check the actual documented metadata operations using the hook. Make the test fail if an incompatible executable snippet is added back. Ensure coverage cannot pass on an empty set of operations. Distinguish later closure examples from startup reads.
- The canonical and installed prompts match. Existing gate denial tests still pass.

## Validation commands

Run `PYTHONPATH=packages/ai-parrot/src pytest -q packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py` in the shared environment, logging output under artifacts/logs/. Run `cmp .claude/agents/sdd-worker.md packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md`.

## Completion Note

Pending implementation.
