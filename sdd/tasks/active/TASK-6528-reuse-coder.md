# TASK-6528: Require fresh reuse evidence from delegated coders

**Feature**: FEAT-1038 - Reuse existing code before implementing an SDD task
**Spec**: `sdd/specs/sdd-worker-reuse-first.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6526
**Assigned-to**: unassigned

## Context

Delegated seats can have a different revision or no command reader. They must verify the live checkout themselves.

## Scope

**Ladder**: R2 · reuses Contract step verified: `.claude/agents/sdd-coder.md:143` · est. 32 LOC · M3 Coder · G2–G4 · Instructions

**Ladder**: R2 · reuses Summary verified: `.agents/agents/sdd-coder/agent.md:168` · est. 32 LOC · M4 Evidence · G3, G5 · Output guidance

Only the two coder definitions and their packaged copies. Shared module estimates apply once across their tasks.

**NOT in scope**: Changes outside the file table, new dependencies, runtime schemas or permissions.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/agents/sdd-coder.md` | MODIFY | Check live sources at step b and preserve JSON summary requirements |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md` | MODIFY | Keep identical to the tracked source for this host |
| `.agents/agents/sdd-coder/agent.md` | MODIFY | Check live sources at step b and preserve JSON summary requirements |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md` | MODIFY | Keep identical to the tracked source for this host |

## Codebase Contract (Anti-Hallucination)

Verified on `aa352d4ba6e86e37d991ede1b9dd03ffd4d45ce5`. Refresh line numbers after dependencies land. Stop for contract drift.

### Verified Imports

No Python imports. Preserve host-specific frontmatter and file format.

### Existing Signatures to Use

Preserve `.claude/agents/sdd-coder.md:143` and the existing summary at `.agents/agents/sdd-coder/agent.md:168`. No public API changes.

### Does NOT Exist

No dedicated assessment field in the delivery contract. Preserve summary and existing STOP output.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/agents/sdd-coder.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/agents/sdd-coder/agent.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Needs TASK-6526 for .claude/commands/sdd-reuse-first.md. Only the two coder definitions and their packaged copies.

## Implementation Blueprint

### Steps (in order)

1. Use the procedure from TASK-6526 at step b before step c. Include a bounded fallback with the first sufficient rung, R7 search evidence, affected sites and protections even when the procedure file is unavailable.
2. Recheck on retry, rebase or feedback. Retain evidence only for unchanged revision and scope. Missing material source or incompatible CREATE triggers the existing STOP route without task edits.
3. Put assessment and closing text inside the existing DevelopmentOutput summary alongside feedback. Preserve valid JSON, lessons, validation and commit fields.

### `.claude/agents/sdd-coder.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .claude/agents/sdd-coder.md:143)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Check live sources at step b and preserve JSON summary requirements. Preserve surrounding rules and apply the ordered steps above.

**Why**: Delegated seats can have a different revision or no command reader. They must verify the live checkout themselves.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md:143)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.claude/agents/sdd-coder.md` without any additional edits.

**Why**: Delegated seats can have a different revision or no command reader. They must verify the live checkout themselves.

### `.agents/agents/sdd-coder/agent.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agents/agents/sdd-coder/agent.md:84)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Check live sources at step b and preserve JSON summary requirements. Preserve surrounding rules and apply the ordered steps above.

**Why**: Delegated seats can have a different revision or no command reader. They must verify the live checkout themselves.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md:84)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.agents/agents/sdd-coder/agent.md` without any additional edits.

**Why**: Delegated seats can have a different revision or no command reader. They must verify the live checkout themselves.

### FILL IN checklist

- [ ] Use the procedure from TASK-6526 at step b before step c. Include a bounded fallback with the first sufficient rung, R7 search evidence, affected sites and protections even when the procedure file is unavailable.
- [ ] Recheck on retry, rebase or feedback. Retain evidence only for unchanged revision and scope. Missing material source or incompatible CREATE triggers the existing STOP route without task edits.
- [ ] Put assessment and closing text inside the existing DevelopmentOutput summary alongside feedback. Preserve valid JSON, lessons, validation and commit fields.
- [ ] Resolve every planning marker before delivery.

## Acceptance Criteria

- [ ] AC1–3. Both host bodies require independent verification before editing and no false absence claim on tool failure.
- [ ] AC4–5. No new JSON keys or prose outside JSON. Failure cannot yield success evidence. Prompt pairs match.

## Validation Commands

- `pytest tests/sdd_scripts/test_necessity_ladder_contract.py::TestNecessityLadderContract::test_task_and_reviewer_bind_the_ladder -q`

## Test Specification

Inspect source and packaged bodies for ordering, then compare a normal summary and a stale retry against the existing output and STOP sections.

Additional required asset check: `python scripts/sdd/check_asset_sync.py --check`. Compare to baseline. Static checks do not prove execution behavior.

## Agent Instructions

Use the feature worktree and read §2, §3 and §5 of the spec. Verify dependencies in `sdd/tasks/index/sdd-worker-reuse-first.json` before editing. Follow the active SDD workflow, limit the commit to declared targets and report validation evidence. Only the owning worker finalizes against the implementation SHA via `parrot sdd task finalize`.

## Completion Note

Reserved for verified task finalization.
