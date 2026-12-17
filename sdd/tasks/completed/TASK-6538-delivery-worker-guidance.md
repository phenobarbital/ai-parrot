# TASK-6538: Align host and packaged worker recovery instructions

**Feature**: FEAT-1039 - SDD Coder delivery recovery
**Spec**: `sdd/specs/sdd-coder-delivery-recovery.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1-2h)
**Depends-on**: TASK-6537
**Assigned-to**: unassigned

## Context

A rejected hotfix left no committed diff. The worker could not reconstruct reusable work from branch history. TASK-6537 supplies the recovery_pending cleanup and restart behavior taught to both hosts.

## Scope

**Ladder**: R7 · reuses cleanup, gap D in §6 · est. 90 LOC (M5 total, AC7–8, retention guard and workflow)

Host operator only. Replace automatic attempt-3 fallback on rejection with mandatory recovery inspection. Preserve existing routing and protected-file restrictions. Explain both tool calls, page coverage, five decisions, verified handoff and explicit discard. Add both MCP permissions to Claude. Preserve unrelated worker changes. Compare source and packaged instructions on both hosts. Verify orphan handling, pending cleanup and blocked fallback are consistent.

**NOT in scope**: Changes outside the table, broadening sandbox access or bypassing fidelity. Host-only protected configuration. Do not send this task to a coder seat.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/agents/sdd-worker.md` | MODIFY | Claude worker |
| `.codex/agents/sdd-worker.toml` | MODIFY | Codex worker |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | Packaged Claude worker |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | Packaged Codex worker |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | Cross-host recovery guidance parity |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use pathlib.Path from the TASK-6534 test module. Claude rejection instructions at .claude/agents/sdd-worker.md:461 and Codex fallback at .codex/agents/sdd-worker.toml:127.

### Existing Signatures to Use

Preserve existing file format and host-specific frontmatter. Claude rejection instructions at .claude/agents/sdd-worker.md:461 and Codex fallback at .codex/agents/sdd-worker.toml:127.

### Does NOT Exist

Current attempt-3 fallback does not require a recovery receipt.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/agents/sdd-worker.md",
      "action": "MODIFY"
    },
    {
      "path": ".codex/agents/sdd-worker.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Host operator only. Replace automatic attempt-3 fallback on rejection with mandatory recovery inspection. Preserve existing routing and protected-file restrictions.

Explain both tool calls, page coverage, five decisions, verified handoff and explicit discard. Add both MCP permissions to Claude. Preserve unrelated worker changes.

Compare source and packaged instructions on both hosts. Verify orphan handling, pending cleanup and blocked fallback are consistent.

## Implementation Blueprint

### Steps (in order)

1. Host operator only. Replace automatic attempt-3 fallback on rejection with mandatory recovery inspection. Preserve existing routing and protected-file restrictions.
2. Explain both tool calls, page coverage, five decisions, verified handoff and explicit discard. Add both MCP permissions to Claude. Preserve unrelated worker changes.
3. Compare source and packaged instructions on both hosts. Verify orphan handling, pending cleanup and blocked fallback are consistent.

### `.claude/agents/sdd-worker.md` (MODIFY)

Anchor `name: sdd-worker` (.claude/agents/sdd-worker.md:2). Occurrences: 1, verified with grep -Fc.

Explain both tool calls, page coverage, five decisions, verified handoff and explicit discard. Add both MCP permissions to Claude. Preserve unrelated worker changes. Update tools and rejection instructions.

### `.codex/agents/sdd-worker.toml` (MODIFY)

Anchor `You are the SDD worker for this repository.` (.codex/agents/sdd-worker.toml:5). Occurrences: 1, verified with grep -Fc.

Explain both tool calls, page coverage, five decisions, verified handoff and explicit discard. Add both MCP permissions to Claude. Preserve unrelated worker changes. Update Codex fallback and resume instructions.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` (MODIFY)

Anchor `name: sdd-worker` (packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:2). Occurrences: 1, verified with grep -Fc.

Explain both tool calls, page coverage, five decisions, verified handoff and explicit discard. Add both MCP permissions to Claude. Preserve unrelated worker changes. Update tools and rejection instructions.

### `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` (MODIFY)

Anchor `You are the SDD worker for this repository.` (packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:5). Occurrences: 1, verified with grep -Fc.

Explain both tool calls, page coverage, five decisions, verified handoff and explicit discard. Add both MCP permissions to Claude. Preserve unrelated worker changes. Update Codex fallback and resume instructions.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` (MODIFY)

Verify one planned anchor from TASK-6534 at line 1 before editing, `"""Admission and lossless recovery regressions for FEAT-1039."""`. Add a synchronous pytest case resolving the checkout from the test file. Check both tools and mandatory review before fallback in each host and packaged copy, including Claude permissions. Preserve host-specific formatting.

### FILL IN checklist

- [ ] Verify all anchors against the dependency HEAD and complete the scoped edits.
- [ ] All four worker files agree on mandatory review. Neither host permits manual merge or blind disposal.
- [ ] Remove all planning markers and record validation evidence.

## Acceptance Criteria

- [ ] All four worker files agree on mandatory review. Neither host permits manual merge or blind disposal.
- [ ] Compare source and packaged instructions on both hosts. Verify orphan handling, pending cleanup and blocked fallback are consistent.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`

## Test Specification

All four worker files agree on mandatory review. Neither host permits manual merge or blind disposal.

Compare source and packaged instructions on both hosts. Verify orphan handling, pending cleanup and blocked fallback are consistent. Compare both packaged copies to their respective sources and inspect tool permissions explicitly.

## Agent Instructions

Host operator only. Keep protected files out of seat dispatch. Verify dependencies in sdd/tasks/index/sdd-coder-delivery-recovery.json. Confirm anchors before editing. Run the listed checks, commit only declared changes and use parrot sdd task finalize with actual HEAD and evidence.

## Completion Note


- Task: TASK-6538
- Feature: sdd-coder-delivery-recovery
- Implementation SHA: ef07ed3a9f4bdec940c88fbdc935999595c25ca7
- Closed at (UTC): 2026-12-17T00:53:58+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deviation | Host-only task. Prompt edits by the host operator (e20fdfb859); parity test by orchestrator (ef07ed3a95). No coder delivery to review. |
| seat_summary | Seat: none (host operator) · Backend: n/a · Model: n/a · Attempts: 2 failed coder attempts (ergo, glm: no delivery) · Duration: n/a · Tokens: n/a |
