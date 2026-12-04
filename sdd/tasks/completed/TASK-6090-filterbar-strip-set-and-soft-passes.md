# TASK-6090: FilterBar joins the D18 strip set — item and column soft passes (M3, soft half)

**Feature**: FEAT-967 — A2UI FilterBar catalog gate (`filterbar-v2`)
**Spec**: `sdd/specs/a2ui-filterbar-catalog-gate.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6088
**Assigned-to**: unassigned

---

## Context

FEAT-950's cosmetic strip (D18) drops unknown top-level props of `KPICard`, `InfoCard`, `DataTable`, `Chart`
with one warning each (D8: logged in report mode, hard in raise mode, stripped at LLM call sites). FilterBar is
not in that set, so today any unknown FilterBar key passes silently (`test_conformance_props.py:56`). This task
adds FilterBar to `STRIP_COMPONENTS` and adds the two passes `_check_props` lacks (it walks top-level keys only,
`_conformance.py:244`): unknown keys inside `filters[]` items, and `DataTable.columns[i].dateFormat`. With the
gate closed every v2 key is "unknown" because `offered_schema` (TASK-6088) offers the legacy item. Spec §2
*Validator codes* rows 1–3, §3 Module 3, AC6, AC7, AC9.

This is a **deliberate runtime change** even with the gate closed (spec Decisions `filterbar-in-strip-set`):
unknown FilterBar keys are now dropped with a warning.

---

## Scope

**Ladder**: M3 — R7 · reuses `_check_props` (`_conformance.py:236`), `_finding` (`:195`) · est. ~190 LOC (shared with TASK-6091)

- Add `"FilterBar"` to `STRIP_COMPONENTS`.
- Add `_check_filter_items(comp, schema, findings)`: drop every `filters[i]` key not in the **offered** item `properties` (`UNKNOWN_PROP`, action `dropped`, prop `filters.<i>.<key>`, so the path is `<id>/filters.<i>.<key>`). A binding `filters` value and non-dict items are left alone.
- Add `_check_column_date_format(comp, findings)`: gate closed → drop `columns[i].dateFormat` (`UNKNOWN_PROP`); gate open → drop a value that is not a string matching `DATE_RECIPE_PATTERN` (`INVALID_PROP_VALUE`). No other column key is touched (spec Non-Goals).
- Call both from `_check_props`, just before `_check_caps` (`:315`).
- Update `test_conformance_props.py`: FilterBar is no longer "left alone" (`:56`) and the `STRIP_COMPONENTS` equality (`:62`) gains `FilterBar` — update, never delete (AC7).
- Create `test_conformance_filterbar.py` with the soft tests.

**NOT in scope**: hard codes, `_is_opted_in`, `_check_filterbar` (TASK-6091); source checks (TASK-6092). Column-level stripping of any key other than `dateFormat`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | strip set; `_check_filter_items`; `_check_column_date_format`; calls in `_check_props` |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py` | MODIFY | strip-set assertions updated for FilterBar |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py` | CREATE | soft-pass tests |

---

## Codebase Contract (Anti-Hallucination)

Re-verified on `origin/dev` @ `b099654e9f`. `C=` `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix   # verified: C/_conformance.py:47
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, UNKNOWN_PROP  # verified: C/_conformance.py:33, :40 (import block :23-45)
import re                                                              # stdlib — NOT yet imported in _conformance.py (:16-20); add it
# created by TASK-6088: _ix.FILTERBAR_V2, _ix.DATE_RECIPE_PATTERN
# tests
from parrot.outputs.a2ui.catalog._conformance import STRIP_COMPONENTS, strip_unknown_props, validate_components  # verified: test_conformance_props.py:16
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin   # verified: test_conformance_props.py:23
from parrot.outputs.a2ui.models import Component                                # verified: test_conformance_props.py:25
```

### Existing Signatures to Use
```python
# C/_conformance.py
STRIP_COMPONENTS: Final[frozenset[str]] = frozenset({"KPICard", "InfoCard", "DataTable", "Chart"})   # :90
_SOFT_CODES: Final[frozenset[str]] = frozenset({UNKNOWN_PROP, INVALID_PROP_VALUE, UNKNOWN_EXTENSION}) # :94
def _is_binding(value: Any) -> bool:                                                                  # :119
class _Finding(dict): ...                                                                              # :191
def _finding(code: str, message: str, comp: dict[str, Any], prop: str, action: str, path: str | None = None) -> _Finding:  # :195 — default path f"{id}/{prop}"
def _check_props(comp: dict[str, Any], name: str, resolved: str, findings: list[_Finding]) -> None:    # :236
    schema = offered_schema(name, entry.definition.schema_)                                            # :240
    _check_caps(name, comp, findings)                                                                  # :315 (last line)
def _analyze(component, *, origin, surface_catalog_id, check_origin_rules=True)                       # :354 — strip gate :376
def strip_unknown_props(components, *, origin, surface_catalog_id) -> tuple[list, list[dict]]        # :901 — warnings {code, component, path, prop, action}
# tests/outputs/a2ui/catalog/test_conformance_props.py
def _comp(**kw) -> Component:                                  # :31
def _strip(comps, origin=LLM, surface=DEFAULT_CATALOG_ID):     # :35
def test_strip_gate_leaves_other_components():                  # :53 — FilterBar bogus at :56; equality at :62
```

### Does NOT Exist
- ~~Item-level or column-level checks in `_check_props`~~ (top-level only, `:244`) — added here.
- ~~`_check_filter_items`, `_check_column_date_format`~~ — created here.
- ~~A new soft code~~ — reuse `UNKNOWN_PROP` / `INVALID_PROP_VALUE`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#STRIP_COMPONENTS",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_props",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_finding",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_is_binding",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#strip_unknown_props"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The gate is read lazily: `_check_props` already calls `offered_schema`, so `_check_filter_items` receives the current offered schema; `_check_column_date_format` reads `_ix.ENABLED_FEATURES` at call time.
- Only the analysed copy is mutated (`_analyze` deep-copies); the input component is untouched (existing strip semantics).
- Unknown item keys are **soft** in both gate states and are removed **before** any hard shape check (AC9; TASK-6091 relies on this).

---

## Implementation Blueprint

### Steps (in order)
1. Add `import re`; extend `STRIP_COMPONENTS` — *why*: D18 widens deliberately to FilterBar (brainstorm Q-1).
2. Add the two helpers above `_check_props` and call them before `_check_caps` — *why*: `_check_props` owns soft findings; the strip at LLM call sites (`strip_unknown_props`) then repairs them for free.
3. Update the two existing assertions; create the soft test file; run the Validation Commands.

### `catalog/_conformance.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'STRIP_COMPONENTS: Final\[frozenset\[str\]\] = frozenset({"KPICard", "InfoCard", "DataTable", "Chart"})' C/_conformance.py) — :90
STRIP_COMPONENTS: Final[frozenset[str]] = frozenset({"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar"})
```
```python
# BEFORE — insert above `def _check_props(` (verified: C/_conformance.py:236; occurrences: 1)
def _check_filter_items(comp: dict[str, Any], schema: Mapping[str, Any], findings: list[_Finding]) -> None:
    """Drop ``filters[i]`` keys that the offered item schema does not declare (soft ``UNKNOWN_PROP``).

    Bindings and non-dict items are left alone; only the analysed copy is mutated.
    """
    filters = comp.get("filters")
    if not isinstance(filters, list):
        return
    filters_schema = (schema.get("properties") or {}).get("filters") or {}
    allowed = ((filters_schema.get("items") or {}).get("properties") or {}) if isinstance(filters_schema, dict) else {}
    for index, item in enumerate(filters):
        if not isinstance(item, dict):
            continue
        for key in [k for k in item if k not in allowed]:
            item.pop(key)
            # FILL IN: findings.append(_finding(UNKNOWN_PROP, <message naming key, index and the allowed listing via
            #   _allowed_listing(allowed)>, comp, f"filters.{index}.{key}", "dropped"))


def _check_column_date_format(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """Gate closed: drop ``columns[i].dateFormat``. Gate open: drop a value that is not a recipe pattern."""
    columns = comp.get("columns")
    if not isinstance(columns, list):
        return
    gate_open = _ix.FILTERBAR_V2 in _ix.ENABLED_FEATURES
    for index, column in enumerate(columns):
        if not isinstance(column, dict) or "dateFormat" not in column:
            continue
        value = column["dateFormat"]
        # FILL IN: closed → pop + UNKNOWN_PROP; open and (not str or not re.match(_ix.DATE_RECIPE_PATTERN, value))
        #   → pop + INVALID_PROP_VALUE; prop f"columns.{index}.dateFormat", action "dropped". Valid → keep.
```
```python
# occurrences: 1 (verified: grep -c '    _check_caps(name, comp, findings)' C/_conformance.py)
# BEFORE — insert above `    _check_caps(name, comp, findings)` (verified: C/_conformance.py:315)
    if name == "FilterBar":
        _check_filter_items(comp, schema, findings)
    elif name == "DataTable":
        _check_column_date_format(comp, findings)
```
**Why**: both passes reuse `_finding`'s `{id}/{prop}` path convention, so the strip warning shape
`{code, component, path, prop, action}` is unchanged (D18).

### `tests/outputs/a2ui/catalog/test_conformance_props.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'assert STRIP_COMPONENTS == {"KPICard", "InfoCard", "DataTable", "Chart"}' …/test_conformance_props.py) — :62
# FILL IN: remove the FilterBar row (:56) from the "left alone" list (keep Timeline, Map, Column) and assert
#   STRIP_COMPONENTS == {"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar"}; keep the test name.
```

### FILL IN checklist
- [ ] Item-pass message; bounded by D18 warning shape.
- [ ] Column pass branches; bounded by AC5/AC6 and spec §2 rows 2–3.
- [ ] Existing assertion update; bounded by AC7 (update, never delete).
- [ ] Test bodies below.

---

## Acceptance Criteria

- [ ] AC6: FilterBar is in `STRIP_COMPONENTS`; with the gate closed every v2 prop (top-level and inside `filters[]`) and a column `dateFormat` is dropped with one warning each; raise mode makes them hard (D8).
- [ ] AC7: `test_strip_gate_leaves_other_components` and the `STRIP_COMPONENTS` assertion are updated, not deleted; `test_conformance_callsites.py` stays green.
- [ ] AC9: unknown item keys are soft (dropped) with the gate open too.
- [ ] Inputs are never mutated; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_callsites.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_components_filterbar.py packages/ai-parrot/tests/outputs/a2ui/test_filterbar_parrot_param.py packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_filterbar_params.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py (CREATE)
"""FEAT-967 — FilterBar conformance: soft strip (this task), hard codes (TASK-6091), sources (TASK-6092)."""
from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.models import Component

LLM = ProducerOrigin.LLM


def _comp(**kw) -> Component:
    return Component.model_validate(kw)


def test_strip_v2_props_while_off(filterbar_v2_disabled):
    # FILL IN: FilterBar with cascade=True and filters[0] {control, optionsFrom, column, label, options} →
    # strip_unknown_props drops cascade, filters.0.control, filters.0.optionsFrom; one warning each with keys
    # {code, component, path, prop, action}; validate_components(props_mode="raise") marks them hard; input untouched.
    ...


def test_strip_unknown_item_key_while_on(filterbar_v2):
    # FILL IN: filters[0].bogus → UNKNOWN_PROP soft, dropped; no FILTER_SHAPE_INVALID code in issues.
    ...


def test_date_format_gate(filterbar_v2_disabled, monkeypatch):
    # FILL IN: closed → dateFormat dropped (UNKNOWN_PROP); reopen (monkeypatch ENABLED_FEATURES | {"filterbar-v2"},
    # clear_model_cache) → "M/D/YYYY" kept, "Q/YYYY" dropped with INVALID_PROP_VALUE; other column keys untouched.
    ...
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-filterbar-catalog-gate --feature-id FEAT-967 --spec sdd/specs/a2ui-filterbar-catalog-gate.spec.md --index sdd/tasks/index/a2ui-filterbar-catalog-gate.json`).
2. Read the spec; check TASK-6088 is `done` in `sdd/tasks/index/a2ui-filterbar-catalog-gate.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/ai-parrot/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-6090 a2ui-filterbar-catalog-gate verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-04
**Notes**: FilterBar joins STRIP_COMPONENTS; item-key and column dateFormat soft passes; tests updated. 63 passed.

**Deviations from spec**: none
