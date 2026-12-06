# TASK-6173: Map region instructions, layer summary and fixture example (M4)

**Feature**: FEAT-982 — A2UI catalog: Map region choropleth (`regions`, `regionField`, `valueField`, `colorScale`)
**Spec**: `sdd/specs/a2ui-map-regions-catalog.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6171
**Assigned-to**: unassigned

---

## Context

Spec §3 D6, §2 G4 (rev 0.2), §4 M4. The LLM learns the region props from one gated sentence in `MAP_INSTRUCTIONS`,
resolved by `render_instructions` (hidden while `map-regions` is closed, so the exported instructions line does not
change). `_layer_summary_text` describes region layers on static surfaces. A fixture-only example (`"guide": False`, the
FEAT-977 `map_bubbles` precedent) proves a valid region surface validates with the gate open; the printed guide and
`GUIDE_MAX_CHARS` are untouched.

No catalog version bump: with the gate closed the instructions and artifact are byte-identical.

---

## Scope

- Append the D6 gated segment to `MAP_INSTRUCTIONS` right after the `colorField` sentence (`map.py:38-39`):
  `⟦map-regions|Region fill: set `regions` ('us-states'/'ca-provinces') with `dataShape` 'rows' and `regionField`
  (state/province code or name column); colour by `valueField` (numeric, `colorScale` 'blues'/'heat') or by `colorField`
  (category). Do not send geometry. ⟧`
- `_layer_summary_text`: append `regions=<kind>` and `value=<field>` when set (after `colour=`), and update its docstring.
- Add the `map_regions_choropleth` entry to `EXAMPLES`: `requires: frozenset({"map-regions"})`, `"guide": False`, one Map
  layer `regions: "us-states"`, `regionField: "state"`, `valueField: "claims"`, `colorScale: "heat"`, `dataShape: "rows"`,
  rows `{state, claims}`.
- Add `"map-regions"` to the shared `enable_all_features` fixture: `test_guide.py::test_all_examples_validate_with_every_flag`
  validates EVERY example with `props_mode="raise"` under that fixture, and the new example would raise `UNKNOWN_PROP`
  with the gate closed.
- Write `test_map_regions_prose.py`.

**NOT in scope**: conformance rules (TASK-6172), printing the example in the guide (decided at gate opening, TASK-6175),
version/export (TASK-6175).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py` | MODIFY | gated sentence + summary |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` | MODIFY | fixture-only example |
| `packages/ai-parrot/tests/outputs/a2ui/conftest.py` | MODIFY | `enable_all_features` gains `"map-regions"` |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_prose.py` | CREATE | prose/summary/example tests |

---

## Codebase Contract (Anti-Hallucination)

Verified on `origin/dev` `13ddb15746`.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import get_component, instructions_text, validate_envelope  # verified: catalog/__init__.py:339 (instructions_text); test_map_bubbles.py:9
from parrot.outputs.a2ui.catalog.base import ProducerOrigin  # verified: test_map_bubbles.py:11
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # verified
from parrot.outputs.a2ui.catalog.parrot.guide import build_guide  # verified: test_filterbar_gate.py:24
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES  # verified: guide_examples.py:167
from parrot.outputs.a2ui.catalog.parrot.map import MAP_INSTRUCTIONS, _layer_summary_text  # verified: test_map_bubbles.py:13
from parrot.outputs.a2ui.models import CreateSurface  # verified: test_map_bubbles.py:14
from parrot.outputs.a2ui.catalog._model import clear_model_cache  # verified: conftest.py:42
```

### Existing Signatures to Use
```python
# .../catalog/parrot/map.py
MAP_INSTRUCTIONS = (...)          # :32-48; the colorField sentence ends at :39:
#   "Bubbles: `sizeField` (numeric column: radius ~ sqrt(value)) and `colorField` (categorical column: one "  # :38
#   "colour per value, legend drawn by the renderer). Optional "                                              # :39
def _layer_summary_text(layer: dict[str, Any]) -> str:   # :50-77; `colour=` part at :71-73

# .../catalog/parrot/_interactions.py
def render_instructions(text: str) -> str:   # :418 — ⟦feature|text⟧ kept when enabled
# created by TASK-6171: ix.MAP_REGIONS == "map-regions"

# .../catalog/parrot/guide_examples.py
def _doc(components: list[dict[str, Any]], data_model: dict[str, Any]) -> dict[str, Any]:  # :32
EXAMPLES: Final[dict[str, dict[str, Any]]] = {   # :167 … closing `}` at :586
    "map_bubbles": {"requires": frozenset(), "guide": False, "surface": _doc([...], {...})},  # :500-535 (template)

# packages/ai-parrot/tests/outputs/a2ui/conftest.py
def enable_all_features(monkeypatch):  # :66 — sets ENABLED_FEATURES at :73-77:
#   frozenset(_interactions.FEATURE_REACTIONS) | {"nested-grouping", "filterbar-v2", "ratio-subtotals", "grouped-interactions"},  # :76

# packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
def test_all_examples_validate_with_every_flag(enable_all_features, name): ...   # :102-104
def test_phase1_has_no_deferred_examples(phase1): ...                              # :70-73 (guide False → never printed)
```

### Does NOT Exist
- ~~`⟦map-regions|`~~ segment, `regions=`/`value=` summary parts, a `map_regions*` example (0 hits).
- ~~A guide-printed Map region example~~ — keep `"guide": False`; never raise `GUIDE_MAX_CHARS` (`guide.py:20`, 10_500).
- ~~A `map_regions` fixture in conftest~~ — only extend `enable_all_features`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/conftest.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_prose.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py#_layer_summary_text",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py#MAP_INSTRUCTIONS",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#render_instructions"
  ]
}
```

---

## Implementation Notes

- **Exclusive (`parallel: false`)**: it edits `tests/outputs/a2ui/conftest.py`, which every a2ui test loads.
- **Parallel features** tonight may also touch `guide_examples.py` (586 lines, grandfathered) or the `enable_all_features`
  fixture. Keep changes minimal and localized: insert the example right after `map_bubbles`; add one string to the fixture
  set. Merge conflicts are resolved tomorrow.
- The `enable_all_features` change also flips the Map instructions under that fixture. Run every test that uses it
  (list in Validation Commands) and fix only failures caused by this sentence.
- `GUIDE_MAX_CHARS` must never be raised; this task does not print anything new in the guide.

---

## Implementation Blueprint

### Steps (in order)
1. Add the gated sentence — *why*: D6; hidden while closed, so the artifact's instructions line is unchanged.
2. Extend `_layer_summary_text` — *why*: static-surface degradation must still describe region layers.
3. Add the example and the fixture string — *why*: G4, proven to validate with the gate open.
4. Tests + mutation checks (drop the `⟦map-regions|` prefix → closed-gate test red; drop `regions=` → summary test red).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'colour per value, legend drawn by the renderer). Optional ' map.py)
# REPLACE line :39
    "colour per value, legend drawn by the renderer). Optional "
# WITH
    "colour per value, legend drawn by the renderer). "
    "⟦map-regions|Region fill: set `regions` ('us-states'/'ca-provinces') with `dataShape` 'rows' and `regionField` "
    "(state/province code or name column); colour by `valueField` (numeric, `colorScale` 'blues'/'heat') or by "
    "`colorField` (category). Do not send geometry. ⟧Optional "
```
```python
# occurrences: 1 (verified: grep -c '        parts.append(f"colour={color_field}")' map.py)
# AFTER — insert below `        parts.append(f"colour={color_field}")` (verified: map.py:73)
    regions = layer.get("regions")
    if regions:
        parts.append(f"regions={regions}")
    value_field = layer.get("valueField")
    if value_field:
        parts.append(f"value={value_field}")
```
**Why**: with the gate closed `render_instructions` removes the segment and the remaining text equals today's line
byte for byte (`"...renderer). " + "Optional "` == `"...renderer). Optional "`). FILL IN: confirm that equality in a
test — it is what keeps the artifact unchanged.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    "grouped_indicator_click": {' guide_examples.py)
# BEFORE — insert above the comment line preceding `    "grouped_indicator_click": {` (verified: guide_examples.py:535-537)
    # FEAT-982 G4 - US state choropleth (fixture-only; deferred: map-regions).
    "map_regions_choropleth": {
        "requires": frozenset({"map-regions"}),
        "guide": False,
        "surface": _doc(
            [
                {
                    "id": "root",
                    "component": "Map",
                    "title": "Claims by state",
                    "layers": [
                        {
                            "layer": "states",
                            "dataShape": "rows",
                            "regions": "us-states",
                            "regionField": "state",
                            "valueField": "claims",
                            "colorScale": "heat",
                            "columns": [
                                {"name": "state", "type": "string", "title": "State"},
                                {"name": "claims", "type": "integer", "title": "Claims"},
                            ],
                            "data": {"path": "/states"},
                        }
                    ],
                }
            ],
            {"states": [{"state": "TX", "claims": 42}, {"state": "CA", "claims": 37}, {"state": "NY", "claims": 18}]},
        ),
    },
```

### `packages/ai-parrot/tests/outputs/a2ui/conftest.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '"ratio-subtotals", "grouped-interactions"},' conftest.py)
# REPLACE (verified: conftest.py:76)
        frozenset(_interactions.FEATURE_REACTIONS) | {"nested-grouping", "filterbar-v2", "ratio-subtotals", "grouped-interactions"},
# WITH
        frozenset(_interactions.FEATURE_REACTIONS)
        | {"nested-grouping", "filterbar-v2", "ratio-subtotals", "grouped-interactions", "map-regions"},
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_prose.py` (CREATE)
```python
"""FEAT-982 D6/G4 — Map region instructions, layer summary and the fixture example."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog import get_component, instructions_text, validate_envelope
from parrot.outputs.a2ui.catalog.base import ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.guide import build_guide
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES
from parrot.outputs.a2ui.catalog.parrot.map import _layer_summary_text
from parrot.outputs.a2ui.models import CreateSurface


def test_closed_gate_hides_region_sentence():
    # FILL IN: "Region fill" not in instructions_text(Map definition); and the line equals the pre-change text
    ...


def test_open_gate_shows_region_sentence(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.MAP_REGIONS})
    # FILL IN: "Region fill" and "Do not send geometry" present
    ...


def test_layer_summary_mentions_regions():
    # FILL IN: _layer_summary_text({... regions us-states, valueField claims}) contains "regions=us-states" and "value=claims"
    ...


def test_example_validates_with_gate_open_and_is_never_printed(monkeypatch):
    # FILL IN: open the gate (clear_model_cache if needed), validate_envelope(CreateSurface.model_validate(...),
    #   origin=ProducerOrigin.LLM, props_mode="raise") on EXAMPLES["map_regions_choropleth"]; assert the name is not in
    #   build_guide() in any phase
    ...
```

### FILL IN checklist
- [ ] closed-gate byte equality of the Map instructions line
- [ ] the four test bodies
- [ ] run every `enable_all_features` test listed below

---

## Acceptance Criteria

- [ ] AC2 (prose half) — gate closed: no "Region fill" in the rendered instructions; the artifact is unchanged.
- [ ] Gate open: the sentence is present; the example validates with zero findings under `props_mode="raise"`.
- [ ] `_layer_summary_text` shows `regions=us-states` and `value=claims`.
- [ ] The printed guide is unchanged in every phase; `GUIDE_MAX_CHARS` untouched.
- [ ] Mutation-checked; `ruff check` clean on `map.py` and `guide_examples.py`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_prose.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_bubbles.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py -q`

---

## Test Specification

See the blueprint. Cases: closed hides + byte equality, open shows, summary, example validates and is never printed.

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug a2ui-map-regions-catalog --feature-id FEAT-982`.
2. Confirm TASK-6171 is `done` (`MAP_REGIONS`, model fields).
3. Verify anchors with `grep -c`; implement; run the Validation Commands.
4. Commit only the listed files; `parrot sdd task close TASK-6173 a2ui-map-regions-catalog verified`.

---

## Completion Note

Done. Gated D6 sentence, `regions=`/`value=` summary parts, fixture-only `map_regions_choropleth` example, `"map-regions"` added to `enable_all_features`. Closed-gate instructions byte-identical (test asserts `renderer). Optional `viewport``). Printed guide and GUIDE_MAX_CHARS untouched. Mutation-checked (drop `⟦map-regions|` prefix, drop `regions=` part → red). Ran all 7 validation commands + sibling tests: 230 passed, 3 pre-existing xfails; 1 PRE-EXISTING failure: conformance/test_agent_output_golden.py::test_the_gate_is_closed_by_default_so_phase1_fixtures_use_the_fixture asserts ENABLED_FEATURES == {cross-filter, filterbar-v2} but dev already enables overlays and nested-grouping (unrelated to this feature; not fixed). No baseline changed. Pre-existing ruff B905 in guide_examples.py:339 untouched.
