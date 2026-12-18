---
type: feature
base_branch: dev
projects: [parrot-formdesigner]
tags: [file-envelope, photo-identity, upload, fieldsync, contract]
docs:
  policy: required
  pages: [wiki/outputs/formdesigner-file-envelope-photo-uuid.md]
  api_modules: [parrot_formdesigner.core.file_envelope, parrot_formdesigner.services.validators]
---

# Feature Specification: Optional photo_uuid on FileEnvelope

**Feature ID**: FEAT-1045
**Date**: 2026-12-18
**Author**: Juan (with Claude)
**Status**: draft
**Target version**: next parrot-formdesigner release (owned by the repository owner)

Source: [`sdd/proposals/formdesigner-photo-uuid.proposal.md`](../proposals/formdesigner-photo-uuid.proposal.md)
(research and reproduction in `sdd/state/FEAT-1045/`). This is spec **P1** of the FieldSync photo-copy series
(FieldSync `sdd/proposals/photo-copy-stores-photos.brainstorm.md` at `c73a414d1`). P2 (FieldSync) and P3
(navigator-svelte) depend on it.

---

## 1. Motivation & Business Requirements

### Problem Statement

FieldSync must give every photo attached to a form a permanent identity, `photo_uuid`, that survives edits, moves
within an array and revisions (FieldSync amendment "Photo identity", 2026-12-18). The amendment asks that "every
serializer, including the shared `FileEnvelope` model, accepts and round-trips the field".

The research reproduced the current behaviour (`sdd/state/FEAT-1045/repro_photo_uuid.py`):
- The `FileEnvelope` model rejects the key (`extra="forbid"`, error `extra_forbidden`).
- The published `FILE_ENVELOPE_SCHEMA` rejects it (`additionalProperties: false`).
- The submit validator keeps it on FILE, IMAGE, IMAGE_DROPZONE and MULTI_UPLOAD, and keeps a malformed value just
  as readily. Nothing anywhere checks that it is a UUID.
- The two legacy-shape mappers drop it.

### Goals

- **G1**: `FileEnvelope` accepts an optional `photo_uuid`, validated as a UUID, and keeps forbidding every other
  unknown key.
- **G2**: The published value-shape contract (`FILE_ENVELOPE_SCHEMA`, and through it the controls catalog)
  declares `photo_uuid` as an optional UUID string.
- **G3**: The submit path round-trips `photo_uuid` on all four upload types, the legacy shapes included, and
  rejects a malformed value.
- **G4**: The change ships in a published parrot-formdesigner release that FieldSync (P2) can require.

### Non-Goals (explicitly out of scope)

- Generating or assigning `photo_uuid` anywhere in formdesigner. **U1 was resolved as (a), accept only**: clients
  generate the value (P3), and FieldSync resolves envelopes without one (P2). The upload endpoint
  (`api/file_upload.py`) is not changed.
- Uniqueness of `photo_uuid` within an answer, a field, a root submission or a tenant, and binding a UUID to its
  content. FieldSync P2 owns these with the full history (U3, resolved: no).
- Canonicalizing the stored string. The submit path keeps the value as sent; consumers compare parsed UUIDs.
- Renderers. html5, pdf and adaptive_card read `filename` (and `thumbnail_url`), a2ui passes the value through
  whole, and teams links to the web form. None rebuilds an envelope (proposal F006).
- Pre-existing envelope gaps in the `postgres_table`, `asyncdb_store`, `csv_file` and `gsheet` sinks. They fail or
  stringify any envelope, with or without `photo_uuid` (proposal F012).
- Raising FieldSync's parrot-formdesigner pin. That belongs to P2, in the FieldSync repository.
- Deferred: `model_dump(mode="json")` in `handle_file_upload`'s response (`api/file_upload.py:345-346`). Under U1
  (a) the endpoint never sets `photo_uuid`, so the Python-mode dump never meets a `UUID`. Build it when the endpoint
  starts accepting or assigning one (U1 option b).
- Deferred: `photo_uuid` in the LLM-facing `value_example` envelopes of `tools/field_helpers.py`. No goal needs
  it. Justified if an agent tool is expected to produce identities.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:3776a7a8b0bfea30937226cad3a687779dc0a70f43761394232c3cd575461e4a evaluation_digest=sha256:364fe980f5cb54758d404ee8a0596ec2971427020ec82eca6820c17644ec82dc rules_version=1 status=pass -->

No eligible decisions govern subsystems: none

## 2. Architectural Design

### Overview

Three small changes to existing code, with no new module or file:

1. **Contract.** Add `photo_uuid: uuid.UUID | None = None` to `FileEnvelope`, and
   `"photo_uuid": {"type": ["string", "null"], "format": "uuid"}` to `FILE_ENVELOPE_SCHEMA`.
   `additionalProperties: False` and `extra="forbid"` stay. The controls snapshot is regenerated with its script.
2. **Submit path.** In `services/validators.py`:
   - Both legacy mappers copy `photo_uuid` when the source item carries the key, and add nothing when it does not.
   - `_validate_by_type` gains one trailing check for the four upload types. When an envelope dict (or a list item)
     carries a `photo_uuid` that is neither `None` nor a canonical UUID string, it appends one error per offending
     value. The value is otherwise left exactly as submitted.
3. **Release.** Publishing is an external completion dependency. The repository owner cuts the release; this
   feature does not bump `version.py`.

Values accepted by the submit check are canonical 8-4-4-4-12 hexadecimal strings, case-insensitive, which is the
form `crypto.randomUUID()` and `str(uuid.uuid4())` produce and the form JSON Schema `format: uuid` describes. A
non-string value (number, object) is rejected too.

### Component Diagram

```
client envelope ──→ FormValidator._coerce_value ──→ _validate_by_type ──→ sanitized_data ──→ storage
   (P3 adds          (legacy mappers now carry       (+ photo_uuid format                (whole dict,
    photo_uuid)       photo_uuid; M2)                  check; M2)                          unchanged)

FileEnvelope model (M1) ──→ /file-upload response   (endpoint unchanged; photo_uuid always null)
FILE_ENVELOPE_SCHEMA (M1) ──→ controls catalog ──→ catalog clients
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `FileEnvelope` | modifies | one optional field |
| `FILE_ENVELOPE_SCHEMA` | modifies | one optional property; reused by `_UNION_SHAPES` and the MULTI_UPLOAD items shape, so all four types pick it up |
| `FormValidator._validate_by_type` | modifies | one trailing check |
| `_map_legacy_dropzone`, `_map_legacy_multi_upload_item` | modifies | carry the key |
| `scripts/generate_form_controls_snapshot.py` | uses | regenerates `tests/fixtures/form_controls_snapshot.json` |

### Data Models

```python
class FileEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # ... existing seven fields unchanged ...
    photo_uuid: uuid.UUID | None = Field(default=None, description="Stable identity of this attachment occurrence")
```

### New Public Interfaces

None beyond the new model field and schema property. The validator helper is module-private.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: envelope contract | R6 | `FileEnvelope` — verified: `core/file_envelope.py:41`; `FILE_ENVELOPE_SCHEMA` — verified: `renderers/jsonschema.py:102`; snapshot script — verified: `tests/unit/test_controls_registry.py:307-310` | G1, G2, AC1, AC2, AC3 | one field + import, one schema property | ~4 |
| M2: submit-path round-trip and check | R7 | upload branches of `_validate_by_type` — verified: `services/validators.py:1374-1412`; mappers — verified: `services/validators.py:91-134`; stdlib `re` (already imported, `validators.py:12`). Nothing covers the format check: Does NOT Exist any UUID validator in `services/validators.py` or the package (query: `grep -rn -i "uuid_pattern\|_UUID_RE\|is_valid_uuid" src/`; `grep -n -i uuid services/validators.py` → no matches) | G3, AC4, AC5, AC6 | 1 regex constant, 1 private helper, 2 mapper lines, 1 call site | ~25 |
| M3: release | R1-exempt (hard constraint) | `version.py` dynamic version — verified: `pyproject.toml:80-81`; owner-run release command — verified: `.claude/commands/release.md:26-30` | G4, AC8 | none (external action) | 0 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 1 · external 1 · deferred 2 · est. new LOC ~29

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | field name, type, default, description; schema fragment exactly as in §2 Overview | — |
| M2 | yes | helper signature and error wording in the skeleton; check placed before the final `return errors` | — |
| M3 | no | — | a release is the repository owner's act, not code |

### Module 1: Envelope contract
- **Path**: `packages/parrot-formdesigner/src/parrot_formdesigner/core/file_envelope.py`,
  `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/jsonschema.py`,
  `packages/parrot-formdesigner/tests/fixtures/form_controls_snapshot.json` (regenerated, never hand-edited)
- **Responsibility**: declare `photo_uuid` on the model and in the published schema.
- **Depends on**: existing code only.
- **Interface Skeleton**:
  ```python
  # core/file_envelope.py  (modifies core/file_envelope.py:11 and :41)
  import uuid

  from pydantic import BaseModel, ConfigDict, Field  # verified: core/file_envelope.py:11

  class FileEnvelope(BaseModel):  # verified: core/file_envelope.py:16
      """... existing docstring; Attributes gains:
          photo_uuid: Stable identity of this attachment occurrence (UUID),
              generated by the client when the file is attached and preserved
              across drafts, retries and revisions. None when the client sent
              none; the host resolves it (FieldSync P2). Never assigned here.
      """
      model_config = ConfigDict(extra="forbid")  # unchanged
      checksum: str | None = Field(default=None, description="SHA-256 hash")  # verified: :41
      photo_uuid: uuid.UUID | None = Field(default=None, description="Stable attachment identity (UUID)")

  # renderers/jsonschema.py  (modifies renderers/jsonschema.py:102)
  FILE_ENVELOPE_SCHEMA: dict[str, Any] = {
      "type": "object",
      "properties": {
          # ... existing seven properties unchanged ...
          "photo_uuid": {"type": ["string", "null"], "format": "uuid"},
      },
      "required": ["filename", "content_type", "size"],   # unchanged
      "additionalProperties": False,                       # unchanged
  }
  ```

### Module 2: Submit-path round-trip and check
- **Path**: `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py`
- **Responsibility**: carry `photo_uuid` through the legacy mappers, and reject a malformed value at submit.
- **Depends on**: none (it reads dicts and does not import M1's field).
- **Interface Skeleton**:
  ```python
  # services/validators.py  (modifies validators.py:71, :91, :113, :1412)
  _PHOTO_UUID_PATTERN = re.compile(
      r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
  )  # placed after _FILE_ENVELOPE_REQUIRED_KEYS, verified: validators.py:71

  def _photo_uuid_errors(value: Any, label: str) -> list[str]:
      """Return one error per malformed ``photo_uuid`` in an upload value.

      Trust boundary: this runs on client-submitted data. ``value`` is the
      coerced upload value: a dict (FILE, IMAGE, single IMAGE_DROPZONE), a list
      of dicts (IMAGE_DROPZONE, MULTI_UPLOAD) or a legacy string. Strings,
      non-dict list items and dicts without the key yield no error (other
      checks own those shapes). A present key whose value is ``None`` is valid.
      Any other value that is not a string matching ``_PHOTO_UUID_PATTERN`` is
      an error, worded ``"{label} photo_uuid must be a UUID"`` for a dict and
      ``"{label} item {i} photo_uuid must be a UUID"`` for list item ``i``.
      The value itself is never modified.
      """

  def _map_legacy_dropzone(value: dict) -> dict:  # verified: validators.py:91
      """... existing docstring; adds: a ``photo_uuid`` key present on ``value``
      is copied unchanged; when absent, the result has no ``photo_uuid`` key."""

  def _map_legacy_multi_upload_item(item: dict) -> dict:  # verified: validators.py:113
      """... same rule for ``item``."""

  # FormValidator._validate_by_type — immediately before its final ``return errors``
  # (verified: validators.py:1412, the line after the MULTI_UPLOAD branch):
  #     if ft in (FieldType.FILE, FieldType.IMAGE, FieldType.IMAGE_DROPZONE, FieldType.MULTI_UPLOAD):
  #         errors.extend(_photo_uuid_errors(value, label))
  ```

### Module 3: Release
- **Path**: none in this branch.
- **Responsibility**: after the merge to `dev`, ask the repository owner for a parrot-formdesigner release
  containing M1 and M2, and record the published version in the FieldSync P2 spec (not here).
- **Depends on**: M1, M2 merged.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_photo_uuid_accepted` | M1 | `FileEnvelope(..., photo_uuid=<uuid4 str>)` validates; `model_dump(mode="json")["photo_uuid"]` equals the canonical string (`tests/unit/test_file_envelope.py`) |
| `test_photo_uuid_defaults_none` | M1 | omitted → `None`; existing `test_extra_forbid` keeps passing for another unknown key |
| `test_photo_uuid_malformed_rejected` | M1 | `photo_uuid="not-a-uuid"` raises `ValidationError` |
| `test_file_envelope_schema_photo_uuid` | M1 | the schema property exists with `{"type": ["string", "null"], "format": "uuid"}`, is not required, and `additionalProperties` stays `False` (`tests/unit/test_jsonschema_file_envelope.py`) |
| `test_photo_uuid_round_trip_all_upload_types` | M2 | FILE, IMAGE, IMAGE_DROPZONE (dict and list), MULTI_UPLOAD: valid UUID and `None` pass and survive unchanged in `sanitized_data` (`tests/unit/test_validator_file_envelope.py`) |
| `test_photo_uuid_malformed_rejected_submit` | M2 | `"not-a-uuid"`, `123`, `{}` and a braced UUID each produce the documented error, with the item index for lists |
| `test_photo_uuid_absent_unchanged` | M2 | an envelope without the key validates as before and gains no key |
| `test_legacy_mappers_carry_photo_uuid` | M2 | both legacy shapes with the key keep it after mapping; without it, the result has no `photo_uuid` key |

### Integration Tests

| Test | Description |
|---|---|
| `test_form_controls_snapshot_is_fresh` (existing, `tests/unit/test_controls_registry.py:318`) | the regenerated snapshot matches the published catalog |
| `test_file_upload_returns_envelope` (existing, extended, `tests/integration/test_file_upload.py`) | the upload response carries `"photo_uuid": null`: the endpoint never assigns one (U1 a) |
| `test_a2ui_prefill_preserves_photo_uuid` (`tests/integration/test_a2ui_form_cycle.py`) | a prefilled IMAGE envelope carrying `photo_uuid` comes back unchanged in the surface's `dataModel.answers` |

### Validation Contract

tests:
- packages/parrot-formdesigner/tests/unit/test_file_envelope.py
- packages/parrot-formdesigner/tests/unit/test_jsonschema_file_envelope.py
- packages/parrot-formdesigner/tests/unit/test_validator_file_envelope.py
- packages/parrot-formdesigner/tests/unit/test_controls_registry.py
- packages/parrot-formdesigner/tests/integration/test_file_upload.py
- packages/parrot-formdesigner/tests/integration/test_a2ui_form_cycle.py
markers: none

### Test Data / Fixtures

```python
VALID = "9ced0b6f-9ff1-4ac8-849f-f392597dc84e"
ENVELOPE = {"filename": "a.jpg", "content_type": "image/jpeg", "size": 10,
            "blob_ref": "s3://b/k", "checksum": "sha256:ab", "photo_uuid": VALID}
```

---

## 5. Acceptance Criteria

- [ ] **AC1** `FileEnvelope` accepts `photo_uuid` as a UUID or `None` (default `None`), rejects a malformed value,
      serializes it as a canonical string in JSON mode, and still raises `extra_forbidden` for any other unknown key.
- [ ] **AC2** `FILE_ENVELOPE_SCHEMA` declares `photo_uuid` as `{"type": ["string", "null"], "format": "uuid"}`, not
      required, with `additionalProperties: False` kept. A `jsonschema.validate` of an envelope carrying a valid
      `photo_uuid` passes for all four upload-type shapes.
- [ ] **AC3** `tests/fixtures/form_controls_snapshot.json` is regenerated by
      `packages/parrot-formdesigner/scripts/generate_form_controls_snapshot.py`, not hand-edited.
- [ ] **AC4** `FormValidator.validate` keeps a valid `photo_uuid` (or `None`) unchanged in `sanitized_data` for
      FILE, IMAGE, IMAGE_DROPZONE (dict and list) and MULTI_UPLOAD.
- [ ] **AC5** `FormValidator.validate` reports a field error for a present, non-null `photo_uuid` that is not a
      canonical UUID string, naming the list index for multi-file values.
- [ ] **AC6** Both legacy-shape mappers carry a supplied `photo_uuid` and add none when absent. Envelopes without
      the key validate exactly as before.
- [ ] **AC7** The `/file-upload` endpoint is unchanged in behaviour and its response carries `"photo_uuid": null`.
- [ ] **AC8** A parrot-formdesigner release containing AC1–AC6 is published by the repository owner (external
      completion dependency, tracked outside this branch).
- [ ] **AC9** The §4 Validation Contract passes, and `ruff check` / `black --check` pass on the touched files.
- [ ] **AC10** The page declared in §10 exists under `wiki/` (`parrot sdd techwiki check`).
- [ ] **AC11** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External
      Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

### Verified Imports

```python
from parrot_formdesigner.core.file_envelope import FileEnvelope, UPLOAD_FIELD_TYPES  # verified: core/file_envelope.py:16, :44
from parrot_formdesigner.renderers.jsonschema import FILE_ENVELOPE_SCHEMA  # verified: renderers/jsonschema.py:93
from parrot_formdesigner.services.validators import FormValidator  # verified: tests/unit/test_validator_file_envelope.py:7
from parrot_formdesigner.core.schema import FormField, FormSchema, FormSection  # verified: services/validators.py:23
from parrot_formdesigner.core.types import FieldType  # verified: services/validators.py:24
```

### Existing Class Signatures

```python
# core/file_envelope.py
class FileEnvelope(BaseModel):                       # line 16
    model_config = ConfigDict(extra="forbid")        # line 33
    filename: str                                    # line 35
    content_type: str                                # line 36
    size: int  # ge=0                                # line 37
    blob_ref: str | None = None                      # line 38
    data_url: str | None = None                      # line 39
    thumbnail_url: str | None = None                 # line 40
    checksum: str | None = None                      # line 41

# services/validators.py
_FILE_ENVELOPE_REQUIRED_KEYS = ("filename", "content_type", "size")   # line 71
def _is_file_envelope_shaped(value: Any) -> bool                     # line 74
def _map_legacy_dropzone(value: dict) -> dict                        # line 91
def _map_legacy_multi_upload_item(item: dict) -> dict                # line 113
class FormValidator:                                                 # line 206
    async def validate(self, form: FormSchema, data: dict[str, Any], *, locale: str = "en", ...) -> ValidationResult  # line 227
    def _coerce_value(self, value: Any, field: FormField) -> Any     # line 952
    def _validate_by_type(self, value: Any, field: FormField, label: str) -> list[str]  # line 1239; final return at 1412
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `photo_uuid` schema property | `_UNION_SHAPES` FILE/IMAGE/IMAGE_DROPZONE, MULTI_UPLOAD items | shared dict reference | `renderers/jsonschema.py:128-135, 212-213` |
| `_photo_uuid_errors` | `FormValidator._validate_by_type` | call before `return errors` | `services/validators.py:1412` |

### Does NOT Exist (Anti-Hallucination)

- ~~any UUID-format helper in `services/validators.py` or elsewhere in the package~~ (query:
  `grep -rn -i "uuid_pattern\|_UUID_RE\|is_valid_uuid" packages/parrot-formdesigner/src/` → none)
- ~~`FileEnvelope.photo_uuid`~~ before this feature
- ~~an identity argument on `_finalize_envelope` or `_process_file_part`~~ — and none is added (U1 a)
- ~~a JSON Schema validation of submissions~~ — the submit path never runs `FILE_ENVELOPE_SCHEMA`; only
  `_validate_by_type` checks envelopes
- ~~`import uuid` in `core/file_envelope.py`~~ — M1 adds it

### Edit Sites (Blueprint Anchors)

Verified against: `92f36c91fd`. Paths are relative to `packages/parrot-formdesigner/`.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `src/parrot_formdesigner/core/file_envelope.py` | MODIFY | `from pydantic import BaseModel, ConfigDict, Field` | `file_envelope.py:11` | 1 |
| `src/parrot_formdesigner/core/file_envelope.py` | MODIFY | `checksum: str \| None = Field(default=None, description="SHA-256 hash")` | `file_envelope.py:41` | 1 |
| `src/parrot_formdesigner/renderers/jsonschema.py` | MODIFY | `"checksum": {"type": ["string", "null"]},` | `jsonschema.py:102` | 1 |
| `src/parrot_formdesigner/services/validators.py` | MODIFY | `_FILE_ENVELOPE_REQUIRED_KEYS = ("filename", "content_type", "size")` | `validators.py:71` | 1 |
| `src/parrot_formdesigner/services/validators.py` | MODIFY | `def _map_legacy_dropzone(value: dict) -> dict:` | `validators.py:91` | 1 |
| `src/parrot_formdesigner/services/validators.py` | MODIFY | `def _map_legacy_multi_upload_item(item: dict) -> dict:` | `validators.py:113` | 1 |
| `src/parrot_formdesigner/services/validators.py` | MODIFY | `errors.append(f"{label} item {i} is missing keys: {', '.join(missing)}")` followed by a blank line and `return errors` (the anchor line alone occurs 2 times, at 1397 and 1410; use the 1410 one, inside the MULTI_UPLOAD branch) | `validators.py:1410-1412` | 2 (use context) |
| `tests/fixtures/form_controls_snapshot.json` | MODIFY (regenerate) | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Optional envelope fields: `X | None = Field(default=None, description=...)`, schema type `["<type>", "null"]`
  (`core/file_envelope.py:38-41`, `renderers/jsonschema.py:98-102`).
- Validator error wording: `"{label} is ..."` / `"{label} item {i} ..."` (`services/validators.py:1376-1410`).
- Envelope detection stays `_is_file_envelope_shaped` (`services/validators.py:74`). The new check does not depend
  on it: any dict carrying the key is checked.
- Run tests from the worktree with `PYTHONPATH=packages/parrot-formdesigner/src`.

### Known Risks / Gotchas

- **Compatibility tightening.** A malformed `photo_uuid` is accepted today, and partial saves keep original values
  even when validation reports errors. No producer was found in `fieldsync/` or `navigator-svelte/src`, but a
  stored malformed value would now fail a later submit. *Mitigation*: the error names the field and the item, so a
  re-attach fixes it.
- **Model vs submit strictness.** Pydantic's `uuid.UUID` also accepts braced, URN and unhyphenated forms; the
  submit check accepts only the canonical form. The model is built only by the upload endpoint, which never sets
  the field (U1 a), so the two never disagree on live data. The spec keeps them as they are rather than adding a
  custom model validator.
- **Catalog clients.** Clients already send undeclared envelope keys (`tags`, `insight`) that the schema forbids
  (proposal F013), so catalog enforcement on clients is weaker than the FEAT-448 comments suggest. The schema change
  is still required for the contract to be truthful.
- **Snapshot.** A hand-edited snapshot hides drift. Regenerate it with the script.
- **Release ordering.** P3 must not ship a client that sends `photo_uuid` until a release with AC1–AC6 is where its
  catalog comes from (series table: P3 depends on P1, P2).

### External Dependencies

None. `uuid` and `re` are standard library; `pydantic` and `jsonschema` are already declared.

---

## Consequences

<!-- decision-audit: input_digest=sha256:3776a7a8b0bfea30937226cad3a687779dc0a70f43761394232c3cd575461e4a evaluation_digest=sha256:364fe980f5cb54758d404ee8a0596ec2971427020ec82eca6820c17644ec82dc rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/juanfran1512/Documents/navigator/AI-BOTS/ai-parrot/sdd/specs/formdesigner-photo-uuid.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: not recorded
- Unmapped tags: contract, fieldsync, file-envelope, photo-identity, upload
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "contract",
      "fieldsync",
      "file-envelope",
      "photo-identity",
      "upload"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/juanfran1512/Documents/navigator/AI-BOTS/ai-parrot/sdd/specs/formdesigner-photo-uuid.spec.md"
    }
  ],
  "evaluation_digest": "sha256:364fe980f5cb54758d404ee8a0596ec2971427020ec82eca6820c17644ec82dc",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:3776a7a8b0bfea30937226cad3a687779dc0a70f43761394232c3cd575461e4a",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **U1: Does the upload endpoint assign `photo_uuid`?** — *Resolved 2026-12-18 (Juan)*: (a) accept only. The
      endpoint neither assigns nor accepts an identity. Clients generate the UUID and merge it onto the returned
      envelope (P3); P2 resolves envelopes without one.
- [x] **U2: Must a server-assigned value survive a replayed upload?** — moot under U1 (a).
- [x] **U3: Reject a repeated `photo_uuid` within one multi-file answer in formdesigner?** — *Resolved 2026-12-18
      (Juan)*: no. FieldSync P2 owns uniqueness.
- [ ] **Release timing.** When will the repository owner cut the parrot-formdesigner release that carries this
      change? — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (the proposal already passed a codex adversarial review, folded and triaged in
> `sdd/state/FEAT-1045/reviews/codex-2026-12-18.triage.md`; the proposal's status is `review`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## Worktree Strategy

- **Isolation**: one feature worktree, `feat-FEAT-1045-formdesigner-photo-uuid`, from `origin/dev`.
- **Module dependency graph**: none between M1 and M2 (M2 reads dicts and does not import M1's field). M3 follows
  the merge and is not a task.
- **Shared files**: none. M1 touches `core/file_envelope.py`, `renderers/jsonschema.py` and the snapshot; M2
  touches `services/validators.py`.
- **Exclusive resources**: the snapshot regeneration (M1) writes a shared fixture; run it once, inside M1's task.
- **Cross-feature dependencies**: none upstream. Downstream: FieldSync P2 and navigator-svelte P3 wait for the
  release.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/outputs/formdesigner-file-envelope-photo-uuid.md` — create: the `photo_uuid` field, who generates it
    (client, U1 a), the submit-time format check, and the fact that formdesigner never assigns or deduplicates it.
- **API modules**:
  - `parrot_formdesigner.core.file_envelope`
  - `parrot_formdesigner.services.validators`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-18 | Juan (with Claude) | Initial draft from the FEAT-1045 proposal; U1 = a, U3 = no |
