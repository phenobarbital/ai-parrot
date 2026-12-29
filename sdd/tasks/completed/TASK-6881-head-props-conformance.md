# TASK-6881: Head props conformance: icon names, meta placeholders and source

**Feature**: FEAT-1095 — A2UI catalog — section cards, head icon and note, ledger share total, split click
**Spec**: `sdd/specs/a2ui-catalog-section-cards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6880
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 1 (part 2 of 2): soft conformance for the head props — drop them while closed, validate icon names and `meta` templates/sources when open.

---

## Scope

**Ladder**: R7 · reuses _check_category_tiles pattern (_conformance.py:550), _drop_nested (_conformance.py:376) · est. ~45 LOC

- Add `_check_head_props(comp, findings)` to `_conformance.py` per the spec skeleton and call it for Chart, DataTable and InfoCard in the per-component dispatch (Section is wired by TASK-6882).
- Extend `test_head_props.py` with the conformance cases.

**NOT in scope**: Section wiring (TASK-6882); the renderer's null/format rules (navigator-svelte spec).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | _check_head_props + dispatch |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_head_props.py` | MODIFY | conformance tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified on `dev` @ `9bdc210d13` (2026-12-29). Paths are repo-relative.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py:60
from parrot.outputs.a2ui.catalog.parrot._head import HEAD_PLACEHOLDERS  # created by TASK-6880
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:9
from parrot.outputs.a2ui.catalog._model import clear_model_cache  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:10
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:11
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:12
from parrot.outputs.a2ui.models import Component  # verified: packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py:14
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py
def _drop_nested(comp: dict[str, Any], holder: dict[str, Any], key: str, code: str, why: str, path: str, findings: list[_Finding]) -> None:  # :376
_ICON_NAME_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9-]+:[a-z0-9-]+$")  # :535
def _check_category_tiles(comp: dict[str, Any], findings: list[_Finding]) -> None:  # :550
#   :803-808 dispatch:  elif name == "Chart": ... _check_thermometer_targets(comp, findings); _check_category_tiles(comp, findings)
#   :797  elif name == "DataTable": _check_column_date_format(comp, findings) ...
INVALID_PROP_VALUE  # imported from catalog.base at the top of _conformance.py
```

### Does NOT Exist
- ~~a renderer-side null rule in the catalog~~ — the catalog only validates shape; null handling is the renderer's.
- ~~`_check_head_props` for KPICard~~ — KPICard is not a head-prop component.
- ~~validating `aggregate.source` against the surface here~~ — `_check_head_props` sees one component; checking that the id exists needs the surface pass: FILL IN decision below.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_head_props.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_category_tiles"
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
1. Add `_check_head_props` right after `_check_category_tiles` — *why*: same soft-finding pattern (never raise).
2. Call it in the dispatch for Chart, DataTable and InfoCard — *why*: those three carry the props in this task; Section joins in TASK-6882.
3. Write the conformance tests — *why*: AC3 cases.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _check_category_tiles(comp: dict[str, Any], findings: list[_Finding]) -> None:' _conformance.py)
# BEFORE — insert above `def _check_category_tiles(comp: dict[str, Any], findings: list[_Finding]) -> None:` (verified: _conformance.py:550)
_PLACEHOLDER_RE: Final[re.Pattern[str]] = re.compile(r"\{([^{}]*)\}")


def _check_head_props(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-1095: head `icon` / `meta`. Closed gates drop them; open gates validate them. Soft findings only."""
    for key, gate in (("icon", _ix.HEAD_ICON), ("meta", _ix.HEAD_META)):
        if key in comp and not _ix._gate_open(gate):
            _drop_nested(comp, comp, key, INVALID_PROP_VALUE, f"{key} needs the {gate} gate", key, findings)
    icon = comp.get("icon")
    if "icon" in comp and not (isinstance(icon, str) and _ICON_NAME_RE.match(icon)):
        _drop_nested(comp, comp, "icon", INVALID_PROP_VALUE, "icon must be '<prefix>:<name>'", "icon", findings)
    meta = comp.get("meta")
    if "meta" not in comp:
        return
    # FILL IN: drop `meta` (one finding) when: it is not a dict; template missing, not a str or > 40 chars;
    #   a placeholder (via _PLACEHOLDER_RE) not in HEAD_PLACEHOLDERS; "{value}" used without `aggregate`;
    #   comp["component"] == "Section" and the aggregate has no `source` — bounded by AC3 and spec §2 Head props
```
```python
# Dispatch (verified: _conformance.py:797-808) — add one call in the DataTable and Chart branches and a new InfoCard branch:
#   elif name == "DataTable": ... _check_head_props(comp, findings)
#   elif name == "Chart":     ... _check_head_props(comp, findings)
#   elif name == "InfoCard":  _check_head_props(comp, findings)
# FILL IN: place the InfoCard branch so it does not shadow an existing `name == "InfoCard"` branch (grep first)
```
**Why**: keeps closed-gate drops and open-gate validation in one function, like `_check_category_tiles`. `source` existence on the surface: FILL IN — if the surface pass (`validate_components`) already resolves `KPICard.aggregate.source`, reuse that path for `meta.aggregate.source`; otherwise accept any non-empty id or a value starting with '/' and leave existence to the renderer (document the choice in the Completion Note).

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_head_props.py` (MODIFY)
```python
# APPEND
LLM = ProducerOrigin.LLM


def _strip(component: str, **props):
    # FILL IN: build Component.model_validate({"id": "x", "component": component, ...minimal required props, **props})
    #   and return strip_unknown_props([...], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID) — pattern of
    #   test_category_tiles.py:34-38
    ...


def test_bad_icon_dropped(gate_open): ...          # FILL IN — AC3
def test_meta_unknown_placeholder_dropped(gate_open): ...  # FILL IN — AC3
def test_meta_value_without_aggregate_dropped(gate_open): ...  # FILL IN — AC3
def test_meta_template_too_long_dropped(gate_open): ...  # FILL IN — AC3
def test_meta_examples_kept(gate_open): ...         # FILL IN: "{value} stores" + {column: stores, fn: sum}; "Top {shown} of {value}" — AC1
def test_closed_gates_drop_props(gate_closed): ...  # FILL IN — AC2
```

### FILL IN checklist
- [ ] `_check_head_props` meta rules — AC3
- [ ] dispatch placement for InfoCard
- [ ] source-existence decision (note it)
- [ ] test bodies

---

## Acceptance Criteria

Covers: AC2, AC3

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
9. **Close the task** with `parrot sdd task close TASK-6881 a2ui-catalog-section-cards verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6881
- Feature: a2ui-catalog-section-cards
- Implementation SHA: d5cf3e805a56bdce20a959216a2d56ee8956fda6
- Closed at (UTC): 2026-12-29T21:24:36+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
