# TASK-6795: Validate the entries in FormValidator.validate

**Feature**: FEAT-1083 — Loop question — a group of questions that repeats inside a form
**Spec**: `sdd/specs/nav-11019-loop-question.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6791, TASK-6793, TASK-6794
**Assigned-to**: unassigned

---

## Context

This task connects `EntryValidator` to every submission. It covers Loops and, as approved by the product owner, plain `ARRAY` fields. Relational `embed` arrays stay as they are.

Implements spec §3 M4. Paths in the comments below are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/` unless they start with `tests/` (`packages/parrot-formdesigner/tests/`) or `wiki/`.

---

## Scope

**Ladder**: R7 (part of M4) · reuses `EntryValidator` and `find_count_field` · est. 70 LOC

- Validate the rows after the `ARRAY` passes its own checks.
- Compare the number of entries with the driving question.
- Apply the `required` rules of a Loop.
- Record `field.entries` in the trace.
- Write the tests listed below.

**NOT in scope**: schema checks (TASK-6796).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py` | MODIFY | Connect the entries |
| `packages/parrot-formdesigner/tests/unit/services/test_entry_validation.py` | MODIFY | Tests through `validate` |
| `packages/parrot-formdesigner/tests/unit/services/test_validator_relation.py` | MODIFY | embed rows untouched |
| `packages/parrot-formdesigner/tests/unit/services/test_validator_trace_fields.py` | MODIFY | Trace tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `18af964415`. Names marked "created by" come from a dependency.

### Verified Imports
```python
from parrot_formdesigner.core.audit_trail import CheckId, CheckOutcome, SkipReason  # verified: services/validators.py:22; FIELD_ENTRIES created by TASK-6793
from parrot_formdesigner.core.resolution import find_count_field  # created by TASK-6791
from parrot_formdesigner.services.entry_validation import EntriesResult, EntryValidator, has_validated_rows  # created by TASK-6794
```

### Existing Signatures to Use
```python
# services/validators.py
class FormValidator:
    async def validate(self, form, data, *, locale, auth_context, location_vars, visit_context, trace) -> ValidationResult  # line 275
    def _sanitize_value(self, field, raw) -> Any | None                        # created by TASK-6794
    def _is_evidence_envelope_value(cls, field, value) -> bool
    def _coerce_value(self, value, field) -> Any                               # wraps a scalar in a list for ARRAY (line 1089)
# services/validation_trace.py — ValidationTraceCollector
    def record(self, field_id, check, outcome, *, bound=None, skip_reason=None, message=None) -> None
# services/rule_evaluator.py — RuleResolution: visible, required (dicts by field_id)
```

### Does NOT Exist
- ~~template children in `_collect_fields`~~ — `_collect_nested_fields` excludes them on purpose; do not add them
- ~~`FieldType.LOOP`~~ — a Loop is an ARRAY with `repeat`; no field type is added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/services/test_entry_validation.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/services/test_validator_relation.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/services/test_validator_trace_fields.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py#FormValidator.validate"
  ]
}
```

---

## Implementation Notes

Import `entry_validation` inside the methods, as `validate` already does with `RuleEvaluator`: a top import is a cycle.

---

## Implementation Blueprint

### Steps (in order)

1. Read the spec section of M4 and the files listed above; confirm each anchor with `grep -cF`.
2. Validate the rows after the `ARRAY` passes its own checks.
3. Compare the number of entries with the driving question.
4. Apply the `required` rules of a Loop.
5. Record `field.entries` in the trace.
6. Write the tests, and see each one fail without its change.
7. Run the validation commands, then `ruff check` on the files you touched. Do not reformat lines you did not change.

### `services/validators.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF '            field_errors = await self.validate_field(' services/validators.py)
# In the loop of `validate` that contains that line (`# Validate each field`):
#  1. right after `visible = ...` add
            raw = data.get(field.field_id)
            if field.repeat is not None:
                # The number decides in "number" mode, and 0 is a valid answer.
                effective_required = effective_required and field.repeat.mode == "button"
                if effective_required and raw == []:
                    raw = None
#  2. pass `raw` to validate_field instead of `data.get(field.field_id)`, but only when the shape is right:
            field_errors = self._loop_shape_errors(field, raw, locale) or await self.validate_field(...)  # same arguments
#  3. before `            if field_errors:` (one occurrence) add
            entries = None
            if not field_errors:
                entries = await self._validate_entries(
                    form, field, scalar_data, resolution, visible=visible, locale=locale, auth_context=auth_context,
                    location_vars=location_vars, visit_context=visit_context, trace=trace,
                )
            elif trace is not None:
                self._skip_entries(field, trace, SkipReason.EARLY_RETURN)
#  4. add between the `if` and the `else` branches
            elif entries is not None and entries.errors:
                errors.update(entries.errors)
            elif entries is not None and not self._is_evidence_envelope_value(field, raw):
                sanitized[field.field_id] = entries.entries

# New methods, after `_sanitize_value`
    @staticmethod
    def _loop_shape_errors(field: FormField, raw: Any, locale: str) -> list[str]:
        """A Loop only accepts a list. A plain ARRAY keeps wrapping a single value."""
        if field.repeat is None or raw is None or isinstance(raw, list):
            return []
        return [f"{_resolve_localized(field.label, locale) or field.field_id} must be a list of entries"]

    def _expected_entries(
        self, form: FormSchema, field: FormField, answers: dict[str, Any], resolution: "RuleResolution"
    ) -> int | None:
        """How many entries the driving question asks for; ``None`` when there is nothing to compare."""
        driver = find_count_field(form, field)
        # FILL IN: None when there is no driver or when the Loop or the driver is hidden (resolution.visible.get(id, True)).
        #          0 when the driver is unanswered (None or blank). Otherwise int from _coerce_value; None when it raises
        #          ValueError or TypeError, because the driver already reports that error (AC7).

    async def _validate_entries(self, form, field, answers, resolution, *, visible, locale, auth_context,
                                location_vars, visit_context, trace) -> "EntriesResult | None":
        """Validate the rows of ``field``; ``None`` when it has no rows to validate."""
        from .entry_validation import EntryValidator, has_validated_rows  # noqa: PLC0415 — import cycle

        if not has_validated_rows(field):
            return None
        value = answers.get(field.field_id)
        expected = self._expected_entries(form, field, answers, resolution)
        is_blank = value is None or (isinstance(value, str) and not value.strip())
        if is_blank and not expected:
            self._skip_entries(field, trace, SkipReason.EMPTY_OPTIONAL)
            return None
        rows = [] if is_blank else self._coerce_value(value, field)
        # FILL IN: result = await EntryValidator(self).validate(...); when `trace` is given record
        #          CheckId.FIELD_ENTRIES as FAIL with the first message, or PASS. Return result.

    @staticmethod
    def _skip_entries(field: FormField, trace: ValidationTraceCollector | None, reason: SkipReason) -> None:
        """Record that the rows were not reached."""
        # FILL IN: record FIELD_ENTRIES as SKIP with `reason`, only when `trace` is given and has_validated_rows(field).
```

**Why**: Write full type hints on `_validate_entries` (they are shortened here); put `RuleResolution` and `EntriesResult` under `TYPE_CHECKING`. `find_count_field` can be a top import: `core` never imports `services`. `record_resolution` must receive the adjusted `effective_required`, so do step 1 before it. A voice envelope on a plain `ARRAY` has its rows checked but is stored by `_sanitize_value`, as today.

### tests — MODIFY

```python
# tests/unit/services/test_entry_validation.py — append tests that call FormValidator().validate(form, data)
# FILL IN: test_loop_count_mismatch (3 vs 1, 0 vs none, unanswered vs none, hidden driver, hidden Loop, driver answered
#          by voice), test_loop_required_button_mode, a string instead of a list, test_loop_max_items_skips_rows,
#          test_plain_array_rows_validated (names[0]), a plain ARRAY with a single value still wrapped in a list.
# tests/unit/services/test_validator_relation.py — append
# FILL IN: test_embed_relation_rows_untouched — a bad row in an embed ARRAY validates and is stored unchanged (AC12).
# tests/unit/services/test_validator_trace_fields.py — append
# FILL IN: test_trace_field_entries — PASS, FAIL with the first message, SKIP after max_items, SKIP when empty.
```

**Why**: Check that reverting each FILL IN turns at least one test red.

### FILL IN checklist

- [ ] `_expected_entries`
- [ ] call and trace in `_validate_entries`
- [ ] `_skip_entries`
- [ ] test bodies

---

## Acceptance Criteria

- [ ] A wrong entry blocks the submission (AC4, AC5).
- [ ] A number that does not match is rejected with both numbers (AC7).
- [ ] Relational arrays behave as today (AC12).
- [ ] Every new test was seen failing without its change.
- [ ] No public symbol, file or dependency beyond the ones listed here.

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/services/test_entry_validation.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/services/test_validator_relation.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/services/test_validator_trace_fields.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/services/test_validator_extra_data.py -q`
- `pytest packages/parrot-formdesigner/tests/integration/test_relational_forms.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/test_submission_mapper.py -q`

---

## Completion Note

Implemented as specified: rows of an ARRAY are validated after the field's own checks, count compared with the driving question, Loop `required` rules, `field.entries` in the trace.

- Validation: services tests, `test_relational_forms.py`, `test_submission_mapper.py`, `tests/formdesigner` and `tests/unit/core` passed (1952). Lint pass clean.
- Seen failing first: 16 of the new tests; the rest of the new cases are guards for behaviour that must not change.
- **Behaviour change (approved in the spec):** plain `ARRAY` rows are validated now.
- Open product point: the count uses the same coercion as the stored driving answer, so a JSON float `2.7` on the INTEGER question is read (and stored) as 2.
