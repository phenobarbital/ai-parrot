# TASK-6791: Resolve the driving question and keep references on clone

**Feature**: FEAT-1083 — Loop question — a group of questions that repeats inside a form
**Spec**: `sdd/specs/nav-11019-loop-question.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6790
**Assigned-to**: unassigned

---

## Context

The driving question must survive a rename and a clone. Today `derive_stable_identities` mints new uids and leaves every rule pointing at the old ones, so **cloning any form with a condition fails**: `Cloned form failed validation: ["Field 'b': depends_on condition references unknown field …"]`.

Implements spec §3 M2. Paths in the comments below are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/` unless they start with `tests/` (`packages/parrot-formdesigner/tests/`) or `wiki/`.

---

## Scope

**Ladder**: R7 · reuses `_uid_for` (`core/resolution.py:63`) and `derive_stable_identities` (`core/schema.py:696`) · est. 65 LOC

- Resolve `repeat.count_field_id` to `count_field_uid` in `resolve_rule_references`.
- Add `find_count_field`.
- Rewrite every uid reference when `derive_stable_identities` changes the uids.
- Write the tests listed below.

**NOT in scope**: checking that the driver is an INTEGER or comes first (TASK-6796).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py` | MODIFY | Remap references |
| `packages/parrot-formdesigner/src/parrot_formdesigner/core/resolution.py` | MODIFY | Resolve and find the driver |
| `packages/parrot-formdesigner/tests/unit/core/test_resolution.py` | MODIFY | Resolution tests |
| `packages/parrot-formdesigner/tests/unit/test_clone_form.py` | MODIFY | Clone tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `18af964415`. Names marked "created by" come from a dependency.

### Verified Imports
```python
from parrot_formdesigner.core.resolution import find_field_by_uid, resolve_rule_references  # verified: core/resolution.py:170, 28
from parrot_formdesigner.core.schema import FormSchema, derive_stable_identities  # verified: core/schema.py:696
from parrot_formdesigner.services.registry import FormRegistry  # verified: services/registry.py:240
```

### Existing Signatures to Use
```python
# core/constraints.py
class FieldCondition(BaseModel): field_id: str | None; field_uid: uuid.UUID | None; source: str = "field"
class LogicGroup(BaseModel): conditions: list[FieldCondition]
class DependencyRule(BaseModel): conditions; groups: list[LogicGroup] | None; operations: list[DependencyOperation] | None
class DependencyOperation(BaseModel): operands: list[str]; target: str      # uid STRINGS once resolved
class PostDependency(BaseModel): target: str; conditions: list[FieldCondition] | None; operation: DependencyOperation | None
# core/resolution.py
def resolve_rule_references(form: FormSchema) -> FormSchema                  # line 28
    def _uid_for(ref: str, owner: str, kind: str) -> str                     # line 63, inner function; raises ValueError
def find_field_by_uid(form, field_uid) -> tuple[FormField, FormSection] | None  # line 170
# services/registry.py
async def clone_form(self, source_form_uid: uuid.UUID, new_form_id: str, patch=None, *, persist=True, tenant=None)  # line 833
#   works on model_copy(deep=True), so rewriting in place cannot touch the source form
```

### Does NOT Exist
- ~~a `resolve_rule_references` call in `api/handlers.py`~~ — POST and PUT store the form as it arrives, so `count_field_uid` can be None
- ~~`FormSchema.get_field()`~~
- ~~`FieldType.LOOP`~~ — a Loop is an ARRAY with `repeat`; no field type is added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/core/resolution.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/core/test_resolution.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/test_clone_form.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py#derive_stable_identities",
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/core/resolution.py#resolve_rule_references"
  ]
}
```

---

## Implementation Notes

Conditions hold `uuid.UUID`; operands and targets hold strings. Mixing them up fails silently, so test both.

---

## Implementation Blueprint

### Steps (in order)

1. Read the spec section of M2 and the files listed above; confirm each anchor with `grep -cF`.
2. Resolve `repeat.count_field_id` to `count_field_uid` in `resolve_rule_references`.
3. Add `find_count_field`.
4. Rewrite every uid reference when `derive_stable_identities` changes the uids.
5. Write the tests, and see each one fail without its change.
6. Run the validation commands, then `ruff check` on the files you touched. Do not reformat lines you did not change.

### `core/schema.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF '        field.field_uid = uuid.uuid5(form_uid, f"field:{field.field_id}")' core/schema.py)
# REPLACE the loop `for field in schema.iter_fields_recursive():` and the line above (verified: core/schema.py:727-728)
    uids: dict[str, uuid.UUID] = {}
    for field in schema.iter_fields_recursive():
        new_uid = uuid.uuid5(form_uid, f"field:{field.field_id}")
        uids[str(field.field_uid)] = new_uid
        field.field_uid = new_uid
    _remap_references(schema, uids)


def _remap_references(schema: FormSchema, uids: Mapping[str, uuid.UUID]) -> None:
    """Make every ``field_uid`` reference follow its field, in place (FEAT-1083).

    A reference that is not in ``uids`` is left as it is, so ``check_schema`` still reports it.
    """

    def _conditions(conditions: Iterable[FieldCondition] | None) -> None:
        for cond in conditions or []:
            if cond.field_uid is not None:
                cond.field_uid = uids.get(str(cond.field_uid), cond.field_uid)

    def _operation(op: DependencyOperation) -> None:
        op.operands = [str(uids.get(ref, ref)) for ref in op.operands]
        op.target = str(uids.get(op.target, op.target))

    def _rule(rule: DependencyRule | None) -> None:
        if rule is None:
            return
        _conditions(rule.conditions)
        for group in rule.groups or []:
            _conditions(group.conditions)
        for op in rule.operations or []:
            _operation(op)

    for section in schema.sections:
        _rule(section.depends_on)
        for item in section.fields:
            if isinstance(item, FormSubsection):
                _rule(item.depends_on)
    for field in schema.iter_fields_recursive():
        _rule(field.depends_on)
        # FILL IN: field.post_depends — target (string), conditions and operation of each entry. Bounded by AC3.
        # FILL IN: field.repeat.count_field_uid when set. Bounded by AC3.
```

**Why**: Collect the whole map first and rewrite after: a rule may point to a field that comes later. Import `Mapping` from `collections.abc`, and `DependencyOperation` and `FieldCondition` from `.constraints` (same module the file already imports `DependencyRule` from). Extend the `derive_stable_identities` docstring with one line about references.

### `core/resolution.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF '    # Section rules need resolving too. They were skipped here for as long as' core/resolution.py)
# BEFORE — insert above that comment, at the end of the `for f in form.iter_fields_recursive():` body
#          that resolves post_depends (verified: core/resolution.py:103-121)
        if f.repeat is not None and f.repeat.mode == "number":
            reference = str(f.repeat.count_field_uid) if f.repeat.count_field_uid else (f.repeat.count_field_id or "")
            f.repeat.count_field_uid = uuid.UUID(_uid_for(reference, f.field_id, "repeat count field"))

# Append at module level, after `find_field_by_uid` (verified: core/resolution.py:170)
def find_count_field(form: FormSchema, loop: FormField) -> FormField | None:
    """Return the question that drives ``loop``, or ``None`` (FEAT-1083).

    ``count_field_uid`` wins. ``count_field_id`` is the fallback for a form that was stored without
    resolving its references. ``None`` for a Loop without a driver and for an unknown reference.
    """
    repeat = loop.repeat
    if repeat is None or repeat.mode != "number":
        return None
    if repeat.count_field_uid is not None:
        found = find_field_by_uid(form, repeat.count_field_uid)
        return found[0] if found else None
    return next((f for f in form.iter_fields_recursive() if f.field_id == repeat.count_field_id), None)
```

**Why**: `_uid_for` already validates a uid and is idempotent, so a second run changes nothing. `find_count_field` stays out of `core/__init__.py`: it is internal.

### tests — MODIFY

```python
# tests/unit/core/test_resolution.py — append
# FILL IN: test_count_field_resolved_and_idempotent, test_count_field_survives_rename (change field_id after
#          resolving), test_find_count_field_unresolved_form, and unknown reference raises ValueError naming the Loop.

# tests/unit/test_clone_form.py — append
# FILL IN: test_clone_form_with_conditions — one form using a flat condition, a LogicGroup, an operation, a
#          post_depends with condition, a section rule and a subsection rule. Resolve, register, clone, and assert:
#          clone_form does not raise; no reference in the clone equals a source uid; the source is unchanged.
# FILL IN: test_clone_form_with_loop — the clone's count_field_uid is the clone's own driver.
```

**Why**: Run the two clone tests before the change: both must fail with the message quoted in Context.

### FILL IN checklist

- [ ] post_depends and repeat in `_remap_references`
- [ ] test bodies

---

## Acceptance Criteria

- [ ] A form with conditions and a form with a Loop can be cloned (AC3).
- [ ] Renaming the driver does not break the Loop (AC2).
- [ ] The source form is not modified by a clone.
- [ ] Every new test was seen failing without its change.
- [ ] No public symbol, file or dependency beyond the ones listed here.

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/core/test_resolution.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/test_clone_form.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/core/test_uid_identity.py -q`
- `pytest packages/parrot-formdesigner/tests/integration/test_clone_rest.py -q`

---

## Completion Note

Implemented as specified: `resolve_rule_references` resolves `repeat.count_field_id`, new `find_count_field`, and `derive_stable_identities` now remaps every uid reference through `_remap_references`.

- Validation: `test_clone_form.py`, `test_resolution.py`, `test_uid_identity.py`, `test_clone_rest.py` 77 passed. Lint pass clean.
- Seen failing first: `find_count_field` import error; both clone tests failed (the conditions one with the message quoted in the task).
- Fix during the task: the first clone fixture had a rule cycle of its own; corrected in a follow-up test commit.
- Reuse: R7 — `_uid_for` and `derive_stable_identities` reused; no remap existed.
- Deviations: none.
