# TASK-6885: Guide prose for the five FEAT-1095 gates

**Feature**: FEAT-1095 — A2UI catalog — section cards, head icon and note, ledger share total, split click
**Spec**: `sdd/specs/a2ui-catalog-section-cards.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6882, TASK-6883, TASK-6884
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 5: `⟦gate|…⟧` guide segments so the design agent learns the new props only when their gate is open.

---

## Scope

**Ladder**: R6 · reuses ⟦gate|…⟧ segments (chart.py:77) · est. ~30 LOC

- Add segments: chart.py (`icon`, `meta`, split `pointClick` — and adjust 'the one variant exempt' wording to name tiles and split); datatable.py (`icon`, `meta`, ledger `totalLabel`, `shareOf`); infocard.py (`icon`, `meta` on banner); section.py (wrap SECTION_INSTRUCTIONS' content in `⟦section-cards|…⟧` if the guide renderer needs it).
- Extend `test_chart_guide_segments.py` so each new segment shows only with its gate open.

**NOT in scope**: Opening the gates (TASK-6886).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | segments |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | segments |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py` | MODIFY | segments |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/section.py` | MODIFY | segment |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_guide_segments.py` | MODIFY | gate visibility tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified on `dev` @ `9bdc210d13` (2026-12-29). Paths are repo-relative.

### Verified Imports
```python
# reuse the imports already in each module and in test_chart_guide_segments.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py:77-79
    "⟦category-tiles| `variant: 'tiles'`: one tile per x with the sum of y, `iconMap` {value: 'prefix:name'}, "
    "`defaultIcon`, `totalTile` (true or a label); tiles emit `pointClick` (e.g. openOverlay with the people list), the "
    "one variant exempt from the no-`variant` click rule.⟧"
# packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_guide_segments.py:22  def test_segments_hidden_while_closed(monkeypatch):
```

### Does NOT Exist
- ~~a new guide mechanism~~ — reuse ⟦gate|…⟧ exactly.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/section.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_guide_segments.py",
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
1. Write each segment in the guide's terse style — *why*: the agent reads them as instructions.
2. Fix the 'one variant exempt' sentence once split-click exists — *why*: it would be false with split-click open.
3. Extend the guide test.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '"⟦category-tiles|' chart.py)
# AFTER the category-tiles segment (chart.py:77-79), add:
    "⟦head-icon|`icon` ('prefix:name', e.g. 'tabler:map-pin'): icon chip next to the title.⟧"
    "⟦head-meta|`meta` {template, aggregate?}: note next to the title filled from the rows, e.g. "
    "{template: '{value} stores', aggregate: {column: 'stores', fn: 'sum'}}; placeholders {value} {rows} {shown}.⟧"
    "⟦split-click|`variant: 'split'` emits `pointClick` per segment (category = segment label).⟧"
# FILL IN: rephrase "the one variant exempt from the no-`variant` click rule" so it stays true with split-click open
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` (MODIFY)
```python
# FILL IN: in DATATABLE_INSTRUCTIONS add
#   "⟦head-icon|…⟧" / "⟦head-meta|… e.g. 'Top {shown} of {value}' with aggregate {column, fn: 'sum'}⟧"
#   "⟦ledger-share-total|With `style: 'ledger'`: `totalLabel` names the total row; a column with `shareOf: '<base>'` "
#   "shows each row's share of the base column (after filters) and its total reads 100%.⟧"
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py` (MODIFY)
```python
# FILL IN: in INFOCARD_INSTRUCTIONS add "⟦head-icon|…⟧" and "⟦head-meta|…⟧" for banner/hero titles
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/section.py` (MODIFY)
```python
# FILL IN: make sure SECTION_INSTRUCTIONS reads as one ⟦section-cards|…⟧ segment if the guide renders component
#   instructions even while GATED_COMPONENTS hides the component (check test_guide.py behaviour first)
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_guide_segments.py` (MODIFY)
```python
# APPEND: one test per new segment: hidden with its gate closed, shown with it open (pattern of :22-35)
```

### FILL IN checklist
- [ ] segment wording
- [ ] exempt-variant sentence
- [ ] test cases

---

## Acceptance Criteria

Covers: AC10, AC13

- [ ] Implementation complete per scope
- [ ] Validation Commands pass
- [ ] `ruff check` clean on the touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_guide_segments.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`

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
9. **Close the task** with `parrot sdd task close TASK-6885 a2ui-catalog-section-cards verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6885
- Feature: a2ui-catalog-section-cards
- Implementation SHA: 0f4e5aebc8f4cccbecc28a658e517193a94cc671
- Closed at (UTC): 2026-12-29T21:52:55+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 359s · Tokens: n/a |
