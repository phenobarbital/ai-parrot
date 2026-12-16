# TASK-6529: Review in-file duplication and unsafe reuse independently

**Feature**: FEAT-1038 - Reuse existing code before implementing an SDD task
**Spec**: `sdd/specs/sdd-worker-reuse-first.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6527, TASK-6528
**Assigned-to**: unassigned

## Context

File fidelity and LOC checks miss duplicated behavior inside approved methods.

## Scope

**Ladder**: R2 · reuses Scope review verified: `.claude/agents/code-reviewer.md:90` · est. 60 LOC · M5 Review · G3–G5 · Checklist

Review only after both evidence channels exist. Shared module estimates apply once across their tasks.

**NOT in scope**: Changes outside the file table, new dependencies, runtime schemas or permissions.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/agents/code-reviewer.md` | MODIFY | Compare candidate behavior and require evidence for findings |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/code-reviewer.md` | MODIFY | Keep identical to the tracked source for this host |
| `.agents/agents/code-reviewer/agent.md` | MODIFY | Compare candidate behavior and require evidence for findings |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/code-reviewer/agent.md` | MODIFY | Keep identical to the tracked source for this host |
| `.agent/rules/code-reviewer.md` | MODIFY | Compare candidate behavior and require evidence for findings |
| `.claude/commands/sdd-codereview.md` | MODIFY | Compare candidate behavior and require evidence for findings |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-codereview.md` | MODIFY | Keep identical to the tracked source for this host |
| `.agent/workflows/sdd-codereview.md` | MODIFY | Compare candidate behavior and require evidence for findings |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-codereview.md` | MODIFY | Keep identical to the tracked source for this host |
| `.agents/skills/sdd-codereview/SKILL.md` | MODIFY | Compare candidate behavior and require evidence for findings |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-codereview/SKILL.md` | MODIFY | Keep identical to the tracked source for this host |
| `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_data/sdd-codereview.md` | MODIFY | Compare candidate behavior and require evidence for findings |
| `.claude/agents/sdd-worker.md` | MODIFY | Require independent reuse review at completion |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | Keep identical to the tracked source for this host |
| `.agents/agents/sdd-worker/agent.md` | MODIFY | Require independent reuse review at completion |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` | MODIFY | Keep identical to the tracked source for this host |
| `.agent/agents/sdd-worker/agent.md` | MODIFY | Require independent reuse review at completion |
| `.codex/agents/sdd-worker.toml` | MODIFY | Require independent reuse review at completion |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | Keep identical to the tracked source for this host |

## Codebase Contract (Anti-Hallucination)

Verified on `aa352d4ba6e86e37d991ede1b9dd03ffd4d45ce5`. Refresh line numbers after dependencies land. Stop for contract drift.

### Verified Imports

No Python imports. Preserve host-specific frontmatter and file format.

### Existing Signatures to Use

Preserve the scope review at `.claude/agents/code-reviewer.md:90` and neutral handoff at `.claude/agents/sdd-worker.md:740`.

### Does NOT Exist

No similarity service or LOC rejection threshold. Use existing review channels.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/agents/code-reviewer.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/code-reviewer.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/agents/code-reviewer/agent.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/code-reviewer/agent.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/rules/code-reviewer.md",
      "action": "MODIFY"
    },
    {
      "path": ".claude/commands/sdd-codereview.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-codereview.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-codereview.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-codereview.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-codereview/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-codereview/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_data/sdd-codereview.md",
      "action": "MODIFY"
    },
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
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Needs TASK-6527 for .claude/agents/sdd-worker.md and its worker variants (overlapping edits). Needs TASK-6528 for .claude/agents/sdd-coder.md delivery summary. Review only after both evidence channels exist.

## Implementation Blueprint

### Steps (in order)

1. Inspect both delivery formats. Add a neutral independent diff check to the worker review handoff without disclosing the implementer verdict first.
2. Require both candidate and changed locations, behavioral comparison and smaller remedy. Inspect helpers, inheritance, wrappers, unnecessary dependencies, config and single-use abstractions.
3. Compare the assessment after independent inspection. Request missing proof, preserve severity channels and check §2 safety, debt and tests. Accept justified differences and never reject solely by LOC.

### `.claude/agents/code-reviewer.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .claude/agents/code-reviewer.md:109)
### Code Quality (🟢 Recommended)
```

**FILL IN**: Compare candidate behavior and require evidence for findings. Preserve surrounding rules and apply the ordered steps above.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/code-reviewer.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/code-reviewer.md:109)
### Code Quality (🟢 Recommended)
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.claude/agents/code-reviewer.md` without any additional edits.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `.agents/agents/code-reviewer/agent.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agents/agents/code-reviewer/agent.md:120)
### Code Quality (🟢 Recommended)
```

**FILL IN**: Compare candidate behavior and require evidence for findings. Preserve surrounding rules and apply the ordered steps above.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/code-reviewer/agent.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/code-reviewer/agent.md:120)
### Code Quality (🟢 Recommended)
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.agents/agents/code-reviewer/agent.md` without any additional edits.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `.agent/rules/code-reviewer.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agent/rules/code-reviewer.md:42)
### 5) Code Quality & Readability
```

**FILL IN**: Compare candidate behavior and require evidence for findings. Preserve surrounding rules and apply the ordered steps above.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `.claude/commands/sdd-codereview.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .claude/commands/sdd-codereview.md:57)
#### Code Quality
```

**FILL IN**: Compare candidate behavior and require evidence for findings. Preserve surrounding rules and apply the ordered steps above.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-codereview.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-codereview.md:57)
#### Code Quality
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.claude/commands/sdd-codereview.md` without any additional edits.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `.agent/workflows/sdd-codereview.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agent/workflows/sdd-codereview.md:60)
#### Code Quality
```

**FILL IN**: Compare candidate behavior and require evidence for findings. Preserve surrounding rules and apply the ordered steps above.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-codereview.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-codereview.md:60)
#### Code Quality
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.agent/workflows/sdd-codereview.md` without any additional edits.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `.agents/skills/sdd-codereview/SKILL.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agents/skills/sdd-codereview/SKILL.md:30)
## Guardrails
```

**FILL IN**: Compare candidate behavior and require evidence for findings. Preserve surrounding rules and apply the ordered steps above.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-codereview/SKILL.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-codereview/SKILL.md:30)
## Guardrails
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. Mirror `.agents/skills/sdd-codereview/SKILL.md` without any additional edits.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_data/sdd-codereview.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_data/sdd-codereview.md:64)
## AI-Parrot standards checklist
```

**FILL IN**: Compare candidate behavior and require evidence for findings. Preserve surrounding rules and apply the ordered steps above.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `.claude/agents/sdd-worker.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .claude/agents/sdd-worker.md:574)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Require independent reuse review at completion. Preserve surrounding rules and apply the ordered steps above. The contract anchor below is for orientation only. Attach the review requirement under `## Completion` (verified: .claude/agents/sdd-worker.md:692, occurrences: 1).

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:574)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. The contract anchor below is for orientation only. Attach the review requirement under `## Completion` (verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:692, occurrences: 1). Mirror `.claude/agents/sdd-worker.md` without any additional edits.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `.agents/agents/sdd-worker/agent.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agents/agents/sdd-worker/agent.md:566)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Require independent reuse review at completion. Preserve surrounding rules and apply the ordered steps above. The contract anchor below is for orientation only. Attach the review requirement under `## Completion` (verified: .agents/agents/sdd-worker/agent.md:684, occurrences: 1).

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md:566)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. The contract anchor below is for orientation only. Attach the review requirement under `## Completion` (verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md:684, occurrences: 1). Mirror `.agents/agents/sdd-worker/agent.md` without any additional edits.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `.agent/agents/sdd-worker/agent.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agent/agents/sdd-worker/agent.md:272)
### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)
```

**FILL IN**: Require independent reuse review at completion. Preserve surrounding rules and apply the ordered steps above. The contract anchor below is for orientation only. Attach the review requirement under `## Completion` (verified: .agent/agents/sdd-worker/agent.md:352, occurrences: 1).

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `.codex/agents/sdd-worker.toml` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .codex/agents/sdd-worker.toml:96)
3. Verify the Codebase Contract with rg and targeted source reads.
```

**FILL IN**: Require independent reuse review at completion. Preserve surrounding rules and apply the ordered steps above. The contract anchor below is for orientation only. Attach the review requirement under `Adversarial review before push:` (verified: .codex/agents/sdd-worker.toml:140, occurrences: 1).

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:96)
3. Verify the Codebase Contract with rg and targeted source reads.
```

**FILL IN**: Keep identical to the tracked source for this host. Preserve surrounding rules and apply the ordered steps above. The contract anchor below is for orientation only. Attach the review requirement under `Adversarial review before push:` (verified: packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:140, occurrences: 1). Mirror `.codex/agents/sdd-worker.toml` without any additional edits.

**Why**: File fidelity and LOC checks miss duplicated behavior inside approved methods.

### FILL IN checklist

- [ ] Inspect both delivery formats. Add a neutral independent diff check to the worker review handoff without disclosing the implementer verdict first.
- [ ] Require both candidate and changed locations, behavioral comparison and smaller remedy. Inspect helpers, inheritance, wrappers, unnecessary dependencies, config and single-use abstractions.
- [ ] Compare the assessment after independent inspection. Request missing proof, preserve severity channels and check §2 safety, debt and tests. Accept justified differences and never reject solely by LOC.
- [ ] Resolve every planning marker before delivery.

## Acceptance Criteria

- [ ] AC3–5. Every reviewer handles a small duplicate and an unsafe partial match differently with concrete evidence.
- [ ] AC4. Neutral handoff, output contracts and worker preflight survive. No additional reviewer permissions.
- [ ] AC7. All registered review mirrors agree.

## Validation Commands

- `pytest tests/sdd_scripts/test_necessity_ladder_contract.py::TestNecessityLadderContract::test_task_and_reviewer_bind_the_ladder -q`

## Test Specification

Walk two opposing examples against the review criteria. Verify the in-file duplicate produces a finding and differing authorization semantics do not force reuse.

Additional required asset check: `python scripts/sdd/check_asset_sync.py --check`. Compare to baseline. Static checks do not prove execution behavior.

## Agent Instructions

Use the feature worktree and read §2, §3 and §5 of the spec. Verify dependencies in `sdd/tasks/index/sdd-worker-reuse-first.json` before editing. Follow the active SDD workflow, limit the commit to declared targets and report validation evidence. Only the owning worker finalizes against the implementation SHA via `parrot sdd task finalize`.

## Completion Note

Reserved for verified task finalization.
