# TASK-6171: MapLayer region fields + closed `map-regions` gate (M1 + M3)

**Feature**: FEAT-982 — A2UI catalog: Map region choropleth (`regions`, `regionField`, `valueField`, `colorScale`)
**Spec**: `sdd/specs/a2ui-map-regions-catalog.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 G1 + G3, §4 M1 + M3 (rev 0.2). `MapLayer` cannot say "these rows are regions joined by a code column".
This task adds the four optional fields and the closed phase gate that hides them from the offered schema. It is the base
the conformance (TASK-6172) and prose (TASK-6173) tasks build on.

**Tonight's version policy**: no catalog version bump. With the gate closed, `export.py:310` builds the artifact through
`offered_schema`, so the four props are stripped and `spec/parrot_catalog.json` stays byte-identical. This task must keep
`test_release_artifact_matches_enabled_features` and `test_offered_off_is_byte_identical` green WITHOUT regenerating
any spec file.

---

## Scope

- Add `regions`, `region_field` (alias `regionField`), `value_field` (alias `valueField`), `color_scale` (alias
  `colorScale`) to `MapLayer`, after `color_field` — exactly the spec M1 skeleton.
- Do NOT touch the `MapLayer` docstring: it is exported verbatim as `$defs.MapLayer.description` (spec D7 rev 0.2), so
  editing it would change the artifact. Its Attributes entries are written in the gate-open task TASK-6175.
- Add `MAP_REGIONS: Final[str] = "map-regions"` to `_interactions.py`, next to `FILTERBAR_V2`.
- Do NOT add `"map-regions"` to `ENABLED_FEATURES` (TASK-6175 does that).
- In `offered_schema`, when `component == "Map"` and `MAP_REGIONS not in ENABLED_FEATURES`, pop the four camelCase
  props from `out["$defs"]["MapLayer"]["properties"]`.
- Write `test_map_regions_model_gate.py`.

**NOT in scope**: conformance (TASK-6172), instructions/summary/example (TASK-6173), docs (TASK-6174), opening the gate /
version / export / re-vendor (TASK-6175).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | four `MapLayer` fields |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `MAP_REGIONS` constant + `offered_schema` strip |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_model_gate.py` | CREATE | model + gate tests |

---

## Codebase Contract (Anti-Hallucination)

Verified on `origin/dev` `13ddb15746` (2026-12-06).

### Verified Imports
```python
from parrot.models.outputs import MapLayer, StructuredMapConfig  # verified: models/outputs.py:775, :887
from parrot.outputs.a2ui.catalog import get_component  # verified: used by test_filterbar_gate.py:15
from parrot.outputs.a2ui.catalog import export  # verified: test_filterbar_gate.py:15 (export.render_artifact)
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # verified: test_filterbar_gate.py:18
from parrot.outputs.a2ui.catalog._model import clear_model_cache  # verified: tests/outputs/a2ui/conftest.py:42
import parrot.outputs.a2ui.catalog.parrot  # noqa: F401 — registers components (test_filterbar_gate.py:13)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/models/outputs.py
class MapLayer(BaseModel):                       # :775, model_config = ConfigDict(populate_by_name=True) (:797)
    data_shape: Literal["geojson", "rows"] = Field(default="geojson", alias="dataShape", ...)
    size_field: Optional[str] = Field(default=None, alias="sizeField", ...)   # :837
    color_field: Optional[str] = Field(                                        # :840-844
        default=None,
        alias="colorField",
        description="Categorical column colouring each marker; the renderer adds a legend.",
    )

# .../catalog/parrot/_interactions.py
ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2", "nested-grouping", "overlays"})  # :39
FILTERBAR_V2: Final[str] = "filterbar-v2"                                  # :59
RATIO_SUBTOTALS: Final[str] = "ratio-subtotals"                            # :61
GROUPED_INTERACTIONS: Final[str] = "grouped-interactions"                  # :63
def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:  # :362 — deep-copies, never mutates
    # $defs strip precedent, :392-395:
    # if component == "DataTable" and FILTERBAR_V2 not in ENABLED_FEATURES:
    #     column = out.get("$defs", {}).get("TableColumn", {})
    #     if isinstance(column.get("properties"), dict):
    #         column["properties"].pop("dateFormat", None)
    # ... returns `out` at :412

# .../catalog/export.py:310 — schema = offered_schema(definition.name, schema)  (artifact uses the gate)
```

### Does NOT Exist
- ~~`MapLayer.regions` / `region_field` / `value_field` / `color_scale`~~ (`grep -c regions outputs.py` = 0).
- ~~`MAP_REGIONS`~~ / the string `"map-regions"` anywhere under `packages/ai-parrot/src` (0 hits).
- ~~`MapRegionKind`, `ColorScale` type aliases~~ — use inline `Literal[...]`, no new model.
- ~~a `map_regions` fixture in `tests/outputs/a2ui/conftest.py`~~ — define a local fixture in the new test file; do NOT edit
  the shared conftest.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/models/outputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_model_gate.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#MapLayer",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema"
  ]
}
```

---

## Implementation Notes

- **Parallel features**: another A2UI feature built tonight may also edit `models/outputs.py` or `_interactions.py`
  (e.g. new gate constants or `offered_schema` branches). Keep the change minimal and localized — four fields after
  `color_field`, one constant line, one `if` block just before `return out`. Merge conflicts are resolved tomorrow.
- `outputs.py` (989 lines) and `_interactions.py` (437) are grandfathered/near budget: add nothing else.
- Field descriptions are stripped with the props while the gate is closed, so they do not reach the artifact.

---

## Implementation Blueprint

### Steps (in order)
1. Add the four fields — *why*: G1, the vocabulary.
2. Add `MAP_REGIONS` and the `offered_schema` strip — *why*: G3, the closed gate keeps the artifact byte-identical.
3. Write the tests and run them, plus `test_filterbar_gate.py` and `test_map_bubbles.py` — *why*: prove the artifact
   did not move.
4. Mutation-check: delete the `pop` loop and see the closed-gate test go red; restore by editing back (never
   `git checkout`).

### `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'description="Categorical column colouring each marker; the renderer adds a legend.",' outputs.py)
# AFTER — insert below the closing `    )` of `color_field` (verified: models/outputs.py:844), still inside MapLayer
    regions: Optional[Literal["us-states", "ca-provinces"]] = Field(
        default=None, description="Renderer-provided region geometry; rows join by regionField."
    )
    region_field: Optional[str] = Field(
        default=None,
        alias="regionField",
        description=(
            "Column with the region code or name (USPS code / state name; CA postal abbreviation / province name)."
        ),
    )
    value_field: Optional[str] = Field(
        default=None, alias="valueField", description="Numeric column filling each region on a sequential scale."
    )
    color_scale: Optional[Literal["blues", "heat"]] = Field(
        default=None, alias="colorScale", description="Sequential palette for valueField; renderer default 'blues'."
    )
```
**Why**: exact spec M1 skeleton (closed enums per Q1/Q2). `Optional`, `Literal`, `Field` are already imported in this module.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'GROUPED_INTERACTIONS: Final\[str\] = "grouped-interactions"' _interactions.py)
# AFTER — insert below `GROUPED_INTERACTIONS: Final[str] = "grouped-interactions"` (verified: _interactions.py:63)
#: FEAT-982: Map region choropleth props (closed until navigator-svelte FEAT-1091 renders them).
MAP_REGIONS: Final[str] = "map-regions"
#: FEAT-982: the MapLayer props the ``map-regions`` gate hides.
MAP_REGION_PROPS: Final[tuple[str, ...]] = ("regions", "regionField", "valueField", "colorScale")
```
```python
# occurrences: 1 (verified: grep -c '            measure_props.pop("denominator", None)' _interactions.py)
# AFTER — insert below `            measure_props.pop("denominator", None)` (verified: _interactions.py:411), before `    return out` (:412)
    if component == "Map" and MAP_REGIONS not in ENABLED_FEATURES:
        layer = out.get("$defs", {}).get("MapLayer", {})
        if isinstance(layer.get("properties"), dict):
            for name in MAP_REGION_PROPS:
                layer["properties"].pop(name, None)
```
**Why**: mirrors the `dateFormat` `$defs` strip (:392-395). `MAP_REGION_PROPS` is the one list TASK-6172's gate-closed
drop reuses, so the schema and conformance cannot disagree. Read `ENABLED_FEATURES` at call time (D16).

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_model_gate.py` (CREATE)
```python
"""FEAT-982 — MapLayer region fields and the closed ``map-regions`` gate."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.models.outputs import MapLayer
from parrot.outputs.a2ui.catalog import export, get_component
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

COLUMNS = [{"name": "state", "type": "string"}, {"name": "claims", "type": "integer"}]


@pytest.fixture
def map_regions(monkeypatch):
    """Open ``map-regions`` for one test on top of the enabled set."""
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.MAP_REGIONS})
    yield
    monkeypatch.undo()
    clear_model_cache()


def _layer_props() -> dict:
    offered = ix.offered_schema("Map", get_component("Map").definition.schema_)
    return offered["$defs"]["MapLayer"]["properties"]


def test_fields_by_alias_and_name():
    # FILL IN: build MapLayer by alias (regionField/valueField/colorScale) and by name; assert both round-trip
    #   — bounded by AC1
    ...


@pytest.mark.parametrize("field,value", [("regions", "mx-states"), ("colorScale", "viridis")])
def test_enums_reject_unknown(field, value):
    with pytest.raises(ValidationError):
        MapLayer(layer="l", columns=COLUMNS, **{field: value})


def test_gate_closed_by_default_and_strips_props():
    assert ix.MAP_REGIONS not in ix.ENABLED_FEATURES
    # FILL IN: assert none of ix.MAP_REGION_PROPS is in _layer_props(); sizeField/colorField still are — AC2
    ...


def test_gate_open_offers_props(map_regions):
    # FILL IN: all four present; colorScale enum == ["blues", "heat"] (follow a $ref/anyOf if pydantic nests it)
    ...


def test_offered_schema_never_mutates_source():
    # FILL IN: deep-copy the Map schema, call offered_schema closed, assert the source is unchanged
    ...


def test_closed_gate_artifact_is_unchanged():
    artifact, lock = export.render_artifact()
    # FILL IN: compare with the committed spec/parrot_catalog.json + version.lock (same as
    #   test_filterbar_gate.test_release_artifact_matches_enabled_features) and assert '"regionField"' not in artifact
    ...
```

### FILL IN checklist
- [ ] `test_fields_by_alias_and_name` — alias + name construction; AC1
- [ ] `test_gate_closed_by_default_and_strips_props` — AC2
- [ ] `test_gate_open_offers_props` — enum shape as pydantic emits it
- [ ] `test_offered_schema_never_mutates_source`
- [ ] `test_closed_gate_artifact_is_unchanged` — artifact byte-identical, no version bump

---

## Acceptance Criteria

- [ ] AC1 — `MapLayer` accepts the four fields by alias and by name; `"mx-states"` / `"viridis"` are rejected.
- [ ] AC2 (schema half) — gate closed: `offered_schema("Map")` has none of the four props; gate open: all four.
- [ ] The committed artifact and lock are unchanged; `test_filterbar_gate.py` and `test_map_bubbles.py` pass unchanged.
- [ ] Each new assertion mutation-checked (revert its guard, see it red).
- [ ] `ruff check` clean on the two modified source files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_model_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_bubbles.py -q`

---

## Test Specification

See the blueprint test file. Minimum cases: alias/name, enum rejection, gate closed strips, gate open offers, no
mutation, artifact unchanged.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-map-regions-catalog --feature-id FEAT-982`).
2. Read the spec (rev 0.2 — D7 explains why the docstring is not touched).
3. Verify the Codebase Contract anchors with `grep -c` before editing.
4. Set the index status to `in-progress`, implement from the blueprint, run the Validation Commands.
5. Commit only the listed files; close with `parrot sdd task close TASK-6171 a2ui-map-regions-catalog verified`.

---

## Completion Note

Implemented as specified. 7 new tests + test_filterbar_gate + test_map_bubbles green (58 passed). Mutation check: replacing the pop with `pass` turned the closed-gate and artifact tests red. Artifact/lock untouched, no baseline changed. Fixture fix: MapColumn needs `title`; enum test asserts the error loc so it cannot pass for the wrong reason. Pre-existing ruff B905 at outputs.py:607 left alone (out of scope).
