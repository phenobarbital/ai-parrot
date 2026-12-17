# TASK-6532: Documentation — wiki/sdd-tooling/sdd/necessity-ladder.md

**Feature**: FEAT-1038 - Reuse existing code before implementing an SDD task
**Spec**: `sdd/specs/sdd-worker-reuse-first.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6526, TASK-6531
**Assigned-to**: unassigned

## Context

Operators need examples distinguishing safe reuse, justified new logic and mandatory reconciliation.

## Scope

**Ladder**: R2 · reuses Existing suite verified: `tests/sdd_scripts/test_necessity_ladder_contract.py:66` · est. 35 LOC · M7 Contracts and docs · G6 · Tests and wiki examples

Owns only the existing wiki page. Shared module estimates apply once across their tasks.

**NOT in scope**: Changes outside the file table, new dependencies, runtime schemas or permissions.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/necessity-ladder.md` | MODIFY | Document implementation decisions and worked examples |

## Codebase Contract (Anti-Hallucination)

Verified on `aa352d4ba6e86e37d991ede1b9dd03ffd4d45ce5`. Refresh line numbers after dependencies land. Stop for contract drift.

### Verified Imports

No Python imports. Preserve host-specific frontmatter and file format.

### Existing Signatures to Use

Keep the existing wiki headings and FEAT-908 markers checked at `tests/sdd_scripts/test_necessity_ladder_contract.py:226`.

### Does NOT Exist

No new wiki page or generated API module required.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/necessity-ladder.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Needs TASK-6526 for .claude/commands/sdd-reuse-first.md public instructions. Needs TASK-6531 for tests/sdd_scripts/test_necessity_ladder_contract.py verified procedure and delivery examples. Owns only the existing wiki page.

## Implementation Blueprint

### Steps (in order)

1. Follow sdd/templates/techwiki-page.md. Preserve frontmatter, design-time ladder, working links and existing sections. Explain when the implementer must recheck the checkout.
2. Show worked R2 reuse, an R7 gap with rejected alternatives, and a conflicting CREATE report. Include evidence and closing lines, restricted access, legacy tasks and the limits of static tests.
3. Cross-check examples against both new contract tests. Run the wiki gate and the focused regression.

### `wiki/sdd-tooling/sdd/necessity-ladder.md` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: wiki/sdd-tooling/sdd/necessity-ladder.md:8)
## Purpose
```

**FILL IN**: Document implementation decisions and worked examples. Preserve surrounding rules and apply the ordered steps above.

**Why**: Operators need examples distinguishing safe reuse, justified new logic and mandatory reconciliation.

### FILL IN checklist

- [ ] Follow sdd/templates/techwiki-page.md. Preserve frontmatter, design-time ladder, working links and existing sections. Explain when the implementer must recheck the checkout.
- [ ] Show worked R2 reuse, an R7 gap with rejected alternatives, and a conflicting CREATE report. Include evidence and closing lines, restricted access, legacy tasks and the limits of static tests.
- [ ] Cross-check examples against both new contract tests. Run the wiki gate and the focused regression.
- [ ] Resolve every planning marker before delivery.

## Acceptance Criteria

- [ ] AC6. All three examples and pre-edit, escalation and evidence rules match the delivered procedure.
- [ ] AC7. `parrot sdd techwiki check --spec sdd/specs/sdd-worker-reuse-first.spec.md --root .` succeeds and existing FEAT-908 coverage remains intact.

## Validation Commands

- `pytest tests/sdd_scripts/test_necessity_ladder_contract.py::TestNecessityLadderContract::test_wiki_page_documents_the_ladder -q`

## Test Specification

Run the required documentation check separately from the pytest runner. Verify each example and all retained references.

Required documentation gate: `parrot sdd techwiki check --spec sdd/specs/sdd-worker-reuse-first.spec.md --root .`.

## Agent Instructions

Use the feature worktree and read §2, §3 and §5 of the spec. Verify dependencies in `sdd/tasks/index/sdd-worker-reuse-first.json` before editing. Follow the active SDD workflow, limit the commit to declared targets and report validation evidence. Only the owning worker finalizes against the implementation SHA via `parrot sdd task finalize`.

## Completion Note


- Task: TASK-6532
- Feature: sdd-worker-reuse-first
- Implementation SHA: d0ae770a89b3596f380f9200ebcedff29d0d1dbf
- Closed at (UTC): 2026-12-17T00:44:34+00:00
- Fix commits: d0ae770a89b3596f380f9200ebcedff29d0d1dbf

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: qwen · Backend: nova · Model: qwen.qwen3-coder-next · Attempts: 1 · Duration: 117s · Tokens: 864336 in / 5628 out |
