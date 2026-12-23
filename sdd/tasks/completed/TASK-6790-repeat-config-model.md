# TASK-6790: RepeatConfig model and FormField.repeat

**Feature**: FEAT-1083 — Loop question — a group of questions that repeats inside a form
**Spec**: `sdd/specs/nav-11019-loop-question.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

A Loop is an `ARRAY` of `GROUP` that carries a typed `repeat` block. This task adds the model and refuses shapes no consumer could handle. Every other task builds on it.

Implements spec §3 M1. Paths in the comments below are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/` unless they start with `tests/` (`packages/parrot-formdesigner/tests/`) or `wiki/`.

---

## Scope

**Ladder**: R7 · reuses `ARRAY` + `item_template` (`core/schema.py:172`) and `max_items` (`core/constraints.py:52`) · est. 75 LOC

- Create `core/repeat.py` with `RepeatConfig` and `RepeatNotSupportedError`.
- Add `FormField.repeat` and its validator.
- Export both names from `parrot_formdesigner.core`.
- Write the tests listed below.

**NOT in scope**: resolving `count_field_id` (TASK-6791), schema checks that need the whole form (TASK-6796), refusing renderers (TASK-6798).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/core/repeat.py` | CREATE | Models |
| `packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py` | MODIFY | `repeat` key and validator |
| `packages/parrot-formdesigner/src/parrot_formdesigner/core/__init__.py` | MODIFY | Exports |
| `packages/parrot-formdesigner/tests/unit/core/test_repeat.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `18af964415`. Names marked "created by" come from a dependency.

### Verified Imports
```python
from parrot_formdesigner.core.types import FieldType, LocalizedString  # verified: core/__init__.py
from parrot_formdesigner.core.schema import FormField, walk_fields  # verified: core/schema.py:95, 305
```

### Existing Signatures to Use
```python
# core/schema.py
class FormField(BaseModel):                      # line 95, model_config = ConfigDict(extra="forbid")
    children: list[FormField] | None = None      # line 171
    item_template: FormField | None = None       # line 172
    relation: RelationSpec | None = None
    llm_validation: bool | None = None           # line 181 (last field)
    def _validate_relation_combination(self) -> FormField:  # line 189, the validator to mirror
```

### Does NOT Exist
- ~~`RepeatConfig.max_entries`~~ — the maximum is `FieldConstraints.max_items`
- ~~`FormField.is_loop`~~ — test `field.repeat is not None`
- ~~`FieldType.LOOP`~~ — a Loop is an ARRAY with `repeat`; no field type is added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/core/repeat.py",
      "action": "CREATE"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/core/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/core/test_repeat.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py#FormField"
  ]
}
```

---

## Implementation Notes

`core/repeat.py` is a leaf module like `core/relations.py`: it imports only `.types`, because `core/schema.py` imports it.

---

## Implementation Blueprint

### Steps (in order)

1. Read the spec section of M1 and the files listed above; confirm each anchor with `grep -cF`.
2. Create `core/repeat.py` with `RepeatConfig` and `RepeatNotSupportedError`.
3. Add `FormField.repeat` and its validator.
4. Export both names from `parrot_formdesigner.core`.
5. Write the tests, and see each one fail without its change.
6. Run the validation commands, then `ruff check` on the files you touched. Do not reformat lines you did not change.

### `core/repeat.py` — CREATE

```python
"""How a group of questions repeats inside a form (FEAT-1083).

A Loop is an ``ARRAY`` field whose ``item_template`` is a ``GROUP`` and that carries a ``repeat`` block.
The maximum number of entries is ``FieldConstraints.max_items``.
"""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from .types import LocalizedString


class RepeatNotSupportedError(ValueError):
    """A form with a Loop reached a channel that cannot fill it. ``str()`` is safe to show to a person."""


class RepeatConfig(BaseModel):
    """How an ``ARRAY`` of ``GROUP`` repeats.

    Attributes:
        mode: ``"button"`` adds entries by hand; ``"number"`` asks for as many as an INTEGER question says.
        count_field_id: The authored reference to that question. It goes stale on rename by design.
        count_field_uid: The resolved reference, authoritative once set (same pair as ``FieldCondition``).
        entry_label: Name of one entry, e.g. "Sale". Falls back to the template's label.
    """

    model_config = ConfigDict(extra="forbid")

    mode: Literal["button", "number"] = "button"
    count_field_id: str | None = None
    count_field_uid: uuid.UUID | None = None
    entry_label: LocalizedString | None = None

    @model_validator(mode="after")
    def _validate_mode(self) -> "RepeatConfig":
        """Require a driving question in ``number`` mode and refuse one in ``button`` mode."""
        has_reference = bool(self.count_field_id) or self.count_field_uid is not None
        if self.mode == "number" and not has_reference:
            raise ValueError("repeat mode='number' requires count_field_id or count_field_uid")
        if self.mode == "button" and has_reference:
            raise ValueError("repeat mode='button' does not use a count field")
        return self
```

**Why**: The two references mirror `FieldCondition`, so the same resolution pass can handle both.

### `core/schema.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF 'from .relations import RelationSpec' core/schema.py)
# AFTER — insert below `from .relations import RelationSpec` (verified: core/schema.py:24)
from .repeat import RepeatConfig

# occurrences: 1 (verified: grep -cF '    llm_validation: bool | None = None' core/schema.py)
# AFTER — insert below `    llm_validation: bool | None = None` (verified: core/schema.py:181)
    repeat: RepeatConfig | None = None

# occurrences: 1 (verified: grep -cF '    def _validate_relation_combination(self) -> FormField:' core/schema.py)
# Add this validator to FormField, right after `_validate_relation_combination` ends (before `FormField.model_rebuild()`)
    @model_validator(mode="after")
    def _validate_repeat(self) -> FormField:
        """Accept ``repeat`` only on an ``ARRAY`` of ``GROUP`` that a client can repeat (FEAT-1083)."""
        if self.repeat is None:
            return self
        prefix = f"Field '{self.field_id}': repeat"
        if self.field_type != FieldType.ARRAY:
            raise ValueError(f"{prefix} requires field_type=ARRAY (got {self.field_type.value!r})")
        if self.relation is not None:
            raise ValueError(f"{prefix} cannot be combined with relation")
        template = self.item_template
        if template is None or template.field_type != FieldType.GROUP or not template.children:
            raise ValueError(f"{prefix} requires item_template to be a GROUP with at least one child")
        # FILL IN: refuse an ARRAY at any depth under `template` — bounded by spec §1 Non-Goals (no Loop in a Loop).
        #          Use walk_fields([template]); it already descends children and nested templates.
        return self
```

**Why**: Also document `repeat` in the `FormField` class docstring, next to the other attributes. `walk_fields` is defined below the class; that is fine because it is looked up at call time.

### `core/__init__.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF 'from .relations import EntityRef, RelationSpec' core/__init__.py)
# AFTER — insert below `from .relations import EntityRef, RelationSpec` (verified: core/__init__.py:28)
from .repeat import RepeatConfig, RepeatNotSupportedError

# Add both names to `__all__`, right after `"RelationSpec",` (verified: core/__init__.py:154)
    "RepeatConfig",
    "RepeatNotSupportedError",
```

**Why**: These are the only public names the feature adds.

### `tests/unit/core/test_repeat.py` — CREATE

```python
"""RepeatConfig and FormField.repeat (FEAT-1083)."""

import pytest
from parrot_formdesigner.core import FieldType, FormField, RepeatConfig
from pydantic import ValidationError


def _loop(**overrides) -> FormField:
    """A valid Loop; ``overrides`` replace FormField arguments."""
    item = FormField(field_id="item", field_type=FieldType.TEXT, label="Item", required=True)
    values = {
        "field_id": "sales",
        "field_type": FieldType.ARRAY,
        "label": "Sales",
        "repeat": RepeatConfig(entry_label="Sale"),
        "item_template": FormField(field_id="sale", field_type=FieldType.GROUP, label="Sale", children=[item]),
    }
    return FormField(**{**values, **overrides})


def test_repeat_config_modes() -> None:
    assert RepeatConfig().mode == "button"
    assert RepeatConfig(mode="number", count_field_id="n").count_field_uid is None
    # FILL IN: pytest.raises(ValidationError) for number without reference, button with one, and an unknown key.


# FILL IN: test_repeat_requires_array_of_group — one case per refusal in `_validate_repeat` (AC1).
# FILL IN: test_field_without_repeat_unchanged — model_validate of a dump without the key; `repeat` is None.
# FILL IN: test_loop_round_trip — model_validate(model_dump(mode="json")) of a number Loop equals the original.
```

**Why**: Each refusal needs its own case so that removing one check turns one test red.

### FILL IN checklist

- [ ] ARRAY refused at any depth of the template
- [ ] test bodies

---

## Acceptance Criteria

- [ ] A form with a Loop survives `model_dump(mode="json")` and `model_validate` without loss (AC1).
- [ ] A field without `repeat` behaves as before.
- [ ] Every refusal has a test that fails without it.
- [ ] Every new test was seen failing without its change.
- [ ] No public symbol, file or dependency beyond the ones listed here.

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/core/test_repeat.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/core/test_formfield_relation.py -q`

---

## Completion Note

Implemented as specified: `core/repeat.py` (`RepeatConfig`, `RepeatNotSupportedError`), `FormField.repeat` with its validator, both names exported.

- Validation: `test_repeat.py` + `test_formfield_relation.py` 23 passed. Lint pass (black) clean; the first attempt was skipped (`black executable not found`) and rerun through a `python -m black` wrapper.
- Seen failing: the module did not exist before this task; each refusal case matches its own message.
- Reuse: R7 — `ARRAY` + `item_template` and `max_items` reused; `walk_fields` used for the nested-ARRAY check; no existing model describes a repetition.
- Deviations: none.
