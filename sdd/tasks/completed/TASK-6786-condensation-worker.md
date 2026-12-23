# TASK-6786: Wire validation fallback in all worker prompts

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6779, TASK-6785
**Assigned-to**: unassigned

## Context

Add the new tool to existing explicit allowlists and wire the finished validation handle into all prompt variants. Start with recording alone until measured baseline savings are available. The worker must not read and resend a log to invoke the tool. See spec §3 and §5. TASK-6779 supplies candidate instructions in the same seven assets. TASK-6785 supplies coder_condense_validation outcome contract.

## Scope

**Ladder**: M2 condensation · R7 · `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:238`. Nothing covers it: Does NOT Exist `coder_condense_validation` (query: `rg coder_condense_validation packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC3–6 · bounded operation, reporting and worker rules · 155

Deliver wire validation fallback in all worker prompts. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.agents/agents/sdd-worker/agent.md` | MODIFY | Wire validation fallback in all worker prompts |
| `.agent/agents/sdd-worker/agent.md` | MODIFY | Wire validation fallback in all worker prompts |
| `.codex/agents/sdd-worker.toml` | MODIFY | Wire validation fallback in all worker prompts |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | Wire validation fallback in all worker prompts |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` | MODIFY | Wire validation fallback in all worker prompts |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | Wire validation fallback in all worker prompts |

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

UtilityCall and coder_condense_validation are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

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

1. Add the new tool to existing explicit allowlists and wire the finished validation handle into all prompt variants. Start with recording alone until measured baseline savings are available. The worker must not read and resend a log to invoke the tool.
2. Use successful checked text only as a reading aid. On fallback or tool error do the work locally once and record one fallback candidate using the same action UUID. If MCP is absent continue locally and disclose the measurement gap. Keep retries, verification, merge and close with the worker and engine.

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

- [ ] Local and packaged instructions agree on both names, one-attempt behavior, action IDs and original evidence.
- [ ] The operation list contains only log condensation pending evidence from two or three real features.

## Acceptance Criteria

- [ ] Local and packaged instructions agree on both names, one-attempt behavior, action IDs and original evidence.
- [ ] The operation list contains only log condensation pending evidence from two or three real features.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py::test_toolkit_exposes_execution_lifecycle_tools`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Use fixture data for any ledger, usage or provider inputs.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note

Implemented by the orchestrator (sdd-worker, claude-sonnet-5-6) after both codex attempts ended as empty
deliveries: `.agents/` and `.codex/` are read-only for those seats (issue:38564036f855).

- Commits: edd4a5001e (six declared assets), 1a42e34970 (review fix: the fallback loop section must not name
  `coder_run_validation`), 42b25f357c (host-applied `.claude/agents/sdd-worker.md`, copied by the user).
- Verification: `cmp` parity of the Claude asset and its packaged copy; 344 contract, toolkit and feedback tests
  passed.
- Reuse Assessment: validation-log condensation wiring; existing tool `coder_condense_validation`. Decision: R7,
  prompt text only.
- Close: no independent review of the prompt wording yet; it is covered by the feature code review.
