# TASK-6794: EntryValidator: validate and sanitize the entries of an ARRAY

**Feature**: FEAT-1083 — Loop question — a group of questions that repeats inside a form
**Spec**: `sdd/specs/nav-11019-loop-question.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6790, TASK-6792
**Assigned-to**: unassigned

---

## Context

The server accepts any entry today: empty, with a required answer missing, or with text in a number. This task adds the component that checks them, without connecting it yet.

Implements spec §3 M4. Paths in the comments below are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/` unless they start with `tests/` (`packages/parrot-formdesigner/tests/`) or `wiki/`.

---

## Scope

**Ladder**: R7 · reuses `validate_field` (`services/validators.py:462`), `_coerce_value`, `_scalar_view` (`:939`) · est. 110 LOC

- Extract `FormValidator._sanitize_value` from `validate` without changing behaviour. Commit that first.
- Create `services/entry_validation.py`.
- Write the tests listed below.

**NOT in scope**: calling it from `FormValidator.validate`, computing `expected`, the trace (TASK-6795).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/entry_validation.py` | CREATE | `EntryValidator` |
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py` | MODIFY | Extract `_sanitize_value` |
| `packages/parrot-formdesigner/tests/unit/services/test_entry_validation.py` | CREATE | Tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `18af964415`. Names marked "created by" come from a dependency.

### Verified Imports
```python
from parrot_formdesigner.core import RepeatConfig  # created by TASK-6790
from parrot_formdesigner.services.rule_evaluator import RuleEvaluator, entry_scope  # entry_scope and resolve_entry created by TASK-6792
from parrot_formdesigner.services.validators import FormValidator, _resolve_localized  # verified: services/validators.py
```

### Existing Signatures to Use
```python
# services/validators.py
def _resolve_localized(value, locale) -> str | None
class FormValidator:
    async def validate_field(self, field, value, *, all_data=None, locale="en", auth_context=None, required=None, trace=None) -> list[str]  # line 462
    def _collect_nested_fields(self, field: FormField) -> list[FormField]      # line 1703; GROUP containers and children
    @classmethod
    def _scalar_view(cls, fields, data) -> dict[str, Any]                      # line 939
    def _coerce_value(self, value, field) -> Any                               # None means "nothing to store"
```

### Does NOT Exist
- ~~an "existing ARRAY recursive path"~~ — a comment in `validate_field` mentions it, but `_coerce_value` returns the list untouched
- ~~`FormValidator.validate_rows`~~
- ~~`FieldType.LOOP`~~ — a Loop is an ARRAY with `repeat`; no field type is added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/services/entry_validation.py",
      "action": "CREATE"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/services/test_entry_validation.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py#FormValidator.validate"
  ]
}
```

---

## Implementation Notes

`validate_field` stores the answer of a REMOTE_RESPONSE on the field object, which all entries share. Sanitize each answer right after validating it, and never validate entries concurrently.

---

## Implementation Blueprint

### Steps (in order)

1. Read the spec section of M4 and the files listed above; confirm each anchor with `grep -cF`.
2. Extract `FormValidator._sanitize_value` from `validate` without changing behaviour. Commit that first.
3. Create `services/entry_validation.py`.
4. Write the tests, and see each one fail without its change.
5. Run the validation commands, then `ruff check` on the files you touched. Do not reformat lines you did not change.

### `services/validators.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF '            if field_errors:' services/validators.py)
# REPLACE the `else:` branch of `            if field_errors:` in `validate` (verified: services/validators.py:390-419)
            else:
                value = self._sanitize_value(field, data.get(field.field_id))
                if value is not None:
                    sanitized[field.field_id] = value

# Add to FormValidator, right after `_seal`
    def _sanitize_value(self, field: FormField, raw: Any) -> Any | None:
        """Return the value to store for an answer that passed ``validate_field``; ``None`` means omit it.

        Call it right after validating ``raw``: a REMOTE_RESPONSE answer is read from the field itself.
        """
        # FILL IN: move the removed branches here, in the same order and with their comments: REMOTE_RESPONSE, REST,
        #          voice envelope, _coerce_value. `sanitized[...] = x` becomes `return x`.
```

**Why**: A pure move. The existing tests must pass before you write anything else.

### `services/entry_validation.py` — CREATE

```python
"""Validation of the entries of an ``ARRAY`` field (FEAT-1083)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from ..core.schema import FormField, FormSchema
from ..core.types import FieldType
from .auth_context import AuthContext
from .rule_evaluator import RuleEvaluator, entry_scope
from .validators import FormValidator, _resolve_localized


@dataclass
class EntriesResult:
    """Outcome for one ``ARRAY``.

    Attributes:
        errors: Messages keyed ``"sales"``, ``"sales[0].item"`` or ``"names[0]"`` (0-based).
        entries: Sanitized entries, same length and order as the input.
    """

    errors: dict[str, list[str]]
    entries: list[Any]


def has_validated_rows(field: FormField) -> bool:
    """Whether the rows of ``field`` are validated. A relational ``embed`` ARRAY belongs to its consumer."""
    return (
        field.field_type == FieldType.ARRAY
        and field.item_template is not None
        and not (field.relation is not None and field.relation.mode == "embed")
    )
```

**Why**: Leave `EntryValidator` for the next block; it goes in the same file.

### `services/entry_validation.py` — CREATE, continued: the class

```python
class EntryValidator:
    """Validates the rows of one ``ARRAY`` with the field checks of its ``FormValidator``."""

    def __init__(self, validator: FormValidator) -> None:
        """Use ``validator`` for every question of every entry."""
        self._validator = validator
        self._evaluator = RuleEvaluator()
        self.logger = logging.getLogger(__name__)

    async def validate(
        self,
        form: FormSchema,
        field: FormField,
        rows: list[Any],
        *,
        answers: dict[str, Any],
        visible: bool,
        expected: int | None,
        locale: str,
        auth_context: AuthContext | None,
        location_vars: dict[str, Any] | None,
        visit_context: dict[str, Any] | None,
    ) -> EntriesResult:
        """Check every entry. ``rows`` is client data: a malformed row is an error, never an exception.

        Args:
            form: The form that owns ``field``.
            field: The ``ARRAY``; see :func:`has_validated_rows`.
            rows: The submitted entries.
            answers: Root answers with voice envelopes already unwrapped.
            visible: Whether the ``ARRAY`` was displayed. If not, nothing in it is required.
            expected: Number of entries the driving question asks for; ``None`` when there is nothing to compare.
            locale: Locale of the messages.
            auth_context: Runtime auth context for REMOTE_RESPONSE questions.
            location_vars: Org-graph location variables for the rules.
            visit_context: Visit-level metadata for the rules.
        """
        label = _resolve_localized(field.label, locale) or field.field_id
        if expected is not None and expected != len(rows):
            message = f"{label}: {expected} entries expected, {len(rows)} received"
            return EntriesResult(errors={field.field_id: [message]}, entries=rows)

        template = field.item_template
        is_group = template.field_type == FieldType.GROUP
        questions = self._validator._collect_nested_fields(template) if is_group else [template]
        entry_name = self._entry_name(field, locale) or label
        errors: dict[str, list[str]] = {}
        entries: list[Any] = []
        for index, row in enumerate(rows):
            key, who = f"{field.field_id}[{index}]", f"{entry_name} {index + 1}"
            if is_group and not isinstance(row, dict):
                errors[key] = [f"{who} is not valid"]
                entries.append(row)
                continue
            values = row if is_group else {template.field_id: row}
            scope = self._validator._scalar_view(questions, entry_scope(questions, answers, values))
            state = await self._evaluator.resolve_entry(
                form, questions, scope, location_vars=location_vars, visit_context=visit_context
            )
            clean = dict(values)
            for question in questions:
                # FILL IN: validate_field(question, values.get(question.field_id), all_data=scope, ...) with
                #          required = state.required and state.visible and `visible` (AC4).
                #          Errors: key `f"{key}.{question.field_id}"` for a GROUP, `key` otherwise; every message
                #          prefixed with `f"{who}: "` (AC8).
                #          No errors: _sanitize_value at once; store it in `clean`, or drop the key when it is None.
                pass
            # FILL IN: append `clean` for a GROUP and `clean.get(template.field_id)` otherwise, so a blank row stays
            #          as None and positions never move.
        return EntriesResult(errors=errors, entries=entries)

    @staticmethod
    def _entry_name(field: FormField, locale: str) -> str | None:
        """Name of one entry: ``repeat.entry_label``, else the template's label."""
        own = _resolve_localized(field.repeat.entry_label, locale) if field.repeat is not None else None
        return own or _resolve_localized(field.item_template.label, locale)
```

**Why**: `clean` starts as a copy of the row, so keys the template does not declare survive; mark that line with `# shortcut: undeclared keys are kept and not reported in extra_data, upgrade when a form with policy "reject" needs it inside entries` (spec §7). `validators.py` must not import this module at the top: it would be a cycle.

### `tests/unit/services/test_entry_validation.py` — CREATE

```python
"""Validation of the entries of an ARRAY (FEAT-1083)."""

import pytest
from parrot_formdesigner.core import (
    ConditionOperator, DependencyRule, FieldCondition, FieldType, FormField, FormSchema, FormSection, RepeatConfig,
    resolve_rule_references,
)
from parrot_formdesigner.services.entry_validation import EntryValidator, has_validated_rows
from parrot_formdesigner.services.validators import FormValidator


@pytest.fixture
def loop_form() -> FormSchema:
    """sales_count drives sales; product_name is required and shown only when is_new is true."""
    # FILL IN: the example of spec §2 plus `is_new` (BOOLEAN) and `product_name` (TEXT). Resolve it before returning.


async def _check(form: FormSchema, rows: list, **overrides):
    """Run EntryValidator on the Loop of ``form``."""
    loop = next(f for f in form.iter_fields_recursive() if f.repeat is not None)
    options = {
        "answers": {}, "visible": True, "expected": None, "locale": "en",
        "auth_context": None, "location_vars": None, "visit_context": None,
    }
    return await EntryValidator(FormValidator()).validate(form, loop, rows, **{**options, **overrides})


# FILL IN: test_loop_required_and_types, test_loop_error_names_entry, test_loop_hidden_child_not_required,
#          test_loop_malformed_rows, test_loop_sanitized_rows, test_loop_photo_answer_kept, count mismatch message,
#          and has_validated_rows for a Loop, a plain ARRAY, an embed ARRAY and a TEXT (spec §4).
```

**Why**: Put the `import` names on one line each if the linter asks. The photo test sends a file envelope with `photo_uuid` and expects the same dictionary back.

### FILL IN checklist

- [ ] move into `_sanitize_value`
- [ ] per-question validation
- [ ] shape of the stored entry
- [ ] fixture and test bodies

---

## Acceptance Criteria

- [ ] `validate` behaves exactly as before in this task.
- [ ] A required or badly typed answer fails on its own key and the message names the entry (AC4, AC5, AC8).
- [ ] No malformed row raises.
- [ ] Every new test was seen failing without its change.
- [ ] No public symbol, file or dependency beyond the ones listed here.

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/services/test_entry_validation.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/services/test_validator_visibility.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/services/test_validators_rest.py -q`
- `pytest packages/parrot-formdesigner/tests/formdesigner/test_validator_envelope_any_type.py -q`

---

## Completion Note

Implemented: `_sanitize_value` extracted in its own commit (services and envelope tests green), then `services/entry_validation.py` (`EntriesResult`, `has_validated_rows`, `EntryValidator`). Not connected yet.

- Validation: `test_entry_validation.py`, `test_validator_visibility.py`, `test_validators_rest.py`, `test_validator_envelope_any_type.py` passed.
- Seen failing first: the module did not exist.
- Difference from the blueprint: a blank answer (`None`, blank string, `{}`) is omitted **before** `_sanitize_value`, and a `ValueError`/`TypeError` from it is reported on the answer's key. `_coerce_value("")` raises for NUMBER/INTEGER even after `validate_field` accepted the empty optional answer, and client rows must never raise. The root path still has that behaviour (not changed here).
- Shortcut (spec §7): undeclared keys inside an entry are kept and not reported in `extra_data`.
- Reuse: R7 — `validate_field`, `_sanitize_value`, `_scalar_view`, `_collect_nested_fields`, `resolve_entry`.
