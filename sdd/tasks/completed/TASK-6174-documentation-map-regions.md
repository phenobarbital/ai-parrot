# TASK-6174: Documentation — wiki/outputs/a2ui-system-a-and-interactions.md (Map regions)

**Feature**: FEAT-982 — A2UI catalog: Map region choropleth (`regions`, `regionField`, `valueField`, `colorScale`)
**Spec**: `sdd/specs/a2ui-map-regions-catalog.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6172, TASK-6173
**Assigned-to**: unassigned

---

## Context

The spec's frontmatter sets `docs.policy: required` with page `wiki/outputs/a2ui-system-a-and-interactions.md` and
api_modules `parrot.models.outputs`, `parrot.outputs.a2ui.catalog.parrot.map`, `parrot.outputs.a2ui.catalog._conformance`,
`parrot.outputs.a2ui.catalog.parrot._interactions`. FEAT-801: one documentation task, last in the graph (before the
blocked gate-open task, which updates the gate status line when it opens).

---

## Scope

- Add a `### Map regions (\`map-regions\`, closed)` subsection right after `### Map bubbles (\`sizeField\`, \`colorField\`)`
  (page line ~267). Document: the four fields and enums; D1 semantics (valueField wins, colorField dropped; sizeField
  dropped on region layers); D2 accepted codes (USPS code/state name; CA postal abbreviation/province name, not validated
  in Python, the renderer counts unmatched rows); D3/D4 findings (`INVALID_PROP_VALUE` open, `UNKNOWN_PROP` closed,
  prop paths `layers.<i>.<key>`); the gate is closed until navigator-svelte FEAT-1091 ships; the fixture-only example
  `map_regions_choropleth`; the extraction to `catalog/_conformance_map.py`.
- Add the gate row to the phase table under `### Vocabulary and phases` (page line ~29-48) if that table lists
  non-reaction gates; otherwise mention it in the new subsection only.
- Follow `sdd/templates/techwiki-page.md` conventions for the page.

**NOT in scope**: any code; the gate-open wording (TASK-6175 updates it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | Map regions subsection |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```text
wiki/outputs/a2ui-system-a-and-interactions.md
  :29  ### Vocabulary and phases
  :194 ## Catalog 1.5.0 (FEAT-977, the legacy-report author fidelity)
  :267 ### Map bubbles (`sizeField`, `colorField`)
  :279 ### Indicator format and grouped `rowClick` (`grouped-interactions`, closed)   <- insert the new subsection before this
  :296 ### Fixture-only examples   <- add `map_regions_choropleth` to its list
```
Symbols to document (created by TASK-6171/6172/6173 — read them in the worktree, do not paraphrase from the spec):
`MapLayer.regions/region_field/value_field/color_scale`, `_interactions.MAP_REGIONS`, `_interactions.MAP_REGION_PROPS`,
`_conformance_map._check_map_regions`, `map._layer_summary_text`.

### Does NOT Exist
- ~~A separate `wiki/outputs/a2ui-map-regions.md` page~~ — do not create one; the spec lists exactly one page.

---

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

---

## Implementation Notes

- Parallel A2UI features tonight may also add subsections to this page; add yours as one self-contained block after
  "Map bubbles" so the merge is trivial.

---

## Implementation Blueprint

### Steps (in order)
1. Read the implemented symbols in the worktree — *why*: the page documents code, not the spec.
2. Insert the subsection; add the example name to "Fixture-only examples".
3. Run the techwiki check.

### `wiki/outputs/a2ui-system-a-and-interactions.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '^### Indicator format and grouped `rowClick`' wiki/outputs/a2ui-system-a-and-interactions.md) -->
<!-- BEFORE — insert above `### Indicator format and grouped \`rowClick\` (\`grouped-interactions\`, closed)` (verified: :279) -->
### Map regions (`map-regions`, closed)

A `MapLayer` may name renderer-provided geometry with `regions` ('us-states' | 'ca-provinces'). Its rows carry only a
region code in `regionField`; colour comes from `valueField` (numeric, `colorScale` 'blues' | 'heat', renderer default
'blues') or from `colorField` (categorical).
<!-- FILL IN: D1 semantics, D2 accepted codes, the findings table (closed UNKNOWN_PROP / open INVALID_PROP_VALUE with
     prop paths), the gate status (closed until navigator-svelte FEAT-1091), _conformance_map.py, a JSON layer example -->
```

### FILL IN checklist
- [ ] semantics, codes, findings, gate status, example — matching the implemented code

---

## Acceptance Criteria

- [ ] The page documents the four fields, the gate, and the findings exactly as implemented.
- [ ] `parrot sdd techwiki check --spec sdd/specs/a2ui-map-regions-catalog.spec.md --root .` passes.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/a2ui-map-regions-catalog.spec.md --root .`

---

## Test Specification

Documentation only: the techwiki check is the test.

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug a2ui-map-regions-catalog --feature-id FEAT-982`.
2. Confirm TASK-6172 and TASK-6173 are `done`.
3. Write the subsection; run the check; commit only the page;
   `parrot sdd task close TASK-6174 a2ui-map-regions-catalog verified`.

---

## Completion Note

Done. Subsection added before the indicator section, plus a line in Fixture-only examples; written from the implemented code. `parrot sdd techwiki check` → `Docs: required — ok`. The page has no phase table of non-reaction gates, so the gate is described only in the new subsection. TASK-6175 must update the gate status wording when it opens the gate.
