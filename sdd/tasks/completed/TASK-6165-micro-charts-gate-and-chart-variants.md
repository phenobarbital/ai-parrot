# TASK-6165: `micro-charts` gate + Chart variants `minibars` / `dots` / `thermometer` (M1 + M3 Chart branch)

**Feature**: FEAT-984 — A2UI catalog — micro-chart variants, YoY pivot and the FEAT-977 gate openings
**Spec**: `sdd/specs/a2ui-catalog-micro-charts.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec D1 (variants, not components) and D3 (one closed gate `micro-charts`). The committed artifact
(`parrot/spec/parrot_catalog.json`) is the OFFERED schema and `test_committed_artifact_is_fresh` regenerates it on
every run, so widening `Chart.variant` without the `offered_schema` strip in the same commit would turn the artifact
stale. That is why this task carries M1 (model + gated text) together with the Chart half of M3 (gate constant +
`offered_schema` Chart branch). The DataTable half of M3 ships with M2 in TASK-6166.

---

## Scope

- Add `MICRO_CHARTS: Final[str] = "micro-charts"` to `_interactions.py`, next to `GROUPED_INTERACTIONS`.
- Widen `StructuredChartConfig.variant` to `Literal["half", "split", "ranked", "minibars", "dots", "thermometer"]`.
- In `offered_schema()`, when `component == "Chart"` and the gate is closed, remove the three new values from the
  `variant` enum (both the top-level `enum` shape and the `anyOf[i].enum` shape pydantic emits for `Optional[Literal]`).
- Add the gated INSTRUCTIONS clause in `parrot/chart.py` (`⟦micro-charts|…⟧`) and a gated guide line in
  `parrot/guide.py` (`if _ix.MICRO_CHARTS in enabled:`). Keep the guide ≤ `GUIDE_MAX_CHARS` with every gate open by
  trimming wording elsewhere in `_variants` — NEVER raise `GUIDE_MAX_CHARS`.
- Add `"micro-charts"` to the "every gate open" fixture set in `tests/outputs/a2ui/conftest.py:76`.
- Create `test_micro_charts.py` with the Chart-side tests (closed/open offered enum, soft validator drop, `pointClick`
  still rejected on a `minibars` chart, gated clause hidden/shown, guide budget open and closed, production state).

**Deviation from spec §2.1 (deliberate, AC1 wins):** do NOT edit the `description` of `variant` or `limit` in
`models/outputs.py`. Those descriptions are copied verbatim into the offered artifact, so naming the new values there
would change the artifact while the gate is closed and break AC1 ("byte-identical"). The variant meanings live in the
gated INSTRUCTIONS/guide text instead.

**NOT in scope**: pivot `sort`/`mutedRows` and the DataTable gate branch (TASK-6166); opening any gate (TASK-6167/
6168/6169); version bump or `export --write` (TASK-6170); any renderer work (navigator-svelte FEAT-1093).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | widen `variant` Literal (descriptions unchanged) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `MICRO_CHARTS` constant + Chart branch in `offered_schema` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | gated INSTRUCTIONS clause |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` | MODIFY | gated guide line (+ trimming to fit the budget) |
| `packages/ai-parrot/tests/outputs/a2ui/conftest.py` | MODIFY | `"micro-charts"` in the every-gate-open set |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py` | CREATE | Chart-side gate tests |

---

## Codebase Contract (Anti-Hallucination)

Verified on ai-parrot `origin/dev` `92f9717643` (2026-12-06).

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix          # used this way in test_ratio_measure.py:10
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA           # chart.py:27; conftest.py:70 imports it
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_INSTRUCTIONS     # chart.py:37
from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide  # test_guide.py:12
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components  # test_conformance_filterbar.py:5
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin                # test_conformance_filterbar.py:6
from parrot.outputs.a2ui.models import Component                                               # test_conformance_filterbar.py:7
from parrot.outputs.a2ui.catalog._model import clear_model_cache                               # conftest.py:68
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/models/outputs.py:544-551 (class StructuredChartConfig)
    variant: Optional[Literal["half", "split", "ranked"]] = Field(       # line 544
        default=None,
        description=(
            "'half' = half gauge (gauge only), 'split' = segmented bar, 'ranked' = top-N list. "   # line 547
            "A chart with a variant emits no point clicks."
        ),
    )
    limit: Optional[int] = Field(default=None, ge=1, description="Top-N for the `ranked` variant.")  # line 551

# .../catalog/parrot/_interactions.py
ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2", "nested-grouping", "overlays"})  # line 39
GROUPED_INTERACTIONS: Final[str] = "grouped-interactions"                                                       # line 63
def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:  # line 362; deep-copies, never mutates
    if component == "DataTable" and isinstance(props.get("groupBy"), dict):    # line 379 (insert the Chart branch above)
def render_instructions(text: str) -> str:   # line ~418; segments ⟦feature|text⟧, unknown feature == closed

# .../catalog/parrot/chart.py:59 (inside CHART_INSTRUCTIONS)
    "('half' gauge only | 'split' segmented bar | 'ranked' top-N list) and `limit` (>= 1, with ranked). "

# .../catalog/parrot/guide.py
GUIDE_MAX_CHARS: Final[int] = 10_500        # line 20 — NEVER raise
def _variants(enabled: frozenset[str], levels: int) -> str:   # line 72
        "'split' for status proportions; 'ranked' for top-N.",   # line 92
    if _ix.FILTERBAR_V2 in enabled:                              # line 95 (pattern for a gated line)

# .../catalog/_conformance.py — no edit needed here:
def _check_props(comp, name, resolved, findings) -> None:   # line 387: checks enums against offered_schema(...),
#   so a closed variant value is dropped automatically with INVALID_PROP_VALUE ("dropped").
        if comp.get("variant") is not None:                  # line 602
            return f"a chart with variant {comp.get('variant')!r} emits no clicks"   # line 603

# packages/ai-parrot/tests/outputs/a2ui/conftest.py:73-77
    monkeypatch.setattr(
        _interactions,
        "ENABLED_FEATURES",
        frozenset(_interactions.FEATURE_REACTIONS) | {"nested-grouping", "filterbar-v2", "ratio-subtotals", "grouped-interactions"},  # line 76
    )
```

Measured: with every current gate open the guide is ~10 496 chars of 10 500 (main checkout, 2026-12-06), so the new
line WILL need trimming elsewhere.

### Does NOT Exist
- ~~`MICRO_CHARTS`~~, ~~`"micro-charts"`~~, ~~`minibars`~~, ~~`thermometer`~~, ~~`"dots"`~~ — 0 hits under
  `outputs/a2ui/` and `models/outputs.py`; this task creates them.
- ~~a `MicroChart` component~~ — rejected by D1; do not add a component.
- ~~a `Chart` YoY mode~~ — rejected (D2).
- ~~a separate schema file for Chart~~ — `CHART_SCHEMA` is `derive_schema(...)` of the model; never hand-edit it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/models/outputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/conftest.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#render_instructions",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py#build_guide",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#strip_unknown_props",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#validate_components"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- AC1: with the gate closed, `python -m parrot.outputs.a2ui.catalog.export --check <abs path to parrot_catalog.json>`
  must exit 0 WITHOUT re-exporting. If it does not, the strip is incomplete (or a description changed) — fix that,
  never run `--write` in this task.
- The strip must keep the original enum order (`["half", "split", "ranked"]`) so the artifact bytes do not move.
- Every test that flips `ENABLED_FEATURES` calls `clear_model_cache()` (the pattern at
  `test_conformance_filterbar.py:66-67`), because the validation model is cached per gate state.
- Parallel features edit the same files tonight: `a2ui-catalog-drill-navigation`, `a2ui-page-finish-catalog`,
  `a2ui-map-regions-catalog`, `a2ui-photo-gallery` may touch `models/outputs.py`, `parrot/chart.py`,
  `parrot/guide.py` and the GUIDE_MAX_CHARS budget. Keep every change minimal and localized; merge conflicts and the
  final guide re-measure are resolved tomorrow.
- `parallel: false` because this task edits `tests/outputs/a2ui/conftest.py`, which every a2ui test module loads.

### References in Codebase
- `_interactions.py:396-413` — the existing DataTable gate branches (indicator, ratio) are the pattern.
- `tests/outputs/a2ui/catalog/test_ratio_measure.py` — closed/open gate test layout.

---

## Implementation Blueprint

### Steps (in order)
1. Add `MICRO_CHARTS` and the Chart branch in `offered_schema` FIRST — *why*: the strip must exist before the
   model widens, or the artifact-freshness test goes red.
2. Widen the `variant` Literal (no description change) — *why*: AC1, descriptions reach the artifact.
3. Run `export --check` (absolute path) and `test_export_artifact.py` — *why*: proves AC1 before writing prose.
4. Add the gated clause to `CHART_INSTRUCTIONS` and the gated guide line; trim wording until the guide fits with
   every gate open — *why*: AC5, the budget is never raised.
5. Add `"micro-charts"` to `conftest.py:76`, write `test_micro_charts.py`, run the validation commands.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'GROUPED_INTERACTIONS: Final[str] = "grouped-interactions"' _interactions.py)
# AFTER — insert below `GROUPED_INTERACTIONS: Final[str] = "grouped-interactions"` (verified: _interactions.py:63)
#: FEAT-984 D3: Chart variants minibars/dots/thermometer and pivot sort/mutedRows (closed until navigator-svelte FEAT-1093).
MICRO_CHARTS: Final[str] = "micro-charts"
#: FEAT-984: the Chart variants offered only while ``micro-charts`` is open.
MICRO_CHART_VARIANTS: Final[tuple[str, ...]] = ("minibars", "dots", "thermometer")
```
```python
# occurrences: 1 (verified: grep -cF 'if component == "DataTable" and isinstance(props.get("groupBy"), dict):' _interactions.py)
# BEFORE — insert above `if component == "DataTable" and isinstance(props.get("groupBy"), dict):` (verified: _interactions.py:379)
    if component == "Chart" and MICRO_CHARTS not in ENABLED_FEATURES:
        _drop_enum_values(props.get("variant"), MICRO_CHART_VARIANTS)
```
```python
# AFTER — insert below the end of `_is_indicator_branch` (verified: _interactions.py:356-359), before `def offered_schema`
def _drop_enum_values(prop: Any, values: tuple[str, ...]) -> None:
    """Remove ``values`` from a prop's ``enum`` (top level or any ``anyOf`` branch), in place, order kept."""
    # FILL IN: handle both shapes — `{"enum": [...]}` and `{"anyOf": [{"enum": [...]}, {"type": "null"}]}`;
    #          ignore anything that is not a dict/list — bounded by AC1 (closed gate == today's artifact bytes)
```
**Why**: `MICRO_CHART_VARIANTS` is the single list both this branch and TASK-6169's tests read. A helper keeps
`offered_schema` under the complexity budget (one line per branch, like the existing ones).

### `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '"ranked"' models/outputs.py)
# REPLACE line 544
    variant: Optional[Literal["half", "split", "ranked", "minibars", "dots", "thermometer"]] = Field(
```
**Why**: D1. The description at :547 and `limit` at :551 stay byte-identical (AC1, see Scope deviation).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF "'ranked' top-N list" chart.py)
# AFTER — insert below line 59 `"('half' gauge only | 'split' segmented bar | 'ranked' top-N list) and `limit` (>= 1, with ranked). "`
    "⟦micro-charts|More variants (no clicks): 'minibars' (top `limit` columns, default 3), 'dots' (one ✓/✗ dot "
    "per x; tone from `thresholds`, else the sign of y[0]), 'thermometer' (one tube per x filled to y[0]; "
    "ratio with valueFormat 'percent', else y / max). ⟧"
```
**Why**: D1 + Q4/Q5/Q6 decisions; `render_instructions` hides the segment while the gate is closed.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'if _ix.FILTERBAR_V2 in enabled:' guide.py)
# BEFORE — insert above `if _ix.FILTERBAR_V2 in enabled:` (verified: guide.py:95)
    if _ix.MICRO_CHARTS in enabled:
        lines.append("- Chart micro variants: 'minibars' top 3; 'dots' ✓/✗ by sign; 'thermometer' % fill.")
    # FILL IN: trim existing wording in `_variants` until len(build_guide()) <= GUIDE_MAX_CHARS with EVERY gate
    #          open (conftest every-gate set incl. micro-charts) — bounded by AC5; never change GUIDE_MAX_CHARS
```

### `packages/ai-parrot/tests/outputs/a2ui/conftest.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '"ratio-subtotals", "grouped-interactions"}' conftest.py)
# REPLACE line 76
        frozenset(_interactions.FEATURE_REACTIONS) | {"nested-grouping", "filterbar-v2", "ratio-subtotals", "grouped-interactions", "micro-charts"},
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py` (CREATE)
```python
"""FEAT-984: the ``micro-charts`` gate — Chart variants minibars / dots / thermometer (pivot props: TASK-6166)."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_INSTRUCTIONS, CHART_SCHEMA
from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide
from parrot.outputs.a2ui.models import Component

LLM = ProducerOrigin.LLM
NEW = {"minibars", "dots", "thermometer"}


def _variant_values(schema: dict) -> set[str]:
    prop = schema["properties"]["variant"]
    branches = [prop, *prop.get("anyOf", [])]
    return {v for b in branches for v in b.get("enum", [])}


def _chart(**kw) -> Component:
    return Component.model_validate({"id": "c", "component": "Chart", "type": "bar", "x": "k", "y": ["v"], **kw})


@pytest.fixture
def gate_open(monkeypatch):
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.MICRO_CHARTS})
    yield
    clear_model_cache()


def test_gate_constant_and_production_state():
    assert ix.MICRO_CHARTS == "micro-charts" and ix.MICRO_CHARTS not in ix.ENABLED_FEATURES


def test_full_schema_carries_the_variants():
    assert NEW <= _variant_values(CHART_SCHEMA)


def test_closed_gate_offers_none_and_keeps_order():
    # FILL IN: offered_schema("Chart", CHART_SCHEMA) has no NEW value and its enum order is half, split, ranked
    ...


def test_open_gate_offers_all(gate_open):
    # FILL IN: NEW <= _variant_values(ix.offered_schema("Chart", CHART_SCHEMA))
    ...


def test_closed_gate_drops_the_variant_with_a_finding():
    # FILL IN: strip_unknown_props([_chart(variant="minibars")], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    #          drops `variant` and reports ("INVALID_PROP_VALUE", "variant", "dropped")
    ...


def test_point_click_still_rejected_on_minibars(gate_open):
    # FILL IN: validate_components on a minibars chart with interactions.pointClick reports
    #          "a chart with variant 'minibars' emits no clicks" (cross-filter is open in production)
    ...


def test_instructions_clause_follows_the_gate(gate_open, monkeypatch):
    # FILL IN: ix.render_instructions(CHART_INSTRUCTIONS) contains 'minibars' when open; after
    #          monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - {ix.MICRO_CHARTS}) it does not
    ...


def test_guide_budget_open_and_closed(enable_all_features):
    assert len(build_guide()) <= GUIDE_MAX_CHARS
    assert len(build_guide(frozenset())) <= GUIDE_MAX_CHARS
    assert "minibars" in build_guide()
```
**Why**: covers spec §4 Chart bullets. `enable_all_features` is the conftest fixture whose set gains
`"micro-charts"` in this task (verify the fixture name in `conftest.py` before use).

### FILL IN checklist
- [ ] `_drop_enum_values` — both enum shapes, order kept; bounded by AC1
- [ ] guide trimming — every-gate guide ≤ 10 500; bounded by AC5, GUIDE_MAX_CHARS unchanged
- [ ] test bodies in `test_micro_charts.py` — each bounded by the comment in its stub

---

## Acceptance Criteria

- [ ] `export --check` on the committed artifact exits 0 with no re-export (spec AC1); `version.lock` untouched.
- [ ] With `micro-charts` open, `offered_schema("Chart", …)` offers the three variants; a `minibars` chart still
      rejects `pointClick` (spec AC2, Chart half).
- [ ] Guide ≤ `GUIDE_MAX_CHARS` with the gate open and closed; `GUIDE_MAX_CHARS` unchanged (spec AC5).
- [ ] `ruff check` clean on the changed files; no new function over the complexity budget.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`

---

## Test Specification

See the `test_micro_charts.py` block above. Mutation check (ARCHITECTURE R6 spirit): delete the Chart branch in
`offered_schema` and `test_closed_gate_offers_none_and_keeps_order` plus `test_committed_artifact_is_fresh` must go red.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-catalog-micro-charts --feature-id FEAT-984`).
2. Read the spec; verify the Codebase Contract anchors (`grep -cF`) before editing.
3. Mark `in-progress` in `sdd/tasks/index/a2ui-catalog-micro-charts.json`, implement from the blueprint, run the
   Validation Commands, commit only the listed files, then `parrot sdd task close TASK-6165 a2ui-catalog-micro-charts verified`.

---

## Completion Note

Implemented via the sequential fallback loop (parrot-sdd-coder MCP not available).
- Added `MICRO_CHARTS`, `MICRO_CHART_VARIANTS`, `_drop_enum_values` + Chart branch in `offered_schema`; widened `variant`
  Literal (descriptions untouched); gated clause in `CHART_INSTRUCTIONS`; gated guide line; `micro-charts` in conftest set;
  new `test_micro_charts.py`.
- Deviation: the guide text is embedded in the exported artifact (`instructions`), so trimming existing guide wording
  unconditionally changed `parrot_catalog.json`. Trims therefore live in `_MICRO_TRIMS` and apply ONLY when `micro-charts`
  is open. Closed guide is byte-identical; open guide is 10492 <= 10500 (GUIDE_MAX_CHARS unchanged). The `titleStyle`
  wording is kept verbatim (test_infocard_title_style asserts it).
- Verification: fresh export to scratch is `cmp`-identical to the committed parrot_catalog.json and version.lock;
  `tests/outputs/a2ui/catalog` 477 passed, 3 xfailed. No golden/baseline changed.
- Note: `export --check` run with the gate closed passes; `test_committed_artifact_is_fresh` is green here.
