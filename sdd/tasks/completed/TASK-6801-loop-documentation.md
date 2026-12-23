# TASK-6801: Documentation — wiki/outputs/formdesigner-loop-question.md

**Feature**: FEAT-1083 — Loop question — a group of questions that repeats inside a form
**Spec**: `sdd/specs/nav-11019-loop-question.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6790, TASK-6795, TASK-6796, TASK-6797, TASK-6799
**Assigned-to**: unassigned

---

## Context

Spec §10 requires a page. The web app and the storage work depend on the answer format and the error keys it describes.

Implements spec §3 docs. Paths in the comments below are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/` unless they start with `tests/` (`packages/parrot-formdesigner/tests/`) or `wiki/`.

---

## Scope

**Ladder**: documentation only · est. 0 LOC

- Create the page from `sdd/templates/techwiki-page.md`.
- Confirm that the audit-trail page updated in TASK-6793 still matches the code.
- Write the tests listed below.

**NOT in scope**: documenting the web app or the storage.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/formdesigner-loop-question.md` | CREATE | The page |

---

## Codebase Contract (Anti-Hallucination)

Verified at `18af964415`. Names marked "created by" come from a dependency.

### Verified Imports
```python
# none — documentation
```

### Existing Signatures to Use
```python
# Describe the merged code, not the spec: read core/repeat.py, services/entry_validation.py and services/validators.py first
```

### Does NOT Exist
- ~~support for a Loop in HTML5, PDF, A2UI, Adaptive Card, Teams, Telegram or audio~~
- ~~`FieldType.LOOP`~~ — a Loop is an ARRAY with `repeat`; no field type is added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/outputs/formdesigner-loop-question.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

ai-parrot is public: use generic examples (sales, items). No client names, no form numbers.

---

## Implementation Blueprint

### Steps (in order)

1. Read the spec section of docs and the files listed above; confirm each anchor with `grep -cF`.
2. Create the page from `sdd/templates/techwiki-page.md`.
3. Confirm that the audit-trail page updated in TASK-6793 still matches the code.
4. Write the tests, and see each one fail without its change.
5. Run the validation commands, then `ruff check` on the files you touched. Do not reformat lines you did not change.

### `wiki/outputs/formdesigner-loop-question.md` — CREATE

```markdown
---
title: Loop Question
summary: Repeat a group of questions inside a form, driven by a button or by a number.
---

# Loop Question

## Purpose

<!-- FILL IN: two or three sentences, with the "how many sales" example -->

## Public API

- [`RepeatConfig`](ref:parrot_formdesigner.core.repeat) — how the group repeats
- [`RepeatNotSupportedError`](ref:parrot_formdesigner.core.repeat) — a channel that cannot fill a Loop

## Configuration & Parameters

<!-- FILL IN: mode, count_field_id, count_field_uid, entry_label, constraints.max_items -->

## Usage Examples

<!-- FILL IN: the YAML of spec §2, a valid answer, and a 422 with `sales[1].item` -->

## Gotchas

<!-- FILL IN: the count rule and `required`; order of the entries; conditions read the entry first; what check_schema
     refuses; rows of plain ARRAY fields are validated and embed ones are not; channels that refuse a Loop -->

## Related

- [Conditional Sections](formdesigner-conditional-sections.md) — the rules used inside an entry
- [Validation Audit Trail](formdesigner-validation-audit-trail.md) — the `field.entries` check
```

**Why**: Every statement must be true in the merged code; run the examples.

### FILL IN checklist

- [ ] the four sections

---

## Acceptance Criteria

- [ ] `parrot sdd techwiki check` reports the page as present.
- [ ] The examples were executed.
- [ ] Every new test was seen failing without its change.
- [ ] No public symbol, file or dependency beyond the ones listed here.

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/test_audit_trail_docs.py -q`

Also: `parrot sdd techwiki check --spec sdd/specs/nav-11019-loop-question.spec.md --root .` (run by hand; not a test runner)

---

## Completion Note

Created `wiki/outputs/formdesigner-loop-question.md` from the template, describing the merged code.

- The page's YAML, answers and 422 body were executed against the code, and the 2.7 count statement too.
- `parrot sdd techwiki check`: `Docs: required — ok`. `test_audit_trail_docs.py` passed; the audit-trail page from TASK-6793 still matches.
- "Every new test was seen failing" does not apply: documentation only.
