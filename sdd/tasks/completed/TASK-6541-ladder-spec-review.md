# TASK-6541: Run the ladder check before manual Lean Review

**Feature**: FEAT-909 - Deterministic check of a spec's Necessity Ladder
**Spec**: `sdd/specs/sdd-spec-ladder-check.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6540
**Assigned-to**: unassigned

## Context

Authors need the computed totals before approval. L6, L7, L8 and L10 still require judgment.

## Scope

**Ladder**: R7 · reuses §5a Lean Review (FEAT-908) and the §5b wording for exit codes — verified: `.claude/commands/sdd-spec.md:612`. Nothing covers it: Does NOT Exist a `parrot sdd spec ladder` mention (query: `git grep -l -F "spec ladder" -- .claude .agent .agents` → 0 files) · est. ~25 LOC · M3: `/sdd-spec` §5a calls the command · G5 · one paragraph + one fenced command × 2 full twins, one bullet in the codex twin

**NOT in scope**: Changes outside the table, edits to sample specs, changes to rung semantics or new dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/commands/sdd-spec.md` | MODIFY | Run the CLI before manual review |
| `.agent/workflows/sdd-spec.md` | MODIFY | Run the CLI before manual review |
| `.agents/skills/sdd-spec/SKILL.md` | MODIFY | Run the CLI before manual review |

## Codebase Contract (Anti-Hallucination)

Verified at `4fe166d68bcd21ecd0c3ab39d185b16b295fe0cc`. Use the current anchors below in place of historical design citations.

### Verified Imports

No imports. Use the existing Markdown command and skill formats.

### Existing Signatures to Use

The verb from TASK-6540 accepts a positional spec and optional --root and --json. The anchors below supersede the pre-FEAT-908 absence notes in §6.

### Does NOT Exist

The three Lean Review locations now exist. No mechanical ladder call there yet. Do not remove the manual steps.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/commands/sdd-spec.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-spec.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-spec/SKILL.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Needs TASK-6540 for the registered spec ladder verb in packages/ai-parrot/src/parrot/sdd/cli.py. Touches only the three source instructions.

## Implementation Blueprint

### Steps (in order)

1. Check the installed verb help first. Place the identical block immediately below each §5a heading so manual review sees the computed results.
2. Extend the existing skill bullet without disturbing the consequence gate. Preserve the host frontmatter and all manual checks. Leave packaged copies to the asset task.

### `.claude/commands/sdd-spec.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .claude/commands/sdd-spec.md:678)
### 5a. Lean Review (checks the Necessity Ladder — never asks)
```

Insert immediately after the heading and before the existing paragraph.

````markdown
Run the mechanical checks first:
```bash
parrot sdd spec ladder sdd/specs/<feature-name>.spec.md
```

Exit codes: `0` pass or skipped · `1` findings · `2` invalid table. It covers L1–L5 and L9 and
verifies the `Totals` line; fix every `ERROR` in the spec and re-run. **Refuse
`**Status**: approved` on a non-zero exit.** Copy the `Ladder:` line it prints into the §7
output. L6, L7, L8 and L10 are still checked by hand, below.
````

**Why**: Authors need the computed totals before approval. L6, L7, L8 and L10 still require judgment.

### `.agent/workflows/sdd-spec.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agent/workflows/sdd-spec.md:682)
### 5a. Lean Review (checks the Necessity Ladder — never asks)
```

Insert immediately after the heading and before the existing paragraph.

````markdown
Run the mechanical checks first:
```bash
parrot sdd spec ladder sdd/specs/<feature-name>.spec.md
```

Exit codes: `0` pass or skipped · `1` findings · `2` invalid table. It covers L1–L5 and L9 and
verifies the `Totals` line; fix every `ERROR` in the spec and re-run. **Refuse
`**Status**: approved` on a non-zero exit.** Copy the `Ladder:` line it prints into the §7
output. L6, L7, L8 and L10 are still checked by hand, below.
````

**Why**: Authors need the computed totals before approval. L6, L7, L8 and L10 still require judgment.

### `.agents/skills/sdd-spec/SKILL.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agents/skills/sdd-spec/SKILL.md:178)
   - Run the Lean Review (full procedure §5a, checks L1–L10) before the consequence gate; never
```

Append to the Lean Review bullet after its continuation line.

```text
Start with `parrot sdd spec ladder <spec>` (exit 0 pass/skipped · 1 findings · 2 invalid).
```

**Why**: Authors need the computed totals before approval. L6, L7, L8 and L10 still require judgment.

### FILL IN checklist

- [ ] Check the installed verb help first. Place the identical block immediately below each §5a heading so manual review sees the computed results.
- [ ] Extend the existing skill bullet without disturbing the consequence gate. Preserve the host frontmatter and all manual checks. Leave packaged copies to the asset task.
- [ ] Resolve all planning markers and verify the resulting diff against AC11.

## Acceptance Criteria

- [ ] AC6. Both full command bodies remain identical below frontmatter. The skill names the same command. All paths require a zero exit for approval.
- [ ] AC4, AC6. Copy the computed Ladder line to §7. Keep manual review and the consequence gate intact.

## Validation Commands

- `pytest tests/sdd_scripts/test_necessity_ladder_contract.py -q`
- `pytest tests/sdd_scripts/test_command_contracts.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_consult_step_twins.py -q`

## Test Specification

Compare both full bodies after removing frontmatter. Confirm a failing exit prevents approval and the §5b gate remains reachable after success.

## Agent Instructions

Use the feature worktree. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-spec-ladder-check.json`. Recheck anchors before edits. Follow the active SDD workflow, commit only declared changes and report exact validation evidence. The owning worker finalizes against the implementation SHA via `parrot sdd task finalize`.

## Completion Note

- Implementation SHA: 1f24399a6c27a5547745b36509f4dde7eddaf31f
- Implemented from the host by the repository owner; no coder seat (coders may not edit `.claude/commands/`).
- Worker review: blueprint block verbatim under both 5a headings, codex bullet extended, only the three contract files changed, no findings.
- Validation (run by the worker): test_necessity_ladder_contract.py, test_command_contracts.py, test_consult_step_twins.py - 80 passed.
- Closed with `scripts/sdd/close_task.sh`, not `parrot sdd task finalize`: finalize's fidelity check rejects any commit that touches `.claude/`.
