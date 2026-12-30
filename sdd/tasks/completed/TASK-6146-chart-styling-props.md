# TASK-6146: Chart styling — `pointLabels`, `seriesStyles`, `colorBy` (M4)

**Feature**: FEAT-977 — A2UI catalog — the legacy-report author fidelity round 3 (catalog vocabulary)
**Spec**: `sdd/specs/a2ui-catalog-report-fidelity.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6145
**Assigned-to**: unassigned

Paths: as in TASK-6145.

---

## Context

Spec D5 and M4. troc-0's trend charts box a value label on every point, draw the projected/budget line dashed, and the
Flex bar colours each category. All optional and ungated: an old renderer ignores them (plain lines, one colour).

## Scope

- `StructuredChartConfig` gains, after the M3 fields:
  - `point_labels` (alias `pointLabels`): `Optional[Union[bool, Literal["last"]]]` — every point, or only the last;
  - `series_styles` (alias `seriesStyles`): `Optional[Dict[str, ChartSeriesStyle]]` keyed by y column, where
    `ChartSeriesStyle` is a new small model `{line: Literal["solid","dashed","dotted"]}` with `extra="forbid"`;
  - `color_by` (alias `colorBy`): `Optional[Literal["series","category"]]`.
- Chart INSTRUCTIONS: one ungated sentence.
- `test_prose_names_each_prop_per_component`: Chart gains the three names.
- Fixture-only example `chart_styling` (`requires: frozenset()`, `"guide": False`): a line chart with
  `pointLabels: true` and `seriesStyles: {"budget": {"line": "dashed"}}`, and a horizontalBar with `colorBy: "category"`.
- `export --write`; tests in a new `T/catalog/test_chart_styling_props.py`.

**NOT in scope**: renderer; per-point label formatting (it follows M3's `valueFormat`/`notation`).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | `ChartSeriesStyle` + three fields |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | instructions |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` | MODIFY | `chart_styling` fixture |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | `export --write` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | `export --write` |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py` | MODIFY | prose list |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_styling_props.py` | CREATE | tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from typing import List, Optional, Any, Tuple, Union, Callable, Literal   # verified: MODELS:1 (no Dict: use dict[str, ...])
from pydantic import BaseModel, Field, ConfigDict                          # verified: MODELS:5
```

### Existing Signatures to Use
```python
# MODELS:337 ToneThresholds / :351 ChartCenterText — small nested models use model_config = ConfigDict(populate_by_name=True, extra="forbid")
#   (ChartCenterText / ToneThresholds pattern, defined above StructuredChartConfig at :364)
# MODELS:364 class StructuredChartConfig ; after TASK-6145 the last fields are value_format / notation / sign_display
# MODELS:526 end_labels: Optional[Union[bool, Literal["value", "value-pct"]]] (pattern for bool|literal)
# T/catalog/test_guide.py:117-125 prose test
```

### Does NOT Exist
- ~~`ChartSeriesStyle`~~, ~~`pointLabels`/`seriesStyles`/`colorBy`~~ — created here.
- ~~`typing.Dict` import in MODELS~~ — not imported; use builtin `dict[str, ChartSeriesStyle]`.
- ~~`seriesStyles[...].color`/`.width`~~ — only `line` (spec D5).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/models/outputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_styling_props.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Define `ChartSeriesStyle` just above `class StructuredChartConfig` — *why*: `derive_schema` exports it as a `$defs`
   entry like `ChartCenterText`.
2. Add the three fields after TASK-6145's `sign_display` — *why*: keep the derived property order stable.
3. Instructions, prose test, fixture, `export --write`, tests.

### `MODELS` (MODIFY)
```python
# BEFORE `class StructuredChartConfig(BaseModel):` (occurrences: 1, MODELS:364)
class ChartSeriesStyle(BaseModel):
    """Per-series line style of a Chart (FEAT-977 D5)."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    line: Literal["solid", "dashed", "dotted"] = Field(default="solid", description="Line dash of the series.")

# AFTER the `sign_display` field added by TASK-6145:
    point_labels: Optional[Union[bool, Literal["last"]]] = Field(
        default=None, alias="pointLabels", description="Value label on every point (true) or only the last ('last')."
    )
    series_styles: Optional[dict[str, ChartSeriesStyle]] = Field(
        default=None, alias="seriesStyles", description="Per y column style, e.g. {'budget': {'line': 'dashed'}}."
    )
    color_by: Optional[Literal["series", "category"]] = Field(
        default=None, alias="colorBy", description="Default series. category: one palette colour per x category."
    )
```

### FILL IN checklist
- [ ] Chart INSTRUCTIONS sentence (ungated, before the ⟦cross-filter|…⟧ segment).
- [ ] `chart_styling` fixture with `"guide": False`.
- [ ] Tests: artifact carries the props and `$defs` entry; invalid `colorBy` dropped (`INVALID_PROP_VALUE`);
      `seriesStyles` with an unknown key rejected by the model; mutation-check each.

## Acceptance Criteria
- [ ] The three props in the artifact; defaults absent; parity test green; `export --check` clean.

## Validation Commands
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_styling_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

## Agent Instructions
Never hand-edit the artifact or lock. Close with `parrot sdd task close TASK-6146 a2ui-catalog-report-fidelity verified`.

## Completion Note

Done. Anchors matched. Artifact+lock regenerated by export --write. 142 passed, 3 xfailed across styling/notation/guide/export/conformance_props/ratio/parity. Mutations (colorBy enum narrowed; ChartSeriesStyle extra=ignore) each turned tests red; restored.
