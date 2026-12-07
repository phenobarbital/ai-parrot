# TASK-6195: KPICard `sparkline`, Chart `tone`/`legendValues`, openOverlay `subtitle`/`size` + the `dashboard-parity` gate (M7)

**Feature**: FEAT-985 — A2UI catalog: coverage- and dashboard-parity contract
**Spec**: `sdd/specs/a2ui-coverage-parity-catalog.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6194
**Assigned-to**: unassigned

---

## Context

Spec D12, D13, D17, D18, "Tone vocabulary", §3 Module 7 and the **closed-artifact rule for M7-M10** (rev 0.4): this task
adds the third gate `dashboard-parity` (requires `map-parity` + `report-parity`) and the props D12/D13/D17, and hides
everything it adds in the same task, proven by a byte-identical export test. `KPICard.sparkline` is the gate's schema
marker (RB FEAT-43 RB10 and svelte detect the gate from it).

While closed: `KPICard.sparkline`, Chart `tone`/`legendValues` are stripped from the offered schema (so `_check_props`
drops them as `UNKNOWN_PROP` — both components are in `STRIP_COMPONENTS`); openOverlay `subtitle`/`size` are stripped
from the offered/exported args, and a producer that still sends them gets a soft `UNKNOWN_PROP` drop (the FEAT-983
`back.widget` pattern), never a hard `INVALID_REACTION_ARGS`.

---

## Scope

**Ladder**: R2 · reuses KPICard schema dict (`kpicard.py:116`), Chart model fields (`models/outputs.py`), `_ARGS["openOverlay"]` (`_interactions.py:260`), `offered_reaction_args` (`:353`), `_strip_back_widget` (`_conformance.py:372`) · est. 70 LOC

- `_interactions.py`: `DASHBOARD_PARITY`, `DASHBOARD_PARITY_PROPS` (spec M7 skeleton, all four keys), a
  `_GATE_REQUIRES` entry `DASHBOARD_PARITY: (MAP_PARITY, REPORT_PARITY)`; `offered_schema` pops
  `DASHBOARD_PARITY_PROPS[component]` while closed; `_ARGS["openOverlay"]` gains `subtitle` and `size`;
  `offered_reaction_args("openOverlay")` pops them while closed.
- `models/outputs.py` (`StructuredChartConfig`, after `series_domain`): `tone`, `legend_values` (`legendValues`).
- `kpicard.py`: `"sparkline"` next to `"sub"`.
- `_conformance.py`: open-gate rules (Chart `tone` single-series only; `legendValues` pie/donut only; `sparkline`
  without `series` dropped) and the closed-gate soft drop of openOverlay `subtitle`/`size`.
- Create `test_dashboard_parity_gate.py` and `test_dashboard_parity_conformance.py`.

**NOT in scope**: pivot v2 / compare (TASK-6196), Map P6 props (TASK-6197), `Narrative` (TASK-6198), KPICard/Chart
guide prose (TASK-6199), opening the gate (TASK-6201).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | gate, props map, strips, overlay args |
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | Chart `tone`, `legend_values` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` | MODIFY | `sparkline` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | D12/D13 drops, overlay soft drop |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py` | CREATE | gate/strip/artifact tests |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py` | CREATE | conformance tests |

---

## External Dependencies

None. (The only normative cross-repo edges of FEAT-985 attach to ai-parrot TASK-6201.)

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `f2254a7a5a` (2026-12-07); anchors created by earlier FEAT-985 tasks are marked *(TASK-NNNN)* —
re-grep them, they did not exist at decomposition time.

### Verified Imports
```python
from parrot.models.outputs import StructuredChartConfig  # verified: outputs.py:372
from parrot.outputs.a2ui.catalog import export, get_component  # verified: test_map_regions_model_gate.py
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components  # verified: :1302, :1203
from parrot.outputs.a2ui.catalog._model import clear_model_cache  # verified: conftest.py:42
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, INVALID_PROP_VALUE, ProducerOrigin, UNKNOWN_PROP
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.models import Component  # verified: test_chart_styling_props.py:17
```

### Existing Signatures to Use
```python
# _interactions.py
_DYNAMIC_STRING: Final[dict[str, Any]]                     # :186
_ARGS["openOverlay"]["properties"]: contentId, presentation, title (`"title": _DYNAMIC_STRING,` :271, 1 occurrence), filters, context
def offered_reaction_args(name: str) -> dict[str, Any]:     # :353; deep copy; `props = schema.get("properties", {})` :363
    # `    if name == "clear" and isinstance(props.get("scope"), dict):` :366 (1 occurrence)
def offered_schema(component, schema) -> dict:             # :443 (+ TASK-6192 strips at its end)
_GATE_REQUIRES: Final[dict[str, tuple[str, ...]]] = {MAP_PARITY: (MAP_REGIONS,)}   # (TASK-6192)
_gate_open(feature) -> bool; MAP_PARITY; REPORT_PARITY      # (TASK-6192)
# export.py:323-327 — exported function args come from offered_reaction_args for DEFINED_REACTIONS

# kpicard.py
"series": {"type": ["array", "object"], ...}                # :88 (description says daily/zero-filled: leave it, it is exported)
"sub": {                                                    # :116 (1 occurrence)

# models/outputs.py — StructuredChartConfig.series_domain (TASK-6190), last field before `@field_validator("data", ...)`

# _conformance.py
def _strip_back_widget(comp, findings) -> None:             # :372 (soft UNKNOWN_PROP drop of a reaction arg)
# _analyze :559-560: `if resolved == DEFAULT_CATALOG_ID and "drill" not in _ix.ENABLED_FEATURES: _strip_back_widget(...)`
# _check_action :832-833: back.widget filtered out of `args` before the jsonschema check while drill is closed
def _check_chart_parity(comp, findings) -> None             # (TASK-6194)
# _check_props dispatch: `    elif name == "Chart":` / `        _check_chart_parity(comp, findings)` (TASK-6194)
```

### Does NOT Exist
- ~~`DASHBOARD_PARITY`, `DASHBOARD_PARITY_PROPS`~~, ~~`KPICard.sparkline`~~ (0 hits in the parrot catalog; the word
  appears only in `viz_core/spec/catalog.json`, a different catalog), ~~`StructuredChartConfig.tone` / `legend_values`~~,
  ~~openOverlay `subtitle` / `size`~~.
- ~~`KPICard.tone` as a colour role~~ — it exists (`good|warn|bad|hl|neutral`, `kpicard.py:121`) and is NOT touched.
- ~~a component-level gate~~ — TASK-6198 adds it for `Narrative`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/models/outputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_reaction_args",
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_strip_back_widget",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_action",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_analyze"
  ]
}
```

---

## Implementation Notes

### Open-gate rules (one `INVALID_PROP_VALUE`, `action: "dropped"`, each)
| Prop | Dropped when |
|---|---|
| Chart `tone` | the chart is category-coloured or multi-series: `type` pie/donut, `colorBy == "category"`, `variant == "split"`, or ≥ 2 `y` series (D13); value outside `primary|neutral|positive|negative` is already an enum drop |
| Chart `legendValues` | `type` is not `pie`/`donut` (D13) |
| KPICard `sparkline` | no `series` on the card (D12) |
Closed: `tone`/`legendValues`/`sparkline` → `UNKNOWN_PROP` automatically; openOverlay `subtitle`/`size` → one
`UNKNOWN_PROP` per arg via the new soft strip, and filtered out of `args` before the jsonschema check (as `back.widget`).

### Gotchas
- Insert `DASHBOARD_PARITY` **above** the `_GATE_REQUIRES` literal (it is referenced in it).
- The generic strip must read `DASHBOARD_PARITY_PROPS.get(component, ())` so TASK-6196/6197 only add nested strips.
- `size` is an enum: the closed offered args must equal the 1.8.0 artifact's `functions.openOverlay` entry exactly.

---

## Implementation Blueprint

### Steps (in order)
1. `_interactions.py`: constants + requirement + strips + overlay args — *why*: D18 and the closed-artifact rule.
2. `models/outputs.py` and `kpicard.py` props — *why*: D12/D13 vocabulary.
3. `_conformance.py`: open-gate rules and the overlay soft strip — *why*: G5 one finding per drop.
4. Tests; run `test_filterbar_gate.py`/`test_export_artifact.py` (artifact unchanged); mutation-check.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (re-verify: grep -cF '_GATE_REQUIRES: Final[dict[str, tuple[str, ...]]] = {MAP_PARITY: (MAP_REGIONS,)}' _interactions.py) (TASK-6192)
# REPLACE that line WITH
#: FEAT-985 rev 0.4 (P6): dashboard parity (closed until navigator-svelte FEAT-1098 renders it; requires both gates above).
DASHBOARD_PARITY: Final[str] = "dashboard-parity"
#: FEAT-985 D18: the top-level props ``dashboard-parity`` hides per component (nested ones are stripped explicitly).
DASHBOARD_PARITY_PROPS: Final[dict[str, tuple[str, ...]]] = {
    "KPICard": ("sparkline",),
    "Chart": ("tone", "legendValues"),
    "DataTable": ("totalColumn", "compare"),  # + pivot.measures/delta, pivot totals, "compare" enum value (TASK-6196)
    "Map": (),  # "us-insets" enum value; MapLayer: tone, splitFields, splitDomain (TASK-6197)
}
#: FEAT-985 D18: the openOverlay args ``dashboard-parity`` hides.
_DASHBOARD_OVERLAY_ARGS: Final[tuple[str, ...]] = ("subtitle", "size")
_GATE_REQUIRES: Final[dict[str, tuple[str, ...]]] = {
    MAP_PARITY: (MAP_REGIONS,),
    DASHBOARD_PARITY: (MAP_PARITY, REPORT_PARITY),
}
```
```python
# occurrences: 1 (verified: grep -cF '"title": _DYNAMIC_STRING,' _interactions.py)
# AFTER — insert below `            "title": _DYNAMIC_STRING,` (verified: _interactions.py:271, inside _ARGS["openOverlay"])
            "subtitle": {
                **_DYNAMIC_STRING,
                "description": "Shown under the title; /$event/... paths resolve as for `title`.",
            },
            "size": {"enum": ["narrow", "wide"], "description": "narrow ~520 px or wide ~1,180 px; default width if omitted."},
```
```python
# occurrences: 1 (verified: grep -cF '    if name == "clear" and isinstance(props.get("scope"), dict):' _interactions.py)
# BEFORE — insert above that line (verified: _interactions.py:366), inside offered_reaction_args
    if name == "openOverlay" and not _gate_open(DASHBOARD_PARITY):
        for arg in _DASHBOARD_OVERLAY_ARGS:
            props.pop(arg, None)
```
```python
# AFTER the TASK-6192 DataTable strip in offered_schema (re-verify: grep -cF '            measure["properties"].pop("decimals", None)' _interactions.py)
    if not _gate_open(DASHBOARD_PARITY):
        for name in DASHBOARD_PARITY_PROPS.get(component, ()):
            props.pop(name, None)
```
**Why**: `offered_reaction_args` runs after `_gate_open` is defined at module level (call time), so no ordering issue.

### `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY)
```python
# AFTER the closing `    )` of `series_domain` (TASK-6190; re-verify: grep -cF 'alias="seriesDomain",' outputs.py == 1)
    tone: Optional[Literal["primary", "neutral", "positive", "negative"]] = Field(
        default=None, description="Colour role of a single-series, non-category chart (default primary)."
    )
    legend_values: Optional[Literal["value", "pct", "value-pct"]] = Field(
        default=None, alias="legendValues", description="Pie/donut legend rows: value, pct or value-pct."
    )
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '"sub": {' kpicard.py)
# BEFORE — insert above `        "sub": {` (verified: kpicard.py:116)
        "sparkline": {
            "type": "string",
            "enum": ["bars", "line"],
            "description": "Series drawing: bars (default; daily) or a line with a dot on the last point (any grain).",
        },
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def _strip_back_widget(comp: dict[str, Any], findings: list[_Finding]) -> None:' _conformance.py)
# BEFORE — insert above it
def _strip_overlay_extras(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-985 D17: drop openOverlay ``subtitle``/``size`` (soft UNKNOWN_PROP) while ``dashboard-parity`` is closed."""
    # FILL IN: same walk as _strip_back_widget (call == "openOverlay", args dict); pop each of
    #   _ix._DASHBOARD_OVERLAY_ARGS present, one UNKNOWN_PROP finding each, path f"interactions.{event}.{arg}"
    #   — bounded by test_overlay_subtitle_size_gated (closed: dropped softly, the action still validates)


def _check_dashboard_props(comp: dict[str, Any], name: str, findings: list[_Finding]) -> None:
    """FEAT-985 D12/D13 (gate open): Chart tone/legendValues placement, KPICard sparkline needs series."""
    if not _ix._gate_open(_ix.DASHBOARD_PARITY):
        return
    # FILL IN: the open-gate rules table (Chart: tone, legendValues; KPICard: sparkline) via _drop_nested(comp, comp,
    #   key, INVALID_PROP_VALUE, why, key, findings) (TASK-6194) — skip bindings — bounded by
    #   test_chart_tone_single_series_only, test_legend_values_pie_only, test_sparkline_needs_series
```
```python
# re-verify (TASK-6194): grep -cF '        _check_chart_parity(comp, findings)' _conformance.py == 1
# AFTER it (inside the Chart branch), then a new KPICard branch:
        _check_dashboard_props(comp, name, findings)
    elif name == "KPICard":
        _check_dashboard_props(comp, name, findings)
```
```python
# occurrences: 1 (verified: grep -cF '        _strip_back_widget(comp, findings)' _conformance.py)
# AFTER — insert below `        _strip_back_widget(comp, findings)` (verified: _conformance.py:560), dedented to the `if` level
    if resolved == DEFAULT_CATALOG_ID and not _ix._gate_open(_ix.DASHBOARD_PARITY):
        _strip_overlay_extras(comp, findings)
```
```python
# occurrences: 1 (verified: grep -cF '        args = {k: v for k, v in args.items() if k != "widget"}  # soft-dropped by _strip_back_widget (FEAT-983 D4)' _conformance.py)
# AFTER — insert below it (verified: _conformance.py:833), dedented to the `if call == "back"` level
    if call == "openOverlay" and not _ix._gate_open(_ix.DASHBOARD_PARITY):
        args = {k: v for k, v in args.items() if k not in _ix._DASHBOARD_OVERLAY_ARGS}  # soft-dropped (FEAT-985 D17)
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py` (CREATE)
```python
"""FEAT-985 D18 — the closed ``dashboard-parity`` gate: strips, requirement, byte-identical artifact."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.outputs.a2ui.catalog import export, get_component
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)
_SPEC_DIR = Path(ix.__file__).resolve().parent / "spec"


@pytest.fixture
def gates(monkeypatch):
    def _set(*extra: str) -> None:
        clear_model_cache()
        monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0 | set(extra))

    yield _set
    monkeypatch.undo()
    clear_model_cache()


def _offered(name: str) -> dict:
    return ix.offered_schema(name, get_component(name).definition.schema_)


def _committed() -> dict:
    return json.loads((_SPEC_DIR / "parrot_catalog.json").read_text(encoding="utf-8"))


def test_dashboard_parity_closed_strips_props(gates):
    gates(ix.MAP_PARITY, ix.REPORT_PARITY)
    # FILL IN: no "sparkline" in KPICard, no "tone"/"legendValues" in Chart, no subtitle/size in
    #   ix.offered_reaction_args("openOverlay") — spec §4 test_dashboard_parity_closed_strips_props (M7 part;
    #   TASK-6196/6197/6198 append theirs)
    ...


def test_dashboard_parity_requires_both_gates(gates):
    # FILL IN: gates(ix.DASHBOARD_PARITY) alone -> sparkline absent; + MAP_PARITY only -> absent;
    #   + both -> present (also tone/legendValues/subtitle/size) — spec §4
    ...


def test_overlay_subtitle_size_gated(gates):
    # FILL IN: closed args == _committed()["functions"]["openOverlay"]["properties"]["args"]; open has both, size enum
    ...


def test_closed_artifact_is_byte_identical():
    artifact, lock = export.render_artifact()
    assert artifact == (_SPEC_DIR / "parrot_catalog.json").read_text(encoding="utf-8")
    assert lock == (_SPEC_DIR / "version.lock").read_text(encoding="utf-8")
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py` (CREATE)
```python
"""FEAT-985 D12-D17 conformance — closed: UNKNOWN_PROP; open: one INVALID_PROP_VALUE per drop."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

GATES_1_8_0 = frozenset(
    {"cross-filter", "filterbar-v2", "nested-grouping", "overlays", "ratio-subtotals", "grouped-interactions",
     "micro-charts", "map-regions", "drill", "tabs", "selection"}
)
ALL_OPEN = GATES_1_8_0 | {ix.MAP_PARITY, ix.REPORT_PARITY, ix.DASHBOARD_PARITY}


@pytest.fixture
def dashboard(monkeypatch):
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ALL_OPEN)
    yield
    monkeypatch.undo()
    clear_model_cache()


def _strip(component: str, **props):
    cleaned, warnings = strip_unknown_props(
        [{"id": "c", "component": component, **props}], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID
    )
    return cleaned[0], warnings

# FILL IN — tests: test_chart_tone_single_series_only (donut / colorBy category / two y -> dropped; single bar kept),
#   test_legend_values_pie_only (bar dropped, donut kept), test_sparkline_needs_series, closed-gate UNKNOWN_PROP for
#   sparkline/tone/legendValues (GATES_1_8_0), openOverlay subtitle/size closed: validate_components on a Chart whose
#   pointClick opens an overlay with subtitle+size -> no hard issue, strip_unknown_props -> two UNKNOWN_PROP warnings;
#   open: kept, size "huge" -> hard INVALID_REACTION_ARGS (jsonschema enum)
```

### FILL IN checklist
- [ ] `_strip_overlay_extras`, `_check_dashboard_props`
- [ ] the gate and conformance tests

---

## Acceptance Criteria

- [ ] `dashboard-parity` closed (1.8.0 set, or opened without both FEAT-985 gates): no `sparkline`, Chart `tone`/
      `legendValues`, overlay `subtitle`/`size` offered or exported; the artifact and lock are byte-identical.
- [ ] Open: the D12/D13 rules drop with one `INVALID_PROP_VALUE` each; closed: each prop/arg is one `UNKNOWN_PROP`
      (overlay args softly, never a hard issue).
- [ ] `tone` takes role names only; `KPICard.tone` untouched.
- [ ] `test_filterbar_gate.py`, `test_export_artifact.py`, `test_interactions.py`, `test_conformance_interactions.py`
      pass unchanged; `ruff check` clean on the four source files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py -q`

---

## Test Specification

See the two test files: closed strips + requirement + byte-identical artifact; open-gate drops and the soft overlay drop.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-coverage-parity-catalog --feature-id FEAT-985`).
2. Confirm TASK-6194 is `done`; re-grep every anchor (several come from TASK-6190/6192/6194).
3. Implement, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; close with `parrot sdd task close TASK-6195 a2ui-coverage-parity-catalog verified`.

---

## Completion Note

Implemented as blueprint; artifact byte-identical; validation commands green (193 across catalog tests); mutation-checked three rules.
