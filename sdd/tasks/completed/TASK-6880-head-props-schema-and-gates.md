# TASK-6880: Head props `icon`/`meta`: shared schema, gates and wiring on Chart/DataTable/InfoCard

**Feature**: FEAT-1095 — A2UI catalog — section cards, head icon and note, ledger share total, split click
**Spec**: `sdd/specs/a2ui-catalog-section-cards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 1 (part 1 of 2): the two head props shared by Chart, DataTable, InfoCard and Section, declared once and stripped while their gates are closed (spec §2 "Head props").

---

## Scope

**Ladder**: R7 · reuses KPICard.aggregate fn vocabulary (kpicard.py:147), _ICON_NAME_RE pattern (_conformance.py:535) · est. ~70 LOC

- Create `_head.py` with `HEAD_ICON_SCHEMA`, `HEAD_META_SCHEMA`, `HEAD_PLACEHOLDERS` and `head_props_schema()` exactly as the spec's Interface Skeleton.
- Add gate constants `HEAD_ICON`, `HEAD_META` and `HEAD_PROP_COMPONENTS` to `_interactions.py`, and strip `icon`/`meta` in `offered_schema()` for those components while each gate is closed.
- Hand-add `icon` and `meta` to `CHART_SCHEMA`, `DATATABLE_SCHEMA` and `INFOCARD_SCHEMA` from `head_props_schema()`.
- Write the schema/gate tests in `test_head_props.py`.

**NOT in scope**: Conformance checks of icon names and meta placeholders (TASK-6881); Section (TASK-6882); guide prose (TASK-6885); opening the gates (TASK-6886).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_head.py` | CREATE | shared head-prop schemas |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | gates + offered_schema strip |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | add icon/meta |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | add icon/meta |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py` | MODIFY | add icon/meta |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_head_props.py` | CREATE | schema/gate tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified on `dev` @ `9bdc210d13` (2026-12-29). Paths are repo-relative.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot._interactions import DRILL_SCHEMA, interactions_schema  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py:24
from parrot.outputs.a2ui.catalog.parrot._interactions import LENGTH_CAPS  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py:16
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:9
from parrot.outputs.a2ui.catalog._model import clear_model_cache  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:10
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:11
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:12
from parrot.outputs.a2ui.models import Component  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:14
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:13
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py
CATEGORY_TILE_VARIANTS: Final[tuple[str, ...]] = ("tiles",)  # :106
def _gate_open(feature: str) -> bool:  # :162
def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:  # :536
    #   :560  if component == "Chart" and not _gate_open(CATEGORY_TILES):
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py:147  "aggregate": {source, column, fn: enum [sum, count, avg, min, max, countDistinct]}
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py:535   _ICON_NAME_RE = re.compile(r"^[a-z0-9-]+:[a-z0-9-]+$")
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py:37     CHART_SCHEMA["properties"]["drill"] = DRILL_SCHEMA
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py:52 DATATABLE_SCHEMA["properties"]["pageSize"] = {
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py:19  INFOCARD_SCHEMA: dict[str, Any] = {   (dict literal; "required": ["title"] closes it)
```

### Does NOT Exist
- ~~`HEAD_META_SCHEMA` / `HEAD_ICON_SCHEMA`~~ — do not exist yet (this task creates them).
- ~~`icon` on Chart/DataTable/InfoCard~~ — only KPICard has `icon` (free form; do NOT touch it).
- ~~`Section`~~ — TASK-6882.
- ~~importing `_conformance` from `_head.py`~~ — not allowed (import cycle); copy the regex pattern string instead.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_head.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_head_props.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Follow the FEAT-1091 gate pattern (constants in `_interactions.py`, strips in `offered_schema`, soft drops in `_conformance.py`).
- Soft findings only in conformance — never raise for a misplaced prop.
- No colour values anywhere (AC14). English in code and docstrings.

### References in Codebase
- `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/narrative.py` — gated component pattern
- `packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py` — gate fixtures pattern

---

## Implementation Blueprint

### Steps (in order)
1. Create `_head.py` with the schemas (no imports from `_conformance`, because `_conformance` imports `_interactions` and the catalog modules — a cycle) — *why*: one definition shared by four components (spec S4).
2. Add the gate constants after `CATEGORY_TILE_VARIANTS` — *why*: the FEAT-1091 gate pattern keeps all gate names in `_interactions.py`.
3. Strip `icon`/`meta` in `offered_schema()` next to the category-tiles strip — *why*: closed gates must not offer the props (AC2).
4. Hand-add the props to the three schemas with `head_props_schema()` — *why*: they are presentation props, never fields of `Structured*Config` (spec §2 Overview 1).
5. Write the tests and run them.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_head.py` (CREATE)
```python
"""Head props shared by titled A2UI components (FEAT-1095): an icon chip and a data-driven note.

Declared once here and hand-added to the Chart, DataTable, InfoCard and Section schemas. Presentation only:
they never enter the ``Structured*Config`` models. Gated by ``head-icon`` / ``head-meta`` (``_interactions``).
"""

from __future__ import annotations

import copy
from typing import Any, Final

#: Same pattern as tile icons (``_conformance._ICON_NAME_RE``); copied, not imported, to avoid an import cycle.
HEAD_ICON_PATTERN: Final[str] = r"^[a-z0-9-]+:[a-z0-9-]+$"

HEAD_ICON_SCHEMA: Final[dict[str, Any]] = {
    "type": "string",
    "pattern": HEAD_ICON_PATTERN,
    "description": "Icon chip next to the title: an iconify name '<prefix>:<name>', e.g. 'tabler:map-pin'. Never a colour.",
}

#: Placeholders a ``meta.template`` may use.
HEAD_PLACEHOLDERS: Final[frozenset[str]] = frozenset({"value", "rows", "shown"})

HEAD_META_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["template"],
    "properties": {
        "template": {
            "type": "string",
            "maxLength": 40,
            "description": "Note next to the title, e.g. '{value} stores' or 'Top {shown} of {value}'. "
            "{value} = the aggregate; {rows} = rows after filters; {shown} = rows on screen (paged tables).",
        },
        "aggregate": {
            "type": "object",
            "additionalProperties": False,
            "required": ["column", "fn"],
            "properties": {
                "source": {"type": "string", "description": "Component id on this surface or a '/path'; default: own rows."},
                "column": {"type": "string"},
                # FILL IN: the fn enum — copy it from KPICard.aggregate (kpicard.py:147) verbatim — bounded by AC4
            },
        },
    },
    "description": "Data-driven note next to the title; the renderer fills it from the rows and re-computes it on filters.",
}


def head_props_schema() -> dict[str, Any]:
    """Return {'icon': ..., 'meta': ...} as deep copies, for hand-adding to a component schema."""
    return {"icon": copy.deepcopy(HEAD_ICON_SCHEMA), "meta": copy.deepcopy(HEAD_META_SCHEMA)}
```
**Why this shape**: the spec fixes these names (§3 Module 1 skeleton) and the `meta` shape (§2 Data Models). Deep copies keep each component schema independent, because `offered_schema()` mutates copies per component.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'CATEGORY_TILE_VARIANTS: Final[tuple[str, ...]] = ("tiles",)' _interactions.py)
# AFTER — insert below `CATEGORY_TILE_VARIANTS: Final[tuple[str, ...]] = ("tiles",)` (verified: _interactions.py:106)
#: FEAT-1095: head icon chip / data-driven head note on titled components (closed until navigator-svelte renders them).
HEAD_ICON: Final[str] = "head-icon"
HEAD_META: Final[str] = "head-meta"
#: components that carry the head props.
HEAD_PROP_COMPONENTS: Final[tuple[str, ...]] = ("Chart", "DataTable", "InfoCard", "Section")
```
```python
# occurrences: 1 (verified: grep -c '    if component == "Chart" and not _gate_open(CATEGORY_TILES):' _interactions.py)
# BEFORE — insert above `    if component == "Chart" and not _gate_open(CATEGORY_TILES):` (verified: _interactions.py:560)
    if component in HEAD_PROP_COMPONENTS and not _gate_open(HEAD_ICON):
        props.pop("icon", None)
    if component in HEAD_PROP_COMPONENTS and not _gate_open(HEAD_META):
        props.pop("meta", None)
```
**Why**: same strip pattern as the tiles block right below it; the gates stay out of `ENABLED_FEATURES` until TASK-6886. Do NOT pop KPICard's `icon` — KPICard is not in `HEAD_PROP_COMPONENTS`.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'CHART_SCHEMA["properties"]["drill"] = DRILL_SCHEMA' chart.py)
# AFTER — insert below `CHART_SCHEMA["properties"]["drill"] = DRILL_SCHEMA` (verified: chart.py:37)
# FEAT-1095: head icon chip + data-driven head note (presentation-only, hand-added; gated in offered_schema).
CHART_SCHEMA["properties"].update(head_props_schema())
```
Add the import `from parrot.outputs.a2ui.catalog.parrot._head import head_props_schema` next to the `_interactions` import (chart.py:24).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'DATATABLE_SCHEMA["properties"]["pageSize"] = {' datatable.py)
# BEFORE — insert above `DATATABLE_SCHEMA["properties"]["pageSize"] = {` (verified: datatable.py:52)
# FEAT-1095: head icon chip + data-driven head note (presentation-only, hand-added; gated in offered_schema).
DATATABLE_SCHEMA["properties"].update(head_props_schema())
```
Add the import `from parrot.outputs.a2ui.catalog.parrot._head import head_props_schema` with the other catalog imports.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'INFOCARD_SCHEMA: dict[str, Any] = {' infocard.py)
# FILL IN: after the INFOCARD_SCHEMA dict literal closes (its "required": ["title"] line), add:
# FEAT-1095: head icon chip + data-driven head note (presentation-only, hand-added; gated in offered_schema).
INFOCARD_SCHEMA["properties"].update(head_props_schema())
```
Add the import `from parrot.outputs.a2ui.catalog.parrot._head import head_props_schema` below `from parrot.outputs.a2ui.catalog.parrot._interactions import LENGTH_CAPS` (infocard.py:16).

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_head_props.py` (CREATE)
```python
"""FEAT-1095: head props `icon` / `meta` — schemas and gates (conformance checks are added by TASK-6881)."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot._head import HEAD_META_SCHEMA, head_props_schema
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_SCHEMA
from parrot.outputs.a2ui.catalog.parrot.infocard import INFOCARD_SCHEMA

SCHEMAS = {"Chart": CHART_SCHEMA, "DataTable": DATATABLE_SCHEMA, "InfoCard": INFOCARD_SCHEMA}
GATES = {"head-icon", "head-meta"}

# FILL IN: gate_closed / gate_open fixtures — the pattern of test_category_tiles.py:40-55 with GATES


def test_gate_constants():
    assert ix.HEAD_ICON == "head-icon" and ix.HEAD_META == "head-meta"
    assert set(ix.HEAD_PROP_COMPONENTS) == {"Chart", "DataTable", "InfoCard", "Section"}


def test_props_declared_on_the_three_schemas():
    for schema in SCHEMAS.values():
        assert {"icon", "meta"} <= set(schema["properties"])


def test_meta_fn_vocabulary_equals_kpicard():
    # FILL IN: compare HEAD_META_SCHEMA aggregate fn enum with KPICARD's aggregate fn enum — AC4
    ...


def test_head_props_gated(gate_closed):
    # FILL IN: offered_schema(name, schema) has neither icon nor meta for every entry of SCHEMAS — AC2
    ...


def test_head_props_offered_when_open(gate_open):
    # FILL IN: offered_schema(name, schema) has both — AC1
    ...


def test_kpicard_icon_untouched(gate_closed):
    # FILL IN: KPICard's offered schema still has `icon` while head-icon is closed — spec §2 (KPICard.icon untouched)
    ...
```

### FILL IN checklist
- [ ] `_head.py` fn enum — copied from kpicard.py:147; bounded by AC4
- [ ] `infocard.py` insertion point — after the dict literal closes
- [ ] `test_head_props.py` fixtures and test bodies — AC1, AC2, AC4

---

## Acceptance Criteria

Covers: AC1, AC2, AC4, AC14

- [ ] Implementation complete per scope
- [ ] Validation Commands pass
- [ ] `ruff check` clean on the touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_head_props.py -q`

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-section-cards --feature-id FEAT-1095`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/a2ui-catalog-section-cards.json`
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in the index → `"in-progress"` and commit only that file
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:`
7. **Verify** — run the Validation Commands
8. **Commit the code** — stage only the files listed above
9. **Close the task** with `parrot sdd task close TASK-6880 a2ui-catalog-section-cards verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6880
- Feature: a2ui-catalog-section-cards
- Implementation SHA: d9b9c9fd05697b800194c38ca36f71159b282c57
- Closed at (UTC): 2026-12-29T21:20:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gemini-neon · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 177s · Tokens: 121968/12594 |
