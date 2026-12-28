# Changelog

All notable changes to `parrot-formdesigner` will be documented in this file.

## [Unreleased]

### Added

- **Loop question (FEAT-1083)**: an `ARRAY` of `GROUP` with a `repeat` block repeats its questions, driven by a button or by
  an integer question. Rules inside an entry read that entry first. The JSON Schema carries `x-repeat`.
  Without `max_items`, a Loop accepts 100 entries.
- **Voice forms — barge-in (FEAT-654)**: `hands_free.barge_in` (default `true`, a client-side
  ceiling) tells v2 clients they may keep the microphone armed during narration and cancel
  playback on speech onset. Enumerated select options are narrated one segment per item
  (`q:<uid>:options_intro`, `q:<uid>:opt:<n>`, `audio_segment.kind: "option"`) with a
  `pause:<option_pause_ms>` gap (`VoiceFormConfig.option_pause_ms`, default 500 ms, per-field
  `meta.voice.option_pause_ms`). Protocol v1 audio is unchanged.
- **Audio forms: client-submit mode** (FEAT-656): `start_session.submit_mode: "client"` (protocol v2 only,
  default `"server"`) makes `review_confirm` validate the answers and reply `answers_ready{data,
  plausibility_summary?}` without persisting anything, so the host can submit through its own endpoint.
  `SubmissionPipeline.attach_verdicts` is now public.

### Changed

- **The rows of every `ARRAY` are now validated (FEAT-1083)**, except relational `embed` arrays. A submission with a blank
  required row or a wrong type used to pass and is now rejected with keys like `names[0]`. Review forms with `ARRAY` fields
  before upgrading. In a row, a question of a nested `GROUP` is a key of the row itself, not of a nested object.
  `NUMBER` and `INTEGER` answers that are not finite are rejected, at the root too.
- An `ARRAY` whose rows hold a remote-response question accepts 100 rows unless `max_items` says otherwise (FEAT-1083):
  each row makes one outbound call.
- HTML, A2UI, PDF, Adaptive Card, Teams, Telegram and audio refuse a form with a Loop.
- **Rules — yes/no answers match legacy `"0"`/`"1"` values (NAV-10726)**: `RuleEvaluator`
  now compares an answer and a rule value as yes/no when either side is a boolean (`eq`, `neq`,
  `in`, `not_in`, `contains`, `not_contains`), the same way navigator-svelte's `condition-engine.ts`
  does (`"true"`/`"yes"`/`"y"`/`"1"` and `"false"`/`"no"`/`"n"`/`"0"`). This works in both
  directions: `false` now matches `eq "0"` and `true` now matches `eq "1"`, and `neq` / `not_in`
  stop matching in the same cases. Submission validation uses the same evaluator, for every
  submission (web and voice). So a follow-up an adopted legacy form guards with such a rule can
  now be shown where it was hidden, or hidden where it was shown: a required follow-up can now
  produce a required-field error for an API client that omitted it, or stop producing one.
- **Voice forms — spoken rejection, review and success line (NAV-10726, protocol v2)**:
  `answer_rejected` (code `NO_MATCH`), `review_prompt` (the full review and every short
  re-prompt) and `form_complete` carry `audio_keys`, the segments a client plays. v1 is unchanged.
- **Voice forms — active-session resume hint (FEAT-655)**: `SESSION_ACTIVE` now carries the
  `session_id` and `form_uid` of the session holding the user's slot (same tenant only), so clients
  can offer "Continue where you left off". The active marker (`active_ttl_seconds`, 600 s, refreshed
  on every saved answer) and the resume snapshot (`voice.resume_ttl_seconds`, per form) have
  separate TTLs. `AudioSessionStore(ttl_seconds=…)` is replaced by
  `resume_ttl_seconds` / `active_ttl_seconds`.
- **NetworkNinja importer — multi-photo questions are `MULTI_UPLOAD`**:
  `FIELD_IMAGE_UPLOAD_MULTIPLE` now imports as `FieldType.MULTI_UPLOAD`
  (keeping `meta.accept = "image/*"`) instead of `FieldType.FILE` with a
  `meta.multiple` flag. `FILE` is single-cardinality everywhere else in the
  library (`is_single_cardinality`, the `/file-upload` handler, the
  validator's list refusal), so the old spelling produced schemas the
  library's own validator flagged on every real multi-photo answer.
  Forms already imported keep working as they are stored; re-import (or a
  registry-based patch) is what moves them to the new spelling.

### Fixed

- A blank (`""`) optional answer to a number, rating, upload, place, availability or credit-card question no longer raises:
  it counts as unanswered (FEAT-1083).
- Cloning a form with conditions no longer fails: the rules follow the new field identities (FEAT-1083).

### Added

- **Idempotent file upload — `X-Parrot-Client-Upload-Id`**: the `/file-upload`
  route accepts a client-chosen upload id. The same id for the same field
  names the SAME blob (`BlobMetadata.blob_id`, derived by hashing the id with
  the tenant, form and field, then with the file's own SHA-256 — so a retry
  that reorders the parts of a multi-upload still names each file's own blob;
  the raw header is never a storage key), so a retried upload returns the same `blob_ref` / `thumbnail_url` /
  checksum and stores no duplicate. Built for offline devices that replay a
  photo until the server answers (FieldSync NAV-10040). The thumbnail follows
  the photo's id; `X-Parrot-Prior-Blob-Ref` no longer deletes the blob the
  request just wrote. Without the header nothing changes. Ids over 128
  characters answer 400. Custom `AbstractBlobStorage` backends that ignore
  `blob_id` keep today's behaviour.

- **FEAT-544 — A2UI v1.0 Form Renderer**: a new `a2ui` render format
  (`GET /api/v1/{tenant}/forms/{form_uid}/render/a2ui`) lowers a
  `FormSchema` into a Basic-Catalog-only A2UI v1.0 `createSurface`
  envelope (`renderers/a2ui.py::A2UIFormRenderer`; no `Form` catalog
  component, per A2UI dialect spec G6) — see the new
  `docs/a2ui-renderer.md` for the full `FieldType` coverage table and
  usage. `POST /data` and `POST /validate` are now **dual-wire**: both
  accept a v1.0 renderer→agent `action` envelope (in addition to the
  existing field_id-keyed JSON body) and reply with A2UI envelopes
  (per-field `error` + `updateDataModel` on 422; `updateDataModel` +
  `updateComponents` confirmation on 200) — legacy JSON callers are
  byte-identical. Requires the optional `ai-parrot` extra
  (`pip install parrot-formdesigner[a2ui]`); without it, `"a2ui"` is
  simply absent from `supported_formats()`.
- **FEAT-456 — Relational Field Cardinality**: a new orthogonal
  `FormField.relation: RelationSpec | None` aspect expresses Many2one,
  Many2many, and One2many semantics without new `FieldType` enum members
  or `OptionsSource` changes.
  - New `core/relations.py`: `EntityRef` (target entity identity) and
    `RelationSpec` (`cardinality`, `mode`, `display_field`,
    `inverse_field`, `on_delete` passthrough hint, `filters`), both
    exported from `parrot_formdesigner.core`.
  - `FormField` enforces the legal (field_type × cardinality × mode)
    combination table and exposes `FormField.is_relational`.
  - One2many reuses the existing `ARRAY` + `item_template` machinery
    (embed mode); `inverse_field` existence is checked at the
    `resolve_rule_references()` resolution boundary.
  - YAML `relation:` block and JSON Schema `x-relation` extension parse
    and round-trip symmetrically (extractors + `JsonSchemaRenderer`).
  - `FormValidator` shape-validates reference-mode submissions (scalar ID
    for `cardinality="one"`, list of IDs for `"many"`) — no existence
    checks, no I/O.
  - **Forward-compatibility caveat**: `relation` defaults to `None` and
    persisted pre-FEAT-456 schemas round-trip unchanged, but a
    pre-FEAT-456 reader will REJECT any schema carrying a `relation` key
    (`extra="forbid"`) — forward compatibility is one-directional.
  - See `docs/formdesigner-relational-fields.md` for full documentation.
- **FEAT-188 — Form Lifecycle Events**: declarative interceptor hooks
  (`onBeforeOpen`, `onSchemaLoaded`, `onBeforeSubmit`, `onAfterSubmit`,
  `onError`) per form. Register async handlers via
  `register_form_event("form_id.hookName")`, declare bindings in
  `FormSchema.events`, and the dispatcher calls them at the right point in
  each API handler.
  - Tenant-scoped registry with global fallback.
  - `FormEventAbort` typed exception for controlled flow cancellation (never
    routed through `onError`).
  - `onBeforeSubmit` can replace the submitted payload before validation.
  - `onSchemaLoaded` can shallowly override returned JSON Schema keys.
  - HTML5 renderer emits DOM `CustomEvent`s (`parrot:before-open`,
    `parrot:before-submit`) + optional `remote: true` fetch bridge with
    per-session CSRF token protection.
  - New route `POST /api/v1/forms/{id}/events/{event_name}` for remote event
    bridging (requires `X-CSRF-Token`).
  - Zero overhead and byte-identical responses for forms that do not declare
    `events`.
  - See `docs/lifecycle-events.md` for full documentation.
  - **Known limitation**: The CSRF token store (`services/csrf.py`) uses an
    in-process dictionary. It is NOT shared across multiple worker processes
    (e.g., `gunicorn -w N` with N > 1). For production multi-worker
    deployments, replace `_STORE` with a shared backend such as Redis.
    A module-level warning is logged at import time to surface this limitation.

## [0.2.0] — 2026-05-07 — Structural Refactor (FEAT-152)

### Breaking Changes

- **`from parrot_formdesigner import setup_form_routes` no longer works.**
  The route helper was split in two:
  - `from parrot_formdesigner.api import setup_form_api` — JSON REST surface.
  - `from parrot_formdesigner.ui import setup_form_ui` — HTML pages + Telegram WebApp.
- **`parrot_formdesigner.handlers` module is removed** entirely.
  All `FormAPIHandler`, `FormPageHandler`, `TelegramWebAppHandler`,
  `setup_form_routes`, and the `templates.py` HTML helpers moved to
  `parrot_formdesigner.api` / `parrot_formdesigner.ui`.
- **`parrot_formdesigner.__init__` no longer re-exports `FormSchema`,
  `FieldType`, `HTML5Renderer`, etc.** Import from explicit submodules
  (`parrot_formdesigner.core`, `parrot_formdesigner.renderers`, …).
  This makes `import parrot_formdesigner` a true zero-cost metadata-only
  import.
- **`navigator-auth` is now a HARD dependency.** Hosts that previously
  ran without auth must configure navigator-auth's `NoAuth` backend on
  the consumer side. The conditional `try/except ImportError` block is
  gone; missing navigator-auth makes
  `import parrot_formdesigner.api` raise `ImportError`.

### Added

- **Render dispatcher** — `GET /api/v1/forms/{form_id}/render/{format}`
  with name-keyed renderer registry. V1 ships `html` and `adaptive`;
  `xml` (XForms 1.1) and `pdf` (AcroForm fillable) are added in
  Wave 2 of FEAT-152 (0.3.x).
- **Form-controls registry** — `parrot_formdesigner.controls.register_field_control()`
  + `GET /api/v1/form-controls` endpoint. Seeded with all `FieldType`
  values; consumers can extend the toolbar via the registration
  function.
- **Edit operations API stub** — `PATCH /api/v1/forms/{id}/operations`
  is mounted with a 501 stub in 0.2.0; full atomic batched-edit
  implementation lands in 0.3.x.

### Deferred to 0.3.x (Wave 2 of FEAT-152)

- XForms 1.1 renderer (`/render/xml`).
- PDF AcroForm fillable renderer (`/render/pdf`).
- Atomic batched-edit endpoint (`PATCH /forms/{id}/operations`).

### Known Limitations of `PATCH /forms/{id}/operations`

The 0.2.0 `/operations` endpoint ships with these 8 ops:

- `add_section`, `add_field`, `move_field`, `remove_field`,
  `update_field`, `update_section_meta`, `update_form_meta`,
  `duplicate_field`.

The corresponding **section-level** ops (`remove_section`,
`move_section`, `duplicate_section`) are **not** included in 0.2.0 —
they were not part of the FEAT-152 spec's operation table. As a
workaround, sections can still be removed via the existing
`PUT /api/v1/forms/{form_id}` (full replace) and `PATCH
/api/v1/forms/{form_id}` (RFC 7396 merge-patch) endpoints, which
remain in place per Q2 (resolved). Section-level ops will be added
in a follow-up minor release if real-world usage demands them.

## [Unreleased]

### Breaking Changes

#### `GET /api/v1/forms` Response Shape (FEAT-148)

**Before:**
```json
{
  "forms": ["form-id-1", "form-id-2"]
}
```

**After:**
```json
{
  "forms": [
    {
      "form_id": "form-id-1",
      "title": "Form Title",
      "description": "Optional description",
      "version": "1.0",
      "source": "memory|db",
      "created_at": "2026-04-12T10:31:00+00:00"
    }
  ]
}
```

**Migration Guide:**
- Change consumers from iterating over a list of strings to a list of descriptor dicts
- Access form ID via `item["form_id"]` instead of using the item directly
- The `source` field indicates the origin: `"memory"` for in-memory registered forms, `"db"` for persisted forms
- The `created_at` field is an ISO-8601 datetime string or `null` for in-memory forms without a creation timestamp

**Rationale:**
This change enables clients to display rich form metadata (title, description, creation date) without requiring N additional `GET /api/v1/forms/{form_id}` requests. The endpoint now merges both in-memory registered forms and persisted forms from storage in a single response.

### Added

- `FormSchema.created_at: datetime | None = None` — Optional timestamp for form creation
- `PostgresFormStorage.list_forms()` now includes `description` and `created_at` in the returned descriptors
- `FormAPIHandler.list_forms()` now merges registry-backed forms with storage-backed forms, deduplicating by `form_id`

### Fixed

- `PostgresFormStorage.load()` now populates `created_at` from the database row when available
- Malformed `schema_json` rows in storage now log a debug message instead of silently failing

### Internal

- Added `_loc_to_str()` helper in `FormAPIHandler` for consistent LocalizedString flattening across storage and API layers
- Updated return type annotations from `list[dict[str, str]]` to `list[dict[str, Any]]` for accuracy
