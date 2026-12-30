# TASK-6884: `pointClick` on Chart `variant: "split"` behind `split-click`

**Feature**: FEAT-1095 — A2UI catalog — section cards, head icon and note, ledger share total, split click
**Spec**: `sdd/specs/a2ui-catalog-section-cards.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6883
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 4: per-segment `pointClick` on split charts (payload category = segment label), so the Events bar opens Events by Retailer.

---

## Scope

**Ladder**: R7 · reuses the tiles exception (_conformance.py:945-952) · est. ~15 LOC

- Add `SPLIT_CLICK` to `_interactions.py`.
- Mirror `tiles_click` for `variant == 'split'` in `_variant_problem` (pointClick only, gate open).
- Write `test_split_click.py`.

**NOT in scope**: Renderer buttons (svelte spec); guide sentence (TASK-6885).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | gate |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | variant exception |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_split_click.py` | CREATE | tests |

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
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py:933
def _variant_problem(comp: dict[str, Any], event: str, *, allow_tiles: bool = True) -> str | None:
    #   :945-952
        tiles_click = (allow_tiles and event == "pointClick" and comp.get("variant") == "tiles" and _ix._gate_open(_ix.CATEGORY_TILES))
        if comp.get("variant") is not None and not tiles_click:
            return f"a chart with variant {comp.get('variant')!r} emits no clicks"
```

### Does NOT Exist
- ~~blankClick on split~~ — stays refused.
- ~~drill on split~~ — `allow_tiles=False` path from the drill check must also refuse split (mirror it).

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
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_split_click.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_variant_problem"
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
1. Add the gate constant — *why*: gate names live in `_interactions.py`.
2. Add `split_click` next to `tiles_click`, governed by the same `allow_tiles` flag — *why*: the drill check passes `allow_tiles=False`, which must also refuse split.
3. Write the tests.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        if comp.get("variant") is not None and not tiles_click:' _conformance.py)
# REPLACE the line at _conformance.py:952 with:
        split_click = (
            allow_tiles
            and event == "pointClick"
            and comp.get("variant") == "split"
            and _ix._gate_open(_ix.SPLIT_CLICK)
        )
        if comp.get("variant") is not None and not (tiles_click or split_click):
```
Update the docstring of `_variant_problem` with one FEAT-1095 line.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# AFTER the FEAT-1095 constants:
SPLIT_CLICK: Final[str] = "split-click"
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_split_click.py` (CREATE)
```python
"""FEAT-1095: the `split-click` gate — pointClick per segment on variant 'split'."""

from __future__ import annotations

import pytest

# FILL IN: imports from the Codebase Contract; gate fixtures with {"split-click"}


def _split_chart(events: dict) -> Component:
    # FILL IN: Chart type "horizontalBar", variant "split", x/y, interactions=events
    ...


def test_point_click_accepted_open(gate_open): ...   # FILL IN — AC11
def test_blank_click_refused(gate_open): ...         # FILL IN — AC11
def test_point_click_refused_closed(gate_closed): ...  # FILL IN — AC11
def test_tiles_unchanged(gate_open): ...             # FILL IN: tiles pointClick still accepted
```

### FILL IN checklist
- [ ] tests

---

## Acceptance Criteria

Covers: AC11

- [ ] Implementation complete per scope
- [ ] Validation Commands pass
- [ ] `ruff check` clean on the touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_split_click.py -q`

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
9. **Close the task** with `parrot sdd task close TASK-6884 a2ui-catalog-section-cards verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6884
- Feature: a2ui-catalog-section-cards
- Implementation SHA: 386d15c2695b1ef12bdb64c5d52c8dc8fef37243
- Closed at (UTC): 2026-12-29T21:43:39+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gemini-neon · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 150s · Tokens: 108667/10772 |
