# TASK-6575: Submit-path photo_uuid round-trip and format check

**Feature**: FEAT-1045 — Optional photo_uuid on FileEnvelope
**Spec**: `sdd/specs/formdesigner-photo-uuid.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6574
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2. `FormValidator` handles envelopes as plain dicts: today it keeps `photo_uuid` on all four upload
types but never checks it, so `"not-a-uuid"` passes. The two legacy-shape mappers build fresh dicts and drop the
key. This task makes the mappers carry the key, and adds one format check to `_validate_by_type` using the pattern
TASK-6574 defines.

---

## Scope

**Ladder**: R7 · reuses `UPLOAD_FIELD_TYPES` (core/file_envelope.py:44), `PHOTO_UUID_PATTERN` (TASK-6574), stdlib `re` (validators.py:12), the upload branches of `_validate_by_type` (validators.py:1374-1412) · est. 22 LOC

- Import `PHOTO_UUID_PATTERN` and `UPLOAD_FIELD_TYPES` from `..core.file_envelope`.
- Add `_PHOTO_UUID_RE = re.compile(PHOTO_UUID_PATTERN)` and the private helper `_photo_uuid_errors(value, label)`.
- Make `_map_legacy_dropzone` and `_map_legacy_multi_upload_item` copy `photo_uuid` when the source has the key.
- Call the helper from `_validate_by_type` for `UPLOAD_FIELD_TYPES`, just before its final `return errors`.
- Add unit tests to `test_validator_file_envelope.py`.

**NOT in scope**: uniqueness of `photo_uuid` within an answer (U3 = no, FieldSync P2 owns it); canonicalizing the
stored value; uploads nested inside an `ARRAY` field (documented P1 gap, P2 validates); the upload endpoint;
closing unknown envelope keys on submit (clients send `tags`/`insight`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py` | MODIFY | import, regex, helper, mappers, call site |
| `packages/parrot-formdesigner/tests/unit/test_validator_file_envelope.py` | MODIFY | unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# validators.py does NOT import core.file_envelope today. Add, next to (verified: validators.py:19)
#   from ..core.mime_match import file_type_allowed
from ..core.file_envelope import PHOTO_UUID_PATTERN, UPLOAD_FIELD_TYPES  # PHOTO_UUID_PATTERN created by TASK-6574; UPLOAD_FIELD_TYPES verified: core/file_envelope.py:44
import re  # verified: validators.py:12 (already imported)
# tests:
from parrot_formdesigner.core.schema import FormField  # verified: tests/unit/test_validator_file_envelope.py:5
from parrot_formdesigner.core.types import FieldType   # verified: tests/unit/test_validator_file_envelope.py:6
from parrot_formdesigner.services.validators import FormValidator  # verified: tests/unit/test_validator_file_envelope.py:7
```
No import cycle: `core/file_envelope.py` imports only pydantic and `core.types` (verified: core/file_envelope.py:11-13).

### Existing Signatures to Use
```python
# packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py
_FILE_ENVELOPE_REQUIRED_KEYS = ("filename", "content_type", "size")   # line 71
def _map_legacy_dropzone(value: dict) -> dict:                        # line 91; its `return {` at line 102
def _map_legacy_multi_upload_item(item: dict) -> dict:                # line 113; its `return {` at line 127
class FormValidator:                                                  # line 206
    async def validate(self, form, data, *, locale="en", ...) -> ValidationResult      # line 227
    async def validate_field(self, field: FormField, value: Any, *, all_data=None, locale="en", ...)  # line 416
    def _coerce_value(self, value: Any, field: FormField) -> Any      # line 952 (calls the mappers)
    def _validate_by_type(self, value: Any, field: FormField, label: str) -> list[str]  # line 1239
        # ... MULTI_UPLOAD branch ends at line 1410, final `return errors` at line 1412
class ValidationResult(BaseModel):  # line 163 — fields is_valid, errors (by field_id), sanitized_data

# tests/unit/test_validator_file_envelope.py
def validator() -> FormValidator            # fixture, line 11
def _field(field_type: FieldType) -> FormField   # line 15 (field_id="upload")
def _one_field_form(field_type: FieldType)       # line 161
```

### Does NOT Exist
- ~~a data-level UUID helper in the package~~ (`grep -rn -i "uuid_pattern\|_UUID_RE\|is_valid_uuid" src/` → none).
  `extract_form_uid` / `extract_uid` (`api/handlers.py:46`) parse a `web.Request` path segment and raise
  `HTTPBadRequest`; do NOT reuse them here.
- ~~`uuid.UUID(...)` parsing for this check~~ — it accepts braced/URN/unhyphenated forms; use `_PHOTO_UUID_RE`.
- ~~a CheckId / `_rec(...)` audit entry for this check~~ — the neighbouring upload checks in `_validate_by_type`
  record none; do not add one.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py", "action": "MODIFY"},
    {"path": "packages/parrot-formdesigner/tests/unit/test_validator_file_envelope.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py#_map_legacy_dropzone",
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py#_map_legacy_multi_upload_item",
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py#FormValidator._validate_by_type"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Trust boundary: the helper runs on client-submitted data; it never raises, it returns error strings.
- Never modify the value; a valid value (any case) and `None` pass unchanged into `sanitized_data`.
- Error wording is fixed by the spec: `"{label} photo_uuid must be a UUID"` for a dict,
  `"{label} item {i} photo_uuid must be a UUID"` for list item `i`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the import next to `from ..core.mime_match import file_type_allowed` — *why*: one pattern shared with the
   model (spec AC5).
2. Add `_PHOTO_UUID_RE` and `_photo_uuid_errors` right after `_FILE_ENVELOPE_REQUIRED_KEYS` — *why*: module-private,
   next to the other envelope constants.
3. In both mappers, assign the dict literal to `result`, copy `photo_uuid` if present, return `result` — *why*: the
   mapping runs in `_coerce_value` before validation, so a dropped key can never be checked or stored (spec AC6).
4. Call the helper before the final `return errors` of `_validate_by_type` — *why*: one call covers all four types
   and both dict and list shapes (spec AC5).
5. Write the tests and run the Validation Commands.

### `services/validators.py` — constants and helper (MODIFY)
```python
# occurrences: 1 (verified: grep -c '_FILE_ENVELOPE_REQUIRED_KEYS = ("filename", "content_type", "size")' services/validators.py)
# AFTER — insert below `_FILE_ENVELOPE_REQUIRED_KEYS = ("filename", "content_type", "size")` (verified: validators.py:71)

# FEAT-1045 — same canonical pattern as FileEnvelope.photo_uuid.
_PHOTO_UUID_RE = re.compile(PHOTO_UUID_PATTERN)


def _photo_uuid_errors(value: Any, label: str) -> list[str]:
    """Return one error per malformed ``photo_uuid`` in an upload value.

    Trust boundary: this runs on client-submitted data. ``value`` is the
    coerced upload value: a dict (FILE, IMAGE, single IMAGE_DROPZONE), a list
    of dicts (IMAGE_DROPZONE, MULTI_UPLOAD) or a legacy string. Strings,
    non-dict list items and dicts without the key yield no error (other
    checks own those shapes). A present key whose value is ``None`` is valid.
    Any other value that is not a string matching ``_PHOTO_UUID_RE`` is an
    error. The value itself is never modified.

    Args:
        value: The coerced upload value.
        label: Resolved field label for error messages.

    Returns:
        Error messages; empty when every ``photo_uuid`` is absent, ``None`` or valid.
    """
    # FILL IN: dict -> check value.get("photo_uuid") when "photo_uuid" in value, message
    #   f"{label} photo_uuid must be a UUID"; list -> same per dict item i, message
    #   f"{label} item {i} photo_uuid must be a UUID"; anything else -> [] — bounded by spec AC5
```

### `services/validators.py` — mappers (MODIFY)
```python
# occurrences: 1 each (verified: grep -c 'def _map_legacy_dropzone(value: dict) -> dict:' and
#   grep -c 'def _map_legacy_multi_upload_item(item: dict) -> dict:' services/validators.py)
# In _map_legacy_dropzone (validators.py:91): replace `return {` (line 102) with `result = {`, keep the
# seven keys unchanged, then after the closing brace:
    if "photo_uuid" in value:
        result["photo_uuid"] = value["photo_uuid"]
    return result
# In _map_legacy_multi_upload_item (validators.py:113): the same at its `return {` (line 127), reading `item`.
```
Docstrings gain: "A ``photo_uuid`` key present on the source is copied unchanged; when absent, the result has no
``photo_uuid`` key (FEAT-1045)."

### `services/validators.py` — call site (MODIFY)
```python
# occurrences: 2 for the one-line anchor (verified: grep -c "errors.append(f\"{label} item {i} is missing keys: {', '.join(missing)}\")" services/validators.py)
# — use the context: the MULTI_UPLOAD branch's last line (validators.py:1410), a blank line, then `return errors` (line 1412).
# BEFORE that `return errors`, at the method's base indentation (8 spaces):
        # FEAT-1045 — photo_uuid format, any upload shape.
        if ft in UPLOAD_FIELD_TYPES:
            errors.extend(_photo_uuid_errors(value, label))
```
**Why**: `ft` is the field type local used by every branch above (verified: `elif ft == FieldType.MULTI_UPLOAD:`
at validators.py:1399).

### Tests — `tests/unit/test_validator_file_envelope.py` (MODIFY, new class at the end)
```python
VALID_UUID = "9ced0b6f-9ff1-4ac8-849f-f392597dc84e"
_ENV = {"filename": "a.jpg", "content_type": "image/jpeg", "size": 1, "blob_ref": "s3://b/k"}


class TestPhotoUuid:
    @pytest.mark.asyncio
    async def test_photo_uuid_round_trip_all_upload_types(self, validator: FormValidator):
        # FILL IN: for FILE, IMAGE (dict), IMAGE_DROPZONE (dict and list), MULTI_UPLOAD (list), with VALID_UUID,
        #   VALID_UUID.upper() and None: validator.validate(_one_field_form(ft), {"upload": value}) is valid and
        #   result.sanitized_data["upload"] carries the identical value — bounded by AC4

    @pytest.mark.asyncio
    async def test_photo_uuid_malformed_rejected_submit(self, validator: FormValidator):
        # FILL IN: "not-a-uuid", 123, {}, "{" + VALID_UUID + "}" each give an error containing "photo_uuid must be a UUID";
        #   for a list value the message names "item <i>" — bounded by AC5

    @pytest.mark.asyncio
    async def test_photo_uuid_absent_unchanged(self, validator: FormValidator):
        # FILL IN: _ENV without the key validates and sanitized_data has no "photo_uuid" — bounded by AC6

    def test_legacy_mappers_carry_photo_uuid(self):
        # FILL IN: import _map_legacy_dropzone, _map_legacy_multi_upload_item; with the key -> kept; without -> no key — AC6

    @pytest.mark.asyncio
    async def test_legacy_shape_malformed_photo_uuid_rejected(self, validator: FormValidator):
        # FILL IN: legacy IMAGE_DROPZONE {name,type,size,dataUrl,photo_uuid:"not-a-uuid"} and legacy MULTI_UPLOAD
        #   [{answer,blob_ref,display,photo_uuid:"not-a-uuid"}] through validator.validate(...) each fail with the
        #   photo_uuid error: the mapping runs before the check — bounded by AC5, AC6
```

### FILL IN checklist
- [ ] `_photo_uuid_errors` body — bounded by spec AC5 and the fixed wording
- [ ] the five test bodies — bounded by AC4, AC5, AC6

---

## Acceptance Criteria

- [ ] A valid `photo_uuid` (any case) or `None` survives unchanged in `sanitized_data` on FILE, IMAGE,
      IMAGE_DROPZONE (dict and list) and MULTI_UPLOAD (spec AC4).
- [ ] A present, non-null value that does not match the pattern is a field error, with the item index for lists,
      legacy shapes included (spec AC5).
- [ ] Both legacy mappers carry the key and add none when absent; envelopes without the key validate as before
      (spec AC6).
- [ ] `ruff check` and `black --check` pass on the touched files.

---

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/test_validator_file_envelope.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug formdesigner-photo-uuid --feature-id FEAT-1045`).
2. Confirm TASK-6574 is `done` (it creates `PHOTO_UUID_PATTERN`); verify the contract before editing.
3. Set this task `in-progress` in the per-spec index; commit only that file.
4. Implement from the blueprint; run tests with `PYTHONPATH=packages/parrot-formdesigner/src`.
5. Commit only the listed files; close with `parrot sdd task close TASK-6575 formdesigner-photo-uuid verified`.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (fallback sequential loop)
**Date**: 2026-12-18
**Notes**: Added _PHOTO_UUID_RE/_photo_uuid_errors, mapper carry-over of photo_uuid, call site in _validate_by_type. 23 tests pass. Reuse Assessment: R7, reused PHOTO_UUID_PATTERN and UPLOAD_FIELD_TYPES. Lint: `parrot sdd lint apply` unavailable (no black executable in sandbox); manual `black --check -l 120` clean.

**Deviations from spec**: none
