# TASK-6793: Audit check for entries and schema fingerprint

**Feature**: FEAT-1083 — Loop question — a group of questions that repeats inside a form
**Spec**: `sdd/specs/nav-11019-loop-question.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6790
**Assigned-to**: unassigned

---

## Context

The audit trail must show that the entries were checked, and the schema fingerprint must change when their rules change.

Implements spec §3 M4. Paths in the comments below are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/` unless they start with `tests/` (`packages/parrot-formdesigner/tests/`) or `wiki/`.

---

## Scope

**Ladder**: R7 (part of M4) · reuses `CheckId` (`core/audit_trail.py:24`) and `_field_subset` (`services/validation_trace.py:222`) · est. 20 LOC

- Add `CheckId.FIELD_ENTRIES`.
- Include `repeat` and the template of an `ARRAY` in the fingerprint, only on fields that have them.
- Update the audit-trail page.
- Write the tests listed below.

**NOT in scope**: recording the check (TASK-6795).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/core/audit_trail.py` | MODIFY | New check id |
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/validation_trace.py` | MODIFY | Fingerprint |
| `wiki/outputs/formdesigner-validation-audit-trail.md` | MODIFY | Document the check |
| `packages/parrot-formdesigner/tests/unit/services/test_validation_trace.py` | MODIFY | Tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `18af964415`. Names marked "created by" come from a dependency.

### Verified Imports
```python
from parrot_formdesigner.core.audit_trail import CheckId  # verified: core/audit_trail.py:24
from parrot_formdesigner.core.schema import walk_fields  # verified: core/schema.py:305
from parrot_formdesigner.services.validation_trace import schema_fingerprint  # verified: services/validation_trace.py:244
```

### Existing Signatures to Use
```python
# services/validation_trace.py
def _jsonable(value: Any) -> Any
def _field_subset(field: FormField) -> dict[str, Any]        # line 222
def schema_fingerprint(form: FormSchema) -> str              # line 244
```

### Does NOT Exist
- ~~a renamed or reused `CheckId` value~~ — the values are a published contract, add only
- ~~`FieldType.LOOP`~~ — a Loop is an ARRAY with `repeat`; no field type is added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/core/audit_trail.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/services/validation_trace.py",
      "action": "MODIFY"
    },
    {
      "path": "wiki/outputs/formdesigner-validation-audit-trail.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/services/test_validation_trace.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/core/audit_trail.py#CheckId",
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/services/validation_trace.py#_field_subset"
  ]
}
```

---

## Implementation Notes

Two statements become false on purpose: the test `test_excludes_array_item_template` and line 169 of the wiki page. Both said that item-template rules are not validated.

---

## Implementation Blueprint

### Steps (in order)

1. Read the spec section of M4 and the files listed above; confirm each anchor with `grep -cF`.
2. Add `CheckId.FIELD_ENTRIES`.
3. Include `repeat` and the template of an `ARRAY` in the fingerprint, only on fields that have them.
4. Update the audit-trail page.
5. Write the tests, and see each one fail without its change.
6. Run the validation commands, then `ruff check` on the files you touched. Do not reformat lines you did not change.

### `core/audit_trail.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF '    FIELD_REST = "field.rest"' core/audit_trail.py)
# AFTER — insert below `    FIELD_REST = "field.rest"` (verified: core/audit_trail.py:46)
    FIELD_ENTRIES = "field.entries"
```

**Why**: `test_audit_trail_docs.py` fails until the page lists it.

### `services/validation_trace.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF '        "meta": _validation_meta(field.meta),' services/validation_trace.py)
# In `_field_subset` (line 222): assign the returned dict to `subset`, and end the function with
    if field.item_template is not None:
        # Rows are validated (FEAT-1083). Only these fields carry the keys, so other fingerprints do not move.
        subset["repeat"] = _jsonable(field.repeat)
        subset["item_template"] = [_field_subset(child) for child in _template_fields(field.item_template)]
    return subset


def _template_fields(template: FormField) -> list[FormField]:
    """The template and its GROUP descendants; a nested ARRAY adds its own template through ``_field_subset``."""
    # FILL IN: [template] + descendants through `children` only — bounded by: walk_fields would also descend into
    #          item_template and count it twice.
```

**Why**: Recursion through `_field_subset` covers an `ARRAY` inside a plain `ARRAY`.

### `wiki/outputs/formdesigner-validation-audit-trail.md` — MODIFY

```markdown
<!-- occurrences: 1. AFTER the row that starts with "| `field.rest` |" (verified: line 89) -->
| `field.entries` | Validates every entry of an `ARRAY` and, for a Loop driven by a number, how many there are | — |

<!-- occurrences: 1. REPLACE the bullet "- **ARRAY `item_template` rules**: …" (verified: line 169) -->
- **ARRAY `item_template` rules**: every entry is validated and recorded as one `field.entries` check on the `ARRAY`. The message is the first failure; the questions of each entry are not listed one by one. Relational `ARRAY` fields in `embed` mode are not checked.
```

**Why**: Keep the column layout of the table.

### `tests/unit/services/test_validation_trace.py` — MODIFY

```python
# Replace `test_excludes_array_item_template` with this; its premise no longer holds.
    def test_array_item_template_moves_the_hash(self) -> None:
        """Entries are validated, so a change in their rules changes the fingerprint (FEAT-1083)."""
        changed = _form()
        changed.sections[0].fields[2].item_template.constraints.max_length = 999
        assert schema_fingerprint(_form()) != schema_fingerprint(changed)

    def test_form_without_array_keeps_its_fingerprint(self) -> None:
        """Pinned before FEAT-1083: old audit rows must still match their forms."""
        form = FormSchema(
            form_id="pin",
            title="Pin",
            sections=[
                FormSection(
                    section_id="s",
                    fields=[
                        FormField(
                            field_id="name",
                            field_type=FieldType.TEXT,
                            label="Name",
                            required=True,
                            constraints=FieldConstraints(max_length=20),
                        ),
                        FormField(field_id="n", field_type=FieldType.INTEGER, label="N"),
                    ],
                )
            ],
        )
        assert schema_fingerprint(form) == "sha256:19ef4d1310035a3f619e9782aa8bda81528ada9068f4555899b74becc29771de"

    # FILL IN: test_repeat_moves_the_hash — same form with mode "button" and with "number".
```

**Why**: The pinned value was computed on `18af964415`. If it does not match, the change is wrong, not the pin.

### FILL IN checklist

- [ ] `_template_fields`
- [ ] `test_repeat_moves_the_hash`

---

## Acceptance Criteria

- [ ] A form without `ARRAY` keeps its fingerprint.
- [ ] `test_audit_trail_docs.py` passes.
- [ ] Every new test was seen failing without its change.
- [ ] No public symbol, file or dependency beyond the ones listed here.

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/services/test_validation_trace.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/test_audit_trail_docs.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/test_audit_trail_models.py -q`

---

## Completion Note

Implemented as specified: `CheckId.FIELD_ENTRIES`, `repeat` and the `ARRAY` template in the fingerprint (only on fields that have them), audit-trail page updated.

- Validation: `test_validation_trace.py`, `test_audit_trail_docs.py`, `test_audit_trail_models.py` 25 passed. Lint pass clean.
- **File outside the task list**: `tests/unit/test_audit_trail_models.py` pins the set of `CheckId` values, so it
  failed on the new value. Added the one line `"field.entries"` in its own commit (the task was first closed with that
  test still failing; this note replaces the wrong one). The reviewer should confirm the edit.
- Seen failing first: both new hash-moves tests. The pinned hash for a form without ARRAY passed before and after.
- `test_excludes_array_item_template` was replaced: its premise is false now (spec §7).
- Reuse: R7 — `_field_subset` recursion.
