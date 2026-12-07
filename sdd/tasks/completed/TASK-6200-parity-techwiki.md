# TASK-6200: Tech-wiki — coverage, report and dashboard parity (closed gates) in the System A page

**Feature**: FEAT-985 — A2UI catalog: coverage- and dashboard-parity contract
**Spec**: `sdd/specs/a2ui-coverage-parity-catalog.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6190, TASK-6191, TASK-6192, TASK-6193, TASK-6194, TASK-6195, TASK-6196, TASK-6197, TASK-6198, TASK-6199
**Assigned-to**: unassigned

---

## Context

Spec §10 (Documentation policy `required`): update `wiki/outputs/a2ui-system-a-and-interactions.md` — Map styling props,
the D6 filter rule, table/donut props — plus the rev 0.4 additions (KPICard `sparkline`, Chart `tone`/`legendValues`,
pivot v2 / compare, Map P6 props, `Narrative`, openOverlay `subtitle`/`size`). API modules named by the spec:
`parrot.models.outputs`, `parrot.outputs.a2ui.catalog._conformance_map`. The page documents the three gates as
**closed**; TASK-6201 flips the status line when it opens them.

Docs-only: it runs in parallel with nothing else touching the page (no other task before TASK-6201 edits the wiki).

---

## Scope

- One new `## Catalog 1.9.0 candidate (FEAT-985, coverage / report / dashboard parity — closed)` section after
  "### Indicator format and grouped `rowClick`" and before "### Fixture-only examples", following the existing
  per-feature subsection style (and the `sdd/templates/techwiki-page.md` section order for anything new):
  - `### Map parity (`map-parity`, closed; requires `map-regions`)` — the 8 layer + 3 map props (D1-D5), the D6 filter
    rule **replacing** "page and overlay filters do not narrow the map" (say it applies only once the gate opens),
    `aggregate` (hue/measures, collision vs malformed drop), `categoryColors` refused, theme-role colours (no colour
    value anywhere).
  - `### Report parity (`report-parity`, closed)` — Chart categoryOrder/neutralValues/legendPosition/seriesDomain,
    pointLabels 'value-pct'; DataTable measure `decimals`, `groupSort`, `totalRow`/`totalLabel` (note `totalRow` ≠
    `totalRows`).
  - `### Dashboard parity (`dashboard-parity`, closed; requires both)` — KPICard `sparkline`, Chart `tone`/`legendValues`,
    pivot `measures`/`delta`/`totalColumn` and `compare`, Map `tone`/`splitFields`/`splitDomain` + 'us-insets',
    openOverlay `subtitle`/`size`, the component-level gate (`GATED_COMPONENTS`, `component_offered`) and `Narrative`
    (static sections / Generate-only agent; no agent name or URL in the catalog).
  - The validation table: one line per drop rule with its code (`UNKNOWN_PROP`, `INVALID_PROP_VALUE`,
    `INVALID_REACTION_ARGS` soft drop, `UNKNOWN_COMPONENT` for closed `Narrative`), mirroring the existing tables.
- `## Public API`: add `ref:` links for `MapLayerAggregate`, `component_offered`, `NarrativeComponent`.
- `## Gotchas`: (1) the gates nest (`_GATE_REQUIRES`): opening `dashboard-parity` alone offers nothing; (2) DataAgent
  (`bots/data.py`) builds `StructuredChartConfig` directly, so its model sees the new Chart fields regardless of gates —
  the catalog strip and conformance are what hide them; (3) the release opens all three gates together (D19).
- `## Related`: the spec, and the svelte FEAT-1098/1099 renderer pages if the wiki has them (link only existing pages).

**NOT in scope**: any code; flipping "closed" to "open" (TASK-6201); new wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | FEAT-985 section, Public API, Gotchas, Related |

---

## External Dependencies

None. (The only normative cross-repo edges of FEAT-985 attach to ai-parrot TASK-6201.)

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `f2254a7a5a` (2026-12-07).

### Verified anchors
```text
wiki/outputs/a2ui-system-a-and-interactions.md (436 lines)
  `### Indicator format and grouped `rowClick` (`grouped-interactions`, closed)`   :373 (1 occurrence)
  `### Fixture-only examples`                                                       :390 (1 occurrence)
  `## Public API` :22 · `## Gotchas` :417 · `## Related` :431
  `### Map regions (`map-regions`, closed)` :303 — the section style to mirror
sdd/templates/techwiki-page.md — Purpose / Public API / Configuration & Parameters / Usage Examples / Gotchas / Related
```

### Symbols to document (created by the dependency tasks — re-grep each before writing it)
```text
parrot.models.outputs: MapLayerAggregate, MapAggregateHue, MapAggregateMeasure, MapSplitField (TASK-6190/6197)
parrot.outputs.a2ui.catalog.parrot._interactions: MAP_PARITY, REPORT_PARITY, DASHBOARD_PARITY, GATED_COMPONENTS,
  component_offered (TASK-6192/6195/6198)
parrot.outputs.a2ui.catalog._conformance_map: _check_parity_layer, _check_layer_aggregate, _check_dashboard_layer
  (TASK-6193/6197 — private: name them in prose, no ref: link)
parrot.outputs.a2ui.catalog.parrot.narrative: NarrativeComponent, NARRATIVE_SCHEMA (TASK-6198)
```

### Does NOT Exist
- ~~a separate FEAT-985 wiki page~~ — the spec names one page to update.
- ~~`categoryColors`~~ — refused by design; document it as refused, never as a prop.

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

## Implementation Blueprint

### Steps (in order)
1. Re-grep every symbol above in the merged code; document what exists, never what the spec planned.
2. Insert the FEAT-985 section before `### Fixture-only examples` (verified: grep -cF '### Fixture-only examples'
   wiki/outputs/a2ui-system-a-and-interactions.md == 1).
3. Public API / Gotchas / Related additions.
4. Run the techwiki check.

### `wiki/outputs/a2ui-system-a-and-interactions.md` (MODIFY)
```markdown
<!-- BEFORE `### Fixture-only examples` (verified: :390) -->
## Catalog 1.9.0 candidate (FEAT-985: coverage, report and dashboard parity — closed)

<!-- FILL IN: three ### subsections + the validation table per Scope; each prop with its model field name
     (snake_case) and wire name (camelCase), as the "Map regions" section does — bounded by the techwiki check
     and by Scope's bullet list -->
```

### FILL IN checklist
- [ ] map-parity / report-parity / dashboard-parity subsections
- [ ] validation table
- [ ] Public API links, Gotchas, Related

---

## Acceptance Criteria

- [ ] Every prop, gate and drop rule added by TASK-6190..6199 is described once, marked closed.
- [ ] No colour value (hex/rgb) in the added text; `categoryColors` documented as refused.
- [ ] `parrot sdd techwiki check` reports `ok`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q` (the page documents the closed
  artifact; it must still match — a docs task never moves it)

Non-runner check (run by hand; it is this task's real gate, AC 3 — no registered test runner recognises it, so it is
not a bullet): `parrot sdd techwiki check --spec sdd/specs/a2ui-coverage-parity-catalog.spec.md --root .`

---

## Test Specification

Docs-only; the techwiki check is the gate.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-coverage-parity-catalog --feature-id FEAT-985`).
2. Confirm TASK-6190..6199 are `done`.
3. Edit the page, run the Validation Command.
4. Commit only the page; close with `parrot sdd task close TASK-6200 a2ui-coverage-parity-catalog verified`.

---

## Completion Note

Docs-only. New FEAT-985 section (three closed gates + validation table), Public API refs, Gotchas, Related. 'parrot sdd techwiki check' -> Docs: required — ok; export artifact test green.
