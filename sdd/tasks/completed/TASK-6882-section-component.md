# TASK-6882: `Section` component: schema, lowering by reference, gate, strip

**Feature**: FEAT-1095 — A2UI catalog — section cards, head icon and note, ledger share total, split click
**Spec**: `sdd/specs/a2ui-catalog-section-cards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L
**Depends-on**: TASK-6880, TASK-6881
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 2: the grid-placed card that groups several pieces under one head, holding them by reference (spec §2 "Section", Decision `section-by-reference`).

---

## Scope

**Ladder**: R7 · reuses register_component(allowed_children) (__init__.py:120), _child_ids checks (__init__.py:529), GATED_COMPONENTS (_interactions.py:145) · est. ~120 LOC

- Create `section.py` (`SECTION_SCHEMA`, `SECTION_INSTRUCTIONS`, `SectionComponent` with `lower`) registered as `Section` with `allowed_children=['Chart','DataTable','KPICard','Row']`.
- Let `BasicNode.children` hold id strings and make `to_components` pass them through unchanged.
- Import `section` in `parrot/__init__.py`; add `SECTION_CARDS` and `GATED_COMPONENTS['Section']`; add `Section` to `STRIP_COMPONENTS`; call `_check_head_props` for Section.
- Write `test_section_cards.py` and the surface-graph cases in `tests/outputs/a2ui/test_catalog.py`.

**NOT in scope**: Report Builder panel limits (RB spec); renderer (svelte spec); guide segment wording beyond SECTION_INSTRUCTIONS' gated sentence (TASK-6885 polishes).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/section.py` | CREATE | Section component |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | id passthrough |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py` | MODIFY | register import |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | SECTION_CARDS + GATED_COMPONENTS |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | STRIP_COMPONENTS + head check |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_section_cards.py` | CREATE | unit tests |
| `packages/ai-parrot/tests/outputs/a2ui/test_catalog.py` | MODIFY | surface graph tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified on `dev` @ `9bdc210d13` (2026-12-29). Paths are repo-relative.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import register_component  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/narrative.py:12
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, BasicNode, BasicTree  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/narrative.py:13
from parrot.outputs.a2ui.models import Component  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/narrative.py:14
from parrot.outputs.a2ui.catalog.parrot._head import head_props_schema  # created by TASK-6880
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:9
from parrot.outputs.a2ui.catalog._model import clear_model_cache  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:10
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:11
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:12
from parrot.outputs.a2ui.models import Component  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:14
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:120
def register_component(name: str, *, requires_actions: bool = False, catalog_id: str = DEFAULT_CATALOG_ID, is_primitive: bool = False, allowed_parents: list[str] | None = None, allowed_children: list[str] | None = None, tool_only: bool = False) -> Callable[[type], type]:
def _child_ids(component: Component) -> list[str]:  # :529 — DANGLING_CHILD / UNALLOWED_CHILD checks at :1262-1290
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py
class BasicNode(BaseModel):  # :183
    children: list[BasicNode] | ChildTemplate | None = None  # :221
def to_components(tree: BasicNode, *, id_prefix: str = "blk") -> list[Component]:  # :246
    #   :279  children_value = [_walk(child) for child in node.children]
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py:145  GATED_COMPONENTS: Final[dict[str, str]] = {"Narrative": DASHBOARD_PARITY}
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py:103          STRIP_COMPONENTS: Final[frozenset[str]] = frozenset(
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py:23        narrative,  # noqa: F401
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/narrative.py:220      class NarrativeComponent: SCHEMA / INSTRUCTIONS / lower(component, data_model) -> BasicTree
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py:162-166      lowered root: BasicNode(id=component.id, component="Card", child=BasicNode(component="Column", ...))
```

### Does NOT Exist
- ~~a sibling component map inside `lower()`~~ — `lower(component, data_model)` gets no surface; reference children by id.
- ~~`Section` inside a `Section`~~ — refused by allowed_children (UNALLOWED_CHILD).
- ~~panel limits (MAX_PANEL_WIDGETS, datasets) in the catalog~~ — Report Builder owns them (spec S2).
- ~~events on Section~~ — display-only (AC8).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/section.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_section_cards.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/test_catalog.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py#to_components",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py#BasicNode"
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
1. Change `BasicNode.children` to `list[BasicNode | str] | ChildTemplate | None` and pass str children through in `to_components` — *why*: a Section references existing top-level components that the adapter lowers on their own (spec S1).
2. Create `section.py` following `narrative.py`'s structure — *why*: same registration and lowering contract.
3. Register the gate: `SECTION_CARDS` + `GATED_COMPONENTS['Section']` — *why*: hides the whole component while closed (AC6).
4. Add `Section` to `STRIP_COMPONENTS` and call `_check_head_props` for it — *why*: closed/unknown props get repaired (spec S5).
5. Import `section` in `parrot/__init__.py` — *why*: importing the package runs `@register_component`.
6. Write the tests.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    children: list[BasicNode] | ChildTemplate | None = None' base.py)
# REPLACE `    children: list[BasicNode] | ChildTemplate | None = None` (verified: base.py:221) with:
    children: list[BasicNode | str] | ChildTemplate | None = None
```
```python
# occurrences: 1 (verified: grep -c '            children_value = [_walk(child) for child in node.children]' base.py)
# REPLACE (verified: base.py:279) with:
            # FEAT-1095: a str child is an existing component id (a Section's reference), passed through as-is.
            children_value = [child if isinstance(child, str) else _walk(child) for child in node.children]
```
Also update the `children:` line of the BasicNode docstring to mention id strings.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/section.py` (CREATE)
```python
"""A2UI ``Section`` catalog component (FEAT-1095; gated by ``section-cards``).

A card that groups several existing pieces (charts, tables, KPIs, a Row of KPIs) under one head: title, optional
icon chip and data-driven note. Children are referenced by id (the wire adjacency list); each child keeps its own
data, interactions and menus. Display-only: no events.
"""

from __future__ import annotations

from typing import Any

from parrot.outputs.a2ui.catalog import register_component
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree
from parrot.outputs.a2ui.catalog.parrot._head import head_props_schema
from parrot.outputs.a2ui.models import Component

SECTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "children"],
    "properties": {
        "title": {"type": "string", "maxLength": 80},
        **head_props_schema(),
        "children": {
            "type": "array",
            "minItems": 1,
            "maxItems": 8,
            "items": {"type": "string"},
            "description": "Ids of the Chart / DataTable / KPICard / Row components this card holds, in order.",
        },
    },
}

SECTION_INSTRUCTIONS = (
    # FILL IN: one guide paragraph in the catalog's voice — when to use a Section (several pieces under one head),
    #   what it may hold (Chart, DataTable, KPICard, a Row of KPICards; never a Section), that each child must be
    #   listed by exactly one Section, and the `meta` aggregate needs `source` — bounded by spec §2 Section / §7 risks
)


@register_component("Section", allowed_children=["Chart", "DataTable", "KPICard", "Row"])
class SectionComponent:
    """A card that groups several pieces under one head (FEAT-1095, gate section-cards). Display-only: no events."""

    SCHEMA = SECTION_SCHEMA
    INSTRUCTIONS = SECTION_INSTRUCTIONS

    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
        """Card(id=component.id) > Column > [Text(title, parrot_role=title), *child ids]; meta is not lowered."""
        props = component.model_extra or {}
        children: list[BasicNode | str] = [
            BasicNode(component="Text", text=props.get("title", ""), metadata={"extensions": {"parrot_role": "title"}})
        ]
        children.extend(c for c in (component.children or []) if isinstance(c, str))
        extensions: dict[str, Any] = {"parrot_variant": "section"}
        # FILL IN: when props has "icon", add extensions["parrot_icon"] = props["icon"] (spec S4: icon on Card metadata)
        return BasicNode(
            id=component.id,
            component="Card",
            child=BasicNode(component="Column", children=children),
            metadata={"extensions": extensions},
        )
```
**Why this shape**: mirrors `narrative.py` (schema constant, instructions, registered class with `lower`) and the chart lowering root (`id=component.id`, `Card > Column`). The child ids stay strings so `to_components` emits each child once, under its own id (AC7). FILL IN: check whether `component.children` is where the wire model keeps the ids (vs `model_extra`) — `_child_ids` (__init__.py:529) reads `component.children`.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'GATED_COMPONENTS: Final[dict[str, str]] = {"Narrative": DASHBOARD_PARITY}' _interactions.py)
# REPLACE (verified: _interactions.py:145) with:
#: FEAT-1095: the Section card (closed until navigator-svelte renders it).
SECTION_CARDS: Final[str] = "section-cards"
GATED_COMPONENTS: Final[dict[str, str]] = {"Narrative": DASHBOARD_PARITY, "Section": SECTION_CARDS}
```
FILL IN: if `DASHBOARD_PARITY` is defined below line 145, keep `SECTION_CARDS` next to the other FEAT-1095 constants (after `HEAD_PROP_COMPONENTS`, TASK-6880) instead — it must be defined before `GATED_COMPONENTS`.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'STRIP_COMPONENTS: Final[frozenset[str]] = frozenset(' _conformance.py)
# REPLACE the set on the next line (verified: _conformance.py:103-105) with:
    {"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar", "PhotoGallery", "Narrative", "Section"}
```
```python
# Dispatch (verified: _conformance.py:797-812) — add a branch:
#   elif name == "Section":
#       _check_head_props(comp, findings)
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    narrative,  # noqa: F401' parrot/__init__.py)
# AFTER — insert below `    narrative,  # noqa: F401` (verified: parrot/__init__.py:23)
    section,  # noqa: F401
```
FILL IN: keep the import list alphabetical if it is (check the neighbours).

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_section_cards.py` (CREATE)
```python
"""FEAT-1095: the `section-cards` gate — Section schema, children rules, lowering by reference."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin, to_components
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.section import SECTION_SCHEMA, SectionComponent
from parrot.outputs.a2ui.models import Component

# FILL IN: gate_closed / gate_open fixtures with {"section-cards", "head-icon", "head-meta"}


def test_section_gated_component(gate_closed): ...       # FILL IN: ix.component_offered("Section") is False — AC6
def test_section_offered_when_open(gate_open): ...        # FILL IN — AC6
def test_children_rules(gate_open): ...                   # FILL IN: 0 / 9 children refused; nested Section → UNALLOWED_CHILD; dangling id — AC5
def test_section_meta_needs_source(gate_open): ...        # FILL IN — spec §2 (Section has no rows)
def test_lower_references_children(gate_open): ...        # FILL IN: Card > Column > [Text, ids]; to_components emits no copy — AC7
def test_to_components_passes_id_strings(): ...           # FILL IN: BasicNode(component="Column", children=["a", BasicNode(...)])
def test_every_allowed_child_lowers_with_its_id(gate_open): ...  # FILL IN: Chart/DataTable/KPICard lower to id=component.id — AC7
def test_section_strip_components(gate_open): ...         # FILL IN: unknown prop on Section repaired — spec S5
def test_section_has_no_events(): ...                     # FILL IN: no EVENT_REACTIONS entry for "Section" — AC8
```

### `packages/ai-parrot/tests/outputs/a2ui/test_catalog.py` (MODIFY)
```python
# APPEND (pattern of the existing surface tests in this file)
# FILL IN: a surface root → Section(children=[row, chart, table]) → Row(children=[k1, k2, k3] KPICards);
#   validates with the section-cards gate open; a dangling child id and a nested Section are reported — spec S10
```

### FILL IN checklist
- [ ] `section.py` SECTION_INSTRUCTIONS text
- [ ] `lower` icon metadata + where children ids live
- [ ] `_interactions.py` constant placement
- [ ] tests

---

## Acceptance Criteria

Covers: AC5, AC6, AC7, AC8

- [ ] Implementation complete per scope
- [ ] Validation Commands pass
- [ ] `ruff check` clean on the touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_section_cards.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_catalog.py -q`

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
9. **Close the task** with `parrot sdd task close TASK-6882 a2ui-catalog-section-cards verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6882
- Feature: a2ui-catalog-section-cards
- Implementation SHA: 534d79961b54fc3806eb1c35f9bede7f4cd4a6ef
- Closed at (UTC): 2026-12-29T21:31:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 209s · Tokens: n/a |
