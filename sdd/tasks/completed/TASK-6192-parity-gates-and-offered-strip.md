# TASK-6192: Closed gates `map-parity` + `report-parity` and the `offered_schema` strip (M3)

**Feature**: FEAT-985 — A2UI catalog: coverage- and dashboard-parity contract
**Spec**: `sdd/specs/a2ui-coverage-parity-catalog.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec D11, G4, §3 Module 3 (rev 0.4). Every prop of D1-D9 is added behind one of two **closed** gates so the exported
artifact (`catalog/parrot/spec/parrot_catalog.json` + `version.lock`) stays byte-identical until the single gate task
(TASK-6201, D19). The Chart and Map component schemas are *derived* from the Pydantic models (`derive_schema`), so the
moment TASK-6190 adds a model field it appears in the export — unless the strip already exists.

**This task therefore lands FIRST** (TASK-6190 and TASK-6191 depend on it): it adds the gate constants, a gate-requirement
helper and the `offered_schema` strip branches for every D1-D9 prop. Popping a prop that does not exist yet is a no-op,
so the artifact is unchanged after this task too, and stays unchanged when TASK-6190/6191 add the props.

---

## Scope

**Ladder**: R2 · reuses `MAP_REGIONS`/`MAP_REGION_PROPS` strip (`_interactions.py:82-84`, `:503-507`), `offered_schema` (`:443`), `_drop_enum_values` (`:431`) · est. 40 LOC

- Add `MAP_PARITY`, `MAP_PARITY_LAYER_PROPS`, `MAP_PARITY_MAP_PROPS`, `REPORT_PARITY` exactly as the spec M3 skeleton,
  plus three module-private tuples (`_MAP_PARITY_DEFS`, `_REPORT_PARITY_CHART_PROPS`, `_REPORT_PARITY_TABLE_PROPS`), the
  private requirement table `_GATE_REQUIRES` and the private helper `_gate_open(feature)`.
- D11 "`map-parity` requires `map-regions`": `_gate_open(MAP_PARITY)` is false unless `map-regions` is enabled too.
  `render_instructions` uses `_gate_open` for each term, so a `⟦map-parity|…⟧` segment follows the same rule.
- `offered_schema` strips, while the gate is closed (`not _gate_open(...)`):
  - Map: the three `MAP_PARITY_MAP_PROPS` from `properties`; the eight `MAP_PARITY_LAYER_PROPS` from
    `$defs.MapLayer.properties`; the `$defs` entries `MapAggregateHue`, `MapAggregateMeasure`, `MapLayerAggregate`.
  - Chart: `categoryOrder`, `neutralValues`, `legendPosition`, `seriesDomain`; `"value-pct"` from the `pointLabels`
    enum, **restoring the single-literal branch to `{"const": "last", "type": "string"}`** (see Gotchas).
  - DataTable: top-level `groupSort`, `totalRow`, `totalLabel`; `decimals` from the `measures` item properties.
- Create `test_coverage_parity_gate.py` with the gate/strip tests below (synthetic schemas: the real props arrive in
  TASK-6190/6191, which extend this file).

**NOT in scope**: the model fields (TASK-6190), the DataTable schema keys (TASK-6191), conformance (TASK-6193/6194),
`dashboard-parity` (TASK-6195), guide prose (TASK-6199), opening any gate / version / export (TASK-6201).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | gate constants, `_gate_open`, strips, `render_instructions` term |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py` | CREATE | gate + strip tests |

---

## External Dependencies

None. (The only normative cross-repo edges of FEAT-985 attach to ai-parrot TASK-6201.)

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `f2254a7a5a` (2026-12-07).

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import export, get_component  # verified: test_map_regions_model_gate.py (TASK-6171)
from parrot.outputs.a2ui.catalog._model import clear_model_cache  # verified: tests/outputs/a2ui/conftest.py:42
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # verified: test_map_regions_conformance.py:9
import parrot.outputs.a2ui.catalog.parrot  # noqa: F401 — registers the components
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py
ENABLED_FEATURES: frozenset[str] = frozenset({... 11 names incl. "map-regions" ...})   # :42-56 (1.8.0 set)
MAP_REGIONS: Final[str] = "map-regions"                                                 # :82
MAP_REGION_PROPS: Final[tuple[str, ...]] = ("regions", "regionField", "valueField", "colorScale")  # :84
MICRO_PIVOT_PROPS: Final[tuple[str, ...]] = ("sort", "mutedRows")                       # :90
def _drop_enum_values(prop: Any, values: tuple[str, ...]) -> None:                      # :431 (top level + anyOf)
def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:          # :443; deep-copies; `props` = out["properties"]
    # last branch, :503-507: Map + MAP_REGIONS closed pops MAP_REGION_PROPS from $defs.MapLayer.properties
    # `    return out` at :508 (second of 2 occurrences; the first, :451, is the early return)
def render_instructions(text: str) -> str:                                              # :514
    # inner _term(): `on = bool(ENABLED_FEATURES) if feature == "*" else feature in ENABLED_FEATURES`  (:526)

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py
def render_artifact(catalog_id: str = DEFAULT_CATALOG_ID) -> tuple[str, str]:          # :378 (artifact, lock)
# export.py:311 — schema = offered_schema(definition.name, schema)   (the artifact goes through the strip)
```

Pydantic shapes the strip must undo (verified with pydantic 2.14 on 2026-12-07):
- `Optional[Union[bool, Literal["last"]]]` → `{"anyOf": [{"type": "boolean"}, {"const": "last", "type": "string"}, {"type": "null"}], ...}`
- `Optional[Union[bool, Literal["last", "value-pct"]]]` → the middle branch becomes `{"enum": ["last", "value-pct"], "type": "string"}`.
- A nested model field (`aggregate: Optional[MapLayerAggregate]`) hoists its models into the ROOT `$defs` of the Map schema.

### Does NOT Exist
- ~~`MAP_PARITY`, `REPORT_PARITY`, `DASHBOARD_PARITY`, `_gate_open`, `_GATE_REQUIRES`~~ — 0 hits under `packages/ai-parrot/src` (this task adds the first four minus DASHBOARD_PARITY, which is TASK-6195's).
- ~~a gate-requirement mechanism~~ — today every gate is a bare membership test; `_gate_open` is new.
- ~~`categoryColors`~~ — never added anywhere (D2, colour decision); do not strip it, it must simply not exist.
- ~~`totalRow` == `totalRows`~~ — `totalRows` (existing, server row count) is NOT a parity prop; never strip it.
- ~~a shared `GATES_1_8_0` fixture~~ — `tests/outputs/a2ui/conftest.py` has only `GATES_1_7_0`; define the 1.8.0 set
  locally in the test file (do NOT edit the shared conftest).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#render_instructions",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#_drop_enum_values",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#render_artifact"
  ]
}
```

---

## Implementation Notes

### Gotchas
- **`pointLabels` const restoration.** Removing `"value-pct"` with `_drop_enum_values` leaves `{"enum": ["last"], "type":
  "string"}`, which is NOT what the 1.8.0 artifact holds (`{"const": "last", "type": "string"}`). Convert any `anyOf`
  branch of `pointLabels` whose `enum` has exactly one value into `{"const": <value>, ...}` (keep the other keys). Only
  for `pointLabels` — never a generic rewrite of other props.
- **Orphan `$defs`.** Popping the `aggregate` property leaves `$defs.MapAggregateHue/MapAggregateMeasure/MapLayerAggregate`
  behind; they must be popped too or the artifact changes.
- `_gate_open` reads `ENABLED_FEATURES` at call time (D16); recurse through `_GATE_REQUIRES` so a chain
  (`dashboard-parity` → `map-parity` → `map-regions`, TASK-6195) works.
- Do not touch any docstring that is exported (`MapLayer`, `StructuredMapConfig`, `StructuredChartConfig`).
- `_interactions.py` is 533 lines; keep the additions inside the two blocks below.

---

## Implementation Blueprint

### Steps (in order)
1. Add the constants, `_GATE_REQUIRES` and `_gate_open` below `MICRO_PIVOT_PROPS` — *why*: one owner for the gate names
   and the D11 requirement, read lazily.
2. Add the three strip branches at the end of `offered_schema` — *why*: G4, the closed artifact stays byte-identical
   when TASK-6190/6191 add the props.
3. Make `render_instructions._term` use `_gate_open` — *why*: a `⟦map-parity|…⟧` segment must hide while `map-regions`
   is closed, exactly like the schema.
4. Write `test_coverage_parity_gate.py`; run it with the guard tests — *why*: prove the artifact did not move.
5. Mutation-check: replace one strip with `pass`, see its test go red, restore by editing back (never `git checkout`).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'MICRO_PIVOT_PROPS: Final[tuple[str, ...]] = ("sort", "mutedRows")' _interactions.py)
# AFTER — insert below `MICRO_PIVOT_PROPS: Final[tuple[str, ...]] = ("sort", "mutedRows")` (verified: _interactions.py:90)
#: FEAT-985 D11: Map styling, layer control, filterable regions (closed until navigator-svelte FEAT-1099 renders them;
#: requires ``map-regions``).
MAP_PARITY: Final[str] = "map-parity"
#: FEAT-985 D1-D4, D6: the MapLayer props ``map-parity`` hides.
MAP_PARITY_LAYER_PROPS: Final[tuple[str, ...]] = (
    "label",
    "categoryOrder",
    "neutralValues",
    "intensityField",
    "markerShape",
    "toggle",
    "visible",
    "aggregate",
)
#: FEAT-985 D5: the Map props ``map-parity`` hides.
MAP_PARITY_MAP_PROPS: Final[tuple[str, ...]] = ("legendPlacement", "baseLayerAttribution", "framing")
#: FEAT-985 D8/D9: DataTable/Chart parity props (closed until navigator-svelte FEAT-1099 renders them).
REPORT_PARITY: Final[str] = "report-parity"
#: Root ``$defs`` the MapLayer ``aggregate`` model adds; stripped with it so the closed artifact keeps no orphan def.
_MAP_PARITY_DEFS: Final[tuple[str, ...]] = ("MapAggregateHue", "MapAggregateMeasure", "MapLayerAggregate")
_REPORT_PARITY_CHART_PROPS: Final[tuple[str, ...]] = ("categoryOrder", "neutralValues", "legendPosition", "seriesDomain")
_REPORT_PARITY_TABLE_PROPS: Final[tuple[str, ...]] = ("groupSort", "totalRow", "totalLabel")
#: Gates that are open only when the gates they name are open too (FEAT-985 D11, D18).
_GATE_REQUIRES: Final[dict[str, tuple[str, ...]]] = {MAP_PARITY: (MAP_REGIONS,)}


def _gate_open(feature: str) -> bool:
    """``feature`` is enabled and so is every gate it requires, transitively (read at call time, D16)."""
    if feature not in ENABLED_FEATURES:
        return False
    return all(_gate_open(required) for required in _GATE_REQUIRES.get(feature, ()))


def _single_enum_to_const(prop: Any) -> None:
    """Turn every ``anyOf`` branch whose ``enum`` holds ONE value back into Pydantic's ``const`` form, in place."""
    # FILL IN: for each dict branch of prop.get("anyOf") with a one-item "enum" list: pop "enum", set "const" to
    #   that value, keep "type" — bounded by: the closed Chart.pointLabels must equal the 1.8.0 artifact entry
    #   ({"const": "last", "type": "string"}); no-op when prop is not a dict or has no anyOf.
```
**Why**: names and tuples are the spec M3 skeleton; the private tuples keep the strip and the later conformance from
disagreeing. `_GATE_REQUIRES` is `Final` but TASK-6195 edits its literal to add `dashboard-parity`.

```python
# occurrences: 1 (verified: grep -cF '                layer["properties"].pop(name, None)' _interactions.py)
# AFTER — insert below `                layer["properties"].pop(name, None)` (verified: _interactions.py:507),
#         i.e. just before the final `    return out` (:508)
    if component == "Map" and not _gate_open(MAP_PARITY):
        for name in MAP_PARITY_MAP_PROPS:
            props.pop(name, None)
        defs = out.get("$defs", {})
        layer = defs.get("MapLayer", {})
        if isinstance(layer.get("properties"), dict):
            for name in MAP_PARITY_LAYER_PROPS:
                layer["properties"].pop(name, None)
        for name in _MAP_PARITY_DEFS:
            defs.pop(name, None)
    if component == "Chart" and not _gate_open(REPORT_PARITY):
        for name in _REPORT_PARITY_CHART_PROPS:
            props.pop(name, None)
        _drop_enum_values(props.get("pointLabels"), ("value-pct",))
        _single_enum_to_const(props.get("pointLabels"))
    if component == "DataTable" and not _gate_open(REPORT_PARITY):
        for name in _REPORT_PARITY_TABLE_PROPS:
            props.pop(name, None)
        measure = props.get("measures", {}).get("items", {}) if isinstance(props.get("measures"), dict) else {}
        if isinstance(measure, dict) and isinstance(measure.get("properties"), dict):
            measure["properties"].pop("decimals", None)
```
**Why**: mirrors the `MAP_REGIONS` `$defs` strip and the `ratio` measure strip already in this function.

```python
# occurrences: 1 (verified: grep -cF '        on = bool(ENABLED_FEATURES) if feature == "*" else feature in ENABLED_FEATURES' _interactions.py)
# REPLACE (verified: _interactions.py:526)
        on = bool(ENABLED_FEATURES) if feature == "*" else feature in ENABLED_FEATURES
# WITH
        on = bool(ENABLED_FEATURES) if feature == "*" else _gate_open(feature)
```
**Why**: identical for every existing gate (none has requirements); a parity segment now hides like its props.

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py` (CREATE)
```python
"""FEAT-985 D11 — the closed ``map-parity`` / ``report-parity`` gates and their ``offered_schema`` strip."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.outputs.a2ui.catalog import export, get_component
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

#: The gate set parrot-catalog 1.8.0 shipped; closed-path tests pin it (never the production state).
GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)
_SPEC_DIR = Path(ix.__file__).resolve().parent / "spec"


@pytest.fixture
def gates(monkeypatch):
    """``gates(*extra)`` sets ENABLED_FEATURES to the 1.8.0 set plus ``extra``; clears the model cache."""

    def _set(*extra: str) -> None:
        clear_model_cache()
        monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0 | set(extra))

    yield _set
    monkeypatch.undo()
    clear_model_cache()


def _committed() -> dict:
    return json.loads((_SPEC_DIR / "parrot_catalog.json").read_text(encoding="utf-8"))


def test_constants_match_the_spec():
    # FILL IN: MAP_PARITY == "map-parity", REPORT_PARITY == "report-parity"; the two prop tuples equal the spec M3
    #   skeleton (8 layer props, 3 map props) — AC "closed: offered_schema('Map') has none of the 11 props"
    ...


def test_map_parity_requires_map_regions(gates):
    # FILL IN: gates(MAP_PARITY) -> _gate_open True; ENABLED = {MAP_PARITY} only -> False; render_instructions(
    #   "⟦map-parity|x⟧") == "x" then "" — D11
    ...


def test_synthetic_map_schema_stripped_while_closed(gates):
    # FILL IN: a dict {"properties": {"layers": {}, "framing": {}, ...}, "$defs": {"MapLayer": {"properties":
    #   {"layer": {}, "label": {}, "aggregate": {}}}, "MapLayerAggregate": {}, ...}} -> closed: every parity prop and
    #   the three defs gone, "layer"/"layers" kept; gates(ix.MAP_PARITY): all kept; input never mutated
    ...


def test_point_labels_value_pct_gated(gates):
    # FILL IN: synthetic {"properties": {"pointLabels": {"anyOf": [{"type": "boolean"}, {"enum": ["last",
    #   "value-pct"], "type": "string"}, {"type": "null"}]}}} -> closed: middle branch == {"const": "last",
    #   "type": "string"}; gates(ix.REPORT_PARITY): enum keeps "value-pct" — spec §4 test_point_labels_value_pct_gated
    ...


def test_synthetic_datatable_schema_stripped_while_closed(gates):
    # FILL IN: groupSort/totalRow/totalLabel and measures.items.properties.decimals popped closed, kept open;
    #   totalRows untouched in both states
    ...


def test_closed_artifact_is_byte_identical():
    artifact, lock = export.render_artifact()
    assert artifact == (_SPEC_DIR / "parrot_catalog.json").read_text(encoding="utf-8")
    assert lock == (_SPEC_DIR / "version.lock").read_text(encoding="utf-8")
```

### FILL IN checklist
- [ ] `_single_enum_to_const` — const restoration; bounded by the 1.8.0 `pointLabels` entry
- [ ] five tests above (synthetic schemas; TASK-6190/6191 add the real-schema assertions)

---

## Acceptance Criteria

- [ ] With every new gate closed, `offered_schema` removes each D1-D9 prop, the three aggregate `$defs` and `"value-pct"`
      (restored to the 1.8.0 `const` form); `totalRows` and every 1.8.0 prop are untouched.
- [ ] `_gate_open("map-parity")` is false while `map-regions` is closed; `render_instructions` follows it.
- [ ] The committed artifact and lock are unchanged (`test_filterbar_gate.py`, `test_export_artifact.py` green, no
      regeneration).
- [ ] Each new assertion mutation-checked; `ruff check` clean on `_interactions.py`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_model_gate.py -q`

---

## Test Specification

See the blueprint test file: constants, requirement rule, synthetic Map/Chart/DataTable strips (closed and open), the
`pointLabels` const restoration, the byte-identical artifact.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-coverage-parity-catalog --feature-id FEAT-985`).
2. Read spec D11 and §3 Module 3. Re-run every `grep -cF` above before editing.
3. Set the index status to `in-progress`, implement from the blueprint, run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; close with `parrot sdd task close TASK-6192 a2ui-coverage-parity-catalog verified`.

---

## Completion Note

Implemented as blueprint. Gates/strips in _interactions.py; tests 7 green; guard tests (filterbar_gate, export_artifact, interactions, map_regions_model_gate) green; artifact byte-identical; mutation-checked decimals strip. Tests run via a sibling worktree venv (read-only) + PYTHONPATH.
