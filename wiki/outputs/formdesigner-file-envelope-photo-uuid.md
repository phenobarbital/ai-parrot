---
title: FileEnvelope photo_uuid
summary: Optional, client-generated attachment identity on parrot-formdesigner upload envelopes (FEAT-1045).
---

# FileEnvelope photo_uuid

## Purpose
FieldSync needs every photo attached to a form to keep one permanent identity that survives edits, moves inside an
array and revisions. `photo_uuid` is that identity. Before FEAT-1045 the `FileEnvelope` model and the published
`FILE_ENVELOPE_SCHEMA` rejected the key (`extra="forbid"` / `additionalProperties: false`), so a client could not send
it and the submit path never checked it. The field is now declared, round-tripped and format-checked.

## Public API
- [`FileEnvelope`](ref:parrot_formdesigner.core.file_envelope) — upload value shape; optional `photo_uuid`
- [`PHOTO_UUID_PATTERN`](ref:parrot_formdesigner.core.file_envelope) — canonical UUID pattern shared by model and validator
- [`FormValidator`](ref:parrot_formdesigner.services.validators) — rejects a malformed `photo_uuid` at submit

## Configuration & Parameters
- **Type**: `str | None`, default `None`. It is a plain string, not `uuid.UUID`, so the value is kept exactly as sent
  (no lowercasing) and `model_dump()` stays JSON-serializable.
- **Format**: canonical 8-4-4-4-12 hexadecimal, case-insensitive (`PHOTO_UUID_PATTERN`). Braced, URN and unhyphenated
  forms are rejected.
- **Null semantics**: absent and `null` are both valid and mean "the client sent no identity"; the host resolves it.
- **Published schema**: `FILE_ENVELOPE_SCHEMA` declares `"photo_uuid": {"type": ["string", "null"], "format": "uuid"}`,
  not required, with `additionalProperties: false` kept. It reaches the FILE, IMAGE, IMAGE_DROPZONE and MULTI_UPLOAD
  shapes and the controls snapshot (`tests/fixtures/form_controls_snapshot.json`, regenerated with
  `scripts/generate_form_controls_snapshot.py`).
- **Submit check**: `FormValidator._validate_by_type` applies the same pattern to all four upload types. Error wording:
  `"{label} photo_uuid must be a UUID"` for a dict and `"{label} item {i} photo_uuid must be a UUID"` for list item `i`.
  The legacy IMAGE_DROPZONE and MULTI_UPLOAD mappers carry the key through, so legacy-shaped values are checked too.

## Usage Examples
```python
import uuid

from parrot_formdesigner.core.file_envelope import FileEnvelope

envelope = FileEnvelope(
    filename="a.jpg",
    content_type="image/jpeg",
    size=1024,
    photo_uuid=str(uuid.uuid4()),
)
payload = envelope.model_dump()  # photo_uuid is kept exactly as sent
```

## Gotchas
- **The client generates it.** The `/file-upload` endpoint never assigns or accepts one: its response carries
  `"photo_uuid": null`. There is no server-side generator.
- **No uniqueness or content binding here.** Formdesigner checks format only; duplicates inside an answer and the
  binding between an identity and its content belong to the host (FieldSync P2).
- **Uploads nested in an `ARRAY` field are not checked** by the submit validator in this release.
- **Unknown envelope keys on submit are still not closed**, because clients send extra keys such as `tags` and
  `insight`; only `photo_uuid` is format-checked.
- The published schema property and the controls snapshot must stay in sync:
  `test_form_controls_snapshot_is_fresh` fails if the snapshot is edited by hand or left stale.

## Related
- [Orphan upload cleanup](formdesigner-orphan-upload-cleanup.md) — the same `/file-upload` endpoint
