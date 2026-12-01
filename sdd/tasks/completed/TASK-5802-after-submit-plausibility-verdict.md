# TASK-5802: `onAfterSubmit` carries the plausibility verdict and the submission id

**Feature**: FEAT-920 — `onAfterSubmit` carries the plausibility verdict and the submission id
**Spec**: `sdd/specs/services-submission-pipeline-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Related**: `issue:acdbcd466eec` (parrot-formdesigner half only; the issue stays open for the FieldSync consumer)

---

## Context

The plausibility report is persisted in `FormSubmission.context["llm_validation"]` but `onAfterSubmit` handlers only
get `payload` (answers), so a FieldSync bus publisher cannot surface the verdict, nor the `on_error="skip"` "check did
not run" case, to a program manager (spec §1). This task adds two optional `onAfterSubmit`-only fields to
`FormEventContext`, threads them through `dispatch()`, and fills them at the pipeline's `onAfterSubmit` call site.

---

## Scope

- `FormEventContext`: `submission_id: str | None = None` and `llm_validation: Mapping[str, Any] | None = None`, both
  `# onAfterSubmit only`, documented in the class docstring `Attributes:`.
- `dispatch()`: keyword-only `submission_id` / `llm_validation` (default `None`) after `error`, documented in `Args:`,
  passed into the `FormEventContext(...)` it builds.
- `SubmissionPipeline.submit`: the `onAfterSubmit` dispatch adds `submission_id=submission.submission_id` and
  `llm_validation=(submission.context or {}).get("llm_validation")`. `payload` unchanged.
- Docs: `packages/parrot-formdesigner/docs/lifecycle-events.md` (two `FormEventContext` rows + short `onAfterSubmit`
  section) and `wiki/outputs/formdesigner-llm-validation-enforcement.md` (new section: verdict on `onAfterSubmit`,
  the `skipped` case, the audit-field caveat).
- New test module `packages/parrot-formdesigner/tests/unit/services/test_after_submit_plausibility.py` (spec §4).

**NOT in scope**: the FieldSync consumer/widget; `SubmissionRow` / reporting field map; `onError` for
`PlausibilityBlocked`; `dispatch_visit()`; the `remote: true` bridge; any change to `PlausibilityReport`,
`wire_report()` or what is persisted. Do NOT close `issue:acdbcd466eec`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/core/events.py` | MODIFY | two optional `FormEventContext` fields |
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/event_dispatcher.py` | MODIFY | two keyword-only `dispatch()` params |
| `packages/parrot-formdesigner/src/parrot_formdesigner/services/submission_pipeline.py` | MODIFY | `onAfterSubmit` call site |
| `packages/parrot-formdesigner/tests/unit/services/test_after_submit_plausibility.py` | CREATE | spec §4 unit tests |
| `packages/parrot-formdesigner/docs/lifecycle-events.md` | MODIFY | context table + `onAfterSubmit` section |
| `wiki/outputs/formdesigner-llm-validation-enforcement.md` | MODIFY | supervisory-surface section |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot_formdesigner.core.events import EventResolution, FormEventBinding, FormEventContext, FormEventsConfig  # core/events.py:54,90,118,182
from parrot_formdesigner.services.event_dispatcher import dispatch  # services/event_dispatcher.py:102
from parrot_formdesigner.services.event_registry import _clear_event_registry_for_tests, register_form_event  # test_event_dispatcher.py:26-29
from parrot_formdesigner.services.submission_pipeline import SubmissionPipeline  # services/submission_pipeline.py:140
from parrot_formdesigner.core.llm_validation import LLMValidationConfig, PlausibilityReport, PlausibilityVerdict  # core/llm_validation.py:28,60,82
from parrot_formdesigner.core.schema import FormField, FormSchema, FormSection  # test_plausibility_enforcement.py:13
from parrot_formdesigner.core.types import FieldType  # test_plausibility_enforcement.py:14
from parrot_formdesigner.services.validators import ValidationResult  # test_plausibility_enforcement.py:20
```

### Existing Signatures to Use
```python
# core/events.py — class FormEventContext(BaseModel), line 118; extra="forbid", arbitrary_types_allowed=True
#   payload: Mapping[str, Any] | None = None  # submit only            (line 141)
#   user_message: str | None = None  # onError mutable                  (line 144)
#   extra: dict[str, Any] = Field(default_factory=dict)  # correlation_id, etc.  (line 145; same line also at 179)

# services/event_dispatcher.py
async def dispatch(event, *, form, request, tenant, auth_context,
                   payload=None, schema_dump=None, error=None) -> EventResolution:  # 102-112; Args docs 115-127
    ...
    ctx = FormEventContext(event=event, form_id=form.form_id, tenant=tenant, auth_context=auth_context,
                           payload=payload, schema_dump=schema_dump, error=error)  # 176-184
    result = await handler(ctx)  # handler registered with the decorator @register_form_event(handler_ref, *, tenant=None)
                                 # (services/event_registry.py:73); handler_ref must be '<form_id>.<event>'

# services/submission_pipeline.py
class SubmissionPipeline:  # 140; __init__(*, validator, submission_storage, forwarder, partial_store, plausibility,
                           #              sink_factory=None, tenant_scoped_submissions=False, logger=None, dispatch_fn=None)
    async def submit(self, form, data, *, tenant, user_id, locale, context, extra_data, auth_context,
                     merge_session_id, plausibility=None, plausibility_ack=False, request=None,
                     visit_context=None, submission_id=None, quota_check=None) -> SubmitOutcome  # 278
    # 357-362 plausibility = await self._charge_quota(...) / self.plausibility.check(...) when None was passed in
    # 385-389 ctx["llm_validation"] = plausibility.model_dump(mode="json"); ["acknowledged"] = True on review+ack
    # 401     FormSubmission(..., context=ctx or None)
    # 487-496 onAfterSubmit dispatch (payload=after_submit_payload)
# _charge_quota(form, quota_check, skippable=True): quota_check() -> object with .allowed / .retry_after_s;
#   denied + annotate → PlausibilityReport(status="skipped", reason="rate_limited", threshold=...)  (246-255)
```

### Does NOT Exist
- ~~`FormEventContext.submission_id` / `.llm_validation`~~ and ~~`dispatch(submission_id=, llm_validation=)`~~: added here.
- ~~`test_after_submit_plausibility.py`~~: created here.
- ~~an `onAfterSubmit` dispatch for refused (`review` without ack / `reject`) submissions~~.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/parrot-formdesigner/src/parrot_formdesigner/core/events.py", "action": "MODIFY"},
    {"path": "packages/parrot-formdesigner/src/parrot_formdesigner/services/event_dispatcher.py", "action": "MODIFY"},
    {"path": "packages/parrot-formdesigner/src/parrot_formdesigner/services/submission_pipeline.py", "action": "MODIFY"},
    {"path": "packages/parrot-formdesigner/tests/unit/services/test_after_submit_plausibility.py", "action": "CREATE"},
    {"path": "packages/parrot-formdesigner/docs/lifecycle-events.md", "action": "MODIFY"},
    {"path": "wiki/outputs/formdesigner-llm-validation-enforcement.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/core/events.py#FormEventContext",
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/services/event_dispatcher.py#dispatch",
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/services/submission_pipeline.py#SubmissionPipeline.submit"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- New `dispatch()` parameters are keyword-only and default to `None`; no positional change.
- Read the verdict from `submission.context` (what was persisted), never re-dump the report.
- Existing `dispatch_fn` doubles take `**kwargs`; do not change them.
- `black` line length 120; Google-style docstrings.

---

## Implementation Blueprint

### `core/events.py` (MODIFY, after `user_message` at :144)
```python
    user_message: str | None = None  # onError mutable
    submission_id: str | None = None  # onAfterSubmit only
    llm_validation: Mapping[str, Any] | None = None  # onAfterSubmit only
    extra: dict[str, Any] = Field(default_factory=dict)  # correlation_id, etc.
```
Docstring `Attributes:` gets `submission_id` (id of the committed submission) and `llm_validation` (the persisted
`context["llm_validation"]`: report dump incl. audit fields + `acknowledged`; `status="skipped"` + `reason` when a
configured check did not run; `None` when none was configured or requested).

### `services/event_dispatcher.py` (MODIFY)
```python
    error: BaseException | None = None,
    submission_id: str | None = None,
    llm_validation: Mapping[str, Any] | None = None,
) -> EventResolution:
    ...
        error=error,
        submission_id=submission_id,
        llm_validation=llm_validation,
    )
```

### `services/submission_pipeline.py` (MODIFY, :489-496)
```python
            await self._dispatch(
                "onAfterSubmit",
                form=form,
                request=request,
                tenant=tenant,
                auth_context=auth,
                payload=after_submit_payload,
                # FEAT-920: the committed id + the persisted verdict, for supervisory consumers (issue:acdbcd466eec).
                submission_id=submission.submission_id,
                llm_validation=(submission.context or {}).get("llm_validation"),
            )
```

### `test_after_submit_plausibility.py` (CREATE)
Recording `dispatch_fn` (`async def _dispatch(event, **kwargs)` appending `(event, kwargs)`), in-file validator /
checker / storage doubles (pattern of `test_plausibility_enforcement.py`), one-field form with `LLMValidationConfig`.
Tests per spec §4, plus two `dispatch()` tests through `register_form_event` with the registry cleared after each test,
and a docs test asserting both doc files mention `submission_id` and `llm_validation`.

---

## Acceptance Criteria

- [ ] All spec §5 criteria.
- [ ] All Validation Commands pass from the worktree with `PYTHONPATH=packages/parrot-formdesigner/src`.
- [ ] `ruff check` passes on the changed Python files; no new `black` drift.

---

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/services/test_after_submit_plausibility.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/services/test_event_dispatcher.py packages/parrot-formdesigner/tests/unit/core/test_form_events_models.py -q`
- `pytest packages/parrot-formdesigner/tests/formdesigner/test_plausibility_enforcement.py packages/parrot-formdesigner/tests/formdesigner/test_submission_pipeline_parity.py -q`
- `pytest packages/parrot-formdesigner/tests/integration/test_lifecycle_events_submit.py packages/parrot-formdesigner/tests/unit/api/test_submit_unknown_fields.py -q`

---

## Test Specification

See spec §4 Unit Tests.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`.
2. **Verify the Codebase Contract** before writing code.
3. **Update the per-spec index** → `"in-progress"` with `started_at`.
4. **Implement** following the scope, the codebase contract, and the notes above.
5. **Verify** all acceptance criteria are met.
6. **Close** with `scripts/sdd/close_task.sh` (from a worktree), fill in the Completion Note.

---

## Completion Note

Implemented by `/sdd-fix` (claude-code, 2026-12-01) in commit `59c0621e30`, for the parrot-formdesigner half of
`issue:acdbcd466eec` (the issue stays open for the FieldSync consumer and widget; not closed here).

- `FormEventContext.submission_id` / `.llm_validation` (`# onAfterSubmit only`, default `None`), documented in
  `Attributes:`; `dispatch()` takes them keyword-only and copies them into the context.
- `SubmissionPipeline.submit` passes `submission_id=submission.submission_id` and
  `llm_validation=(submission.context or {}).get("llm_validation")` to `onAfterSubmit`; `payload` unchanged.
- Tests: `test_after_submit_plausibility.py` (10 tests) green. Mutation check: reverting the pipeline call site fails
  5 of them (annotated / skipped / rate-limited / acknowledged / no-plausibility). The Validation Contract suites:
  125 passed (115 on base + 10 new). The adjacent lifecycle suites (`test_lifecycle_events_e2e.py`,
  `test_submit_a2ui.py`, `test_form_schema_events.py`, `test_html5_lifecycle.py`): 39 passed.
- Docs: `packages/parrot-formdesigner/docs/lifecycle-events.md` (two context rows + an `onAfterSubmit` section) and
  `wiki/outputs/formdesigner-llm-validation-enforcement.md` (§4.6, plus a §9 bullet).
- Lint: `ruff check` reports only the pre-existing `B904` at `event_dispatcher.py:166` (present on base, out of scope).
  `black` drift in `event_dispatcher.py` and `submission_pipeline.py` predates this task (the line counts are the same on
  base), so those files were not reformatted. `events.py` and the new test file are black-clean.
