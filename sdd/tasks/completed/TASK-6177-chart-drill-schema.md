# TASK-6177: M2: Chart.drill schema (catalog-only), DRILL_INVALID and drill-target rules

**Feature**: FEAT-983 — A2UI catalog — drill, tabs and selection phases
**Spec**: `sdd/specs/a2ui-catalog-drill-navigation.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L
**Depends-on**: TASK-6176
**Assigned-to**: unassigned

---

## Context

Spec §2 D1, D2, D3, Q1/Q2/Q6, §3 Module 2. `drill` is hand-added to `CHART_SCHEMA` only (never `StructuredChartConfig`, FEAT-950 D10 rev 0.9), popped by `offered_schema` while the gate is closed, and validated when open: `x == levels[0]` (hard), clickable type and no variant, `drillInto`/`back.widget` target a Chart that declares `drill`.

---

## Scope

- `_interactions.py`: `DRILL_SCHEMA: Final[dict]` (D2: levels 2–4 unique non-empty, breadcrumb default true, aggregate enum = `_AGGREGATE_FNS` values, default sum); `offered_schema` pops `Chart.drill` while `drill` is closed.
- `chart.py`: `CHART_SCHEMA["properties"]["drill"] = DRILL_SCHEMA` next to `interactions`.
- `base.py`: `DRILL_INVALID` code (hard). `_conformance.py`: drill checks with drill open, extended target rule.
- `tests/outputs/a2ui/conftest.py`: `enable_all_features` stops injecting a test-only drill prop (the real one exists).
- Update the tests that pin "no drill in CHART_SCHEMA" (`test_components_chart_datatable_map.py:210`, `test_system_a_props.py:122-124`, `test_interactions.py:100-113`) to "no drill in the offered/closed schema and never in StructuredChartConfig"; add `test_conformance_drill.py` and `test_dataagent_chart_schema.py`.

**NOT in scope**: opening the gate (TASK-6181); guide text and examples (TASK-6179).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | DRILL_SCHEMA + offered_schema pop |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | hand-add drill |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | DRILL_INVALID code |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | drill checks + target rule |
| `packages/ai-parrot/tests/outputs/a2ui/conftest.py` | MODIFY | enable_all_features uses the real drill prop |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_drill.py` | CREATE | drill validator tests |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dataagent_chart_schema.py` | CREATE | DataAgent never advertises drill/interactions |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py` | MODIFY | fixture/state assertions |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py` | MODIFY | drill absent from offered schema, never in the model |
| `packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py` | MODIFY | derived-schema assertion |

---

## Codebase Contract (Anti-Hallucination)

> Verified on the `dev` clone at `712a2ba002`, 2026-12-06. Use these exact names; grep anything not listed.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot._interactions import interactions_schema   # chart.py:24
from parrot.models.outputs import StructuredChartConfig                         # chart.py:20 (DO NOT MODIFY the model)
from parrot.outputs.a2ui.catalog.base import AGGREGATE_INVALID                   # _conformance.py:25 (import block to extend with DRILL_INVALID)
```

### Existing Signatures to Use
```python
# parrot/chart.py
CHART_SCHEMA["properties"]["interactions"] = interactions_schema("Chart", enabled_only=False)   # :35 (occ 1)

# parrot/_interactions.py
POINT_CLICK_CHART_TYPES: Final[frozenset[str]]   # :123
def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:   # :362 (occ 1)
    if component == "KPICard" and "cross-filter" not in ENABLED_FEATURES:      # :371 (occ 1) — the pop pattern

# _conformance.py
("back", "widget"): frozenset({"Chart"}),     # :563 (occ 1) in _TARGET_TYPES
_AGGREGATE_FNS: Final[tuple[str, ...]] = ("sum", "count", "avg", "min", "max", "countDistinct")   # :567
def _variant_problem(comp, event) -> str | None   # :592
def _check_targets(call, args, by_id, *, complete, owner) -> list[dict]   # :614 (occ 1)

# base.py
AGGREGATE_INVALID = "AGGREGATE_INVALID"   # :144 (add DRILL_INVALID next to it)

# bots/data.py:2403  _forced_output_type = StructuredChartConfig  (DataAgent — must never gain drill)
```

### Does NOT Exist
- ~~`StructuredChartConfig.drill`~~ — must never exist (D1, FEAT-950 D10).
- ~~`DRILL_SCHEMA`, `DRILL_INVALID`~~ — do not exist yet.
- ~~importing `_AGGREGATE_FNS` from `_conformance` into `_interactions`~~ — that would be an import cycle; inline the tuple or move it to `_interactions` and re-export (FILL IN).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/conftest.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_drill.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_dataagent_chart_schema.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py#CHART_SCHEMA",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_targets",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_variant_problem",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_AGGREGATE_FNS",
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig"
  ]
}
```

---

## Implementation Notes

- **Artifact invariant (tonight's version policy):** with the production gate (`ENABLED_FEATURES` unchanged) the exported catalog must stay byte-identical, so `test_export_artifact.py::test_committed_artifact_is_fresh` stays green without regenerating the artifact or bumping the version. If your change alters the export, stop and report. `offered_schema` pops `drill` while closed, so the exported Chart schema is unchanged.
- `conftest.py` is loaded by every a2ui test → this task is exclusive (`parallel: false`).
- Drill checks run only with `drill` open; with it closed, `drill` is a soft `UNKNOWN_PROP` via `_check_props` (existing behaviour, `test_conformance_props.py:116-122` stays green).
- Target rule: extend `_check_targets` (or a sibling) so `drillInto.widget` / `back.widget` (default: the emitter for drillInto) must name a Chart whose `drill` is set → `DRILL_INVALID` otherwise.
- Parallel features tonight (ai-parrot FEAT-980 page-finish-catalog, FEAT-981 photo-gallery, FEAT-982 map-regions, FEAT-984 micro-charts) also edit `_interactions.py`, `_conformance.py`, `chart.py`, `guide.py`/`guide_examples.py` and share the GUIDE_MAX_CHARS budget; keep the change minimal and localized — merge conflicts are resolved tomorrow.

---

## Implementation Blueprint

### Steps (in order)
1. Add `DRILL_SCHEMA` and the `offered_schema` pop — *why*: D1/D2, lazy gate.
2. Hand-add to `CHART_SCHEMA` — *why*: same mechanism as `interactions`.
3. Add `DRILL_INVALID` and the checks — *why*: D3/Q6 hard.
4. Switch `enable_all_features` to the real prop and update the pinned tests — *why*: they assert the old absence.
5. New test files.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# AFTER the _ARGS dict / register loop (verified: parrot/_interactions.py:279-291), insert:
DRILL_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "description": "In-place drill: clicking a category regroups this chart by the next level (needs row-level data).",
    "properties": {
        "levels": {"type": "array", "items": {"type": "string", "minLength": 1}, "minItems": 2, "maxItems": 4, "uniqueItems": True},
        "breadcrumb": {"type": "boolean", "default": True},
        "aggregate": {"enum": ["sum", "count", "avg", "min", "max", "countDistinct"], "default": "sum"},
    },
    "required": ["levels"],
}
# occurrences: 1 — :371 `if component == "KPICard" and "cross-filter" not in ENABLED_FEATURES:`
# AFTER the KPICard pop (:372) insert:
    if component == "Chart" and "drill" not in ENABLED_FEATURES:
        props.pop("drill", None)
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` (MODIFY)
```python
# occurrences: 1 — :35 `CHART_SCHEMA["properties"]["interactions"] = interactions_schema("Chart", enabled_only=False)`
# AFTER it insert (and add DRILL_SCHEMA to the :24 import):
# FEAT-983 D1: `drill` is catalog-only like `interactions`; offered_schema pops it while the gate is closed.
CHART_SCHEMA["properties"]["drill"] = DRILL_SCHEMA
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)
```python
# AFTER `AGGREGATE_INVALID = "AGGREGATE_INVALID"` (verified: base.py:144)
# FEAT-983 — drill / tabs phases.
#: [hard] ``Chart.drill`` is malformed, ``x != levels[0]``, the chart cannot drill, or a drill target lacks ``drill``.
DRILL_INVALID = "DRILL_INVALID"
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# FILL IN: import DRILL_INVALID in the base import block (:24-…)
def _check_drill(comp: dict[str, Any]) -> list[dict[str, Any]]:
    """FEAT-983 D3 (drill open): x == levels[0]; clickable type, no variant; levels 2-4 unique."""
    # FILL IN: return hard DRILL_INVALID findings via _hard(...) — bounded by D3/Q6; reuse _variant_problem(comp, "pointClick")
    return []
# FILL IN: call _check_drill from the per-component loop (next to the KPICard/FilterBar branches, :1168-1177) when
# data.get("component") == "Chart" and "drill" in data and "drill" in _ix.ENABLED_FEATURES
# FILL IN: drill-target rule for drillInto.widget (default emitter) and back.widget -> DRILL_INVALID when the target has no drill
```

### `packages/ai-parrot/tests/outputs/a2ui/conftest.py` (MODIFY)
```python
# FILL IN: in enable_all_features (:66-92) delete the monkeypatch.setitem(CHART_SCHEMA["properties"], "drill", …) block —
# the real DRILL_SCHEMA is now in CHART_SCHEMA and offered once "drill" is in ENABLED_FEATURES
```

### FILL IN checklist
- [ ] `_AGGREGATE_FNS` sharing without a cycle
- [ ] `_check_drill` — D3/Q6
- [ ] target rule
- [ ] conftest change
- [ ] pinned-test updates (3 files)

---

## Acceptance Criteria

- [ ] With the production gate the exported Chart schema has no `drill` (artifact unchanged); with `drill` enabled it is offered.
- [ ] `x != levels[0]`, 1/5/duplicate levels, `gauge` type, `variant:'ranked'` → hard `DRILL_INVALID`.
- [ ] `drillInto` targeting a Chart without `drill` → hard.
- [ ] `StructuredChartConfig` / DataAgent schema never shows `drill` or `interactions`, even with every feature on.
- [ ] Every new assertion mutation-checked.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_drill.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_dataagent_chart_schema.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_drill.py
import pytest
pytestmark = pytest.mark.usefixtures("enable_all_features")

def test_drill_x_must_equal_level0(): ...        # FILL IN: hard DRILL_INVALID
def test_drill_levels_bounds_unique(): ...        # 1 / 5 / duplicate -> hard
def test_drill_on_unclickable_type_or_variant(): ...  # gauge, variant 'ranked' -> hard
def test_drillInto_target_without_drill(): ...    # hard

# packages/ai-parrot/tests/outputs/a2ui/catalog/test_dataagent_chart_schema.py
def test_never_advertises_drill_or_interactions(enable_all_features):
    from parrot.models.outputs import StructuredChartConfig
    props = StructuredChartConfig.model_json_schema()["properties"]
    assert "drill" not in props and "interactions" not in props
```

---

## Agent Instructions

1. Work in the FEAT-983 worktree (`parrot sdd worktree ensure --slug a2ui-catalog-drill-navigation --feature-id FEAT-983`), never on `dev`.
2. Check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-drill-navigation.json`; mark this task `in-progress`.
3. Re-verify the Codebase Contract (grep each anchor; a count of 0 is drift: stop and report).
4. Start from the Implementation Blueprint, complete every `FILL IN`, never change a fixed signature or path.
5. Run the Validation Commands; mutation-check every new assertion (revert the line, see red, restore by
   re-applying the edit, never `git checkout`).
6. Commit only the files listed above; close with `parrot sdd task close TASK-6177 a2ui-catalog-drill-navigation verified`; fill in the
   Completion Note.
7. Activate the project venv first; run only the listed test files (never a full-suite pytest). `ruff check` the touched files.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback, no coder MCP)
**Date**: 2026-12-06
**Notes**: `DRILL_SCHEMA` (aggregate enum inlined; a test pins it equal to `_AGGREGATE_FNS`), hand-added to `CHART_SCHEMA`, popped by `offered_schema` while closed; `DRILL_INVALID` in base.py; `_check_drill` (schema errors, x==levels[0], clickable type/no variant) and `_check_drill_targets` (drillInto default emitter, back.widget) run only with drill open. `enable_all_features` now uses the real prop. Pinned tests updated to assert via `offered_schema` (closed gate) instead of raw CHART_SCHEMA. No golden/snapshot baseline changed. Committed artifact unchanged (test_export_artifact green). 4 mutations checked red.

**Deviations from spec**: none
