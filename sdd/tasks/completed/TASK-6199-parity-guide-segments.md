# TASK-6199: Guide segments for `map-parity`, `report-parity`, `dashboard-parity` + layer summary (M5)

**Feature**: FEAT-985 — A2UI catalog: coverage- and dashboard-parity contract
**Spec**: `sdd/specs/a2ui-coverage-parity-catalog.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6197
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5 (+ the rev 0.4 note: the `⟦dashboard-parity|…⟧` segments land "in the same pass as the other two"),
D6 (the new map filter rule replaces "page and overlay filters do not narrow the map"), G2, G4, and §4
`test_coverage_parity_example_open`. Every new prop of TASK-6190..6197 is documented here, inside gated segments, so the
closed instructions (and therefore the exported artifact's `instructions` string) stay byte-identical. Component
instructions are not bounded by `GUIDE_MAX_CHARS` (`guide.py:20` caps `build_guide()` only); keep each segment short
anyway — the spec asks for one budget judgement and `test_guide.py` still checks the guide.

`Narrative`'s own instructions live in `narrative.py` (TASK-6198) and are hidden by the component gate; nothing here.

---

## Scope

**Ladder**: R2 · reuses the `⟦gate|…⟧` segment grammar resolved by `render_instructions` (`_interactions.py:514`) and the
`⟦*+!overlays|…⟧` / `⟦cross-filter+!overlays|…⟧` negative-gate patterns (`map.py:47`, `datatable.py:191`) · est. 60 LOC + tests

- `map.py`: split the line-49 overlay segment so the "do not narrow" clause becomes `⟦overlays+!map-parity|…⟧`; add a
  `⟦map-parity|…⟧` segment (styling props, theme-role colour sentence, D6 filter rule, `aggregate`) and a
  `⟦dashboard-parity|…⟧` segment (layer `tone`, `splitFields`/`splitDomain`, `framing` 'us-insets').
- `_layer_summary_text`: add `label` (the new layer display name, D-M1) and `aggregate=<n> measures`.
- `chart.py`: `⟦report-parity|…⟧` (categoryOrder, neutralValues, legendPosition, seriesDomain, pointLabels 'value-pct')
  and `⟦dashboard-parity|…⟧` (tone, legendValues).
- `datatable.py`: `⟦report-parity|…⟧` (measure `decimals`, `groupSort`, `totalRow`/`totalLabel`) and
  `⟦dashboard-parity|…⟧` (pivot `measures`/`delta`/`totalColumn`, totals on pivot, `variant` compare + `compare`).
- `kpicard.py`: `⟦dashboard-parity|…⟧` (`sparkline`).
- `guide.py`: the `openOverlay` reaction text (`_REACTION_TEXT["openOverlay"]`, `guide.py:37-40`) is a plain string, not a
  gated segment — `_reaction_section` appends one line naming `subtitle` and `size` (narrow|wide) only when
  `dashboard-parity` **and** its required gates are in `enabled` (spec §6 lists `guide.py` only under M10; this is the
  sole place reaction args are documented, so M5 needs it — reported as a spec gap).
- Create `test_coverage_parity_prose.py` (segments hidden/shown, closed text identical, summary, the coverage example).

**NOT in scope**: `guide_examples.py` (not in §6 — the coverage example is a fixture inside the test, never printed); the
wiki (TASK-6200); opening gates (TASK-6201).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py` | MODIFY | segments + layer summary |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | segments |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | segments |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` | MODIFY | segment |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` | MODIFY | openOverlay `subtitle`/`size` line |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_prose.py` | CREATE | prose + example tests |

---

## External Dependencies

None. (The only normative cross-repo edges of FEAT-985 attach to ai-parrot TASK-6201.)

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `f2254a7a5a` (2026-12-07); *(TASK-NNNN)* marks anchors created by earlier FEAT-985 tasks — re-grep.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import get_component, instructions_text, validate_envelope  # verified: test_map_regions_prose.py:7
from parrot.outputs.a2ui.catalog._model import clear_model_cache  # verified: test_map_regions_prose.py:8
from parrot.outputs.a2ui.catalog.base import ProducerOrigin  # verified: test_map_regions_prose.py:9
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # verified: test_map_regions_prose.py:10
from parrot.outputs.a2ui.catalog.parrot.guide import build_guide  # verified: test_map_regions_prose.py:11
from parrot.outputs.a2ui.catalog.parrot.map import MAP_INSTRUCTIONS, _layer_summary_text  # verified: test_map_regions_prose.py:13
from parrot.outputs.a2ui.models import CreateSurface  # verified: test_map_regions_prose.py:14
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_INSTRUCTIONS  # verified: chart.py:39
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_INSTRUCTIONS  # verified: datatable.py:180
from parrot.outputs.a2ui.catalog.parrot.kpicard import KPICARD_INSTRUCTIONS  # verified: kpicard.py:179
```

### Existing Signatures to Use
```python
# map.py
MAP_INSTRUCTIONS = (...)                                   # :32-50
def _layer_summary_text(layer: dict[str, Any]) -> str:     # :53  (`    if layer.get("capped"):` :86, 1 occurrence)
# chart.py: CHART_INSTRUCTIONS :39; styling sentence ends at :68
# datatable.py: DATATABLE_INSTRUCTIONS :180-213; `    " Display-only."` closes it (:212)
# kpicard.py: KPICARD_INSTRUCTIONS :179
# guide.py
_REACTION_TEXT: Final[dict[str, str]] = {...}                              # :29 ("openOverlay" entry :37-40)
def _reaction_section(enabled: frozenset[str], reactions: list[str]) -> str:  # :128
    #   `        lines.append(f"- Not available yet: {', '.join(missing)}. Put it in the page.")` (1 occurrence)
def build_guide(enabled: frozenset[str] | None = None) -> str:             # :189; GUIDE_MAX_CHARS :20 (10_500)
# _interactions.py
def render_instructions(text: str) -> str:   # :514 — resolves ⟦a+!b|…⟧; `_term` honours _GATE_REQUIRES (TASK-6192/6195)
```

### Does NOT Exist
- ~~a `⟦map-parity|…⟧`, `⟦report-parity|…⟧` or `⟦dashboard-parity|…⟧` segment~~ — 0 hits today; added here.
- ~~a "Coverage map" entry in `guide_examples.EXAMPLES`~~ — never; the example is a test fixture (spec: "fixture-only").
- ~~a per-component `GUIDE_MAX_CHARS`~~ — the cap applies to `build_guide()` only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_prose.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py#_layer_summary_text",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#render_instructions",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py#_reaction_section"
  ]
}
```

---

## Implementation Notes

- **Closed identity is the hard rule.** With every new gate closed, `render_instructions(X_INSTRUCTIONS)` must equal
  today's output for every gate combination the existing tests use (`GATES_1_7_0`, `GATES_1_8_0`, overlays on/off). The
  map split below is the only place an existing sentence moves.
- **No colour values.** The map/chart segments say "colours are theme roles: order identities with `categoryOrder`, grey
  the rest with `neutralValues`; never a colour value" (spec M5). No hex anywhere, in prose or in the example.
- **D6 sentence** (map-parity): "A page FilterBar narrows a Map only when it lists the Map in `targets`; it then narrows
  each layer whose rows carry the filter's column (others untouched); overlay filters follow the same rule. A region
  layer with one row per region sets `aggregate` {hue {field, weight}, measures [...]} so it can be re-derived."

---

## Implementation Blueprint

### Steps (in order)
1. Map split first; run `test_map_regions_prose.py` + `test_filterbar_gate.py` — both must stay green untouched.
2. Add the new segments per component; keep each ≤ ~500 chars.
3. Layer summary terms.
4. Test file; mutation-check (drop the `!map-parity` from the split → the closed-identity test goes red).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py` (MODIFY) — the overlay split
```python
# occurrences: 1 (verified: grep -cF '"`blankClick` ({}) to open or close an overlay; page and overlay filters do not narrow the map. ⟧Display-only."' map.py)
# REPLACE (verified: map.py:49) WITH
    "`blankClick` ({}) to open or close an overlay; ⟧"
    "⟦overlays+!map-parity|page and overlay filters do not narrow the map. ⟧"
    "⟦map-parity|<FILL IN: theme-role colour sentence + styling props + D6 sentence + aggregate> ⟧"
    "⟦dashboard-parity|<FILL IN: layer tone, splitFields/splitDomain, framing 'us-insets'> ⟧"
    "Display-only."
# FILL IN — map-parity segment terms (exactly the M1/M3 props): layer `label`, `categoryOrder`, `neutralValues`,
#   `intensityField` (numeric, regions only), `markerShape`, `toggle`/`visible`, `aggregate`; map `legendPlacement`,
#   `baseLayerAttribution`, `framing` ('geo' | 'us-ca-insets', region layers only) — bounded by test_map_parity_segment_terms
```

### `map.py` (MODIFY) — `_layer_summary_text`
```python
# occurrences: 1 (verified: grep -cF '    if layer.get("capped"):' map.py)
# BEFORE — insert above it (verified: map.py:86)
    aggregate = layer.get("aggregate")
    if isinstance(aggregate, dict) and isinstance(aggregate.get("measures"), list):
        parts.append(f"aggregate={len(aggregate['measures'])} measures")
# and after `parts = [str(layer.get("layer", ""))]` (map.py:66): FILL IN — if layer.get("label"): parts.append(f"name={...}")
#   (the key `label=` is already used for labelField; use `name=` — bounded by test_layer_summary_mentions_label_and_aggregate)
# update the docstring Returns list accordingly
```

### `chart.py` / `datatable.py` / `kpicard.py` (MODIFY)
```python
# chart.py — occurrences: 1 (verified: grep -cF 'solid|dashed|dotted}}, e.g. a dashed budget line) and `colorBy` (series|category: one colour per bar). "' chart.py)
# AFTER that line (verified: chart.py:68) insert
    "⟦report-parity|<FILL IN: categoryOrder/neutralValues (with colorBy 'category' or pie/donut; theme roles, never a "
    "colour), legendPosition, seriesDomain, pointLabels 'value-pct'> ⟧"
    "⟦dashboard-parity|<FILL IN: tone (single-series only), legendValues (pie/donut only)> ⟧"

# datatable.py — occurrences: 1 (verified: grep -cF '    " Display-only."' datatable.py)
# BEFORE it (verified: datatable.py:212) insert
    "⟦report-parity| <FILL IN: measure `decimals` (ratio/avg), `groupSort`, `totalRow`/`totalLabel` (grouped)>⟧"
    "⟦dashboard-parity| <FILL IN: pivot `measures` (≤ 6, instead of `measure`), `delta`, `totalColumn`, totals on "
    "pivot, variant 'compare' with `compare`; pivot rowClick only with `rows` and a single `measure`>⟧"

# kpicard.py — FILL IN: re-grep the last line of KPICARD_INSTRUCTIONS (kpicard.py:179-~205) and append
    "⟦dashboard-parity| `sparkline` (true: draw `series` as a mini line; needs `series`).⟧"
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF "    missing = [" guide.py)
# BEFORE — insert above `    missing = [` in _reaction_section (verified: guide.py:143)
    if "openOverlay" in reactions and {_ix.DASHBOARD_PARITY, _ix.MAP_PARITY, _ix.REPORT_PARITY} <= enabled:
        lines.append("- `openOverlay` also takes `subtitle` (text under the title) and `size` ('narrow' | 'wide').")
# build_guide() must stay <= GUIDE_MAX_CHARS with every gate open (test_guide.py) — trim segment wording, never the cap
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_prose.py` (CREATE)
```python
"""FEAT-985 M5 — parity guide segments, layer summary and the fixture-only "Coverage map" example."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog import get_component, instructions_text, validate_envelope
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.map import _layer_summary_text
from parrot.outputs.a2ui.models import CreateSurface

GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)
PARITY = frozenset({ix.MAP_PARITY, ix.REPORT_PARITY, ix.DASHBOARD_PARITY})
CLOSED_TEXT = {}  # FILL IN: the four components' instructions_text captured under GATES_1_8_0 BEFORE this task
#   (hard-code the map overlay sentence; for the others assert no "parity" segment text leaks) — bounded by AC 1

COVERAGE_MAP = {}  # FILL IN: CreateSurface payload per spec §4 — two toggle point layers (flag/dot) sharing colorField +
#   categoryOrder, one region layer with aggregate + intensityField, a donut with categoryOrder/neutralValues; no hex

# FILL IN — tests:
#   test_closed_text_identical (GATES_1_8_0, and with overlays off): "do not narrow the map" still present,
#     no categoryOrder/sparkline/groupSort/compare term in any of the four texts
#   test_map_parity_segment_terms / test_report_parity_segment_terms / test_dashboard_parity_segment_terms (gates open):
#     each term listed above present; "do not narrow" absent with map-parity open
#   test_no_colour_value_in_segments: no '#[0-9a-fA-F]{3,8}' / 'rgb(' in any opened text
#   test_layer_summary_mentions_label_and_aggregate
#   test_guide_overlay_args_line: build_guide(GATES_1_8_0) lacks "`size`"; build_guide(GATES_1_8_0 | PARITY) has it
#     and len(...) <= GUIDE_MAX_CHARS
#   test_coverage_parity_example_open: validates with GATES_1_8_0 | PARITY, findings == [], no '#' hex in json.dumps
#   (use monkeypatch.setattr(ix, "ENABLED_FEATURES", ...) + clear_model_cache(), as test_map_regions_prose.py does)
```

### FILL IN checklist
- [ ] map split (+ the two new map segments)
- [ ] summary `name=` and `aggregate=`
- [ ] chart, datatable, kpicard segments; guide overlay line
- [ ] `CLOSED_TEXT`, `COVERAGE_MAP`, the tests

---

## Acceptance Criteria

- [ ] Closed (any existing gate set): all four instruction texts and the exported artifact are byte-identical.
- [ ] Open: every prop of D1-D9, D12-D15, D17 that the agent writes is named in a segment; the D6 rule replaces "do not
      narrow"; no colour value anywhere.
- [ ] `test_coverage_parity_example_open` validates clean with the three gates opened in-test.
- [ ] `test_map_regions_prose.py`, `test_filterbar_gate.py`, `test_guide.py` pass unchanged; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_prose.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_prose.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

---

## Test Specification

See the test file stub: closed identity, three open-segment term tests, no colour value, layer summary, coverage example.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-coverage-parity-catalog --feature-id FEAT-985`).
2. Confirm TASK-6197 is `done` (so 6190-6196 too); re-grep every anchor.
3. Implement, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; close with `parrot sdd task close TASK-6199 a2ui-coverage-parity-catalog verified`.

---

## Completion Note

Implemented per blueprint; closed instruction text and artifact byte-identical (test_export_artifact, test_filterbar_gate green); guide with all gates open within GUIDE_MAX_CHARS. Spec gap (already noted in task): guide.py openOverlay line. In the coverage example intensityField names the aggregated measure 'n' (aggregate exposes only aggregated names, D6).
