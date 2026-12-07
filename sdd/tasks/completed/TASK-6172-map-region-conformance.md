# TASK-6172: Map conformance extraction + gate-aware region checks (M2)

**Feature**: FEAT-982 — A2UI catalog: Map region choropleth (`regions`, `regionField`, `valueField`, `colorScale`)
**Spec**: `sdd/specs/a2ui-map-regions-catalog.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6171
**Assigned-to**: unassigned

---

## Context

Spec §3 D1, D3, D4, D5 and §4 M2. `_conformance.py` is 1,217 lines (grandfathered). The Map checks
`_map_field_problem` / `_check_map_layers` (`:348-384`) move to a new `catalog/_conformance_map.py` FIRST (net shrink),
and the region rules are added there. Gate closed → the four region props are dropped as `UNKNOWN_PROP` (the
`dateFormat` pattern, `_conformance.py:269-302`). Gate open → the D3 rules, one finding per drop.

No catalog version bump (conformance is not exported).

---

## Scope

- Create `catalog/_conformance_map.py` with `_map_field_problem`, `_check_map_regions`, `_check_map_layers` (spec M2
  signatures). Move the two existing functions verbatim, then extend.
- In `_conformance.py`: delete the two moved functions and import `_check_map_layers` from the new module so that
  `from parrot.outputs.a2ui.catalog._conformance import _check_map_layers` (test_map_bubbles.py:10) still works. The call
  site at `:551` is unchanged.
- Rules (spec D1/D3/D4):
  - gate closed: each present region prop dropped, `UNKNOWN_PROP`, `action: "dropped"`;
  - gate open:
    - `regionField` must name a column, else drop it;
    - `regions` without a valid `regionField`, or with `dataShape != "rows"`, drops all four region props (one finding);
    - `valueField` must name an `integer`/`number` column, else drop it;
    - `colorScale` outside `("blues", "heat")` (e.g. a non-binding odd value) is dropped;
    - `valueField` and `colorField` both set → `colorField` dropped (Q3, accepted);
    - `sizeField` on a layer with `regions` → `sizeField` dropped.
  - Bindings (`_is_binding`) are never judged, as today.
- Write `test_map_regions_conformance.py`.

**NOT in scope**: model/gate (TASK-6171), prose/example (TASK-6173), opening the gate (TASK-6175).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py` | CREATE | moved Map checks + region rules |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | delete `:348-384`, import from the new module |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_conformance.py` | CREATE | D3/D4 tests |

---

## Codebase Contract (Anti-Hallucination)

Verified on `origin/dev` `13ddb15746`.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, UNKNOWN_PROP  # verified: _conformance.py:24-51
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix  # verified: _conformance.py:53
# created by TASK-6171 (verify it landed before starting):
#   _ix.MAP_REGIONS == "map-regions"; _ix.MAP_REGION_PROPS == ("regions", "regionField", "valueField", "colorScale")
from parrot.outputs.a2ui.catalog._conformance import _check_map_layers, strip_unknown_props  # verified: test_map_bubbles.py:10
from parrot.outputs.a2ui.catalog import validate_envelope  # verified: test_map_bubbles.py:9
```

### Existing Signatures to Use
```python
# .../catalog/_conformance.py
def _is_binding(value: Any) -> bool:                                    # :125
class _Finding(dict): ...                                               # :197
def _finding(code: str, message: str, comp: dict[str, Any], prop: str, action: str, path: str | None = None) -> _Finding:  # :201
def _check_column_date_format(comp, findings) -> None:                  # :269 — gate-closed/open drop pattern
def _map_field_problem(key: str, value: Any, types: dict[str, Any]) -> str | None:  # :348-356 (move verbatim)
def _check_map_layers(comp: dict[str, Any], findings: list[_Finding]) -> None:      # :359-384 (move verbatim)
# call site, unchanged:
#   if resolved == DEFAULT_CATALOG_ID and name == "Map":      # :549
#       _check_map_layers(comp, findings)                     # :551
```

### Does NOT Exist
- ~~`catalog/_conformance_map.py`~~ — created here.
- ~~`_check_map_regions`~~ — created here.
- ~~a generic Map strip~~ — `Map` is NOT in `STRIP_COMPONENTS` (`_conformance.py:96`), which is why gated props are dropped
  explicitly.
- ~~`MAP_REGION_KINDS` / `COLOR_SCALES` constants in `_interactions.py`~~ — define the two tuples locally in
  `_conformance_map.py` (or read them from the model's `Literal` via `typing.get_args`); do not add them to
  `_interactions.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_conformance.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_map_field_problem",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_map_layers",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_finding",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_is_binding"
  ]
}
```

---

## Implementation Notes

- **Import cycle**: `_conformance.py` imports `_check_map_layers` from `_conformance_map.py`, and the moved code needs
  `_finding`/`_is_binding` from `_conformance.py`. Do NOT `from ._conformance import _finding` at the top of the new
  module (circular partial import). Use `from parrot.outputs.a2ui.catalog import _conformance as _c` inside the
  functions, or move nothing but pass helpers — the blueprint uses a function-level import. Place the import in
  `_conformance.py` where `ruff` accepts it (top-level import block is fine because `_conformance_map` only imports
  `_conformance` lazily).
- AC4: `wc -l _conformance.py` must be lower than 1,217 after the change.
- CC ≤ 10 and ≤ 60 lines per function: split `_check_map_regions` into a closed-gate helper and an open-gate helper if
  needed.
- Parallel features tonight may edit `_conformance.py`; keep the change to the delete + one import line.

---

## Implementation Blueprint

### Steps (in order)
1. Create `_conformance_map.py`, move the two functions verbatim (adapt only the helper access) — *why*: D5 extraction
   before growth.
2. Delete them from `_conformance.py`; add the import — *why*: keep `test_map_bubbles.py` imports working.
3. Run `test_map_bubbles.py` — must pass unchanged before adding any rule.
4. Add `_check_map_regions` and call it per layer from `_check_map_layers` — *why*: D3/D4.
5. Write the new tests; mutation-check (remove the `dataShape` check; remove the closed-gate drop).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py` (CREATE)
```python
"""Map layer conformance checks (FEAT-977 D7, FEAT-982 D3/D4), extracted from ``_conformance``."""

from __future__ import annotations

from typing import Any, Final

from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, UNKNOWN_PROP
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix

_REGION_KINDS: Final[tuple[str, ...]] = ("us-states", "ca-provinces")
_COLOR_SCALES: Final[tuple[str, ...]] = ("blues", "heat")


def _helpers():
    """``(_finding, _is_binding)`` from ``_conformance``, imported late to avoid the import cycle."""
    from parrot.outputs.a2ui.catalog import _conformance as _c

    return _c._finding, _c._is_binding


def _map_field_problem(key: str, value: Any, types: dict[str, Any]) -> str | None:
    """Why a layer's sizeField/colorField/regionField/valueField cannot be drawn, or None."""
    _, is_binding = _helpers()
    # FILL IN: the moved body of _conformance.py:350-356, extended so valueField also requires integer/number
    ...


def _check_map_regions(comp: dict[str, Any], index: int, layer: dict[str, Any], findings: list) -> None:
    """D3/D4: gate-aware region-prop checks for one layer."""
    finding, _ = _helpers()
    present = [k for k in _ix.MAP_REGION_PROPS if k in layer]
    if not present:
        return
    if _ix.MAP_REGIONS not in _ix.ENABLED_FEATURES:
        # FILL IN: pop each present prop; one UNKNOWN_PROP finding each, prop f"layers.{index}.{key}",
        #   action "dropped" — bounded by D4 (dateFormat pattern, _conformance.py:280-290)
        return
    # FILL IN: gate-open rules in this order, one INVALID_PROP_VALUE finding per drop — bounded by D1/D3:
    #   1. regions present but regionField invalid (via _map_field_problem) or dataShape != "rows"
    #      -> pop all four region props, ONE finding on layers.{index}.regions
    #   2. regionField without regions -> FILL IN: drop regionField (it has no meaning) with a finding
    #   3. valueField not a numeric column -> drop valueField
    #   4. colorScale not in _COLOR_SCALES (and not a binding) -> drop colorScale
    #   5. valueField and colorField both kept -> drop colorField
    #   6. regions kept and sizeField present -> drop sizeField


def _check_map_layers(comp: dict[str, Any], findings: list) -> None:
    """FEAT-977 D7 checks plus _check_map_regions per layer."""
    # FILL IN: the moved body of _conformance.py:361-384 (use `finding` from _helpers()), then, still inside the
    #   per-layer loop, call _check_map_regions(comp, index, layer, findings)
    ...
```
**Why this shape**: `_helpers()` breaks the cycle; `MAP_REGION_PROPS` is shared with `offered_schema` (TASK-6171) so the
schema and the drop list agree. The region check runs AFTER the FEAT-977 checks so a `colorField` naming no column is
reported once, by the old rule.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^def _map_field_problem' _conformance.py) and 1 for '^def _check_map_layers'
# DELETE lines :348-385 (both functions and their trailing blank lines), then
# AFTER — insert below `from parrot.outputs.a2ui.catalog.basic import BASIC_CATALOG_ID` (verified: _conformance.py:52)
from parrot.outputs.a2ui.catalog._conformance_map import _check_map_layers  # FEAT-982 D5 (re-exported for tests)
```
**Why**: the call site at `:551` keeps resolving `_check_map_layers` by module global; tests importing it from
`_conformance` keep working.

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_conformance.py` (CREATE)
```python
"""FEAT-982 D3/D4 — Map region-prop conformance, gate closed and open."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import _check_map_layers
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, UNKNOWN_PROP
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

COLUMNS = [
    {"name": "state", "type": "string"},
    {"name": "region", "type": "string"},
    {"name": "claims", "type": "integer"},
]
REGION = {"regions": "us-states", "regionField": "state", "dataShape": "rows"}


@pytest.fixture
def map_regions(monkeypatch):
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.MAP_REGIONS})


def _run(**layer):
    comp = {"id": "m", "component": "Map", "layers": [{"layer": "l", "columns": COLUMNS, **layer}]}
    findings: list = []
    _check_map_layers(comp, findings)
    return comp["layers"][0], findings


def test_closed_gate_drops_all_four_as_unknown_prop():
    # FILL IN: REGION + valueField + colorScale -> 4 UNKNOWN_PROP findings, all four keys gone — AC2
    ...


def test_open_gate_keeps_a_valid_layer(map_regions):
    # FILL IN: REGION + valueField="claims" + colorScale="heat" -> zero findings, props kept — AC3
    ...


@pytest.mark.parametrize(
    "extra,dropped",
    [
        # FILL IN: dangling regionField; non-numeric valueField ("region"); dataShape "geojson";
        #   regions without regionField; valueField+colorField -> colorField; sizeField on a region layer
    ],
)
def test_open_gate_rules_one_finding_each(map_regions, extra, dropped):
    # FILL IN: exactly one INVALID_PROP_VALUE finding per case, naming the dropped prop — AC3
    ...
```

### FILL IN checklist
- [ ] `_map_field_problem` — moved body + valueField numeric rule
- [ ] `_check_map_regions` — closed drop (D4) and the six open rules (D1/D3)
- [ ] `_check_map_layers` — moved body + region call
- [ ] the three test bodies + parametrize cases

---

## Acceptance Criteria

- [ ] AC2 (conformance half) — gate closed: an LLM envelope carrying the props loses them with `UNKNOWN_PROP`.
- [ ] AC3 — gate open: each D3 rule holds with exactly one finding.
- [ ] AC4 — `_conformance.py` is shorter than 1,217 lines; `_check_map_layers` importable from it; `test_map_bubbles.py`
  passes unchanged.
- [ ] Mutation-checked; `ruff check` clean on both source files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_conformance.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_bubbles.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`

---

## Test Specification

See the blueprint. Cases: closed drop ×4, open keep, six open rules each with one finding.

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug a2ui-map-regions-catalog --feature-id FEAT-982`.
2. Confirm TASK-6171 is `done` (needs `MAP_REGIONS`, `MAP_REGION_PROPS`, the model fields).
3. Verify anchors with `grep -c`; implement; run the Validation Commands.
4. Commit only the listed files; `parrot sdd task close TASK-6172 a2ui-map-regions-catalog verified`.

---

## Completion Note

Done. `_conformance.py` 1217 → 1179 lines; `_check_map_layers` still importable from it. 13 new tests + test_map_bubbles + test_conformance_props green (54 passed, 3 pre-existing xfails). Mutation-checked: removing the dataShape check and the closed-gate drop each turn tests red. Interpretation: `regionField` without `regions` is dropped (per blueprint); `valueField` without `regions` is left alone (spec silent). Region-drop helper `_drop` shared by old and new rules (messages of the FEAT-977 findings unchanged). Pre-existing ruff B007 at _conformance.py:1029 untouched. No baseline changed.
