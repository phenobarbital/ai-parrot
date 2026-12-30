# TASK-6152: Documentation — `wiki/outputs/a2ui-system-a-and-interactions.md`

**Feature**: FEAT-977 — A2UI catalog — the legacy-report author fidelity round 3 (catalog vocabulary)
**Spec**: `sdd/specs/a2ui-catalog-report-fidelity.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6150
**Assigned-to**: unassigned

---

## Context

The spec's `docs.policy` is `required` with page `wiki/outputs/a2ui-system-a-and-interactions.md` (FEAT-801). The page
already documents FEAT-950; this task adds the 1.5.0 vocabulary.

## Scope

- Add a section "Catalog 1.5.0 (FEAT-977, the legacy-report author fidelity)" covering, briefly, with one JSON snippet each:
  `nested-grouping` open (4 levels); ratio measures and the closed `ratio-subtotals` gate; `notation`/`signDisplay`
  with the fixed compact rule (M 2 decimals, K 1 decimal, below whole; percent never compacted) and Chart `valueFormat`;
  `pointLabels`/`seriesStyles`/`colorBy`; `InfoCard` `banner`; Map `sizeField`/`colorField`; `formats.indicator` and
  grouped `rowClick` behind `grouped-interactions` with the `/$event/row` contract; fixture-only examples
  (`"guide": False`) and why (guide budget).
- Update the gate table on the page (if it lists gates) with `ratio-subtotals` and `grouped-interactions` (closed) and
  `nested-grouping` (open).
- Keep the page's frontmatter; follow `sdd/templates/techwiki-page.md` headings for the new section.

**NOT in scope**: code changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | 1.5.0 section |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```python
# wiki/outputs/a2ui-system-a-and-interactions.md frontmatter: title "A2UI catalog — System A variants and the interaction vocabulary (FEAT 950)"
# Symbols to document come from TASK-6143..6150: RATIO_SUBTOTALS, GROUPED_INTERACTIONS, ChartSeriesStyle,
# MapLayer.size_field/color_field, StructuredChartConfig.value_format/notation/sign_display/point_labels/series_styles/color_by
```

### Does NOT Exist
- ~~a separate 1.5.0 page~~ — extend the existing one (docs.pages lists only it).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/outputs/a2ui-system-a-and-interactions.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)
1. Read the current page and the merged code of TASK-6143..6150 — *why*: document what exists, not the spec's intent.
2. Write the section; run the techwiki check.

### FILL IN checklist
- [ ] Every snippet copied from a real fixture in `guide_examples.EXAMPLES`.

## Acceptance Criteria
- [ ] `parrot sdd techwiki check --spec sdd/specs/a2ui-catalog-report-fidelity.spec.md --root .` passes.

## Validation Commands
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`

## Agent Instructions
Close with `parrot sdd task close TASK-6152 a2ui-catalog-report-fidelity verified`.

## Completion Note

Done. Added 'Catalog 1.5.0 (FEAT-977, the legacy-report author fidelity)' to wiki/outputs/a2ui-system-a-and-interactions.md (frontmatter kept): nested-grouping open (merge ec82a7801), ratio measures + closed ratio-subtotals, notation/signDisplay + fixed compact rule + Chart valueFormat, pointLabels/seriesStyles/colorBy, InfoCard banner, Map sizeField/colorField, indicator + grouped rowClick behind closed grouped-interactions with the /$event/row contract, fixture-only examples and the guide-budget reason; one snippet each, copied from EXAMPLES. Gate table updated (nested-grouping open; ratio-subtotals and grouped-interactions closed) and the page's gate paragraph now lists the three-flag set at 1.5.0. techwiki check: 'Docs: required — ok'. test_guide + test_filterbar_gate pass. No code changed.
