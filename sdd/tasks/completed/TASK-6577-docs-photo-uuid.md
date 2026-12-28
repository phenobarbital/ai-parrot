# TASK-6577: Documentation — wiki/outputs/formdesigner-file-envelope-photo-uuid.md

**Feature**: FEAT-1045 — Optional photo_uuid on FileEnvelope
**Spec**: `sdd/specs/formdesigner-photo-uuid.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6574, TASK-6575
**Assigned-to**: unassigned

---

## Context

Spec §10 (`docs.policy: required`). One wiki page documents the field, who generates it, the submit-time check
and what formdesigner deliberately does not do.

---

## Scope

**Ladder**: documentation for spec §10 · est. 0 source LOC

- Create `wiki/outputs/formdesigner-file-envelope-photo-uuid.md` from `sdd/templates/techwiki-page.md`, covering:
  - `FileEnvelope.photo_uuid` (`str | None`, canonical UUID, kept as sent) and `PHOTO_UUID_PATTERN`;
  - who generates it: the client when the photo is attached (decision U1 = a); the upload endpoint never assigns
    or accepts one, and its response carries `null`;
  - the submit-time check in `FormValidator` (error wording, legacy shapes carried through);
  - gotchas: no uniqueness or content binding here (host's job, FieldSync P2); uploads nested in an `ARRAY` are not
    checked; the published schema property and the controls snapshot.

**NOT in scope**: any code change.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/formdesigner-file-envelope-photo-uuid.md` | CREATE | feature page |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot_formdesigner.core.file_envelope import FileEnvelope, PHOTO_UUID_PATTERN  # FileEnvelope verified: core/file_envelope.py:16; PHOTO_UUID_PATTERN created by TASK-6574
from parrot_formdesigner.services.validators import FormValidator  # verified: services/validators.py:206
```

### Existing Signatures to Use
- Template: `sdd/templates/techwiki-page.md` (frontmatter `title`, `summary`; sections Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas, Related).
- Neighbouring page style: `wiki/outputs/formdesigner-orphan-upload-cleanup.md`.

### Does NOT Exist
- ~~a server-side `photo_uuid` generator~~ — do not document one
- ~~`ref:` targets other than defining modules~~ — use `ref:parrot_formdesigner.core.file_envelope` and `ref:parrot_formdesigner.services.validators`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/outputs/formdesigner-file-envelope-photo-uuid.md", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Copy the template to the target path and fill each section from the Scope list — *why*: `techwiki check`
   validates the structure.
2. Write a usage example that builds a `FileEnvelope` with `photo_uuid=str(uuid.uuid4())`.
3. Run the Validation Command.

### `wiki/outputs/formdesigner-file-envelope-photo-uuid.md` (CREATE)
```markdown
---
title: FileEnvelope photo_uuid
summary: Optional, client-generated attachment identity on parrot-formdesigner upload envelopes (FEAT-1045).
---

# FileEnvelope photo_uuid

## Purpose
<!-- FILL IN: why the field exists (stable identity per attached photo across revisions, FieldSync photo copy) -->

## Public API
- [`FileEnvelope`](ref:parrot_formdesigner.core.file_envelope) — upload value shape; optional `photo_uuid`
- [`PHOTO_UUID_PATTERN`](ref:parrot_formdesigner.core.file_envelope) — canonical UUID pattern shared by model and validator
- [`FormValidator`](ref:parrot_formdesigner.services.validators) — rejects a malformed `photo_uuid` at submit

## Configuration & Parameters
<!-- FILL IN: field type, format, null semantics, published schema property -->

## Usage Examples
<!-- FILL IN: python example -->

## Gotchas
<!-- FILL IN: the four gotchas from Scope -->

## Related
- [Orphan upload cleanup](formdesigner-orphan-upload-cleanup.md) — the same `/file-upload` endpoint
```

### FILL IN checklist
- [ ] the four `FILL IN` sections — bounded by spec §10 and the Scope list

---

## Acceptance Criteria

- [ ] The page exists and `parrot sdd techwiki check` passes (spec AC10).

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/formdesigner-photo-uuid.spec.md --root .`

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6574 and TASK-6575 are `done`.
2. Set this task `in-progress` in the per-spec index; commit only that file.
3. Write the page; run the Validation Command.
4. Commit only the page; close with `parrot sdd task close TASK-6577 formdesigner-photo-uuid verified`.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (fallback sequential loop)
**Date**: 2026-12-18
**Notes**: Wiki page created; `parrot sdd techwiki check` reports "Docs: required — ok".

**Deviations from spec**: none
