---
type: feature
base_branch: dev
feature_id: FEAT-920
projects: [parrot-formdesigner]
tags: [formbuilder, llm-validation, plausibility, lifecycle-events, ledger-fix]
docs:
  policy: required
  pages:
    - wiki/outputs/formdesigner-llm-validation-enforcement.md
  api_modules:
    - parrot_formdesigner.core.events
    - parrot_formdesigner.services.event_dispatcher
---

# Feature Specification: `onAfterSubmit` carries the plausibility verdict and the submission id

**Feature ID**: FEAT-920
**Date**: 2026-12-01
**Author**: Jesus Lara (via /sdd-fix, Claude Code)
**Status**: approved
**Target version**: next parrot-formdesigner release

---

## 1. Motivation & Business Requirements

### Problem Statement

Ledger `issue:acdbcd466eec` (tech_debt / major, from FEAT-728, `/sdd-fix` group `fixgroup:4ed8879d9477`): the
answer-plausibility report is persisted in `FormSubmission.context["llm_validation"]` and echoed to the submitting
client, but it reaches no supervisory surface. The issue's agreed direction (owner, 2026-10-23) is to surface it by
**consuming the lifecycle bus**: a FieldSync handler bound to `onAfterSubmit` publishes the verdict to the FieldSync
visit/assignment bus (FEAT-329), and a program-manager widget subscribes. The same seam must carry the `on_error`
"check did not run" case (questionnaire Q7), so an unavailable model never silently leaves a gap.

That consumer lives in `navigator/fieldsync`. This feature is **only the parrot-formdesigner half**: today the seam
cannot carry the verdict. Verified 2026-12-01 against `origin/dev` `8129ec5ee9`:

- `SubmissionPipeline.submit` (`services/submission_pipeline.py:487-496`) dispatches `onAfterSubmit` with
  `payload=submission.data` (or `{**submission.data, **extras}` under `unknown_fields=keep`). `context` is never passed.
- `attach_verdicts()` (`:581`) copies verdicts only into voice envelopes, so scalar answers carry no verdict in the payload.
- `dispatch()` (`services/event_dispatcher.py:102-112`) accepts only `payload`, `schema_dump` and `error`, and
  `FormEventContext` (`core/events.py:118-145`) has no field for the verdict.
- The context also has no submission id, so a handler cannot say *which* stored submission a verdict belongs to.

Because every channel (HTTP `submit_data`, A2UI, audio) commits through `SubmissionPipeline.submit` (FEAT-649), one
change at that call site covers all of them.

### Goals
- `FormEventContext` gains two optional, `onAfterSubmit`-only fields: `submission_id` and `llm_validation`.
- `dispatch()` gains matching keyword-only parameters (default `None`) and copies them into the context.
- `SubmissionPipeline.submit` passes the committed submission's id and the exact `context["llm_validation"]` it
  persisted. A configured check that did not run (`on_error="skip"` LLM failure, or the `annotate` rate-limit skip)
  arrives as `status="skipped"` with its `reason`. No check configured or requested arrives as `None`.
- `payload` stays exactly as today (answers only), so existing handlers see no change.
- Documented in the package's lifecycle-events page and the FEAT-728 wiki page.

### Non-Goals (explicitly out of scope)
- The FieldSync bus consumer, its event schema and the program-manager widget (`navigator/fieldsync`). The ledger issue
  **stays open** for that half; this spec does not resolve it.
- Widening `SubmissionRow` / the reporting field map (the issue's hole 1). The owner chose the bus instead.
- `onError` for `on_error="block"` (`PlausibilityBlocked` is re-raised without `onError`, `:509-517`). That submission
  is refused with `503`, so the client sees it; no silent gap.
- Refused submissions (`review` without ack, `reject`): they never reach `onAfterSubmit` (FEAT-728 AC5), unchanged.
- The `remote: true` client-side bridge and `dispatch_visit()` (FEAT-329). Neither runs the server pipeline.
- Any change to `PlausibilityReport`, `wire_report()` or what is persisted.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:a0bee83228b6f024482de6e00712e32a645820d9b79834550f22ccf2db9c7e5d evaluation_digest=sha256:547761e31d975073f071204180da6bbcca659e65b6e758c19c88681e3ced2503 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

1. `core/events.py` — `FormEventContext` gets, after `user_message`:
   ```python
   submission_id: str | None = None  # onAfterSubmit only
   llm_validation: Mapping[str, Any] | None = None  # onAfterSubmit only
   ```
   Both default to `None`, so every existing constructor call stays valid (`extra="forbid"` is unaffected: the
   fields are declared). Docstring `Attributes:` documents both.
2. `services/event_dispatcher.py` — `dispatch()` gets two keyword-only parameters after `error`:
   `submission_id: str | None = None` and `llm_validation: Mapping[str, Any] | None = None`, documented in `Args:` and
   passed into the `FormEventContext(...)` built at `:176`.
3. `services/submission_pipeline.py` — the `onAfterSubmit` dispatch adds
   `submission_id=submission.submission_id` and
   `llm_validation=(submission.context or {}).get("llm_validation")`. That is the dict actually stored (after the
   `acknowledged` flag and any metadata `core_overrides`), not a second dump of the report.

**Why separate fields rather than the payload or `extra`.** Mutating `payload` would put a non-answer key into what
handlers treat as the answer set (and what FEAT-458 defines as the merged answer view). `extra` is documented as a
free-form correlation bag that `EventResolution.metadata` writes into, so a consumer could not rely on its shape. Two
typed fields are discoverable, validated, and invisible to handlers that do not read them.

**Shape.** `llm_validation` is the persisted audit shape: the `PlausibilityReport` JSON dump (`status`, `reason`,
`items`, `not_examined`, `threshold`, `model`, plus the FEAT-732 audit fields `resolved_model`, `provider`, `usage`)
and `acknowledged: true` when a `review` refusal was reconfirmed. `onAfterSubmit` handlers are trusted server code,
at the same trust level as the database row. A handler that forwards the verdict to a client-facing surface should
drop `PLAUSIBILITY_AUDIT_FIELDS` (`core/llm_validation.py`), as `wire_report()` does.

### Component Diagram
```
SubmissionPipeline.submit ── persist (context["llm_validation"]) ── forward ── cleanup
        │
        └─ dispatch("onAfterSubmit", payload=answers, submission_id=…, llm_validation=persisted dict)
                 │
                 └─ FormEventContext(submission_id, llm_validation) ─> host handler (e.g. FieldSync bus publisher, out of scope)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `FormEventContext` (`core/events.py:118`) | extends | two optional fields |
| `dispatch()` (`services/event_dispatcher.py:102`) | extends | two keyword-only params, default `None` |
| `SubmissionPipeline.submit` (`services/submission_pipeline.py:278`) | modifies | `onAfterSubmit` call site `:487-496` |
| injected `dispatch_fn` test doubles | unchanged | existing doubles take `**kwargs` |

### Data Models
No new models. `FormEventContext` gains two optional fields (above).

### New Public Interfaces
```python
class FormEventContext(BaseModel):
    ...
    submission_id: str | None = None  # onAfterSubmit only
    llm_validation: Mapping[str, Any] | None = None  # onAfterSubmit only

async def dispatch(
    event: FormEventName, *, form, request, tenant, auth_context,
    payload=None, schema_dump=None, error=None,
    submission_id: str | None = None,
    llm_validation: Mapping[str, Any] | None = None,
) -> EventResolution: ...
```

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: event context + dispatch + pipeline call site + docs | yes | fields, params and call-site expression fixed in §2 | — |

### Module 1: verdict on `onAfterSubmit`
- **Paths**: `packages/parrot-formdesigner/src/parrot_formdesigner/core/events.py`,
  `packages/parrot-formdesigner/src/parrot_formdesigner/services/event_dispatcher.py`,
  `packages/parrot-formdesigner/src/parrot_formdesigner/services/submission_pipeline.py`,
  `packages/parrot-formdesigner/docs/lifecycle-events.md`,
  `wiki/outputs/formdesigner-llm-validation-enforcement.md`,
  new `packages/parrot-formdesigner/tests/unit/services/test_after_submit_plausibility.py`.
- **Responsibility**: carry the persisted verdict and the submission id to `onAfterSubmit` handlers.
- **Depends on**: nothing new.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_dispatch_copies_submission_id_and_llm_validation` | M1 | a registered handler sees both fields on its `FormEventContext` |
| `test_dispatch_defaults_leave_fields_none` | M1 | a dispatch without them leaves both `None` |
| `test_after_submit_carries_annotated_verdict` | M1 | `annotate` + implausible verdict: `llm_validation` equals the stored `context["llm_validation"]`, `submission_id` equals the outcome's id |
| `test_after_submit_carries_skipped_check` | M1 | checker returns `status="skipped"` (`on_error="skip"` failure): `llm_validation["status"] == "skipped"` with its reason |
| `test_after_submit_carries_rate_limited_skip` | M1 | quota denied under `annotate`: `status="skipped"`, `reason="rate_limited"` |
| `test_after_submit_carries_review_acknowledgement` | M1 | `review` + ack: `llm_validation["acknowledged"] is True` |
| `test_after_submit_without_plausibility_is_none` | M1 | no checker configured: `llm_validation is None`, `submission_id` still set |
| `test_after_submit_payload_unchanged` | M1 | the `payload` kwarg holds answers only, no `llm_validation` key |
| `test_lifecycle_docs_document_after_submit_fields` | M1 | both doc pages name `submission_id` and `llm_validation` |

### Integration Tests
| Test | Description |
|---|---|
| existing lifecycle / pipeline / plausibility suites | regression: unchanged behaviour (115 tests green on `8129ec5ee9`) |

### Validation Contract

tests:
- packages/parrot-formdesigner/tests/unit/services/test_after_submit_plausibility.py
- packages/parrot-formdesigner/tests/unit/services/test_event_dispatcher.py
- packages/parrot-formdesigner/tests/unit/core/test_form_events_models.py
- packages/parrot-formdesigner/tests/formdesigner/test_plausibility_enforcement.py
- packages/parrot-formdesigner/tests/formdesigner/test_submission_pipeline_parity.py
- packages/parrot-formdesigner/tests/integration/test_lifecycle_events_submit.py
- packages/parrot-formdesigner/tests/unit/api/test_submit_unknown_fields.py
markers: none

### Test Data / Fixtures

In-file doubles only (validator, checker, storage, recording `dispatch_fn`), as in `test_plausibility_enforcement.py`.
The dispatch tests use `register_form_event` / `_clear_event_registry_for_tests` like `test_event_dispatcher.py`.

---

## 5. Acceptance Criteria

- [ ] An `onAfterSubmit` handler receives `ctx.submission_id` equal to the committed submission's id on every
      successful submit.
- [ ] It receives `ctx.llm_validation` equal to the persisted `context["llm_validation"]` when a check ran or was
      skipped (`status="skipped"` + `reason` for `on_error="skip"` failures and the `annotate` rate-limit skip), and
      `None` when no check was configured or requested.
- [ ] `ctx.payload` is unchanged (answers only; the `keep` merged view is unchanged).
- [ ] Every other event (`onBeforeOpen`, `onSchemaLoaded`, `onBeforeSubmit`, `onError`) leaves both fields `None`.
- [ ] All Validation Contract tests pass from the worktree with `PYTHONPATH=packages/parrot-formdesigner/src`.
- [ ] `ruff check` passes on the changed Python files; no new `black` drift on them (line length 120).
- [ ] `packages/parrot-formdesigner/docs/lifecycle-events.md` and
      `wiki/outputs/formdesigner-llm-validation-enforcement.md` document both fields, the `skipped` case and the
      audit-field caveat.
- [ ] `issue:acdbcd466eec` is NOT closed by this feature (FieldSync half remains).

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot_formdesigner.core.events import FormEventContext, EventResolution, FormEventBinding, FormEventsConfig  # core/events.py:54-182
from parrot_formdesigner.services.event_dispatcher import dispatch  # services/event_dispatcher.py:102
from parrot_formdesigner.services.event_registry import register_form_event, _clear_event_registry_for_tests  # used by test_event_dispatcher.py:26-29
from parrot_formdesigner.services.submission_pipeline import SubmissionPipeline  # services/submission_pipeline.py:140
from parrot_formdesigner.core.llm_validation import LLMValidationConfig, PlausibilityReport, PlausibilityVerdict  # core/llm_validation.py:28,60,82
from parrot_formdesigner.services.validators import ValidationResult  # used by test_plausibility_enforcement.py:20
```

### Existing Class Signatures
```python
# core/events.py
class FormEventContext(BaseModel):  # line 118; model_config extra="forbid", arbitrary_types_allowed=True
    event: FormEventName
    form_id: str
    tenant: str | None
    auth_context: Any
    payload: Mapping[str, Any] | None = None  # line 141
    schema_dump: Mapping[str, Any] | None = None
    error: BaseException | None = None
    user_message: str | None = None  # line 144
    extra: dict[str, Any] = Field(default_factory=dict)  # line 145

# services/event_dispatcher.py
async def dispatch(event, *, form, request, tenant, auth_context,
                   payload=None, schema_dump=None, error=None) -> EventResolution:  # lines 102-112
    ctx = FormEventContext(event=..., form_id=..., tenant=..., auth_context=...,
                           payload=payload, schema_dump=schema_dump, error=error)  # lines 176-184

# services/submission_pipeline.py
class SubmissionPipeline:  # line 140; __init__(..., dispatch_fn: Any = None) → self._dispatch (line 156)
    async def submit(self, form, data, *, tenant, user_id, locale, context, extra_data, auth_context,
                     merge_session_id, plausibility=None, plausibility_ack=False, request=None,
                     visit_context=None, submission_id=None, quota_check=None) -> SubmitOutcome:  # line 278
    # ctx["llm_validation"] = plausibility.model_dump(mode="json")  — line 386; acknowledged flag line 389
    # FormSubmission(..., context=ctx or None)  — line 401
    # onAfterSubmit dispatch — lines 487-496
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `FormEventContext.submission_id` / `.llm_validation` | `dispatch()` | constructor kwargs | `event_dispatcher.py:176` |
| `dispatch(submission_id=, llm_validation=)` | `SubmissionPipeline.submit` | `self._dispatch(...)` | `submission_pipeline.py:489` |

### Does NOT Exist (Anti-Hallucination)
- ~~`FormEventContext.submission_id` / `.llm_validation`~~: added by this feature.
- ~~a submission id or the report anywhere in today's `onAfterSubmit` context~~: only `payload` (answers).
- ~~an `onAfterSubmit` for refused submissions~~: the gate raises before it (FEAT-728 AC5).
- ~~a FieldSync publisher in this repository~~: out of scope.

### Edit Sites (Blueprint Anchors)

Verified against: `8129ec5ee9`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/core/events.py` | MODIFY | `    user_message: str \| None = None  # onError mutable` | `:144` | 1 |
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/event_dispatcher.py` | MODIFY | `    error: BaseException \| None = None,` | `:111` | 1 |
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/event_dispatcher.py` | MODIFY | ``        error: The exception that triggered ``onError`` (if applicable).`` | `:127` | 1 |
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/event_dispatcher.py` | MODIFY | `        error=error,` | `:183` | 1 |
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/submission_pipeline.py` | MODIFY | `                payload=after_submit_payload,` | `:495` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Keyword-only, defaulted parameters: no positional change to `dispatch()`.
- Comments state the contract (`# onAfterSubmit only`), as the existing fields do.
- `black` line length 120; Google-style docstrings for the new `Attributes:` / `Args:` entries.

### Known Risks / Gotchas
- `extra: dict[str, Any] = Field(...)  # correlation_id, etc.` occurs twice in `core/events.py` (`FormEventContext`
  and `VisitEventContext`); anchor on `user_message`, which is unique.
- Read `llm_validation` from `submission.context`, not from `ctx`: `submission` is what was persisted.
- In a worktree run pytest with `PYTHONPATH=packages/parrot-formdesigner/src`.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:a0bee83228b6f024482de6e00712e32a645820d9b79834550f22ccf2db9c7e5d evaluation_digest=sha256:547761e31d975073f071204180da6bbcca659e65b6e758c19c88681e3ced2503 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/432c5dff-096a-481c-b277-79dd00c875a9/scratchpad/clone-services-submission-pipeline-tech-debt/sdd/specs/services-submission-pipeline-tech-debt.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: not recorded
- Unmapped tags: formbuilder, ledger-fix, lifecycle-events, llm-validation, plausibility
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
      "formbuilder",
      "ledger-fix",
      "lifecycle-events",
      "llm-validation",
      "plausibility"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/432c5dff-096a-481c-b277-79dd00c875a9/scratchpad/clone-services-submission-pipeline-tech-debt/sdd/specs/services-submission-pipeline-tech-debt.spec.md"
    }
  ],
  "evaluation_digest": "sha256:547761e31d975073f071204180da6bbcca659e65b6e758c19c88681e3ced2503",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:a0bee83228b6f024482de6e00712e32a645820d9b79834550f22ccf2db9c7e5d",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Q1. Close `issue:acdbcd466eec` with this feature? — *Resolved (user, /sdd-fix 2026-12-01)*: no. Only the
  parrot-side seam ships here; the issue stays open for the FieldSync consumer and widget. The task cites it as
  `Related`, not `Discovered-from`, and this frontmatter carries no `discovered_from`.
- [x] Q2. Payload key, `extra`, or typed fields? — *Resolved*: typed fields (§2 rationale).
- [x] Q3. Persisted shape or `wire_report()` shape? — *Resolved*: persisted shape (what the issue names,
  `context["llm_validation"]`); handlers are server-side. Documented caveat for client-facing forwarding.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored by /sdd-fix from a ledger issue)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required` — a public lifecycle-event contract changes.
- **Pages**:
  - `wiki/outputs/formdesigner-llm-validation-enforcement.md` — update: new section on `onAfterSubmit` carrying the
    verdict (supervisory surfaces), incl. the `skipped` case and the audit-field caveat.
  - `packages/parrot-formdesigner/docs/lifecycle-events.md` — update (package doc): two rows in the
    `FormEventContext` table and a short `onAfterSubmit` section.
- **API modules**:
  - `parrot_formdesigner.core.events`
  - `parrot_formdesigner.services.event_dispatcher`

---

## Worktree Strategy

One feature worktree `feat-FEAT-920-services-submission-pipeline-tech-debt` off `origin/dev`, one task.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-01 | Jesus Lara | Created by /sdd-fix for the parrot-formdesigner half of `issue:acdbcd466eec` (fixgroup:4ed8879d9477) |
