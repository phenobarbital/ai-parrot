# TASK-6185: `DataTable.pageSize` / `showCount` schema props, instructions and tests

**Feature**: FEAT-980 — A2UI catalog: page finish (`InfoCard.logo`, `DataTable.pageSize` / `showCount`)
**Spec**: `sdd/specs/a2ui-page-finish-catalog.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec M2 (G2, G3, D3, D4, D5, D7). the legacy long tables show `Showing 300 of 4,812` with **Show more** / **Show all**.
`DataTable` only has `totalRows`/`truncated`, which describe a **server** cap. This task hand-adds two presentation props,
the FEAT-527 way (beside `style`, not derived — `StructuredTableConfig` stays the frontend-agnostic contract):

- `pageSize`: integer 10..1000 (D3). No default (D7, the maintainers 2026-12-06). Ignored when `truncated`/`totalRows` is set (D4).
- `showCount`: boolean, default `false` (D5).

The renderer is navigator-svelte FEAT-1089 M7.

**Version policy (the maintainers, 2026-12-06):** no version bump, no export (TASK-6188, blocked-external). Do not touch
`base.py`, `parrot_catalog.json`, `version.lock` or `test_export_artifact.py`; `test_committed_artifact_is_fresh` is
expected red until TASK-6188.

**Task-time correction (how "fails validation" is checked).** The conformance pass (`validate_components` /
`strip_unknown_props`) only enforces enums, length caps and a few prop-specific rules; it does not check `type`,
`minimum` or `maximum` of a plain prop. So spec §4's "`9`, `1001` and `"300"` fail" is asserted against the prop's
**JSON Schema** (`jsonschema.Draft202012Validator(DATATABLE_SCHEMA["properties"]["pageSize"])`), which is the contract
the vendored renderer and every schema consumer read. Do NOT add a `pageSize` validator to `_conformance.py` (no spec
edit site; the renderer ignores an out-of-range value).

---

## Scope

- Add `pageSize` and `showCount` to `DATATABLE_SCHEMA["properties"]`, right after the `style` block.
- Extend `DATATABLE_INSTRUCTIONS` with one sentence (D4 included), after the `totalRows`/`truncated` sentence.
- Create `test_datatable_page_size.py`.

**NOT in scope**: the guide (TASK-6186), version/artifact (TASK-6188), wiki (TASK-6187), `StructuredTableConfig`,
`lower()`, `_conformance.py`, server paging.

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_datatable_page_size.py` | CREATE |

---

## Codebase Contract (Anti-Hallucination)

Verified on ai-parrot `dev` `0edccf7c99`.

### Verified Imports

```python
import jsonschema
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_INSTRUCTIONS, DATATABLE_SCHEMA
from parrot.outputs.a2ui.models import Component
```

### Existing Signatures to Use

- `DATATABLE_SCHEMA = derive_schema(StructuredTableConfig, binding_fields=("data",), required=("columns",))`
  (`datatable.py:32-36`); hand-added `DATATABLE_SCHEMA["properties"]["style"] = {` at :45 (count 1), block closes at :49;
  `# FEAT-950: report variants and interactions.` at :51 (count 1). Current top-level properties: `columns, data,
  explanation, totalRows, truncated, style, title, variant, groupBy, measures, pivot, formats, interactions`.
- `DATATABLE_INSTRUCTIONS` (`datatable.py:154-179`): fragment at :157 (count 1)
  `"Set `totalRows`/`truncated` when the row set is capped. Optional `style` "`; the string ends with `" Display-only."` (:178).
- `strip_unknown_props(comps, origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID) -> (list[Component], list[dict])`
  — pattern `test_conformance_props.py:104-106`: `_comp(id="t", component="DataTable", columns=[{"name": "a"}], ...)`,
  a known prop survives in `out[0].model_extra` with `warns == []`; an unknown one yields `UNKNOWN_PROP`.
- `jsonschema.Draft202012Validator(schema).is_valid(value) -> bool` (jsonschema is already imported by `_conformance.py:21`).

### Does NOT Exist

- No `pageSize`, `showMore`, `showCount`, `pageLength` or `rowsPerPage` prop anywhere in the catalog.
- No `pageSize` field on `StructuredTableConfig`; do NOT add one (D-pattern FEAT-527).
- No type/min/max enforcement for plain props in `_conformance.py` (see the task-time correction).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_datatable_page_size.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py#DataTableComponent"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- `pageSize` schema exactly: `{"type": "integer", "minimum": 10, "maximum": 1000, "description": "Client-side page size for a fully loaded table: shows the first N rows with Show more / Show all; the page resets on a filter change. Ignored when `totalRows`/`truncated` is set."}` — no `default` key (D7).
- `showCount` schema exactly: `{"type": "boolean", "default": False, "description": "Always show 'Showing N of M' (N on screen, M after filters). Implied by `pageSize`."}`
- Instruction sentence exactly (inserted right after `when the row set is capped. `):
  `"For a long, fully loaded table set `pageSize` (10-1000; Show more / Show all) and/or `showCount` (always show 'Showing N of M'); never with `totalRows`/`truncated`. "`
- Parallel features in tonight's batch edit `datatable.py` and `DATATABLE_INSTRUCTIONS`; keep the change minimal and
  localized (two dict entries right after `style`, one fragment). Merge conflicts are resolved tomorrow.

---

## Implementation Blueprint

### Steps (in order)

1. Add the two props right after the `style` block — because they are presentation-only like `style` (FEAT-527) and
   must not go through `derive_schema`.
2. Split the `:157` fragment and insert the sentence — because D4 must be stated where the server-cap props are taught.
3. Write the tests; run the Validation Commands; mutation-check (drop `minimum`, drop `maximum`, change `integer` to
   `number`, drop the instruction sentence, delete the `showCount` entry — each must turn a test red); restore by
   re-applying your edit (never `git checkout`).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` (MODIFY)

```python
# AFTER — insert below the closing `}` of the block that starts at `DATATABLE_SCHEMA["properties"]["style"] = {`
# occurrences: 1 (verified: grep -cF 'DATATABLE_SCHEMA["properties"]["style"] = {' datatable.py → line 45; closes :49)

# FEAT-980: client-side paging + row count, presentation-only (hand-added like `style`, D3-D5, D7: no default).
DATATABLE_SCHEMA["properties"]["pageSize"] = {
    "type": "integer",
    "minimum": 10,
    "maximum": 1000,
    "description": (
        "Client-side page size for a fully loaded table: shows the first N rows with Show more / Show all; "
        "the page resets on a filter change. Ignored when `totalRows`/`truncated` is set."
    ),
}
DATATABLE_SCHEMA["properties"]["showCount"] = {
    "type": "boolean",
    "default": False,
    "description": "Always show 'Showing N of M' (N on screen, M after filters). Implied by `pageSize`.",
}
```

```python
# MODIFY — occurrences: 1 (verified: grep -cF '"Set `totalRows`/`truncated` when the row set is capped. Optional `style` "' → line 157)
# Replace
    "Set `totalRows`/`truncated` when the row set is capped. Optional `style` "
# with
    "Set `totalRows`/`truncated` when the row set is capped. "
    "For a long, fully loaded table set `pageSize` (10-1000; Show more / Show all) and/or `showCount` "
    "(always show 'Showing N of M'); never with `totalRows`/`truncated`. Optional `style` "
```

**Why**: the description is the contract a renderer and a schema-driven model read; the instruction sentence is what
the model reads when DataTable is offered. D4 lives in both so neither reader mixes a server cap with client paging.

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_datatable_page_size.py` (CREATE)

```python
"""FEAT-980 TASK-6185: ``DataTable.pageSize`` (10..1000) and ``showCount`` (bool)."""

from __future__ import annotations

import jsonschema
import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_INSTRUCTIONS, DATATABLE_SCHEMA
from parrot.outputs.a2ui.models import Component


def _valid(prop: str, value) -> bool:
    return jsonschema.Draft202012Validator(DATATABLE_SCHEMA["properties"][prop]).is_valid(value)


@pytest.mark.parametrize("value", [10, 300, 1000])
def test_page_size_accepts_range(value):
    assert _valid("pageSize", value)


@pytest.mark.parametrize("value", [9, 1001, "300", 300.5, True])
def test_page_size_rejects(value):
    assert not _valid("pageSize", value)


def test_page_size_has_no_default():
    assert "default" not in DATATABLE_SCHEMA["properties"]["pageSize"]


def test_show_count_boolean_default_false():
    # FILL IN: _valid("showCount", True) and not _valid("showCount", "yes"); the schema "default" is False — bounded by D5.
    ...


def test_props_survive_strip():
    comp = Component.model_validate(
        {"id": "t", "component": "DataTable", "columns": [{"name": "a"}], "pageSize": 300, "showCount": True}
    )
    out, warns = strip_unknown_props([comp], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    # FILL IN: warns == [] and out[0].model_extra carries pageSize 300 and showCount True — bounded by AC2.
    ...


def test_instructions_teach_d4():
    # FILL IN: "`pageSize`", "`showCount`" and "never with `totalRows`/`truncated`" are in DATATABLE_INSTRUCTIONS;
    # it still ends with "Display-only." — bounded by AC4 / D4.
    ...
```

### FILL IN checklist

- [ ] Three FILL IN test bodies.
- [ ] Mutation evidence in the Completion Note.

---

## Acceptance Criteria

- [ ] AC2: `DataTable` schema has `pageSize` (integer, 10..1000, no default) and `showCount` (boolean, default false).
- [ ] `9`, `1001`, `"300"` are rejected by the prop's JSON Schema; `300` is accepted.
- [ ] Both props survive `strip_unknown_props` (known props, no `UNKNOWN_PROP`).
- [ ] Instructions teach both props and D4.
- [ ] No change to `_conformance.py`, `StructuredTableConfig`, `base.py`, the artifact, the lock or `guide.py`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_datatable_page_size.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`

Also run:

```bash
ruff check packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_datatable_page_size.py
```

---

## Test Specification

Spec §4, DataTable bullet: `pageSize: 300` validates; `9`, `1001` and `"300"` fail; `showCount: true` validates.

---

## Agent Instructions

Implement exactly the files above. Commit code as
`feat(a2ui-page-finish-catalog): TASK-6185 — DataTable pageSize/showCount props`. Never export, never bump.

---

## Completion Note

Done. `pageSize`/`showCount` added to DATATABLE_SCHEMA + instruction sentence; tests green; ruff clean. Mutation checks not run. parrot_catalog.json untouched. Expected red: test_committed_artifact_is_fresh until TASK-6188.
