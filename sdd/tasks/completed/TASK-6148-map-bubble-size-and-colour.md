# TASK-6148: Map layer `sizeField` and `colorField` (M6)

**Feature**: FEAT-977 — A2UI catalog — the legacy-report author fidelity round 3 (catalog vocabulary)
**Spec**: `sdd/specs/a2ui-catalog-report-fidelity.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6147
**Assigned-to**: unassigned

Paths: `CAT`, `T`, `MODELS` as in TASK-6145.

---

## Context

Spec D7 and M6. flex-0's map sizes each state's bubble by headcount and colours it by region, with a legend. Today a
layer has only one fixed `markerColor`. Ungated: an old renderer ignores the fields and draws fixed markers.

## Scope

- `MapLayer` (`MODELS:744`) gains, after `marker_color`:
  - `size_field` (alias `sizeField`): `Optional[str]` — a numeric column; radius scales with `sqrt(value)`;
  - `color_field` (alias `colorField`): `Optional[str]` — a categorical column; one palette colour per value, with a
    legend drawn by the renderer.
- `map.py`: INSTRUCTIONS name both; `_layer_summary_text` appends `size=<field>` / `colour=<field>` when set (static
  surfaces show what the bubbles mean).
- `_conformance.py`: `_check_map_layers(comp, findings)` called from `_check_props` for `Map`. For each layer, a
  `sizeField`/`colorField` that is not one of that layer's `columns[].name` is dropped (soft `INVALID_PROP_VALUE`,
  prop `layers.<i>.sizeField`); a `sizeField` whose column `type` is not `integer`/`number` is dropped too.
- Fixture-only example `map_bubbles` (`requires: frozenset()`, `"guide": False`), rows shape, three states.
- `export --write`; tests in a new `T/catalog/test_map_bubbles.py`.

**NOT in scope**: a legend prop (renderer decides), a flat US base map (`baseLayer` stays free), renderer work.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | two MapLayer fields |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py` | MODIFY | instructions + summary |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | `_check_map_layers` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` | MODIFY | `map_bubbles` fixture |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | `export --write` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | `export --write` |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_bubbles.py` | CREATE | tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.models.outputs import MapLayer, StructuredMapConfig    # verified: MODELS:744, :848
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE     # verified: CAT/base.py:110
```

### Existing Signatures to Use
```python
# MODELS:744 class MapLayer(BaseModel); model_config populate_by_name (MODELS:766)
# MODELS:798-805 marker_color: Optional[str] = Field(default=None, alias="markerColor", description=(...))
#   anchor `        alias="markerColor",` occurrences: 1 (MODELS:800); insert the new fields after the closing `)` of that Field (MODELS:805)
# MODELS:733-736 MapColumn.type: str  ("string | integer | number | boolean | date | ...")
# CAT/parrot/map.py:33-44 MAP_INSTRUCTIONS; line 37: "count vs. truncation), `geodesic` (path type) and `markerColor`. Optional " (occurrences: 1)
# CAT/parrot/map.py:51-71 def _layer_summary_text(layer: dict[str, Any]) -> str ; line 64 `    if "totalCount" in layer:` (occurrences: 1)
# CAT/_conformance.py:305 def _check_props(...) ; :384-389 per-component dispatch (if name == "FilterBar" … elif name == "DataTable" …)
# CAT/_conformance.py:201 def _finding(code, message, comp, prop, action, path=None)
```

### Does NOT Exist
- ~~`MapLayer.legend`~~, ~~`sizeRange`~~, ~~`colorPalette`~~ — not in D7.
- ~~`_check_map_layers`~~ — created here.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/models/outputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_bubbles.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#MapLayer",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py#_layer_summary_text",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_props"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Model fields — *why*: Map props are derived (`derive_schema`), the `$defs.MapLayer` picks them up.
2. Instructions and summary text.
3. `_check_map_layers` + dispatch — *why*: a dangling field would silently draw nothing.
4. Fixture, `export --write`, tests (mutation: drop the numeric-type check → its test red).

### `MODELS` (MODIFY)
```python
# AFTER the marker_color Field closing `)` (MODELS:805):
    size_field: Optional[str] = Field(
        default=None, alias="sizeField", description="Numeric column sizing each marker (radius ~ sqrt(value))."
    )
    color_field: Optional[str] = Field(
        default=None, alias="colorField", description="Categorical column colouring each marker; the renderer adds a legend."
    )
```

### `CAT/_conformance.py` (MODIFY)
```python
# In _check_props' dispatch (after the DataTable branch):
    elif name == "Map":
        _check_map_layers(comp, findings)

def _check_map_layers(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """Drop a layer's sizeField/colorField that names no column, or a non-numeric sizeField (FEAT-977 D7)."""
    layers = comp.get("layers")
    if not isinstance(layers, list):
        return
    # FILL IN: per dict layer, types = {c["name"]: c.get("type") for c in layer.get("columns", []) if dict};
    # skip bindings (`_is_binding`); drop + _finding(INVALID_PROP_VALUE, ..., comp, f"layers.{i}.<key>", "dropped")
    # — bounded by complexity <= 10 (helper per field if needed).
```

## Acceptance Criteria
- [ ] Artifact's `$defs.MapLayer` has `sizeField`, `colorField`; invalid ones dropped softly; summary text names them.
- [ ] Parity test green; `export --check` clean.

## Validation Commands
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_bubbles.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

## Agent Instructions
Never hand-edit the artifact or lock. Close with `parrot sdd task close TASK-6148 a2ui-catalog-report-fidelity verified`.

## Completion Note

Done. Anchors moved: MapLayer marker_color alias is at MODELS:831 (contract said ~800), the new fields go after its closing paren. DEVIATION: Map is not in STRIP_COMPONENTS (D18 gate, pinned by test_conformance_props), so a check hung off _check_props never runs for Map. _check_map_layers is therefore called from _analyze for Map (default catalog), and not from _check_props; STRIP_COMPONENTS is unchanged. Artifact+lock regenerated by export --write. 135 passed, 3 xfailed (map_bubbles/guide/export/system_a_props/conformance_props/parity). Mutations (dispatch removed, numeric-type check off, dangling-name check off) each turned map_bubbles tests red; restored.
