# TASK-6193: Map conformance D1-D6 (`map-parity`, M4)

**Feature**: FEAT-985 — A2UI catalog: coverage- and dashboard-parity contract
**Spec**: `sdd/specs/a2ui-coverage-parity-catalog.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6192
**Assigned-to**: unassigned

---

## Context

Spec D1-D6, G5, §3 Module 4 (Map half), AC "aggregate makes {regionField, regionName, hue.field} ∪ measures the names …".
`Map` is not in `STRIP_COMPONENTS` (`_conformance.py:99-101`), so nothing drops its props automatically: the map
checks live in `catalog/_conformance_map.py` (`_check_map_layers`, `:112`, called from `_conformance._analyze`). This task
adds the `map-parity` rules there:

- gate closed → every present `MAP_PARITY_LAYER_PROPS` / `MAP_PARITY_MAP_PROPS` key is dropped as `UNKNOWN_PROP`
  (one finding each, the FEAT-982 `_check_map_regions` pattern);
- gate open → each invalid value dropped with one `INVALID_PROP_VALUE` finding (`action: "dropped"`);
- `categoryColors` on a layer is dropped as `UNKNOWN_PROP` in **every** phase (it is in no schema; today an unknown
  layer key is silently kept).

The `aggregate` rule changes name resolution: with a valid `aggregate`, `colorField`, `intensityField`, `valueField`,
`labelField` and every `{name}` of `tooltipTemplate` resolve against `{regionField, regionName, hue.field} ∪ measures`,
not against the row `columns`; `regionField` and the aggregate's own fields still resolve against the row columns.

---

## Scope

**Ladder**: R2 · reuses `_drop`, `_map_field_problem`, `_check_regions_open`, `_check_map_layers` (`_conformance_map.py:23-129`) · est. 140 LOC (Map half)

- Add `_list_problem(key, value, cap)` (shared with TASK-6194 for the Chart lists): a list of 1..cap unique non-empty
  strings, else the reason.
- Add `_check_layer_aggregate(comp, index, layer, types, findings) -> dict[str, Any]`: validates `aggregate` against the
  row columns and returns the name→type map the layer exposes (aggregated names when `aggregate` survives, else `types`).
- Add `_check_parity_layer(comp, index, layer, types, findings)` (spec skeleton; `types` = the exposed names) for D1-D4
  and D2 placement, and `_check_parity_map(comp, findings)` for D5.
- Rewire `_check_map_layers`: refused keys → closed-gate drops or aggregate → size/colour checks against the exposed
  names → region checks (valueField against the exposed names) → parity layer checks; then the map-level checks.
- Create `test_coverage_parity_conformance.py` with the Map tests of spec §4.

**NOT in scope**: Chart/DataTable conformance (TASK-6194), `tone`/`splitFields`/`us-insets`/region `labelField` rules
(TASK-6197 — but read `tone` from the wire dict for D3, see below), guide prose (TASK-6199).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py` | MODIFY | D1-D6 checks, gate-aware |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py` | CREATE | Map conformance tests |

---

## External Dependencies

None. (The only normative cross-repo edges of FEAT-985 attach to ai-parrot TASK-6201.)

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `f2254a7a5a` (2026-12-07).

### Verified Imports
```python
# already at the top of _conformance_map.py (:5-9)
from collections.abc import Callable
from typing import Any, Final
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, UNKNOWN_PROP
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix
# add (stdlib) for tooltip names:
import string
# tests
from parrot.outputs.a2ui.catalog._conformance import _check_map_layers  # verified: re-export, _conformance.py:55
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py
_NUMERIC: Final[tuple[str, ...]] = ("integer", "number")                     # :12
def _helpers() -> tuple[Callable[..., Any], Callable[[Any], bool]]:          # :16 -> (_finding, _is_binding), late import
def _map_field_problem(key: str, value: Any, types: dict[str, Any]) -> str | None:   # :23 (numeric check for sizeField/valueField)
def _drop(comp, index, layer, key, code, why, findings) -> None:            # :35 (pops layer[key]; path f"layers.{index}.{key}")
def _check_regions_valid(comp, index, layer, types, findings) -> None:      # :52 (regionField vs types)
def _check_regions_open(comp, index, layer, types, findings) -> None:       # :76; valueField vs types (:84-87);
    # valueField + colorField -> colorField dropped (:92-93, FEAT-982 D1 — unchanged)
def _check_map_regions(comp, index, layer, findings) -> None:               # :98; recomputes types from columns (:107-108)
def _check_map_layers(comp: dict[str, Any], findings: list[Any]) -> None:   # :112; loop :118-129
    #   sizeField/colorField checked against column types (:123-128), then _check_map_regions (:129)

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py
def _finding(code: str, message: str, comp: dict[str, Any], prop: str, action: str, path: str | None = None) -> _Finding:  # :206

# _interactions.py (TASK-6192)
MAP_PARITY, MAP_PARITY_LAYER_PROPS, MAP_PARITY_MAP_PROPS, _gate_open(feature) -> bool
```

### Does NOT Exist
- ~~`_check_parity_layer`, `_check_parity_map`, `_check_layer_aggregate`, `_list_problem`~~ — added here.
- ~~an unknown-layer-key drop~~ — `_check_map_layers` never drops unknown layer keys today; only `categoryColors` is
  added as a refused key (do NOT generalise: other producers' extra keys would start emitting findings).
- ~~`MapLayer.tone`~~ as a model field — TASK-6197 adds it; here `tone` is read from the wire dict only (spec M4 skeleton).
- ~~`regionName` column~~ — it is a property the renderer adds from the region asset; it exists only in the aggregated
  name set.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py#_check_map_layers",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py#_check_map_regions",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py#_check_regions_open",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py#_map_field_problem",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py#_drop",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_finding"
  ]
}
```

---

## Implementation Notes

### Rules (gate open; one `INVALID_PROP_VALUE` finding per drop; bindings are never judged)
| Prop | Dropped when |
|---|---|
| `categoryOrder` / `neutralValues` | not a list of unique non-empty strings, > 64 / > 8 entries, or the layer has neither `colorField` nor `splitFields` (D2) |
| `intensityField` | no `regions`; neither `colorField` nor `tone`; `valueField` set; not a numeric name in the exposed names (D3) |
| `markerShape` | on a region layer; not `dot`/`flag` (D4) |
| `visible` | without `toggle: true`; not a bool (D1) |
| `toggle`, `label` | not a bool / not a non-empty string |
| `aggregate` (whole prop) | no `regions`; not an object; `hue.field`/`hue.weight`/measure fields naming no row column; a measure `aggregate` outside `sum|ratio|countDistinct`; `sum`/`countDistinct` without `field`; `ratio` missing a side (G5: a malformed entry drops the whole prop) |
| one `aggregate.measures[name]` | named `regionField`'s value, `regionName` or `hue.field` (D6: that measure is dropped) |
| `colorField`/`valueField`/`labelField` with `aggregate` | not in the aggregated names |
| `tooltipTemplate` with `aggregate` | a `{name}` whose root is not in the aggregated names |
| `legendPlacement` | not `overlay`/`side` |
| `baseLayerAttribution` | no `baseLayer`; not a string; > 200 chars; contains `<` or `>` (plain text, no HTML) |
| `framing` | not `geo`/`us-ca-insets`; `us-ca-insets` with a `baseLayer` or any layer without `regions` (D5) |

Aggregated names and types: `regionField`'s value → `"string"`, `"regionName"` → `"string"`, `hue.field` → `"string"`,
each measure name → `"integer"` for `countDistinct`, else `"number"`.

### Ordering inside the layer loop (it decides which finding a cascade produces)
1. `categoryColors` → `UNKNOWN_PROP` (every phase).
2. Gate closed → each present `MAP_PARITY_LAYER_PROPS` key → `UNKNOWN_PROP`; then the existing checks exactly as today.
3. Gate open → `names = _check_layer_aggregate(...)`; size/colour checks against `names`; `_check_map_regions(...)` with
   `valueField` resolved against `names` and `regionField` against the row columns; `_check_parity_layer(..., names, ...)`.
After the loop: closed → each present `MAP_PARITY_MAP_PROPS` key → `UNKNOWN_PROP`; open → `_check_parity_map`.

`_conformance_map.py` is 129 lines; it may grow to ~300. The Chart/DataTable helpers stay in `_conformance.py` (TASK-6194).

---

## Implementation Blueprint

### Steps (in order)
1. Add the constants and `_list_problem` — *why*: one list rule for MapLayer and Chart (TASK-6194 imports it).
2. Add `_check_layer_aggregate` — *why*: D6 name resolution must exist before the colour/value checks run.
3. Add `_check_parity_layer`, `_check_parity_map`, `_drop_map_prop` — *why*: D1-D5 drops.
4. Thread an optional `value_types` through `_check_map_regions` → `_check_regions_open` — *why*: `valueField` names a
   measure when `aggregate` is set; `regionField` still names a row column.
5. Rewire `_check_map_layers` in the order above; write the tests; mutation-check each rule.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py` (MODIFY) — constants and helpers
```python
# occurrences: 1 (verified: grep -cF '_REGION_KINDS: Final[tuple[str, ...]] = ("us-states", "ca-provinces")' _conformance_map.py)
# AFTER — insert below `_REGION_KINDS: Final[tuple[str, ...]] = ("us-states", "ca-provinces")` (verified: _conformance_map.py:13)
_MARKER_SHAPES: Final[tuple[str, ...]] = ("dot", "flag")
_LEGEND_PLACEMENTS: Final[tuple[str, ...]] = ("overlay", "side")
_FRAMINGS: Final[tuple[str, ...]] = ("geo", "us-ca-insets")  # TASK-6197 adds "us-insets" behind dashboard-parity
_INSETS_FRAMINGS: Final[tuple[str, ...]] = ("us-ca-insets",)
_LIST_CAPS: Final[dict[str, int]] = {"categoryOrder": 64, "neutralValues": 8}
_MAP_AGGREGATES: Final[tuple[str, ...]] = ("sum", "ratio", "countDistinct")
#: Keys in no schema in any phase (FEAT-985 D2: no colour values); dropped as UNKNOWN_PROP.
_REFUSED_LAYER_KEYS: Final[tuple[str, ...]] = ("categoryColors",)


def _list_problem(key: str, value: Any, cap: int) -> str | None:
    """Why ``value`` is not a list of 1..``cap`` unique non-empty strings (FEAT-985 D2), else None."""
    # FILL IN: not a list / empty / an entry that is not a non-empty str / duplicates / len > cap — one message
    #   each — bounded by spec §4 test_category_order_shape_and_cap (64 and 8 accepted, 65 and 9 dropped)
    ...


def _drop_map_prop(comp: dict[str, Any], key: str, code: str, why: str, findings: list[Any]) -> None:
    """Pop the Map-level ``comp[key]`` and record one ``dropped`` finding."""
    finding, _ = _helpers()
    comp.pop(key, None)
    findings.append(finding(code, f"Map (id={comp.get('id')!r}).{key} dropped: {why}.", comp, key, "dropped"))
```

### `_conformance_map.py` (MODIFY) — aggregate and parity checks (append above `_check_map_layers`)
```python
# occurrences: 1 (verified: grep -cF 'def _check_map_layers(comp: dict[str, Any], findings: list[Any]) -> None:' _conformance_map.py)
# BEFORE — insert above `def _check_map_layers(...)` (verified: _conformance_map.py:112)
def _check_layer_aggregate(
    comp: dict[str, Any], index: int, layer: dict[str, Any], types: dict[str, Any], findings: list[Any]
) -> dict[str, Any]:
    """D6: validate ``aggregate`` against the row columns; return the names the layer's encodings resolve against."""
    if "aggregate" not in layer:
        return types
    # FILL IN: whole-prop drops per the Rules table (no regions, not a dict, hue/measure fields not in `types`,
    #   unknown measure aggregate, missing field / ratio side) — one INVALID_PROP_VALUE each, then `return types`;
    #   drop a single measure named regionField's value, "regionName" or hue.field (path aggregate.measures.<name>);
    #   on success return {regionField value: "string", "regionName": "string", hue.field: "string",
    #   <measure>: "integer" | "number"} — bounded by spec D6 and test_aggregate_exposes_measure_names
    ...


def _check_parity_layer(
    comp: dict[str, Any], index: int, layer: dict[str, Any], types: dict[str, Any], findings: list[Any]
) -> None:
    """Gate open, D1-D4 + D2 placement; ``types`` are the names the layer exposes (aggregated when ``aggregate`` is set).

    Drop, with one finding each: categoryOrder / neutralValues without colorField (or splitFields), not a list of unique
    non-empty strings, or over the cap (64 / 8); intensityField unless regions and (colorField or tone) — ``tone`` is
    read from the wire dict even before TASK-6197 adds its model field —, with valueField, or naming a non-numeric name;
    markerShape on a region layer; visible without toggle; labelField / tooltipTemplate names outside ``types`` when
    ``aggregate`` is set.
    """
    # FILL IN: the Rules table rows for categoryOrder, neutralValues, intensityField, markerShape, visible, toggle,
    #   label, labelField/tooltipTemplate (only when "aggregate" in layer; tooltip roots via
    #   string.Formatter().parse, root = field name before the first "." or "[") — skip bindings — bounded by AC
    #   "every drop emits exactly one INVALID_PROP_VALUE finding"
    ...


def _check_parity_map(comp: dict[str, Any], findings: list[Any]) -> None:
    """Drop baseLayerAttribution without baseLayer; framing 'us-ca-insets' unless every layer has regions and no baseLayer."""
    # FILL IN: legendPlacement / baseLayerAttribution / framing rows of the Rules table via _drop_map_prop;
    #   evaluate framing AFTER the layer loop so dropped `regions` count — bounded by test_framing_insets_needs_region_only
    ...
```

### `_conformance_map.py` (MODIFY) — thread `value_types`
```python
# occurrences: 1 (verified: grep -cF 'def _check_map_regions(comp: dict[str, Any], index: int, layer: dict[str, Any], findings: list[Any]) -> None:' _conformance_map.py)
# FILL IN: add a keyword-only `value_types: dict[str, Any] | None = None` to _check_map_regions (:98) and to
#   _check_regions_open (:76); in _check_regions_open use `value_types or types` for the valueField check (:84-87)
#   only — regionField stays checked against the row `types` — bounded by test_aggregate_exposes_measure_names and the
#   unchanged test_map_regions_conformance.py
```

### `_conformance_map.py` (MODIFY) — rewire `_check_map_layers`
```python
# occurrences: 1 (verified: grep -cF '        _check_map_regions(comp, index, layer, findings)' _conformance_map.py)
# REPLACE the loop body :121-129 (columns/types, the sizeField/colorField loop, the _check_map_regions call) WITH
        columns = layer.get("columns") if isinstance(layer.get("columns"), list) else []
        types = {c["name"]: c.get("type") for c in columns if isinstance(c, dict) and isinstance(c.get("name"), str)}
        for key in _REFUSED_LAYER_KEYS:
            if key in layer:
                _drop(comp, index, layer, key, UNKNOWN_PROP, f"unknown key {key!r}", findings)
        parity_open = _ix._gate_open(_ix.MAP_PARITY)
        if not parity_open:
            for key in [k for k in _ix.MAP_PARITY_LAYER_PROPS if k in layer]:
                _drop(comp, index, layer, key, UNKNOWN_PROP, f"unknown key {key!r}", findings)
        names = _check_layer_aggregate(comp, index, layer, types, findings) if parity_open else types
        for key in ("sizeField", "colorField"):
            if key not in layer:
                continue
            problem = _map_field_problem(key, layer[key], names)
            if problem is not None:
                _drop(comp, index, layer, key, INVALID_PROP_VALUE, problem, findings)
        _check_map_regions(comp, index, layer, findings, value_types=names)
        if parity_open:
            _check_parity_layer(comp, index, layer, names, findings)
    # FILL IN (after the loop, dedented to function level): closed -> each present MAP_PARITY_MAP_PROPS key dropped
    #   with _drop_map_prop(..., UNKNOWN_PROP, ...); open -> _check_parity_map(comp, findings)
```
**Why**: with the gate closed `names is types` and nothing else changes, so `test_map_regions_conformance.py` and
`test_map_bubbles.py` stay green unchanged; the FEAT-982 order (region checks after the size/colour checks) is kept.

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py` (CREATE)
```python
"""FEAT-985 G5 — map-parity conformance (gate closed: UNKNOWN_PROP; open: one INVALID_PROP_VALUE per drop)."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import _check_map_layers
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, UNKNOWN_PROP
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)
ROWS = [
    {"name": "state", "type": "string"}, {"name": "retailer", "type": "string"}, {"name": "hue_region", "type": "string"},
    {"name": "stores", "type": "integer"}, {"name": "tied_stores", "type": "integer"},
    {"name": "tied_covered", "type": "integer"}, {"name": "manager_key", "type": "string"},
    {"name": "lat", "type": "number"}, {"name": "lon", "type": "number"},
]
REGION = {"regions": "us-states", "regionField": "state", "dataShape": "rows"}
AGGREGATE = {
    "hue": {"field": "hue_region", "weight": "stores"},
    "measures": {
        "stores": {"aggregate": "sum", "field": "stores"},
        "tied_pct": {"aggregate": "ratio", "numerator": "tied_covered", "denominator": "tied_stores"},
        "managers": {"aggregate": "countDistinct", "field": "manager_key"},
    },
}


@pytest.fixture
def map_parity(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0 | {ix.MAP_PARITY})


@pytest.fixture
def closed(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0)


def _run(map_props: dict | None = None, **layer):
    comp = {"id": "m", "component": "Map", "layers": [{"layer": "l", "columns": ROWS, **layer}], **(map_props or {})}
    findings: list = []
    _check_map_layers(comp, findings)
    return comp, findings


def test_map_parity_closed_drops_unknown(closed):
    # FILL IN: every one of the 8 layer props and 3 map props -> exactly one UNKNOWN_PROP each, all removed
    ...


def test_category_colors_not_in_contract(closed, map_parity):  # FILL IN: parametrize over both phases instead
    # FILL IN: layer {"colorField": "retailer", "categoryColors": {"A": "#fff"}} -> one UNKNOWN_PROP, colorField kept
    ...


# FILL IN — one test per spec §4 Map row, each asserting the surviving props and exactly one finding per drop:
#   test_category_order_needs_color_field, test_category_order_shape_and_cap (64/8 kept; 65/9, dup, "", 3 dropped),
#   test_intensity_requires_regions_and_color_field (point layer; no colorField/tone; valueField present -> dropped;
#   regions + tone without colorField kept), test_intensity_non_numeric_dropped, test_marker_shape_on_region_dropped,
#   test_visible_without_toggle_dropped, test_aggregate_fields_checked (unknown hue/measure column; ratio without a
#   side; no regions), test_aggregate_exposes_measure_names (colorField "hue_region", intensityField "tied_pct",
#   valueField "stores", tooltipTemplate "{regionName}: {tied_pct:.0%}" all kept with AGGREGATE), a measure named
#   "regionName" dropped alone, test_framing_insets_needs_region_only, test_attribution_needs_base_layer
```

### FILL IN checklist
- [ ] `_list_problem` — shape and caps
- [ ] `_check_layer_aggregate` — whole-prop vs single-measure drops; exposed names
- [ ] `_check_parity_layer`, `_check_parity_map` — the Rules table
- [ ] `value_types` threading (valueField only)
- [ ] the map-level closed drops after the loop
- [ ] the tests listed in the test file

---

## Acceptance Criteria

- [ ] Closed: each of the 11 props is one `UNKNOWN_PROP`; open: every drop in the Rules table is exactly one
      `INVALID_PROP_VALUE` with `action: "dropped"`.
- [ ] With `aggregate`, `colorField`/`intensityField`/`valueField`/`labelField`/`tooltipTemplate` resolve against
      `{regionField, regionName, hue.field} ∪ measures`.
- [ ] `categoryColors` is dropped as `UNKNOWN_PROP` in every phase.
- [ ] `test_map_regions_conformance.py`, `test_map_bubbles.py`, `test_conformance_props.py` pass unchanged.
- [ ] Each rule mutation-checked; `ruff check` clean on `_conformance_map.py`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_conformance.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_bubbles.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`

---

## Test Specification

See the test file: closed drops, `categoryColors`, and one test per §4 Map row with the P3 worked input (D6) as the
aggregate fixture.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-coverage-parity-catalog --feature-id FEAT-985`).
2. Confirm TASK-6192 is `done`; re-run the `grep -cF` anchors.
3. Implement, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; close with `parrot sdd task close TASK-6193 a2ui-coverage-parity-catalog verified`.

---

## Completion Note

Implemented per Rules table. Findings are dicts (test helper indexes f['code']). Validation commands green; mutation-checked visible/attribution rules; ruff clean.
