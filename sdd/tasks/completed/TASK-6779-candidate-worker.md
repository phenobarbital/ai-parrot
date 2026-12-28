# TASK-6779: Record local actions in worker instructions

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6778
**Assigned-to**: unassigned

## Context

Add the candidate tool to each explicit allowlist that exists. In each worker prompt specify one worker-generated UUID per non-code action, one short action slug, and origin self for local work. See spec §3 and §5. TASK-6778 supplies coder_record_candidate tool signature.

## Scope

**Ladder**: M1 candidates · R7 · `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84`. Nothing covers it: Does NOT Exist `UtilityCandidate` (query: `rg UtilityCandidate packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC1–2 · typed events, tool, replay, worker instructions · 110

Deliver record local actions in worker instructions. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.agents/agents/sdd-worker/agent.md` | MODIFY | Record local actions in worker instructions |
| `.agent/agents/sdd-worker/agent.md` | MODIFY | Record local actions in worker instructions |
| `.codex/agents/sdd-worker.toml` | MODIFY | Record local actions in worker instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | Record local actions in worker instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` | MODIFY | Record local actions in worker instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | Record local actions in worker instructions |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Text-only edit. The worker consumes the registered tool names and scopes described below.

### Existing Signatures to Use

- `.agents/agents/sdd-worker/agent.md:500` — `Keep `recovery_required` blocked until completion/termination evidence is available. Then continue with "## Completion" (code review, push, summary with the per-model table).`
- `.agent/agents/sdd-worker/agent.md:378` — `## Completion`
- `.codex/agents/sdd-worker.toml:4` — `developer_instructions = """`
- `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:562` — `Keep `recovery_required` blocked until completion/termination evidence is available. Then continue with "## Completion" (code review, push, summary with the per-model table).`
- `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md:500` — `Keep `recovery_required` blocked until completion/termination evidence is available. Then continue with "## Completion" (code review, push, summary with the per-model table).`
- `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:4` — `developer_instructions = """`

### Does NOT Exist

UtilityCandidate and coder_record_candidate are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".agents/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/agents/sdd-worker/agent.md",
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
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)

1. Add the candidate tool to each explicit allowlist that exists. In each worker prompt specify one worker-generated UUID per non-code action, one short action slug, and origin self for local work.
2. Exclude recording itself. If recording fails, disclose the gap and continue the feature. Without MCP do local work and disclose missing measurements. Keep the candidate-only rollout free of provider calls.

### `.agents/agents/sdd-worker/agent.md` (MODIFY)

Verbatim anchor at line 726, 1 exact occurrence.

```text
## Completion
```

Insert the worker instructions from the ordered steps immediately before Completion.

### `.agent/agents/sdd-worker/agent.md` (MODIFY)

Verbatim anchor at line 378, 1 exact occurrence.

```text
## Completion
```

Insert the worker instructions from the ordered steps immediately before Completion.

### `.codex/agents/sdd-worker.toml` (MODIFY)

Verbatim anchor at line 4, 1 exact occurrence.

```text
developer_instructions = """
```

Insert the worker instructions from the ordered steps inside developer_instructions.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` (MODIFY)

Verbatim anchor at line 775, 1 exact occurrence.

```text
## Completion
```

Extend the explicit MCP tool list on its existing tools line. Insert the worker instructions from the ordered steps immediately before Completion.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` (MODIFY)

Verbatim anchor at line 726, 1 exact occurrence.

```text
## Completion
```

Insert the worker instructions from the ordered steps immediately before Completion.

### `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` (MODIFY)

Verbatim anchor at line 4, 1 exact occurrence.

```text
developer_instructions = """
```

Insert the worker instructions from the ordered steps inside developer_instructions.

### Host-applied worker configuration (verification only)

At implementation, the host applies this task’s instruction and allowlist changes to `.claude/agents/sdd-worker.md` in the feature checkout. Its verified anchor is `## Completion` (1 occurrence). The task owns the packaged Claude copy. Verify byte parity with `cmp .claude/agents/sdd-worker.md packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` before marking the task complete. Record the host commit and parity result.

### FILL IN checklist

- [ ] All seven worker assets describe the same candidate semantics.
- [ ] Bookkeeping and recording failures cannot recursively generate candidates or block completion.

## Acceptance Criteria

- [ ] All seven worker assets describe the same candidate semantics.
- [ ] Bookkeeping and recording failures cannot recursively generate candidates or block completion.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py::test_toolkit_exposes_execution_lifecycle_tools`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Use fixture data for any ledger, usage or provider inputs.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6779
- Feature: sdd-coder-utility-seat
- Implementation SHA: aa24adc2b93dcf4e13d4cc0aa661202a89672370
- Closed at (UTC): 2026-12-23T14:21:05+00:00
- Fix commits: 4271135c3c76a466ffda97430523cdf41ad1870b

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_notes | Host-applied .claude/agents/sdd-worker.md in 1319fef62d (copied by the user), cmp parity verified, 255 contract tests passed. |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 3 · Duration: 909s · Tokens: n/a |
