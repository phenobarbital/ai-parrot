# TASK-6883: Ledger `totalLabel` and `TableColumn.shareOf` behind `ledger-share-total`

**Feature**: FEAT-1095 — A2UI catalog — section cards, head icon and note, ledger share total, split click
**Spec**: `sdd/specs/a2ui-catalog-section-cards.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-6882
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 3: `totalLabel` on ledger tables and `shareOf: "<column>"` (Emmanuel 2026-12-29, design research S7): shares computed by the renderer from a base column after filters; the total reads 100%.

---

## Scope

**Ladder**: R7 · reuses totalLabel rule (_conformance.py:413), hand-added TableColumn props (datatable.py:43) · est. ~35 LOC

- Add `LEDGER_SHARE_TOTAL` to `_interactions.py`; strip TableColumn `shareOf` in `offered_schema()` while closed.
- Hand-add `TableColumn.shareOf` (string) in `datatable.py`.
- In `_conformance.py`: allow `totalLabel` with `style: ledger` when the gate is open; drop `shareOf` with a finding when closed, self-referencing, naming a missing/non-numeric column, or off ledger/grouped.
- Write `test_ledger_share_total.py`.

**NOT in scope**: Renderer computation of the shares (svelte spec); guide text (TASK-6885).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | gate + strip |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | shareOf prop |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | rules |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_ledger_share_total.py` | CREATE | tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified on `dev` @ `9bdc210d13` (2026-12-29). Paths are repo-relative.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:9
from parrot.outputs.a2ui.catalog._model import clear_model_cache  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:10
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:11
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:12
from parrot.outputs.a2ui.models import Component  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:14
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_SCHEMA  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py:32
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py:413-430
    for key in ("groupSort", "totalRow", "totalLabel"):
        ...
        allowed = ("grouped", "pivot") if key != "groupSort" and _ix._gate_open(_ix.DASHBOARD_PARITY) else ("grouped",)
        if comp.get("variant") not in allowed:
            problem = f"{key} needs variant 'grouped'"
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py:43  DATATABLE_SCHEMA["$defs"]["TableColumn"]["properties"]["dateFormat"] = DATE_RECIPE_SCHEMA
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py:45  DATATABLE_SCHEMA["properties"]["style"] = {... "ledger" ...}
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py:536 offered_schema — DataTable TableColumn strip pattern for `dateFormat` (filterbar-v2)
```

### Does NOT Exist
- ~~`TableColumn.shareOfTotal`~~ — replaced by `shareOf` (spec Q-S7).
- ~~summing percent columns~~ — still never done; only `shareOf` columns get a 100% total.
- ~~a model field on `TableColumn` (models/outputs.py)~~ — hand-added in datatable.py only.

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
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_ledger_share_total.py",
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
1. Add the gate constant next to the FEAT-1095 constants — *why*: one place for gate names.
2. Hand-add `shareOf` next to `dateFormat` and strip it in `offered_schema` like `dateFormat` — *why*: same TableColumn extension pattern.
3. Extend the totalLabel branch for ledger and add the shareOf checks — *why*: AC9/AC10.
4. Write the tests.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'DATATABLE_SCHEMA["$defs"]["TableColumn"]["properties"]["dateFormat"] = DATE_RECIPE_SCHEMA' datatable.py)
# AFTER — insert below that line (verified: datatable.py:43)
# FEAT-1095: share-of-total column — the renderer computes row[base] / Σ base after filters; the total reads 100%.
DATATABLE_SCHEMA["$defs"]["TableColumn"]["properties"]["shareOf"] = {
    "type": "string",
    "description": "Base column name: this column shows each row's share of that column's total (after filters); its total reads 100%.",
}
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# AFTER the FEAT-1095 constants added by TASK-6880/6882:
LEDGER_SHARE_TOTAL: Final[str] = "ledger-share-total"
```
```python
# In offered_schema(), next to the `dateFormat` TableColumn pop (verified pattern: _interactions.py, DataTable + FILTERBAR_V2 block):
    if component == "DataTable" and not _gate_open(LEDGER_SHARE_TOTAL):
        column = out.get("$defs", {}).get("TableColumn", {})
        if isinstance(column.get("properties"), dict):
            column["properties"].pop("shareOf", None)
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    for key in ("groupSort", "totalRow", "totalLabel"):' _conformance.py)
# MODIFY the loop at _conformance.py:413-430:
# FILL IN: when key == "totalLabel" and comp.get("style") == "ledger" and _ix._gate_open(_ix.LEDGER_SHARE_TOTAL),
#   treat it as allowed (skip the variant problem); grouped/pivot behaviour unchanged — bounded by AC9
```
```python
# NEW function, called from the DataTable dispatch branch (_conformance.py:797):
def _check_share_of(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-1095: TableColumn.shareOf — gate, placement (ledger style or grouped variant), base column validity."""
    # FILL IN: for each column dict with "shareOf": drop it (one finding, path columns.<i>.shareOf) when the gate is
    #   closed; when it names the column itself; when no other column has that name or that column's type is not
    #   integer/number; when style != "ledger" and variant != "grouped" — bounded by AC10
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_ledger_share_total.py` (CREATE)
```python
"""FEAT-1095: the `ledger-share-total` gate — ledger totalLabel and TableColumn.shareOf."""

from __future__ import annotations

import pytest

# FILL IN: imports from the Codebase Contract; gate fixtures with {"ledger-share-total"}

COLUMNS = [
    {"name": "retailer", "type": "string", "title": "Retailer"},
    {"name": "completed", "type": "integer", "title": "Total"},
    {"name": "pct", "type": "number", "title": "% to Total", "shareOf": "completed"},
]


def test_ledger_total_label_open(gate_open): ...      # FILL IN — AC9
def test_ledger_total_label_closed(gate_closed): ...  # FILL IN: refused as today — AC9
def test_share_of_reference(gate_open): ...           # FILL IN: valid kept; self / missing / string base dropped — AC10
def test_share_of_off_ledger_dropped(gate_open): ...  # FILL IN — AC10
def test_share_of_stripped_closed(gate_closed): ...   # FILL IN — AC10
```

### FILL IN checklist
- [ ] totalLabel ledger branch
- [ ] _check_share_of rules
- [ ] tests

---

## Acceptance Criteria

Covers: AC9, AC10

- [ ] Implementation complete per scope
- [ ] Validation Commands pass
- [ ] `ruff check` clean on the touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_ledger_share_total.py -q`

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
9. **Close the task** with `parrot sdd task close TASK-6883 a2ui-catalog-section-cards verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6883
- Feature: a2ui-catalog-section-cards
- Implementation SHA: c7863414815e9cd4e3de1a1bd57b49d0f165027b
- Closed at (UTC): 2026-12-29T21:38:08+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 169s · Tokens: n/a |
