# TASK-6887: Documentation — wiki/outputs/a2ui-system-a-and-interactions.md

**Feature**: FEAT-1095 — A2UI catalog — section cards, head icon and note, ledger share total, split click
**Spec**: `sdd/specs/a2ui-catalog-section-cards.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S
**Depends-on**: TASK-6882, TASK-6883, TASK-6884
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 7 / §10: document the five gates in the A2UI System A wiki page.

---

## Scope

**Ladder**: R6 · reuses wiki/outputs/a2ui-system-a-and-interactions.md · est. ~60 LOC (prose)

- Add a FEAT-1095 section before `## Usage Examples`: one subsection per gate with props, an example and what the renderer does; note the release (1.10.0).
- Run `parrot sdd techwiki check`.

**NOT in scope**: Code changes.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | FEAT-1095 section |

---

## Codebase Contract (Anti-Hallucination)

> Verified on `dev` @ `9bdc210d13` (2026-12-29). Paths are repo-relative.

### Verified Imports
```python
# none (docs)
```

### Existing Signatures to Use
```python
# wiki/outputs/a2ui-system-a-and-interactions.md:534  ## Usage Examples
```

### Does NOT Exist
- ~~a new wiki page~~ — update the existing one.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/outputs/a2ui-system-a-and-interactions.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Follow the FEAT-1091 gate pattern (constants in `_interactions.py`, strips in `offered_schema`, soft drops in `_conformance.py`).
- Soft findings only in conformance — never raise for a misplaced prop.
- No colour values anywhere (AC14). English in code and docstrings.

### References in Codebase
- `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/narrative.py` — gated component pattern
- `packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py` — gate fixtures pattern

---

## Implementation Blueprint

### Steps (in order)
1. Write the section from the spec §2 (props, examples) — *why*: one source of truth.
2. Run the techwiki check.

### `wiki/outputs/a2ui-system-a-and-interactions.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '^## Usage Examples' wiki/outputs/a2ui-system-a-and-interactions.md) -->
<!-- BEFORE `## Usage Examples` (verified: :534) -->
## Section cards, head icon and note, ledger share total, split click (FEAT-1095, catalog 1.10.0)
<!-- FILL IN: one ### per gate — section-cards, head-icon, head-meta, ledger-share-total, split-click — from spec §2 -->
```

### FILL IN checklist
- [ ] section prose

---

## Acceptance Criteria

Covers: AC15

- [ ] Implementation complete per scope
- [ ] Validation Commands pass
- [ ] `ruff check` clean on the touched files

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/a2ui-catalog-section-cards.spec.md --root .`

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-section-cards --feature-id FEAT-1095`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/a2ui-catalog-section-cards.json`
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in the index → `"in-progress"` and commit only that file
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:`
7. **Verify** — run the Validation Commands
8. **Commit the code** — stage only the files listed above
9. **Close the task** with `parrot sdd task close TASK-6887 a2ui-catalog-section-cards verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6887
- Feature: a2ui-catalog-section-cards
- Implementation SHA: 6b942b06c8c3b5ee91da9733b39e2fd42ab8dd1b
- Closed at (UTC): 2026-12-29T21:53:16+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gemini-carbon · Backend: google_coding · Model: gemini-4-carbon-high · Attempts: 1 · Duration: 371s · Tokens: 156718/20011 |
