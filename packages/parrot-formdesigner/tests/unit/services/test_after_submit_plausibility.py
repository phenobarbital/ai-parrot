"""``onAfterSubmit`` carries the plausibility verdict and the submission id (FEAT-920, TASK-5802).

The parrot-formdesigner half of ``issue:acdbcd466eec``: a supervisory consumer bound to
``onAfterSubmit`` (e.g. a FieldSync bus publisher) must see which stored submission an
event is about and the verdict that was persisted for it, including the "check did not
run" case, without the answer payload changing shape.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from parrot_formdesigner.core.events import (
    EventResolution,
    FormEventBinding,
    FormEventContext,
    FormEventsConfig,
)
from parrot_formdesigner.core.llm_validation import (
    LLMValidationConfig,
    PlausibilityReport,
    PlausibilityVerdict,
)
from parrot_formdesigner.core.schema import FormField, FormSchema, FormSection
from parrot_formdesigner.core.types import FieldType
from parrot_formdesigner.services.event_dispatcher import dispatch
from parrot_formdesigner.services.event_registry import (
    _clear_event_registry_for_tests,
    register_form_event,
)
from parrot_formdesigner.services.submission_pipeline import SubmissionPipeline
from parrot_formdesigner.services.validators import ValidationResult

_REPO_ROOT = Path(__file__).resolve().parents[5]


def _form(policy: str = "annotate", *, llm: bool = True) -> FormSchema:
    """Build a one-field form; ``llm=False`` omits the plausibility block entirely."""
    params: dict[str, Any] = {
        "form_id": "after-form",
        "title": "After",
        "tenant": "test-tenant",
        "sections": [
            FormSection(
                section_id="s1",
                fields=[FormField(field_id="name", field_type=FieldType.TEXT, label="Name", required=True)],
            )
        ],
    }
    if llm:
        params["llm_validation"] = LLMValidationConfig(enabled=True, on_implausible=policy)
    return FormSchema(**params)


def _implausible_report() -> PlausibilityReport:
    """Return an ``ok`` report flagging the form's one field as implausible."""
    return PlausibilityReport(
        status="ok",
        threshold=0.7,
        items={"name": PlausibilityVerdict(plausible=False, confidence=0.1, reason="odd")},
    )


class _Validator:
    """Validator double: every payload is valid and sanitised to ``{"name": "Ann"}``."""

    async def validate(self, *args: Any, **kwargs: Any) -> ValidationResult:
        return ValidationResult(is_valid=True, errors={}, sanitized_data={"name": "Ann"}, extra_data={})


class _Checker:
    """Plausibility-checker double returning one configured report."""

    def __init__(self, report: PlausibilityReport) -> None:
        self.report = report

    async def check(self, *args: Any, **kwargs: Any) -> PlausibilityReport:
        return self.report


class _Storage:
    """In-memory generic storage double."""

    def __init__(self) -> None:
        self.submissions: list[Any] = []

    async def store(self, submission: Any) -> None:
        self.submissions.append(submission)


class _Resolution:
    """No-op lifecycle response."""

    payload = None
    user_message = None


def _pipeline(
    checker: _Checker | None, storage: _Storage, calls: list[tuple[str, dict[str, Any]]]
) -> SubmissionPipeline:
    """Build a pipeline whose dispatcher records ``(event, kwargs)`` for every lifecycle event."""

    async def _dispatch(event: str, **kwargs: Any) -> _Resolution:
        calls.append((event, kwargs))
        return _Resolution()

    return SubmissionPipeline(
        validator=_Validator(),
        submission_storage=storage,
        forwarder=None,
        partial_store=None,
        plausibility=checker,
        dispatch_fn=_dispatch,
    )


async def _submit(pipeline: SubmissionPipeline, form: FormSchema, **kwargs: Any) -> Any:
    """Submit one valid payload through the shared pipeline."""
    return await pipeline.submit(
        form,
        {"name": "Ann"},
        tenant="test-tenant",
        user_id=None,
        locale="en",
        context=None,
        extra_data=None,
        auth_context=None,
        merge_session_id=None,
        **kwargs,
    )


def _after_submit(calls: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    """Return the kwargs of the single ``onAfterSubmit`` dispatch."""
    after = [kwargs for event, kwargs in calls if event == "onAfterSubmit"]
    assert len(after) == 1
    return after[0]


class TestDispatchFields:
    """``dispatch()`` copies the two new fields into the handler's context."""

    @pytest.fixture(autouse=True)
    def _clear_registry(self) -> Any:
        """Isolate registry state between tests."""
        yield
        _clear_event_registry_for_tests()

    @staticmethod
    def _bound_form() -> FormSchema:
        return FormSchema(
            form_id="f1",
            title={"en": "Test Form"},
            sections=[],
            events=FormEventsConfig(onAfterSubmit=FormEventBinding(handler_ref="f1.onAfterSubmit")),
        )

    async def test_dispatch_copies_submission_id_and_llm_validation(self) -> None:
        seen: list[FormEventContext] = []

        @register_form_event("f1.onAfterSubmit")
        async def _handler(ctx: FormEventContext) -> EventResolution:
            seen.append(ctx)
            return EventResolution()

        verdict = {"status": "skipped", "reason": "timeout", "threshold": 0.7}
        await dispatch(
            "onAfterSubmit",
            form=self._bound_form(),
            request=MagicMock(),
            tenant=None,
            auth_context=None,
            payload={"name": "Ann"},
            submission_id="sub-1",
            llm_validation=verdict,
        )
        assert len(seen) == 1
        assert seen[0].submission_id == "sub-1"
        assert dict(seen[0].llm_validation) == verdict
        assert dict(seen[0].payload) == {"name": "Ann"}

    async def test_dispatch_defaults_leave_fields_none(self) -> None:
        seen: list[FormEventContext] = []

        @register_form_event("f1.onAfterSubmit")
        async def _handler(ctx: FormEventContext) -> EventResolution:
            seen.append(ctx)
            return EventResolution()

        await dispatch(
            "onAfterSubmit",
            form=self._bound_form(),
            request=MagicMock(),
            tenant=None,
            auth_context=None,
            payload={"name": "Ann"},
        )
        assert seen[0].submission_id is None
        assert seen[0].llm_validation is None


class TestAfterSubmitVerdict:
    """``SubmissionPipeline.submit`` fills the fields from what it persisted."""

    async def test_after_submit_carries_annotated_verdict(self) -> None:
        calls: list[tuple[str, dict[str, Any]]] = []
        storage = _Storage()
        outcome = await _submit(_pipeline(_Checker(_implausible_report()), storage, calls), _form("annotate"))

        after = _after_submit(calls)
        stored = storage.submissions[0]
        assert after["submission_id"] == outcome.submission_id == stored.submission_id
        assert after["llm_validation"] == stored.context["llm_validation"]
        assert after["llm_validation"]["status"] == "ok"
        assert after["llm_validation"]["items"]["name"]["plausible"] is False

    async def test_after_submit_carries_skipped_check(self) -> None:
        calls: list[tuple[str, dict[str, Any]]] = []
        skipped = PlausibilityReport(status="skipped", reason="llm_unavailable", threshold=0.7)
        await _submit(_pipeline(_Checker(skipped), _Storage(), calls), _form("annotate"))

        verdict = _after_submit(calls)["llm_validation"]
        assert verdict["status"] == "skipped"
        assert verdict["reason"] == "llm_unavailable"

    async def test_after_submit_carries_rate_limited_skip(self) -> None:
        calls: list[tuple[str, dict[str, Any]]] = []

        async def _denied() -> Any:
            return SimpleNamespace(allowed=False, retry_after_s=12)

        await _submit(
            _pipeline(_Checker(_implausible_report()), _Storage(), calls), _form("annotate"), quota_check=_denied
        )

        verdict = _after_submit(calls)["llm_validation"]
        assert verdict["status"] == "skipped"
        assert verdict["reason"] == "rate_limited"

    async def test_after_submit_carries_review_acknowledgement(self) -> None:
        calls: list[tuple[str, dict[str, Any]]] = []
        await _submit(
            _pipeline(None, _Storage(), calls),
            _form("review"),
            plausibility=_implausible_report(),
            plausibility_ack=True,
        )

        assert _after_submit(calls)["llm_validation"]["acknowledged"] is True

    async def test_after_submit_without_plausibility_is_none(self) -> None:
        calls: list[tuple[str, dict[str, Any]]] = []
        outcome = await _submit(_pipeline(None, _Storage(), calls), _form(llm=False))

        after = _after_submit(calls)
        assert after["llm_validation"] is None
        assert after["submission_id"] == outcome.submission_id

    async def test_after_submit_payload_unchanged(self) -> None:
        calls: list[tuple[str, dict[str, Any]]] = []
        await _submit(_pipeline(_Checker(_implausible_report()), _Storage(), calls), _form("annotate"))

        assert _after_submit(calls)["payload"] == {"name": "Ann"}

    async def test_other_events_carry_no_verdict(self) -> None:
        calls: list[tuple[str, dict[str, Any]]] = []
        await _submit(_pipeline(_Checker(_implausible_report()), _Storage(), calls), _form("annotate"))

        before = [kwargs for event, kwargs in calls if event == "onBeforeSubmit"]
        assert before and all("llm_validation" not in kw and "submission_id" not in kw for kw in before)


def test_lifecycle_docs_document_after_submit_fields() -> None:
    """Both doc pages name the two new ``onAfterSubmit`` fields."""
    for rel in (
        "packages/parrot-formdesigner/docs/lifecycle-events.md",
        "wiki/outputs/formdesigner-llm-validation-enforcement.md",
    ):
        text = (_REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "submission_id" in text, rel
        assert "llm_validation" in text, rel
        assert "onAfterSubmit" in text, rel
