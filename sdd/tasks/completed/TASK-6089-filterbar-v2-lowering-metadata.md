# TASK-6089: FilterBar v2 lowering — control, descriptor and bar metadata (M1 lowering)

**Feature**: FEAT-967 — A2UI FilterBar catalog gate (`filterbar-v2`)
**Spec**: `sdd/specs/a2ui-filterbar-catalog-gate.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6088
**Assigned-to**: unassigned

---

## Context

The HTML renderers (TASK-6094/6095) never see the agent's FilterBar: they see the lowered Basic tree (a `Row`
with `parrot_variant: "filter-bar"` and one `ChoicePicker` per filter). Today the lowering throws away everything
a v2 descriptor adds, so a renderer cannot tell a derived option list (`optionsFrom: {}`) from an empty literal
list, nor a scoped bar from a global one. This task preserves the v2 descriptor and the opted-in bar props as
internal lowering metadata, and fixes pre-selection per control. Wholly legacy bars lower **byte-identically**
(golden `tests/outputs/a2ui/golden/filterbar_lowered.json`). Spec §2 *HTML renderers* (first two paragraphs), §3
Module 1 skeleton for `_lower_filter`, AC4.

---

## Scope

**Ladder**: M1 — R7 · reuses `_lower_filter` (`filterbar.py:83`), `FilterBarComponent.lower` (`:134`) · est. ~170 LOC (shared with TASK-6088)

- Extend `_lower_filter` with keyword-only `control`, `default`, `descriptor` (all default `None`).
- For a filter with a `control`: add `parrot_filter_control: <control>` and `parrot_filter_descriptor: <deep copy of the filter dict>` to its extensions; a `toggle` lowers to one option `{label, value}` (from the descriptor's `label`/`value`) that is selected **only** when `default is True`; every other explicit v2 control starts with `value: []`. The legacy single-option pre-select rule applies only to filters without `control`.
- A filter **without** `control` but with `optionsFrom`/`boundsFrom`/`default` (opted-in through those keys) also carries `parrot_filter_descriptor` (so `optionsFrom: {}` survives); it keeps the legacy pre-select rule.
- In `FilterBarComponent.lower`, when the bar is opted in (spec §2 rule: any filter has `control` or uses `optionsFrom`/`boundsFrom`/`default`, or the bar sets `cascade`/`collapsible`/`targets`; `summary` alone is not a trigger), add `parrot_filterbar_props`: a deep copy of whichever of `cascade`, `collapsible`, `targets`, `summary` are present.
- Append the lowering test to `test_filterbar_gate.py`.

**NOT in scope**: resolving source rows (the lowering never fills `options` from data — spec Non-Goals); renderer behaviour (TASK-6094/6095); validation (TASK-6090–6092). `_is_opted_in` in `_conformance.py` is TASK-6091's; this task uses a private helper in `filterbar.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/filterbar.py` | MODIFY | `_lower_filter` keywords; `lower()` passes them and adds `parrot_filterbar_props` |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py` | MODIFY | `test_lowering_legacy_unchanged_and_control_extension` |

---

## Codebase Contract (Anti-Hallucination)

Re-verified on `origin/dev` @ `b099654e9f`. `C=` `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree   # verified: C/parrot/filterbar.py:26
from parrot.outputs.a2ui.models import Component                   # verified: C/parrot/filterbar.py:27
import copy                                                         # stdlib (not yet imported in filterbar.py — add it)
from parrot.outputs.a2ui.catalog.parrot.filterbar import FILTERBAR_V2_BAR_PROPS  # created by TASK-6088
```

### Existing Signatures to Use
```python
# C/parrot/filterbar.py (line numbers as on origin/dev; TASK-6088 moves the schema block above, so re-grep)
def _lower_filter(*, column: str, label: str, options: list[dict[str, Any]], multiple: bool, node_id: str,
                  param: dict[str, Any] | None = None) -> BasicNode:                  # :83
    value = [choice_options[0]["value"]] if len(choice_options) == 1 else []         # :112 (legacy pre-select)
    extensions: dict[str, Any] = {"parrot_role": "filter", "parrot_filter_column": column}   # :113
class FilterBarComponent:                                                            # :127
    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:  # :134
        param=f.get("param"),                                                        # :145
        metadata={"extensions": {"parrot_variant": "filter-bar"}},                    # :154
```
Golden: `packages/ai-parrot/tests/outputs/a2ui/golden/filterbar_lowered.json` (checked by `tests/outputs/a2ui/test_components_filterbar.py`).

### Does NOT Exist
- ~~`parrot_filter_control`, `parrot_filter_descriptor`, `parrot_filterbar_props`~~ — created here (internal lowering metadata, not agent-authored props).
- ~~`_is_opted_in` in `filterbar.py`~~ — add a private `_bar_opted_in`; the conformance one (TASK-6091) lives in `_conformance.py`.
- ~~Server-side option resolution~~ in the lowering — never.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/filterbar.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/filterbar.py#_lower_filter",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/filterbar.py#FilterBarComponent.lower"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- With `control`, `default` and `descriptor` all `None`, `_lower_filter` returns exactly today's node (no new keys) — the legacy golden must not change (AC4).
- Deep-copy the descriptor and the bar props (`copy.deepcopy`) — the renderer must not alias agent input.
- Never infer "derived" from an empty `options` list: presence of `optionsFrom` in the preserved descriptor is the only signal (spec §2).
- The lowering is not gated by `filterbar-v2`: a closed gate means the strip (TASK-6090) already removed v2 keys before lowering on LLM paths; trusted emitters get faithful metadata either way.

---

## Implementation Blueprint

### Steps (in order)
1. Add `import copy` and the `FILTERBAR_V2_BAR_PROPS` reference; add `_V2_FILTER_KEYS` (private) — *why*: one place says what makes a filter opted in.
2. Extend `_lower_filter` — *why*: the per-filter metadata and the toggle/pre-select rules belong to the filter lowering.
3. Extend `lower()` — *why*: bar props are a property of the Row.
4. Add the test; run the Validation Commands.

### `catalog/parrot/filterbar.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _lower_filter(' C/parrot/filterbar.py)
_V2_FILTER_KEYS: Final[tuple[str, ...]] = ("control", "optionsFrom", "boundsFrom", "default")


def _bar_opted_in(props: dict[str, Any]) -> bool:
    """Spec §2 opted-in rule (FEAT-1078): a v2 filter key, or `cascade`/`collapsible`/`targets` on the bar."""
    filters = props.get("filters") if isinstance(props.get("filters"), list) else []
    if any(isinstance(f, dict) and any(k in f for k in _V2_FILTER_KEYS) for f in filters):
        return True
    return any(k in props for k in ("cascade", "collapsible", "targets"))


def _lower_filter(
    *,
    column: str,
    label: str,
    options: list[dict[str, Any]],
    multiple: bool,
    node_id: str,
    param: dict[str, Any] | None = None,
    control: str | None = None,
    default: Any = None,
    descriptor: Mapping[str, Any] | None = None,
) -> BasicNode:
    """Lower one declared filter to a ``ChoicePicker`` primitive.

    Args:
        (existing args unchanged)
        control: The v2 ``control``; ``None`` for a legacy filter.
        default: The descriptor's ``default`` (a toggle is selected only when it is ``True``).
        descriptor: The filter dict, preserved as ``parrot_filter_descriptor`` when it carries any v2 key.

    Returns:
        A ``ChoicePicker`` node; byte-identical to the legacy lowering when the three new args are ``None``.
    """
    # FILL IN: choice_options — for control == "toggle": [{"label": label, "value": str(descriptor["value"])}]
    #   (value read type-safely; missing → ""); otherwise today's comprehension over `options`.
    # FILL IN: value — control None: today's rule (:112); toggle: [option value] iff default is True; else [].
    extensions: dict[str, Any] = {"parrot_role": "filter", "parrot_filter_column": column}
    # (keep today's parrot_param block unchanged)
    if control is not None:
        extensions["parrot_filter_control"] = control
    if descriptor is not None:
        extensions["parrot_filter_descriptor"] = copy.deepcopy(dict(descriptor))
    # FILL IN: return BasicNode(... exactly as today ...)
```
```python
# occurrences: 1 (verified: grep -c 'param=f.get("param"),' C/parrot/filterbar.py) — in lower(), below :145
                control=f.get("control") if isinstance(f.get("control"), str) else None,
                default=f.get("default"),
                descriptor=f if any(k in f for k in _V2_FILTER_KEYS) else None,
# occurrences: 1 (verified: grep -c 'metadata={"extensions": {"parrot_variant": "filter-bar"}},' C/parrot/filterbar.py) — :154
# FILL IN: build `bar_ext = {"parrot_variant": "filter-bar"}`; when _bar_opted_in(props), add
#   bar_ext["parrot_filterbar_props"] = copy.deepcopy({k: props[k] for k in FILTERBAR_V2_BAR_PROPS if k in props});
#   pass metadata={"extensions": bar_ext}. A legacy bar keeps exactly {"parrot_variant": "filter-bar"}.
```
Also add `Mapping` to the typing import (`from collections.abc import Mapping`).

**Why**: renderers decide implement/degrade from these three keys only (spec §2); the legacy shape is the
compatibility contract for every existing surface.

### FILL IN checklist
- [ ] toggle option and selection; bounded by AC4 ("not selected unless `default: true`").
- [ ] legacy pre-select only when `control is None`; bounded by the golden `filterbar_lowered.json`.
- [ ] `parrot_filterbar_props` only for opted-in bars; `summary` alone does not opt in (spec §2).
- [ ] test body.

---

## Acceptance Criteria

- [ ] AC4: wholly legacy bars lower byte-identically (`test_components_filterbar.py` golden passes unchanged); v2 descriptors and opted-in bar props are deep-copied into extensions alongside `parrot_filter_control`; `optionsFrom: {}` is distinguishable from `options: []`; a toggle is unselected unless `default: true`; other explicit v2 controls start with `value: []`.
- [ ] `ruff check` clean on `filterbar.py`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py::test_lowering_legacy_unchanged_and_control_extension -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_components_filterbar.py packages/ai-parrot/tests/outputs/a2ui/test_filterbar_parrot_param.py -q`

---

## Test Specification

```python
# append to packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py
from parrot.outputs.a2ui.catalog import get_component
from parrot.outputs.a2ui.models import Component


def _lower(**props):
    comp = Component.model_validate({"id": "fb", "component": "FilterBar", **props})
    return get_component("FilterBar").component_cls().lower(comp, {})


def test_lowering_legacy_unchanged_and_control_extension():
    # FILL IN: (1) legacy bar → no parrot_filter_* / parrot_filterbar_props keys, single option pre-selected;
    # (2) select with literal options → parrot_filter_control == "select", value == [] even with one option;
    # (3) select with optionsFrom {} → descriptor["optionsFrom"] == {} and options == [];
    # (4) toggle → one option, unselected; toggle default True → selected;
    # (5) bar with targets [] → parrot_filterbar_props == {"targets": []}; summary False alone → no props key;
    # (6) mutate the input descriptor after lowering → node metadata unchanged (deep copy).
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
7. Close with `parrot sdd task close TASK-6089 a2ui-filterbar-catalog-gate verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-04
**Notes**: Lowering preserves v2 descriptor/control/bar props; legacy golden unchanged; 56 tests pass.

**Deviations from spec**: none
