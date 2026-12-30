# TASK-6792: Resolve rules inside one entry

**Feature**: FEAT-1083 — Loop question — a group of questions that repeats inside a form
**Spec**: `sdd/specs/nav-11019-loop-question.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

`RuleEvaluator.resolve` reads root fields only. A Loop needs the same rules evaluated once per entry, where a condition sees the answers of that entry first and then the form.

Implements spec §3 M3. Paths in the comments below are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/` unless they start with `tests/` (`packages/parrot-formdesigner/tests/`) or `wiki/`.

---

## Scope

**Ladder**: R7 · reuses `_apply_pre_dependency`, `_apply_post_dependencies`, `_topo_order` (`services/rule_evaluator.py:523`) · est. 70 LOC

- Extract the two passes of `resolve` into `_resolve_fields` without changing behaviour. Commit that first.
- Add `entry_scope` and `RuleEvaluator.resolve_entry`.
- Write the tests listed below.

**NOT in scope**: validating answers (TASK-6794). Children of an ordinary root GROUP are still not evaluated by `resolve`: known limit, leave it.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/rule_evaluator.py` | MODIFY | `entry_scope`, `resolve_entry`, `_resolve_fields` |
| `packages/parrot-formdesigner/tests/unit/services/test_rule_evaluator.py` | MODIFY | Tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `18af964415`. Names marked "created by" come from a dependency.

### Verified Imports
```python
from parrot_formdesigner.core.schema import FormField, FormSchema, walk_fields  # verified: services/rule_evaluator.py:42
from parrot_formdesigner.services import RuleEvaluator, RuleResolution  # verified: services/__init__.py
```

### Existing Signatures to Use
```python
# services/rule_evaluator.py
def _topo_order(fields: list[FormField]) -> list[FormField]          # line 523; ignores references outside `fields`
class RuleEvaluator:
    async def resolve(self, form, answers, *, locale="en", location_vars=None, visit_context=None) -> RuleResolution  # line 617
    def _apply_section_visibility(self, form, answers, visible, required, location_vars, visit_context) -> None       # line 681
    async def _apply_pre_dependency(self, field, answers, form, visible, required, computed, location_vars, visit_context)
    async def _apply_post_dependencies(self, field, answers, form, visible, required, computed, cleared, location_vars, visit_context)
class RuleResolution(BaseModel): visible: dict; required: dict; computed: dict; cleared: list    # keyed by field_id
# A condition finds its field with find_field_by_uid(form, …), which also searches item_template, and then reads
# answers[field_id]. That is why an entry only needs its own `answers` dict.
```

### Does NOT Exist
- ~~any use of `item_template` in `rule_evaluator.py` today~~
- ~~`RuleEvaluator.evaluate()`~~
- ~~`FieldType.LOOP`~~ — a Loop is an ARRAY with `repeat`; no field type is added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/services/rule_evaluator.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/services/test_rule_evaluator.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/services/rule_evaluator.py#RuleEvaluator.resolve"
  ]
}
```

---

## Implementation Notes

`field_id` is unique in the whole form, template included, so merging both dictionaries is safe once the template keys of the form are removed.

---

## Implementation Blueprint

### Steps (in order)

1. Read the spec section of M3 and the files listed above; confirm each anchor with `grep -cF`.
2. Extract the two passes of `resolve` into `_resolve_fields` without changing behaviour. Commit that first.
3. Add `entry_scope` and `RuleEvaluator.resolve_entry`.
4. Write the tests, and see each one fail without its change.
5. Run the validation commands, then `ruff check` on the files you touched. Do not reformat lines you did not change.

### `services/rule_evaluator.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF '        all_fields = list(form.iter_all_fields())' services/rule_evaluator.py)
# REPLACE in `resolve`, from `        all_fields = list(form.iter_all_fields())` (line 637) to the end of the
# `_apply_post_dependencies` loop (line 663). Keep the section comment, but call _apply_section_visibility
# with resolution.visible and resolution.required, and end with `return resolution`.
        resolution = await self._resolve_fields(
            list(form.iter_all_fields()), answers, form, location_vars, visit_context
        )

# occurrences: 1 (verified: grep -cF '    def _apply_section_visibility(' services/rule_evaluator.py)
# BEFORE — insert above `    def _apply_section_visibility(` (verified: services/rule_evaluator.py:681)
    async def _resolve_fields(
        self,
        fields: list[FormField],
        answers: dict[str, Any],
        form: FormSchema,
        location_vars: dict[str, Any] | None,
        visit_context: dict[str, Any] | None,
    ) -> RuleResolution:
        """Run the pre- and post-dependency passes over ``fields`` (shared by a form and by one entry)."""
        # FILL IN: move here, unchanged, the lines removed from `resolve`: defaults, _topo_order and both loops.

    async def resolve_entry(
        self,
        form: FormSchema,
        template_fields: list[FormField],
        scope: dict[str, Any],
        *,
        location_vars: dict[str, Any] | None = None,
        visit_context: dict[str, Any] | None = None,
    ) -> RuleResolution:
        """Resolve the rules of one entry of an ``ARRAY`` (FEAT-1083).

        Args:
            form: The form that owns the ``ARRAY``.
            template_fields: Every question of the entry, nested GROUP containers and their children included.
            scope: The answers the entry sees; see :func:`entry_scope`.
            location_vars: Org-graph location variables, keyed by name.
            visit_context: Visit-level metadata, keyed by name.

        Returns:
            The resolution of ``template_fields`` only. An effect on a field outside the entry is discarded,
            because several entries could disagree about it.
        """
        resolution = await self._resolve_fields(template_fields, scope, form, location_vars, visit_context)
        for field in template_fields:
            if field.children and not resolution.visible[field.field_id]:
                for child in walk_fields(field.children):
                    resolution.visible[child.field_id] = False
                    resolution.required[child.field_id] = False
        own_ids = {field.field_id for field in template_fields}
        # FILL IN: return a RuleResolution whose visible, required, computed and cleared keep only `own_ids`.

# Module level, right above the `RuleEvaluator` section comment
def entry_scope(
    template_fields: list[FormField], answers: dict[str, Any], entry: dict[str, Any]
) -> dict[str, Any]:
    """Return the answers one entry sees: the form's, then its own (FEAT-1083).

    A template key at the root is dropped, so a question left blank never reads a stray value. A key of ``entry``
    that the template does not declare is ignored, so client data cannot shadow an answer of the form.
    """
    own_ids = {field.field_id for field in template_fields}
    scope = {key: value for key, value in answers.items() if key not in own_ids}
    scope.update({key: value for key, value in entry.items() if key in own_ids})
    return scope
```

**Why**: `_topo_order` tolerates a cycle and unknown references, so no extra guard is needed here.

### `tests/unit/services/test_rule_evaluator.py` — MODIFY

```python
# Append a class TestEntryRules using the file's `_field`, `_form` and `_cond` helpers.
# FILL IN: test_entry_scope_isolation — stray root key dropped; undeclared entry key ignored.
# FILL IN: test_resolve_entry_per_row — child shown when `is_new` is yes: two scopes, two results. Also a child whose
#          condition reads a ROOT field.
# FILL IN: test_resolve_entry_hidden_group — hidden nested GROUP hides and un-requires its children.
# FILL IN: test_resolve_entry_discards_outside_effects — a child's post_depends on a root field leaves no key.
```

**Why**: Build the forms with `_form(...)`: it resolves the references, as production does.

### FILL IN checklist

- [ ] move of the two passes
- [ ] filter by `own_ids`
- [ ] test bodies

---

## Acceptance Criteria

- [ ] The existing tests of this file pass unchanged after the extraction.
- [ ] A condition in one entry never reads another entry (AC6).
- [ ] Every new test was seen failing without its change.
- [ ] No public symbol, file or dependency beyond the ones listed here.

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/services/test_rule_evaluator.py -q`
- `pytest packages/parrot-formdesigner/tests/integration/test_integration_conditional.py -q`

---

## Completion Note

Implemented as specified: `_resolve_fields` extracted in its own commit (no behaviour change), then `entry_scope` and `RuleEvaluator.resolve_entry`.

- Validation: `test_rule_evaluator.py` + `test_integration_conditional.py` green before and after the extraction. Lint pass clean.
- Seen failing first: `entry_scope` import error.
- Reuse: R7 — the existing pre/post-dependency passes and `_topo_order` are shared.
- Deviations: none.
