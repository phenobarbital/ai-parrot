---
kind: inline
jira_key: null
fetched_at: 2026-12-18T14:30:00-04:00
summary_oneline: Optional photo_uuid on parrot_formdesigner FileEnvelope (spec P1 of FieldSync photo-copy series)
---

Add an optional photo_uuid (UUID) to parrot_formdesigner FileEnvelope (core/file_envelope.py, extra=forbid) so
FieldSync can give each attached photo a stable identity across revisions. Source: fieldsync
sdd/proposals/photo-copy-stores-photos.brainstorm.md (origin/dev c73a414d1), sections 'Photo identity (amendment,
2026-12-18)' and 'Review decisions' > Spec series row P1. Scope P1 only: the field is optional, validated as UUID,
round-tripped by every serializer and renderer that builds or reads a FileEnvelope, and released in a new
parrot-formdesigner version. Open question to resolve with Jesus: whether _finalize_envelope (api/file_upload.py)
should generate it server-side or only accept a client-generated one. Reproduce each behaviour claim against the
real model, then run codex adversarial before the spec.

## Upstream excerpts (fieldsync c73a414d1)

- Amendment, "Submission and client contract": "Generate a UUIDv4 once when the client adds an attachment, before
  offline persistence or upload retries. Persist it in the attachment envelope as `photo_uuid`. [...] Verify that
  every serializer, including the shared `FileEnvelope` model, accepts and round-trips the field. If the installed
  contract rejects or strips it, release the compatible upstream model before enabling the client change."
- Spec series, row P1: "ai-parrot (`parrot-formdesigner`) | `FileEnvelope` gains optional `photo_uuid`
  (`extra="forbid"` rejects it today); round-trip through every serializer; release | depends on —".
- Open question (Owner: Jesus Lara): "Who generates `photo_uuid`: the client when the photo is attached (amendment),
  or the server in the upload endpoint (`_finalize_envelope`) with clients only preserving it? Server-side would cover
  every client (rep app, public form, Teams renderer) without a client change; the amendment's case for the client is
  stability across offline upload retries."
