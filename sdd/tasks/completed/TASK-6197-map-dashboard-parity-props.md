# TASK-6197: Map P6 props D15 — MapLayer `tone`/`splitFields`/`splitDomain`, `framing: "us-insets"`, region `labelField` + conformance (M9)

**Feature**: FEAT-985 — A2UI catalog: coverage- and dashboard-parity contract
**Spec**: `sdd/specs/a2ui-coverage-parity-catalog.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6196
**Assigned-to**: unassigned

---

## Context

Spec D15, D18, D2 (split bands are a colour domain), §3 Module 9 and the closed-artifact rule for M7-M10. The P6 US map
needs the US-only insets framing, a single-hue region layer (`tone`), split-fill bands per region (`splitFields` +
`splitDomain`) and permanent region labels in an insets framing (the existing `labelField`, today markers only). Insets
clicks (D15) are renderer behaviour on the existing `featureClick`/`blankClick` events: no catalog change.

Everything added hides while `dashboard-parity` is closed (offered and exported schema byte-identical): MapLayer
`tone`/`splitFields`/`splitDomain`, the `$defs.MapSplitField` model, and `"us-insets"` from the `framing` enum.

---

## Scope

**Ladder**: R2 · reuses TASK-6190's MapLayer fields, TASK-6193's `_check_parity_layer`/`_check_parity_map`, D5 `framing` · est. 90 LOC

- `models/outputs.py`: `MapSplitField` (`field`, `label ≤ 40`) above `MapLayer`; MapLayer `tone`
  (`primary|positive|negative`), `split_fields` (`splitFields`, 2-4), `split_domain` (`splitDomain`) after `aggregate`;
  `StructuredMapConfig.framing` Literal + `"us-insets"`.
- `_interactions.py` (`offered_schema`, Map, `dashboard-parity` closed): pop the three MapLayer props and
  `$defs.MapSplitField`; drop `"us-insets"` from `framing` (when `framing` is present, i.e. `map-parity` open).
- `_conformance_map.py`: `_check_dashboard_layer(comp, index, layer, types, findings)` (spec skeleton) run in a second
  pass after the map-level checks; `"us-insets"` accepted by `_check_parity_map` only with the gate open; closed:
  `tone`/`splitFields`/`splitDomain` → `UNKNOWN_PROP`.
- Append tests to both dashboard test files.

**NOT in scope**: Map guide prose and `_layer_summary_text` (TASK-6199), renderer geometry/projection (svelte FEAT-1099 R9,
FEAT-1098 SV8).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | `MapSplitField`, 3 MapLayer fields, `framing` value |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | closed strip |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py` | MODIFY | D15 checks |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py` | MODIFY | closed Map == artifact |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py` | MODIFY | D15 tests |

---

## External Dependencies

None. (The only normative cross-repo edges of FEAT-985 attach to ai-parrot TASK-6201.)

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `f2254a7a5a` (2026-12-07); *(TASK-NNNN)* marks anchors created by earlier FEAT-985 tasks — re-grep.

### Verified Imports
```python
from parrot.models.outputs import MapLayer, StructuredMapConfig  # verified: outputs.py:775, :903
from parrot.outputs.a2ui.catalog._conformance import _check_map_layers  # verified: _conformance.py:55
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, UNKNOWN_PROP  # verified: _conformance_map.py:8
```

### Existing Signatures to Use
```python
# models/outputs.py
class MapLayerAggregate(BaseModel)                    # (TASK-6190), directly above `class MapLayer(BaseModel):` (:775 today)
MapLayer.aggregate: Optional[MapLayerAggregate]       # (TASK-6190) last MapLayer field
MapLayer.label_field: Optional[str]                   # :806 alias labelField (markers today; D15 extends to insets regions)
StructuredMapConfig.framing: Optional[Literal["geo", "us-ca-insets"]]   # (TASK-6190)

# _conformance_map.py (TASK-6193)
_FRAMINGS = ("geo", "us-ca-insets"); _INSETS_FRAMINGS = ("us-ca-insets",)
def _check_parity_layer(comp, index, layer, types, findings) -> None   # reads `tone` and `splitFields` from the wire
def _check_parity_map(comp, findings) -> None
def _drop(...), _drop_map_prop(...), _list_problem(...)
def _check_map_layers(comp, findings) -> None          # loop + map-level checks after the loop

# _interactions.py (TASK-6192/6195)
DASHBOARD_PARITY, _gate_open, DASHBOARD_PARITY_PROPS["Map"] == ()   # top-level Map props: none
def _drop_enum_values(prop, values) -> None            # :431 (handles anyOf branches)
```

### Does NOT Exist
- ~~`MapSplitField`, `MapLayer.tone` / `split_fields` / `split_domain`~~, ~~`"us-insets"`~~ — 0 hits.
- ~~`_check_dashboard_layer`~~ — added here.
- ~~`Map.projection`, `regionLabels`, `colorRange`~~ — never added (spec Does NOT Exist).
- ~~a `neutral` MapLayer tone~~ — D15 offers `primary|positive|negative` only.
- ~~`ca-provinces` under `us-insets`~~ — every layer must be `regions: "us-states"`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/models/outputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#MapLayer",
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredMapConfig",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py#_check_map_layers"
  ]
}
```

---

## Implementation Notes

### Rules (gate open; one `INVALID_PROP_VALUE`, `action: "dropped"`, each)
| Prop | Dropped when |
|---|---|
| `tone` | point layer (no `regions`); layer has `colorField` or `splitFields`; value outside `primary|positive|negative` |
| `splitFields` + `splitDomain` (both, one finding) | `splitDomain` missing/empty; framing not an insets framing; layer has `colorField`, `valueField`, `intensityField` or `tone`; not 2-4 items; an item without a numeric column `field` or a string `label` ≤ 40; duplicate labels; not a region layer |
| `splitDomain` alone | without `splitFields` |
| `labelField` | region layer in `geo` framing (or no framing) |
| `framing: "us-insets"` | any layer without `regions: "us-states"`, or a `baseLayer` (same validity as `us-ca-insets` + US only) |
Closed gate: `tone`/`splitFields`/`splitDomain` → `UNKNOWN_PROP` each; `"us-insets"` → `INVALID_PROP_VALUE` ("not
offered") through `_check_parity_map`'s value check; `labelField` on regions keeps today's behaviour (no drop).

### Ordering
`framing` validity depends on every layer's `regions`; the split/label rules depend on the (validated) framing. So:
layer loop (TASK-6193) → map-level checks (`_check_parity_map`, framing settled) → a second loop calling
`_check_dashboard_layer` for each layer when the gate is open (closed: the UNKNOWN_PROP drops can run in the first loop).

`categoryOrder`/`neutralValues` on a split layer are kept (TASK-6193 already accepts `splitFields` as a placement); they
steer the `splitDomain` domain (D2).

---

## Implementation Blueprint

### Steps (in order)
1. Model additions — *why*: D15 vocabulary.
2. Closed strip in `offered_schema` — *why*: closed-artifact rule; run `test_filterbar_gate.py` + `test_export_artifact.py`.
3. Conformance (`_check_dashboard_layer`, `us-insets`, closed drops) — *why*: G5.
4. Tests; mutation-check.

### `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'class MapLayer(BaseModel):' outputs.py)
# BEFORE — insert above `class MapLayer(BaseModel):`, below TASK-6190's MapLayerAggregate
class MapSplitField(BaseModel):
    """One band of a split-fill region (FEAT-985 D15)."""

    field: str = Field(..., description="Numeric column; the band width is its share of the region's sum.")
    label: str = Field(..., max_length=40, description="Band label; its colour comes from the splitDomain domain.")
```
```python
# AFTER the closing `    )` of MapLayer.aggregate (TASK-6190; re-verify: grep -cF 'description="Region layers: group the (filtered) rows by regionField into hue + measures."' outputs.py == 1)
    tone: Optional[Literal["primary", "positive", "negative"]] = Field(
        default=None, description="Single hue of a region layer without colorField/splitFields (theme role)."
    )
    split_fields: Optional[List[MapSplitField]] = Field(
        default=None,
        alias="splitFields",
        min_length=2,
        max_length=4,
        description="Insets framings: vertical bands per region, widths proportional to these numeric fields.",
    )
    split_domain: Optional[str] = Field(
        default=None, alias="splitDomain", description="Colour domain (a category column name) of the band labels."
    )
```
```python
# (TASK-6190) re-verify: grep -cF 'framing: Optional[Literal["geo", "us-ca-insets"]] = Field(' outputs.py == 1
# REPLACE that line WITH
    framing: Optional[Literal["geo", "us-ca-insets", "us-insets"]] = Field(
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# AFTER the TASK-6196 DataTable restoration block in offered_schema
#   (re-verify: grep -cF '            pivot["required"] = ["rows", "column", "measure"]' _interactions.py == 1)
    if component == "Map" and not _gate_open(DASHBOARD_PARITY):
        _drop_enum_values(props.get("framing"), ("us-insets",))
        defs = out.get("$defs", {})
        layer = defs.get("MapLayer", {})
        if isinstance(layer.get("properties"), dict):
            for name in _DASHBOARD_LAYER_PROPS:
                layer["properties"].pop(name, None)
        defs.pop("MapSplitField", None)
# and, next to _DASHBOARD_OVERLAY_ARGS (TASK-6195):
#: FEAT-985 D15: the MapLayer props ``dashboard-parity`` hides.
_DASHBOARD_LAYER_PROPS: Final[tuple[str, ...]] = ("tone", "splitFields", "splitDomain")
```
**Why**: with `map-parity` open and `dashboard-parity` closed, `framing`'s enum must be exactly TASK-6190's
`["geo", "us-ca-insets"]` (a 3→2 value drop keeps Pydantic's `enum` form, no `const` issue).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py` (MODIFY)
```python
# (TASK-6193) re-verify: grep -cF '_INSETS_FRAMINGS: Final[tuple[str, ...]] = ("us-ca-insets",)' _conformance_map.py == 1
# AFTER it
_DASHBOARD_FRAMINGS: Final[tuple[str, ...]] = ("us-insets",)
_TONES: Final[tuple[str, ...]] = ("primary", "positive", "negative")


def _framings() -> tuple[str, ...]:
    """Framing values offered now (``us-insets`` only with ``dashboard-parity``)."""
    return _FRAMINGS + (_DASHBOARD_FRAMINGS if _ix._gate_open(_ix.DASHBOARD_PARITY) else ())


def _check_dashboard_layer(
    comp: dict[str, Any], index: int, layer: dict[str, Any], types: dict[str, Any], findings: list[Any]
) -> None:
    """D15 drops: tone on a point layer or with colorField/splitFields; splitFields without splitDomain, outside an
    insets framing, with colorField/valueField/intensityField/tone, non-numeric fields; labelField on a region layer
    in geo framing; us-insets unless every layer is regions: 'us-states'."""
    # FILL IN: the Rules table rows for tone, splitFields+splitDomain (drop both, ONE finding), splitDomain alone,
    #   labelField — read the settled comp.get("framing"); insets = framing in _INSETS_FRAMINGS + _DASHBOARD_FRAMINGS
    #   — bounded by test_map_tone_rules, test_split_fields_rules, test_region_label_field_insets_only
```
```python
# FILL IN in _check_parity_map (TASK-6193): validate `framing` against _framings() instead of _FRAMINGS; "us-insets"
#   additionally needs every layer `regions == "us-states"` — bounded by test_us_insets_requires_us_states
# FILL IN in _check_map_layers (TASK-6193):
#   - first loop, closed dashboard gate: each present _DASHBOARD_LAYER_PROPS key -> _drop(..., UNKNOWN_PROP, ...)
#     (import the tuple as _ix._DASHBOARD_LAYER_PROPS);
#   - after the map-level checks, when _ix._gate_open(_ix.DASHBOARD_PARITY): second loop over the dict layers calling
#     _check_dashboard_layer(comp, index, layer, <the layer's exposed names>, findings)
#     (recompute names cheaply from columns, or keep them from the first loop in a list)
```

### Tests (MODIFY both dashboard test files — append)
```python
# test_dashboard_parity_gate.py
def test_closed_map_schema_is_todays(gates):
    gates()
    # FILL IN: _offered("Map") == _committed()["components"]["Map"]; gates(MAP_PARITY, REPORT_PARITY): framing enum ==
    #   ["geo", "us-ca-insets"], no tone/splitFields/splitDomain in $defs.MapLayer, no $defs.MapSplitField;
    #   + DASHBOARD_PARITY: all present, framing has "us-insets"
    ...

# test_dashboard_parity_conformance.py — FILL IN (call _check_map_layers on Map dicts, ALL_OPEN unless noted):
#   test_map_tone_rules (point layer / with colorField -> dropped; with valueField or intensityField kept)
#   test_split_fields_rules (needs splitDomain + insets framing; exclusive with colorField/valueField/intensityField/
#     tone; 1 or 5 fields dropped; duplicate labels dropped; one finding for the pair)
#   test_us_insets_requires_us_states (a ca-provinces layer -> framing dropped)
#   test_region_label_field_insets_only (region labelField in geo -> dropped; in us-insets kept; marker labelField kept)
#   test_series_domain_and_split_lists (layer half: categoryOrder on a split layer kept)
#   closed (map+report open, dashboard closed): tone/splitFields/splitDomain -> UNKNOWN_PROP; framing "us-insets" ->
#     INVALID_PROP_VALUE
```

### FILL IN checklist
- [ ] `_check_dashboard_layer`
- [ ] `_check_parity_map` framing values; the closed drops and the second loop in `_check_map_layers`
- [ ] the gate and conformance tests

---

## Acceptance Criteria

- [ ] `framing` is one enum (`geo`, `us-ca-insets`, `us-insets`); `"us-insets"` offered only with `dashboard-parity`.
- [ ] Closed: offered/exported Map schema equals the committed entry; artifact and lock byte-identical.
- [ ] Open: each D15 Rules-table drop is one `INVALID_PROP_VALUE`; closed: each prop one `UNKNOWN_PROP`.
- [ ] `test_coverage_parity_conformance.py`, `test_map_regions_conformance.py`, `test_map_bubbles.py`,
      `test_filterbar_gate.py` pass unchanged; `ruff check` clean on the three source files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_conformance.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`

Also run by hand (regression on a file another task created — TASK-6193; not a bullet, so the graph does not
require this task to declare it): `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py -q`.

---

## Test Specification

See the test blocks: closed Map schema == today's; the five §4 M9 tests plus closed drops.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-coverage-parity-catalog --feature-id FEAT-985`).
2. Confirm TASK-6196 is `done` (and so TASK-6190/6193/6195); re-grep every anchor.
3. Implement, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; close with `parrot sdd task close TASK-6197 a2ui-coverage-parity-catalog verified`.

---

## Completion Note

Implemented as blueprint. splitFields is validated before tone so a split+tone layer drops splitFields (spec D15 'exclusive'). Closed Map schema equals committed entry; artifact byte-identical. Deviation: test_coverage_parity_conformance.py (TASK-6193) category/intensity tests now open dashboard-parity (tone/splitFields are UNKNOWN_PROP while it is closed) — test_coverage_parity_conformance.py touched beyond the listed files for that reason only.
