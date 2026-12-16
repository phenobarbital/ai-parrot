# TASK-6527: Require inspection and evidence in worker and direct execution

**Feature**: FEAT-1038 - Reuse existing code before implementing an SDD task
**Spec**: `sdd/specs/sdd-worker-reuse-first.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6526
**Assigned-to**: unassigned

## Context

Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

## Scope

**Ladder**: R2 · reuses Contract step verified: `.claude/agents/sdd-worker.md:574` · est. 65 LOC · M2 Worker · G1, G2, G4 · Instructions

**Ladder**: R2 · reuses Summary verified: `.agents/agents/sdd-coder/agent.md:168` · est. 32 LOC · M4 Evidence · G3, G5 · Output guidance

Only worker and direct start prompts. Shared module estimates apply once across their tasks.

**NOT in scope**: Changes outside the file table, new dependencies, runtime schemas or permissions.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/agents/sdd-worker.md` | MODIFY | Require preflight before direct edits and carry evidence into completion |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | Keep identical to the tracked source for this host |
| `.agents/agents/sdd-worker/agent.md` | MODIFY | Require preflight before direct edits and carry evidence into completion |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` | MODIFY | Keep identical to the tracked source for this host |
| `.agent/agents/sdd-worker/agent.md` | MODIFY | Require preflight before direct edits and carry evidence into completion |
| `.codex/agents/sdd-worker.toml` | MODIFY | Require preflight before direct edits and carry evidence into completion |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | Keep identical to the tracked source for this host |
| `.claude/commands/sdd-start.md` | MODIFY | Run preflight before implementation and any writer handoff |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-start.md` | MODIFY | Keep identical to the tracked source for this host |
| `.agent/workflows/sdd-start.md` | MODIFY | Run preflight before implementation and any writer handoff |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-start.md` | MODIFY | Keep identical to the tracked source for this host |
| `.agents/skills/sdd-start/SKILL.md` | MODIFY | Run preflight before implementation and any writer handoff |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-start/SKILL.md` | MODIFY | Keep identical to the tracked source for this host |

## Codebase Contract (Anti-Hallucination)

Verified on `aa352d4ba6e86e37d991ede1b9dd03ffd4d45ce5`. Refresh line numbers after dependencies land. Stop for contract drift.

### Verified Imports

No Python imports. Preserve host-specific frontmatter and file format.

### Existing Signatures to Use

Preserve the stale reference rule at `.claude/agents/sdd-worker.md:580` for equivalent corrections only. Follow each host’s contract and closeout steps.

### Does NOT Exist

No automatic reconciliation API. Do not equate approval of an interface with permission to expand scope.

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
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md",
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
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml",
      "action": "MODIFY"
    },
    {
      "path": ".claude/commands/sdd-start.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-start.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-start.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-start.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-start/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-start/SKILL.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Needs TASK-6526 for .claude/commands/sdd-reuse-first.md. Only worker and direct start prompts.

## Implementation Blueprint

### Steps (in order)

1. Read the command from TASK-6526. Require the editing seat to run it after contract verification and before any edit, including direct start, brief, hotfix, legacy and fallback paths.
2. In coordinator mode delegate the inspection to a seat with source access. Send a targeted writer only a prechecked blueprint. Preserve locks and bounded reads.
3. Verify returned evidence against the diff before acceptance. Request missing evidence. Carry it into the completion narrative and terminal report while preserving existing state ownership.
4. Distinguish a stale path correction from a redundant CREATE or changed rung. Block the latter and route to the owner with §2 evidence.

### `.claude/agents/sdd-worker.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .claude/agents/sdd-worker.md:574)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Require preflight before direct edits and carry evidence into completion. Preserve surrounding rules and apply the ordered steps above.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:574)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.claude/agents/sdd-worker.md` without any additional edits.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### `.agents/agents/sdd-worker/agent.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agents/agents/sdd-worker/agent.md:566)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Require preflight before direct edits and carry evidence into completion. Preserve surrounding rules and apply the ordered steps above.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md:566)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.agents/agents/sdd-worker/agent.md` without any additional edits.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### `.agent/agents/sdd-worker/agent.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agent/agents/sdd-worker/agent.md:272)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Require preflight before direct edits and carry evidence into completion. Preserve surrounding rules and apply the ordered steps above.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### `.codex/agents/sdd-worker.toml` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .codex/agents/sdd-worker.toml:96)
3. Verify the Codebase Contract with rg and targeted source reads.
```

**FILL IN**: Require preflight before direct edits and carry evidence into completion. Preserve surrounding rules and apply the ordered steps above.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:96)
3. Verify the Codebase Contract with rg and targeted source reads.
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.codex/agents/sdd-worker.toml` without any additional edits.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### `.claude/commands/sdd-start.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .claude/commands/sdd-start.md:223)
### 7. Begin Implementation (in the worktree)
```

**FILL IN**: Run preflight before implementation and any writer handoff. Preserve surrounding rules and apply the ordered steps above.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-start.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-start.md:223)
### 7. Begin Implementation (in the worktree)
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.claude/commands/sdd-start.md` without any additional edits.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### `.agent/workflows/sdd-start.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agent/workflows/sdd-start.md:220)
### 7. Begin Implementation (in the worktree)
```

**FILL IN**: Run preflight before implementation and any writer handoff. Preserve surrounding rules and apply the ordered steps above.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-start.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-start.md:220)
### 7. Begin Implementation (in the worktree)
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.agent/workflows/sdd-start.md` without any additional edits.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### `.agents/skills/sdd-start/SKILL.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agents/skills/sdd-start/SKILL.md:27)
## Guardrails
```

**FILL IN**: Run preflight before implementation and any writer handoff. Preserve surrounding rules and apply the ordered steps above.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-start/SKILL.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-start/SKILL.md:27)
## Guardrails
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.agents/skills/sdd-start/SKILL.md` without any additional edits.

**Why**: Workers can edit locally, delegate or hand off a mechanical blueprint. A preflight must precede every write.

### FILL IN checklist

- [ ] Read the command from TASK-6526. Require the editing seat to run it after contract verification and before any edit, including direct start, brief, hotfix, legacy and fallback paths.
- [ ] In coordinator mode delegate the inspection to a seat with source access. Send a targeted writer only a prechecked blueprint. Preserve locks and bounded reads.
- [ ] Verify returned evidence against the diff before acceptance. Request missing evidence. Carry it into the completion narrative and terminal report while preserving existing state ownership.
- [ ] Distinguish a stale path correction from a redundant CREATE or changed rung. Block the latter and route to the owner with §2 evidence.
- [ ] Resolve every planning marker before delivery.

## Acceptance Criteria

- [ ] AC1–3. Every host checks before editing and cannot silently correct a scope conflict or close it as successful.
- [ ] AC4. Coordinators need no extra source permissions. Human summaries include omissions, unchecked work and risk.
- [ ] AC7. Packaged and source prompts agree and Codex TOML remains valid.

## Validation Commands

- `pytest tests/sdd_scripts/test_necessity_ladder_contract.py::TestNecessityLadderContract::test_task_and_reviewer_bind_the_ladder -q`

## Test Specification

Trace direct, delegated, no-Ladder and fallback routes to their first edit. Check that the summary obligation precedes finalize.

Additional required asset check: `python scripts/sdd/check_asset_sync.py --check`. Compare to baseline. Static checks do not prove execution behavior.

## Agent Instructions

Use the feature worktree and read §2, §3 and §5 of the spec. Verify dependencies in `sdd/tasks/index/sdd-worker-reuse-first.json` before editing. Follow the active SDD workflow, limit the commit to declared targets and report validation evidence. Only the owning worker finalizes against the implementation SHA via `parrot sdd task finalize`.

## Completion Note

Reserved for verified task finalization.
