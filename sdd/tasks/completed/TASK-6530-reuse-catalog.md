# TASK-6530: Extend the project reuse catalog with verified primitives

**Feature**: FEAT-1038 - Reuse existing code before implementing an SDD task
**Spec**: `sdd/specs/sdd-worker-reuse-first.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

The portable seed is intentionally empty. The AI-Parrot catalog already covers four preferred packages.

## Scope

**Ladder**: R2 · reuses Catalog verified: `.claude/rules/codebase-conventions.md:30` · est. 18 LOC · M6 Conventions · G2 · Additional entries

Only the three project rule copies. Existing definitions are read-only inputs. Shared module estimates apply once across their tasks.

**NOT in scope**: Changes outside the file table, new dependencies, runtime schemas or permissions.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/rules/codebase-conventions.md` | MODIFY | Extend the existing project catalog with six verified entries |
| `.agent/rules/codebase-conventions.md` | MODIFY | Extend the existing project catalog with six verified entries |
| `packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md` | MODIFY | Extend the existing project catalog with six verified entries |

## Codebase Contract (Anti-Hallucination)

Verified on `aa352d4ba6e86e37d991ede1b9dd03ffd4d45ce5`. Refresh line numbers after dependencies land. Stop for contract drift.

### Verified Imports

No Python imports. Preserve host-specific frontmatter and file format.

### Existing Signatures to Use

- HTTPService, AbstractClient — HTTP and model calls — `packages/ai-parrot/src/parrot/interfaces/http.py:143`, `packages/ai-parrot/src/parrot/clients/base.py:356`
- tool, AbstractTool, AbstractToolkit — functions and collections — `packages/ai-parrot/src/parrot/tools/decorators.py:59`, `packages/ai-parrot/src/parrot/tools/abstract.py:423`, `packages/ai-parrot/src/parrot/tools/toolkit.py:232`
- AgentCrew — orchestration — `packages/ai-parrot/src/parrot/bots/flows/crew/crew.py:161` |

### Does NOT Exist

No project catalog in the portable seed. Never populate it with local packages.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/rules/codebase-conventions.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/rules/codebase-conventions.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/interfaces/http.py#HTTPService",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient",
    "sym:packages/ai-parrot/src/parrot/tools/decorators.py#tool",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit",
    "sym:packages/ai-parrot/src/parrot/bots/flows/crew/crew.py#AgentCrew"
  ]
}
```

## Implementation Notes

Only the three project rule copies. Existing definitions are read-only inputs.

## Implementation Blueprint

### Steps (in order)

1. Verify each §6 catalog definition and its use case. Extend the existing table in place with HTTP, client, tool and orchestration entries.
2. Keep asyncdb, navconfig, navigator-auth and navigator-eventbus. Prefer a suitable project component before another dependency.
3. Replicate the exact bytes in both rule copies. Leave sdd/CONVENTIONS.md and distributed seeds untouched.

### `.claude/rules/codebase-conventions.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .claude/rules/codebase-conventions.md:30)
## Reuse first — check these before writing new code
```

**FILL IN**: Extend the existing project catalog with six verified entries. Preserve surrounding rules and apply the ordered steps above.

**Why**: The portable seed is intentionally empty. The AI-Parrot catalog already covers four preferred packages.

### `.agent/rules/codebase-conventions.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: .agent/rules/codebase-conventions.md:30)
## Reuse first — check these before writing new code
```

**FILL IN**: Extend the existing project catalog with six verified entries. Preserve surrounding rules and apply the ordered steps above.

**Why**: The portable seed is intentionally empty. The AI-Parrot catalog already covers four preferred packages.

### `packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md:30)
## Reuse first — check these before writing new code
```

**FILL IN**: Extend the existing project catalog with six verified entries. Preserve surrounding rules and apply the ordered steps above.

**Why**: The portable seed is intentionally empty. The AI-Parrot catalog already covers four preferred packages.

### FILL IN checklist

- [ ] Verify each §6 catalog definition and its use case. Extend the existing table in place with HTTP, client, tool and orchestration entries.
- [ ] Keep asyncdb, navconfig, navigator-auth and navigator-eventbus. Prefer a suitable project component before another dependency.
- [ ] Replicate the exact bytes in both rule copies. Leave sdd/CONVENTIONS.md and distributed seeds untouched.
- [ ] Resolve every planning marker before delivery.

## Acceptance Criteria

- [ ] AC2. All six entries give a concrete use case and correct source and preserve all four existing recommendations.
- [ ] AC7. Compare all three files byte for byte and verify no local catalog has leaked into the seed.

## Validation Commands

- `pytest tests/sdd_scripts/test_necessity_ladder_contract.py::TestNecessityLadderContract::test_conventions_name_reuse_first -q`

## Test Specification

Run the existing catalog parity test and inspect all six definition links against §6.

## Agent Instructions

Use the feature worktree and read §2, §3 and §5 of the spec. Verify dependencies in `sdd/tasks/index/sdd-worker-reuse-first.json` before editing. Follow the active SDD workflow, limit the commit to declared targets and report validation evidence. Only the owning worker finalizes against the implementation SHA via `parrot sdd task finalize`.

## Completion Note

Implemented by codex gpt-5.6-sol (attempt 1, 195 s), merged by the engine (`3d584f60f0`, merge `797bbfbfb9`). Adds the reuse-first rows to the three convention copies. Validation: merge-tier necessity-ladder contract tests, 7 passed. Review: no fixes.
Closed manually with `parrot sdd task close ... verified` (operator-approved): `finalize` failed because the review was recorded at HEAD `78fec37ee5` (TASK-6526 commit), which is not an ancestor of this task's implementation commit. No model defect.
