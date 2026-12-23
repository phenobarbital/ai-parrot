# TASK-6797: x-repeat in JSON Schema and repeat in YAML

**Feature**: FEAT-1083 — Loop question — a group of questions that repeats inside a form
**Spec**: `sdd/specs/nav-11019-loop-question.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6790, TASK-6791
**Assigned-to**: unassigned

---

## Context

Clients that read the JSON Schema must see that a field is a Loop, and an author must be able to write one in YAML.

Implements spec §3 M6. Paths in the comments below are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/` unless they start with `tests/` (`packages/parrot-formdesigner/tests/`) or `wiki/`.

---

## Scope

**Ladder**: R6 · one key in `renderers/jsonschema.py:608` and one in `extractors/yaml.py:383` · est. 10 LOC

- Emit `x-repeat` next to `items`.
- Read `repeat` in the YAML extractor.
- Write the tests listed below.

**NOT in scope**: reading `x-repeat` back in `JsonSchemaExtractor` (deferred in the spec).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/jsonschema.py` | MODIFY | `x-repeat` |
| `packages/parrot-formdesigner/src/parrot_formdesigner/extractors/yaml.py` | MODIFY | `repeat` |
| `packages/parrot-formdesigner/tests/unit/renderers/test_jsonschema_repeat.py` | CREATE | Test |
| `packages/parrot-formdesigner/tests/unit/test_extractors.py` | MODIFY | Test |

---

## Codebase Contract (Anti-Hallucination)

Verified at `18af964415`. Names marked "created by" come from a dependency.

### Verified Imports
```python
from parrot_formdesigner.core.repeat import RepeatConfig  # created by TASK-6790
from parrot_formdesigner.renderers import JsonSchemaRenderer  # verified: renderers/__init__.py
from parrot_formdesigner.extractors.yaml import YamlExtractor  # verified: used by tests/integration/test_relational_forms.py
```

### Existing Signatures to Use
```python
# renderers/jsonschema.py
#   _field_to_property(self, field, locale, prefilled) -> dict     # line 608 builds prop["items"]
# extractors/yaml.py
#   _parse_field(self, data) -> FormField | None                   # FormField(...) call, item_template= at line 383
#   extract() ends with resolve_rule_references(form)              # line 232
```

### Does NOT Exist
- ~~`x-field-uid`~~
- ~~`x-loop`~~
- ~~`FieldType.LOOP`~~ — a Loop is an ARRAY with `repeat`; no field type is added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/renderers/jsonschema.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/extractors/yaml.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/renderers/test_jsonschema_repeat.py",
      "action": "CREATE"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/test_extractors.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/renderers/jsonschema.py#JsonSchemaRenderer._field_to_property",
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/extractors/yaml.py#YamlExtractor._parse_field"
  ]
}
```

---

## Implementation Notes

`x-repeat` carries `count_field_id` and `count_field_uid`; the web app needs both.

---

## Implementation Blueprint

### Steps (in order)

1. Read the spec section of M6 and the files listed above; confirm each anchor with `grep -cF`.
2. Emit `x-repeat` next to `items`.
3. Read `repeat` in the YAML extractor.
4. Write the tests, and see each one fail without its change.
5. Run the validation commands, then `ruff check` on the files you touched. Do not reformat lines you did not change.

### `renderers/jsonschema.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF '            prop["items"] = self._field_to_property(field.item_template, locale, prefilled)' renderers/jsonschema.py)
# AFTER — insert below that line (verified: renderers/jsonschema.py:608)
            if field.repeat is not None:
                prop["x-repeat"] = field.repeat.model_dump(mode="json", exclude_none=True)
```

**Why**: `mode="json"` turns the uid into a string.

### `extractors/yaml.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF '            item_template=item_template,' extractors/yaml.py)
# AFTER — insert below `            item_template=item_template,` (verified: extractors/yaml.py:383)
            repeat=repeat,

# Before `        return FormField(` in the same method, and import RepeatConfig from ..core.repeat
        # A malformed block raises, as `relation` does: a Loop must not degrade to a plain list in silence.
        raw_repeat = field_config.get("repeat")
        repeat = RepeatConfig.model_validate(raw_repeat) if raw_repeat is not None else None
```

**Why**: Test with `is not None`: `repeat: {}` is a valid Loop with a button.

### tests

```python
# tests/unit/renderers/test_jsonschema_repeat.py — CREATE
"""x-repeat in the JSON Schema output (FEAT-1083)."""
# FILL IN: test_jsonschema_emits_x_repeat — present on a Loop with its uid as a string, absent on a plain ARRAY.

# tests/unit/test_extractors.py — append to TestYAMLExtractor
# FILL IN: test_yaml_loop — the YAML of spec §2 loads and count_field_uid equals the driver's field_uid; `repeat: {}` is
#          a button Loop; `repeat: {mode: number}` raises ValueError.
```

### FILL IN checklist

- [ ] test bodies

---

## Acceptance Criteria

- [ ] The JSON Schema of a Loop carries `x-repeat` and YAML can declare one (AC10).
- [ ] The JSON Schema of any other form does not change.
- [ ] Every new test was seen failing without its change.
- [ ] No public symbol, file or dependency beyond the ones listed here.

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/renderers/test_jsonschema_repeat.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/test_extractors.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/api/test_get_schema_dialect.py -q`

---

## Completion Note

Implemented as specified: `x-repeat` next to `items`; the YAML extractor reads `repeat` and a malformed block raises.

- Validation: `test_jsonschema_repeat.py`, `test_extractors.py`, `test_get_schema_dialect.py` passed. Lint pass clean.
- Seen failing first: both new tests.
- Notes: the YAML example in spec §2 is not valid as written (an unquoted `?` inside a `{...}` mapping) and the extractor reads fields only under `sections`; the test and the documentation must follow both.
