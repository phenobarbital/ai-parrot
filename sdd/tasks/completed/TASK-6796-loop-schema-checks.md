# TASK-6796: Refuse a Loop that cannot work in check_schema

**Feature**: FEAT-1083 — Loop question — a group of questions that repeats inside a form
**Spec**: `sdd/specs/nav-11019-loop-question.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6791, TASK-6795
**Assigned-to**: unassigned

---

## Context

`validate_rules` and the cycle search skip the children of a template. A Loop with a bad driver or a rule that cannot be evaluated must be refused when the form is checked, not discovered by a rep.

Implements spec §3 M5. Paths in the comments below are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/` unless they start with `tests/` (`packages/parrot-formdesigner/tests/`) or `wiki/`.

---

## Scope

**Ladder**: R7 · reuses `validate_rules` (`services/validators.py:1794`) and `_detect_circular_dependencies` (`:1975`) · est. 85 LOC

- Extract `_field_rule_errors` and `_cycle_errors` without changing any message. Commit that first.
- Add `_validate_repeat_rules` and call it for each Loop.
- Look for cycles that include a child of a Loop.
- Refuse a Loop inside the template of a plain `ARRAY`.
- Write the tests listed below.

**NOT in scope**: checking the children of an `ARRAY` without `repeat`: a rule error blocks every submission of a form, so existing forms must not get new ones.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py` | MODIFY | Schema checks |
| `packages/parrot-formdesigner/tests/unit/services/test_rule_validation.py` | MODIFY | Tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `18af964415`. Names marked "created by" come from a dependency.

### Verified Imports
```python
from parrot_formdesigner.core.resolution import find_count_field  # created by TASK-6791
from parrot_formdesigner.services import FormValidator  # verified: services/__init__.py
```

### Existing Signatures to Use
```python
# services/validators.py
class FormValidator:
    def validate_rules(self, form: FormSchema) -> list[str]                    # line 1794; loop body per field to extract
    def _validate_operation(self, op, owner_fid, field_map, field_order, owner_pos) -> list[str]
    def check_schema(self, form: FormSchema) -> list[str]                      # cycles + validate_rules
    def _detect_circular_dependencies(self, form: FormSchema) -> list[str]     # line 1975
    def _collect_nested_fields(self, field: FormField) -> list[FormField]
# field_map: dict[str, FormField] and field_order: dict[str, int] are keyed by str(field.field_uid)
```

### Does NOT Exist
- ~~a Loop check in `core/schema.py` for the driver~~ — `FormField` cannot see the rest of the form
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
      "path": "packages/parrot-formdesigner/tests/unit/services/test_rule_validation.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py#FormValidator.validate_rules",
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py#FormValidator._detect_circular_dependencies"
  ]
}
```

---

## Implementation Notes

A root rule that points into a Loop is already refused as an unknown field. Keep it that way and test it.

---

## Implementation Blueprint

### Steps (in order)

1. Read the spec section of M5 and the files listed above; confirm each anchor with `grep -cF`.
2. Extract `_field_rule_errors` and `_cycle_errors` without changing any message. Commit that first.
3. Add `_validate_repeat_rules` and call it for each Loop.
4. Look for cycles that include a child of a Loop.
5. Refuse a Loop inside the template of a plain `ARRAY`.
6. Write the tests, and see each one fail without its change.
7. Run the validation commands, then `ruff check` on the files you touched. Do not reformat lines you did not change.

### `services/validators.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF '    def validate_rules(self, form: FormSchema) -> list[str]:' services/validators.py)
# In `validate_rules`: replace the body of the final `for field in all_fields:` loop, and add the Loop checks
        for field in all_fields:
            errors.extend(self._field_rule_errors(field, field_map, field_order))
        root_ids = {field.field_id for field in all_fields}
        for loop in (f for f in form.iter_fields_recursive() if f.repeat is not None):
            if loop.field_id in root_ids:
                errors.extend(self._validate_repeat_rules(form, loop, all_fields))
            else:
                errors.append(f"Field '{loop.field_id}': repeat is not supported inside another repeated entry")
        return errors

    def _field_rule_errors(
        self, field: FormField, field_map: dict[str, FormField], field_order: dict[str, int]
    ) -> list[str]:
        """Rule-integrity errors of one field."""
        # FILL IN: move the loop body here unchanged; collect into a local `errors` and return it.

    def _validate_repeat_rules(self, form: FormSchema, loop: FormField, root_fields: list[FormField]) -> list[str]:
        """Errors of a Loop: its driving question and the rules of its own questions (FEAT-1083)."""
        errors: list[str] = []
        prefix = f"Field '{loop.field_id}': repeat"
        root_ids = [field.field_id for field in root_fields]
        position = root_ids.index(loop.field_id)
        if loop.repeat.mode == "number":
            driver = find_count_field(form, loop)
            # FILL IN: one message per case, in this order, at most one — unknown; not a root field; not INTEGER;
            #          declared at the same position as the Loop or later (AC9).

        children = self._collect_nested_fields(loop.item_template)
        fields = [*root_fields[: position + 1], *children, *root_fields[position + 1 :]]
        field_map = {str(f.field_uid): f for f in fields}
        field_order = {str(f.field_uid): i for i, f in enumerate(fields)}
        for child in children:
            errors.extend(self._field_rule_errors(child, field_map, field_order))
            # FILL IN: refuse depends_on.operations, and post_depends whose effect is set, calc or reload_options:
            #          f"Field '{child.field_id}': calculations are not supported inside a repeated entry" (AC9).
        return errors

# occurrences: 1 (verified: grep -cF '    def _detect_circular_dependencies(self, form: FormSchema) -> list[str]:' services/validators.py)
# `_detect_circular_dependencies` keeps its docstring and becomes:
        root_fields: list[FormField] = []
        for section in form.sections:
            root_fields.extend(self._collect_fields(section))
        cycles = self._cycle_errors(root_fields)
        for loop in (f for f in root_fields if f.repeat is not None):
            children = self._collect_nested_fields(loop.item_template)
            cycles.extend(self._cycle_errors([*root_fields, *children], only={str(c.field_uid) for c in children}))
        return cycles

    def _cycle_errors(self, fields: list[FormField], *, only: set[str] | None = None) -> list[str]:
        """Cycles among ``fields``. With ``only``, just the ones that include one of those uids."""
        # FILL IN: move the graph and the DFS here unchanged. Skip a cycle when `only` is given and shares no uid with it.
```

**Why**: With `only`, a cycle among root fields is not reported twice. The children of one Loop never see those of another, so a rule across Loops is an unknown field.

### `tests/unit/services/test_rule_validation.py` — MODIFY

```python
# FILL IN: test_check_schema_messages_unchanged — BEFORE the extraction, capture check_schema() of a form that triggers
#          each current message and assert the literal list.
# FILL IN: test_check_schema_driver, test_check_schema_children_rules, test_check_schema_loop_in_plain_array (spec §4).
#          Include a valid Loop with a condition on a sibling and one on a root field: no errors.
```

**Why**: Write the first test against the current code; it protects the two extractions.

### FILL IN checklist

- [ ] both moves
- [ ] driver messages
- [ ] refused calculations
- [ ] test bodies

---

## Acceptance Criteria

- [ ] Messages of root rules do not change.
- [ ] A bad driver, a rule across Loops, a cycle and `set`/`calc` are refused (AC9).
- [ ] A form without Loops gets no new error.
- [ ] Every new test was seen failing without its change.
- [ ] No public symbol, file or dependency beyond the ones listed here.

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/services/test_rule_validation.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/services/test_validator_trace_form.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/test_edit_toolkit_rules.py -q`

---

## Completion Note

Implemented: `_field_rule_errors` and `_cycle_errors` extracted in their own commit (with the current messages pinned by a test written first), then `_validate_repeat_rules`, the cycle search over Loop children, and the refusal of a Loop inside a plain ARRAY.

- Validation: `test_rule_validation.py`, `test_validator_trace_form.py`, `test_edit_toolkit_rules.py` passed. Lint pass clean.
- Seen failing first: 13 of the new cases.
- Addition to the blueprint: conditions in `groups` of a child are checked too. `validate_rules` only reads the flat list, so a grouped condition into another Loop would have passed (AC9). Root fields keep today's behaviour.
- A driver inside a root GROUP counts as a root field (its answer is a root key); "not a root field" means inside a repeated entry.
- Open product point: a child's `post_depends` (show/hide/require) on a field outside its entry is accepted and silently has no effect.
