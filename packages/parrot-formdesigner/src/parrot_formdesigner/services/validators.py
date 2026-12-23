"""Platform-agnostic form validation for FormSchema.

This module provides FormValidator and ValidationResult for validating
form submission data against FormSchema constraints. The validator is
async-native to support ASYNC_REMOTE and UNIQUE validation callbacks.

Migrated and enhanced from parrot/integrations/msteams/dialogs/validator.py.
"""

import json
import logging
import math
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable

from pydantic import BaseModel, Field
from pydantic import ValidationError as PydanticValidationError

from ..core.mime_match import file_type_allowed
from ..core.file_envelope import PHOTO_UUID_PATTERN, UPLOAD_FIELD_TYPES
from ..core._location_data import is_valid_iso_country_code
from ..core.audit_trail import CheckId, CheckOutcome, SkipReason, ValidationTrace
from ..core.constraints import ConditionOperator, DependencyOperation, FieldConstraints
from ..core.resolution import find_count_field, max_entries
from ..core.schema import FormField, FormSchema, FormSection
from ..core.types import FieldType, LocalizedString
from ..core.voice_answer import VoiceAnswerEnvelope, VoiceEvidenceEnvelope, is_voice_envelope
from ..version import __version__ as _RULESET_VERSION
from .auth_context import AuthContext
from .remote_response_resolver import RemoteResponseResolver, RemoteResponseSpec
from .unknown_fields import compute_extra_data
from .validation_trace import ValidationTraceCollector, callable_identity, schema_fingerprint

if TYPE_CHECKING:
    from .entry_validation import EntriesResult
    from .rule_evaluator import RuleResolution

logger = logging.getLogger(__name__)

# pycountry guard — only used for LOCATION validation
try:
    import pycountry as _pycountry

    _HAS_PYCOUNTRY = True
except ImportError:
    _pycountry = None  # type: ignore[assignment]
    _HAS_PYCOUNTRY = False


def _validate_location(value: str) -> bool:
    """Check if value is a valid ISO 3166 alpha-2 country code.

    Args:
        value: Country code string to validate.

    Returns:
        True if valid or pycountry is not installed.
    """
    if not _HAS_PYCOUNTRY:
        return True  # skip validation when pycountry not available
    return _pycountry.countries.get(alpha_2=value.upper()) is not None


# Standard regex patterns
EMAIL_PATTERN = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
URL_PATTERN = re.compile(r"^https?://[^\s/$.?#].[^\s]*$")
PHONE_PATTERN = re.compile(r"^\+?[\d\s\-().]{7,}$")

# FEAT-448 — client-absorbed field types
_HEX_COLOR_PATTERN = re.compile(r"^#[0-9a-f]{6}$")
_PNG_DATA_URL_PATTERN = re.compile(r"^data:image/png;base64,")
_CRON_FIELD_COUNT = 5
_IMAGE_DROPZONE_KEYS = ("name", "type", "size", "dataUrl")
_MULTI_UPLOAD_KEYS = ("answer", "blob_ref")

# FEAT-460 — raw upload field types dual-read coercer.
_FILE_ENVELOPE_REQUIRED_KEYS = ("filename", "content_type", "size")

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

    def _bad(candidate: Any) -> bool:
        return candidate is not None and not (isinstance(candidate, str) and _PHOTO_UUID_RE.fullmatch(candidate))

    if isinstance(value, dict):
        if "photo_uuid" in value and _bad(value["photo_uuid"]):
            return [f"{label} photo_uuid must be a UUID"]
        return []
    if isinstance(value, list):
        return [
            f"{label} item {i} photo_uuid must be a UUID"
            for i, item in enumerate(value)
            if isinstance(item, dict) and "photo_uuid" in item and _bad(item["photo_uuid"])
        ]
    return []


def _is_file_envelope_shaped(value: Any) -> bool:
    """Return whether a dict already looks like a FileEnvelope.

    Detected by the presence of both ``filename`` and ``content_type`` —
    both required FileEnvelope fields that legacy shapes never carry
    (legacy IMAGE_DROPZONE uses ``name``/``type``; legacy MULTI_UPLOAD uses
    ``answer``/``blob_ref``).

    Args:
        value: The candidate value.

    Returns:
        True if ``value`` is a dict with both ``filename`` and ``content_type``.
    """
    return isinstance(value, dict) and "filename" in value and "content_type" in value


def _map_legacy_dropzone(value: dict) -> dict:
    """Map a legacy IMAGE_DROPZONE ``{name,type,size,dataUrl}`` dict to a
    FileEnvelope-shaped dict.

    Args:
        value: The legacy dropzone dict.

    Returns:
        A FileEnvelope-shaped dict. ``blob_ref`` is None — legacy dropzone
        values were never server-persisted. A ``photo_uuid`` key present on
        the source is copied unchanged; when absent, the result has no
        ``photo_uuid`` key (FEAT-1045).
    """
    result = {
        "filename": value.get("name"),
        "content_type": value.get("type"),
        "size": value.get("size"),
        "blob_ref": None,
        "data_url": value.get("dataUrl"),
        "thumbnail_url": None,
        "checksum": None,
    }
    if "photo_uuid" in value:
        result["photo_uuid"] = value["photo_uuid"]
    return result


def _map_legacy_multi_upload_item(item: dict) -> dict:
    """Map a legacy MULTI_UPLOAD ``{answer,blob_ref,display}`` dict to a
    FileEnvelope-shaped dict.

    Args:
        item: The legacy multi-upload item.

    Returns:
        A FileEnvelope-shaped dict. ``size`` and ``content_type`` are lossy
        fallbacks (0 / "application/octet-stream") — the legacy shape
        carries neither. A ``photo_uuid`` key present on the source is copied
        unchanged; when absent, the result has no ``photo_uuid`` key (FEAT-1045).
    """
    answer = item.get("answer")
    data_url = answer if isinstance(answer, str) and answer.startswith("data:") else None
    result = {
        "filename": item.get("display") or "unknown",
        "content_type": "application/octet-stream",
        "size": 0,
        "blob_ref": item.get("blob_ref"),
        "data_url": data_url,
        "thumbnail_url": None,
        "checksum": None,
    }
    if "photo_uuid" in item:
        result["photo_uuid"] = item["photo_uuid"]
    return result


def _resolve_localized(value: LocalizedString | None, locale: str = "en") -> str | None:
    """Resolve a LocalizedString to a plain string using the given locale.

    Args:
        value: Either a plain string or a locale-keyed dict.
        locale: BCP 47 locale tag (e.g., "en", "es").

    Returns:
        Resolved string, or None if value is None.
    """
    if value is None:
        return None
    if isinstance(value, str):
        return value
    # Try exact locale match, then language-only match, then "en", then first value
    if locale in value:
        return value[locale]
    lang = locale.split("-")[0]
    if lang in value:
        return value[lang]
    if "en" in value:
        return value["en"]
    return next(iter(value.values()), None)


class ValidationResult(BaseModel):
    """Result of validating a form submission.

    Attributes:
        is_valid: Whether the entire submission passed validation.
        errors: Field-level error messages keyed by field_id.
        sanitized_data: Type-coerced and sanitized form data.
        extra_data: Top-level payload keys with no matching declared
            ``field_id`` (FEAT-458). REPORTED, never judged — the validator
            reads no policy field. ``{}`` when the payload matches the
            schema exactly, or on the ``__circular__``/``__rules__`` early
            returns.
        trace: Sealed deterministic evidence (FEAT-732), or ``None`` when no
            collector was passed.
    """

    is_valid: bool
    errors: dict[str, list[str]]
    sanitized_data: dict[str, Any]
    extra_data: dict[str, Any] = Field(default_factory=dict)
    trace: ValidationTrace | None = None


def _summarize_pydantic_errors(exc: PydanticValidationError) -> str:
    """Render a Pydantic ValidationError as a short, user-facing string.

    Pydantic's own ``str(exc)`` is multi-line and includes a docs URL, which
    reads badly inside a form field error list.

    Args:
        exc: The ValidationError raised by ``model_validate``.

    Returns:
        Comma-separated ``field: message`` pairs, e.g.
        ``"answer: Field required, extra: Extra inputs are not permitted"``.
    """
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", ())) or "(root)"
        parts.append(f"{loc}: {err.get('msg', 'invalid')}")
    return ", ".join(parts)


class FormValidator:
    """Platform-agnostic validator for FormSchema data.

    Validates form submission data against FormSchema constraints,
    including required checks, type coercion, regex patterns, numeric
    bounds, cross-field rules, and circular dependency detection.

    All validation methods are async to support ASYNC_REMOTE and UNIQUE
    validation callbacks specified via FormField.meta.

    Example:
        validator = FormValidator()
        result = await validator.validate(form_schema, submitted_data)
        if not result.is_valid:
            print(result.errors)
    """

    def __init__(self) -> None:
        """Initialize FormValidator."""
        self.logger = logging.getLogger(__name__)

    async def validate(
        self,
        form: FormSchema,
        data: dict[str, Any],
        *,
        locale: str = "en",
        auth_context: AuthContext | None = None,
        location_vars: dict[str, Any] | None = None,
        visit_context: dict[str, Any] | None = None,
        trace: ValidationTraceCollector | None = None,
    ) -> ValidationResult:
        """Validate all form submission data against the schema.

        Conditional visibility is resolved first, and a field the form did
        not display is not required — see the note at the resolution call.

        Args:
            form: The FormSchema to validate against.
            data: Submitted form data keyed by field_id.
            locale: Locale for error message resolution.
            auth_context: Optional runtime auth context for REMOTE_RESPONSE fields.
            location_vars: Org-graph location variables, forwarded to rule
                resolution. A rule reading one of these evaluates against
                nothing when it is omitted, which reads as "not shown" and so
                relaxes that field's required check — pass the same context
                the renderer used to keep both sides in agreement.
            visit_context: Visit-level metadata, forwarded to rule resolution
                with the same caveat as ``location_vars``.
            trace: Optional collector (FEAT-732). When given, the result
                carries a sealed ``ValidationTrace``; when ``None`` validation
                is unchanged.

        Returns:
            ValidationResult with field-level errors and sanitized data.
        """
        errors: dict[str, list[str]] = {}
        sanitized: dict[str, Any] = {}

        # Detect circular dependencies first (includes post_depends and operation edges)
        circular_errors = self._detect_circular_dependencies(form)
        if trace is not None:
            trace.record_form(
                CheckId.FORM_CIRCULAR_DEPENDENCIES,
                CheckOutcome.FAIL if circular_errors else CheckOutcome.PASS,
                message="; ".join(circular_errors) or None,
            )
        if circular_errors:
            errors["__circular__"] = circular_errors
            if trace is not None:
                trace.record_form(CheckId.FORM_RULE_INTEGRITY, CheckOutcome.SKIP, skip_reason=SkipReason.EARLY_RETURN)
            return self._seal(form, trace, ValidationResult(is_valid=False, errors=errors, sanitized_data=sanitized))

        # Rule-integrity pass: validate references, ordering, and operator/type compatibility
        rule_errors = self.validate_rules(form)
        if trace is not None:
            trace.record_form(
                CheckId.FORM_RULE_INTEGRITY,
                CheckOutcome.FAIL if rule_errors else CheckOutcome.PASS,
                message="; ".join(rule_errors) or None,
            )
        if rule_errors:
            errors["__rules__"] = rule_errors
            return self._seal(form, trace, ValidationResult(is_valid=False, errors=errors, sanitized_data=sanitized))

        # Collect all fields from all sections
        all_fields: list[FormField] = []
        for section in form.sections:
            all_fields.extend(self._collect_fields(section))

        # Resolve conditional visibility before demanding anything. A field
        # the form never displayed — because its own rule did not fire, or
        # because it sits in a section whose rule did not — cannot be
        # required: enforcing the schema's static `required` flag rejected
        # submissions a rep had filled in correctly.
        #
        # Only the required check is relaxed. A hidden field that DID arrive
        # with a value is still validated in full, so nothing is silently
        # accepted, and a visible field behaves exactly as before.
        from .rule_evaluator import RuleEvaluator  # noqa: PLC0415

        # FEAT-649: rules and cross-field validators see the unwrapped scalar
        # of a spoken answer, never the envelope (persistence keeps envelopes).
        scalar_data = self._scalar_view(all_fields, data)

        resolution = await RuleEvaluator().resolve(
            form,
            scalar_data,
            locale=locale,
            location_vars=location_vars,
            visit_context=visit_context,
        )

        drivers = {driver.field_uid for f in all_fields if (driver := find_count_field(form, f)) is not None}

        # Validate each field
        for field in all_fields:
            effective_required = resolution.required.get(field.field_id, field.required) and resolution.visible.get(
                field.field_id, True
            )
            visible = resolution.visible.get(field.field_id, True)
            raw = data.get(field.field_id)
            if field.repeat is not None:
                # The number decides in "number" mode, and 0 is a valid answer.
                effective_required = effective_required and field.repeat.mode == "button"
                if effective_required and raw == []:
                    raw = None
            if trace is not None:
                trace.record_resolution(field.field_id, visible=visible, required=effective_required)
            shape_errors = self._loop_shape_errors(field, raw, locale)
            field_errors = shape_errors or await self.validate_field(
                self._with_entry_bounds(field, drives_loop=field.field_uid in drivers),
                raw,
                all_data=scalar_data,
                locale=locale,
                auth_context=auth_context,
                required=effective_required,
                trace=trace,
            )
            if trace is not None and not visible and resolution.required.get(field.field_id, field.required):
                trace.record(
                    field.field_id, CheckId.FIELD_REQUIRED, CheckOutcome.SKIP, skip_reason=SkipReason.NOT_DISPLAYED
                )
            entries = None
            if not field_errors:
                # Rows are read only once the ARRAY passed its own checks, so max_items bounds the work.
                entries = await self._validate_entries(
                    form,
                    field,
                    scalar_data,
                    resolution,
                    visible=visible,
                    locale=locale,
                    auth_context=auth_context,
                    location_vars=location_vars,
                    visit_context=visit_context,
                    trace=trace,
                )
            elif shape_errors and trace is not None:
                trace.record(field.field_id, CheckId.FIELD_ENTRIES, CheckOutcome.FAIL, message=shape_errors[0])
            elif trace is not None:
                self._skip_entries(field, trace, SkipReason.EARLY_RETURN)
            if field_errors:
                errors[field.field_id] = field_errors
            elif entries is not None and entries.errors:
                errors.update(entries.errors)
            elif entries is not None and not self._is_evidence_envelope_value(field, data.get(field.field_id)):
                sanitized[field.field_id] = entries.entries
            else:
                value = self._sanitize_value(field, data.get(field.field_id))
                if value is not None:
                    sanitized[field.field_id] = value

        # FEAT-458 — payload-side diff, reported (not judged) into extra_data.
        #
        # Two ordering rules the caller guarantees:
        #   1. `data` arrives AFTER _extract_visit_context (api/handlers.py),
        #      so the reserved `visit_context` envelope key is already gone
        #      and is never reported as an extra.
        #   2. `data` arrives AFTER the onBeforeSubmit hook, which may replace
        #      the payload wholesale, so a hook injecting declared fields is
        #      not punished.
        #
        # The trap this MUST avoid: derive the id set from `all_fields`,
        # NEVER from `sanitized.keys()`. The loop above omits a declared
        # field whose coerced value is None; keying off `sanitized` would
        # reclassify every empty optional answer as caller junk.
        # `_declared_field_ids_for_extras` additionally folds in each ARRAY
        # field's `item_template` field_id (code-review fix, spec AC9) —
        # NOT via `all_fields` itself, which must stay exactly the set the
        # main per-field validate/coerce loop above already iterated.
        declared_ids = self._declared_field_ids_for_extras(all_fields)
        extra_data = compute_extra_data(data, declared_ids)

        return self._seal(
            form,
            trace,
            ValidationResult(
                is_valid=len(errors) == 0,
                errors=errors,
                sanitized_data=sanitized,
                extra_data=extra_data,
            ),
        )

    @staticmethod
    def _seal(form: FormSchema, trace: ValidationTraceCollector | None, result: ValidationResult) -> ValidationResult:
        """Attach the sealed trace to ``result`` (FEAT-732); a no-op without a collector."""
        if trace is None:
            return result
        result.trace = trace.finish(
            form,
            fingerprint=schema_fingerprint(form),
            ruleset_version=_RULESET_VERSION,
            is_valid=result.is_valid,
        )
        return result

    def _sanitize_value(self, field: FormField, raw: Any) -> Any | None:
        """Return the value to store for an answer that passed ``validate_field``; ``None`` means omit it.

        Call it right after validating ``raw``: a REMOTE_RESPONSE answer is read from the field itself.

        Args:
            field: The field that was answered.
            raw: The submitted value.

        Returns:
            The sanitized value, or ``None``.
        """
        # For REMOTE_RESPONSE, use the resolved value stored by the validator
        if field.field_type == FieldType.REMOTE_RESPONSE:
            return getattr(field, "_resolved_remote_value", None)
        if field.field_type == FieldType.REST:
            # REST field: the validator mutates the dict in-place (strips status).
            # Use the submitted dict directly (already coerced by _validate_rest_field).
            return raw
        if self._is_evidence_envelope_value(field, raw):
            envelope = raw if isinstance(raw, VoiceEvidenceEnvelope) else VoiceEvidenceEnvelope.model_validate(raw)
            scalar = self._coerce_answer(envelope.answer, field)
            # An empty optional spoken answer is kept only when it references audio.
            if scalar is not None or envelope.blob_ref:
                return envelope.model_copy(update={"answer": scalar}).model_dump(mode="json")
            return None
        return self._coerce_answer(raw, field)

    def _coerce_answer(self, value: Any, field: FormField) -> Any | None:
        """Coerce an answer that passed ``validate_field``.

        A blank optional answer passes without being coerced, so for a type that cannot read a blank
        (a number, an upload, a place) it is no answer.
        """
        try:
            return self._coerce_value(value, field)
        except (ValueError, TypeError):
            if self._is_blank_answer(value):
                return None
            raise

    @staticmethod
    def _is_blank_answer(value: Any) -> bool:
        """Whether ``value`` is what ``validate_field`` accepts as "not answered" for any type."""
        return value is None or value == {} or (isinstance(value, str) and not value.strip())

    @staticmethod
    def _with_entry_bounds(field: FormField, *, drives_loop: bool) -> FormField:
        """``field`` with the limits a Loop implies: a driving number is never negative and entries are capped."""
        own = field.constraints or FieldConstraints()
        bounds: dict[str, Any] = {}
        if drives_loop and (own.min_value is None or own.min_value < 0):
            bounds["min_value"] = 0
        limit = max_entries(field)
        if limit != own.max_items:
            bounds["max_items"] = limit
        if not bounds:
            return field
        return field.model_copy(update={"constraints": own.model_copy(update=bounds)})

    @staticmethod
    def _loop_shape_errors(field: FormField, raw: Any, locale: str) -> list[str]:
        """A Loop only accepts a list. A plain ARRAY keeps wrapping a single value."""
        if field.repeat is None or raw is None or isinstance(raw, list):
            return []
        return [f"{_resolve_localized(field.label, locale) or field.field_id} must be a list of entries"]

    def _expected_entries(
        self, form: FormSchema, field: FormField, answers: dict[str, Any], resolution: "RuleResolution"
    ) -> int | None:
        """How many entries the driving question asks for.

        Args:
            form: The form that owns ``field``.
            field: The ``ARRAY`` being checked.
            answers: Root answers with voice envelopes already unwrapped.
            resolution: Rule resolution of the root fields.

        Returns:
            ``None`` when there is nothing to compare: no Loop driven by a number, a hidden Loop or driving
            question, or a driving answer that is negative or not a number (that question reports its own error).
            0 when the driving question is unanswered.
        """
        driver = find_count_field(form, field)
        if driver is None:
            return None
        if not all(resolution.visible.get(f.field_id, True) for f in (field, driver)):
            return None
        value = answers.get(driver.field_id)
        if self._is_blank_answer(value):
            return 0
        try:
            count = int(self._coerce_value(value, driver))
        except (ValueError, TypeError):
            return None
        return count if count >= 0 else None

    async def _validate_entries(
        self,
        form: FormSchema,
        field: FormField,
        answers: dict[str, Any],
        resolution: "RuleResolution",
        *,
        visible: bool,
        locale: str,
        auth_context: AuthContext | None,
        location_vars: dict[str, Any] | None,
        visit_context: dict[str, Any] | None,
        trace: ValidationTraceCollector | None,
    ) -> "EntriesResult | None":
        """Validate the rows of ``field``.

        Returns:
            The outcome of the rows, or ``None`` when ``field`` has no rows to validate.
        """
        from .entry_validation import EntryValidator, has_validated_rows  # noqa: PLC0415 — import cycle

        if not has_validated_rows(field):
            return None
        value = answers.get(field.field_id)
        expected = self._expected_entries(form, field, answers, resolution)
        is_blank = value is None or (isinstance(value, str) and not value.strip())
        if is_blank and not expected:
            self._skip_entries(field, trace, SkipReason.EMPTY_OPTIONAL)
            return None
        result = await EntryValidator(self).validate(
            form,
            field,
            [] if is_blank else self._coerce_value(value, field),
            answers=answers,
            visible=visible,
            expected=expected,
            locale=locale,
            auth_context=auth_context,
            location_vars=location_vars,
            visit_context=visit_context,
        )
        if trace is not None:
            first = next(iter(result.errors.values()), None)
            trace.record(
                field.field_id,
                CheckId.FIELD_ENTRIES,
                CheckOutcome.FAIL if first else CheckOutcome.PASS,
                message=first[0] if first else None,
            )
        return result

    @staticmethod
    def _skip_entries(field: FormField, trace: ValidationTraceCollector | None, reason: SkipReason) -> None:
        """Record that the rows of ``field`` were not reached."""
        from .entry_validation import has_validated_rows  # noqa: PLC0415 — import cycle

        if trace is not None and has_validated_rows(field):
            trace.record(field.field_id, CheckId.FIELD_ENTRIES, CheckOutcome.SKIP, skip_reason=reason)

    async def validate_field(
        self,
        field: FormField,
        value: Any,
        *,
        all_data: dict[str, Any] | None = None,
        locale: str = "en",
        auth_context: AuthContext | None = None,
        required: bool | None = None,
        trace: ValidationTraceCollector | None = None,
    ) -> list[str]:
        """Validate a single field value against its constraints.

        Args:
            field: The FormField definition.
            value: The submitted value.
            all_data: Full submission data for cross-field validation.
            locale: Locale for error message resolution.
            auth_context: Optional runtime auth context for REMOTE_RESPONSE fields.
            required: Overrides ``field.required`` for this call. ``validate``
                passes the rule-resolved value, so a field the form never
                displayed is not demanded; ``None`` keeps the schema default.
            trace: Optional collector (FEAT-732), forwarded into the
                voice-envelope recursion. Never changes the return value.

        Returns:
            List of error messages (empty list if valid).
        """
        errors: list[str] = []
        is_required = field.required if required is None else required

        # Resolve label for error messages
        label = _resolve_localized(field.label, locale) or field.field_id
        fid = field.field_id

        def _rec(
            check: CheckId,
            mark: int,
            *,
            declared: bool = True,
            applies: bool = True,
            bound: str | None = None,
            skip_reason: SkipReason = SkipReason.WRONG_VALUE_SHAPE,
        ) -> None:
            """Record one check, inferring PASS or FAIL from new errors."""
            if trace is None or not declared:
                return
            if not applies:
                trace.record(fid, check, CheckOutcome.SKIP, bound=bound, skip_reason=skip_reason)
                return
            new = errors[mark:]
            trace.record(
                fid,
                check,
                CheckOutcome.FAIL if new else CheckOutcome.PASS,
                bound=bound,
                message=new[0] if new else None,
            )

        def _skip_rest(reason: SkipReason) -> None:
            """Record every declared check that validation did not reach."""
            if trace is not None:
                trace.skip_remaining(fid, self._declared_checks(field), reason)

        # REMOTE_RESPONSE: resolve via external API before standard validation
        if field.field_type == FieldType.REMOTE_RESPONSE:
            remote_errors = await self._validate_remote_response(field, value, label, auth_context=auth_context)
            if trace is not None:
                trace.record(
                    fid,
                    CheckId.FIELD_REMOTE_RESPONSE,
                    CheckOutcome.FAIL if remote_errors else CheckOutcome.PASS,
                    message=remote_errors[0] if remote_errors else None,
                )
            return remote_errors

        # REST: validate the submitted {answer, blob_ref, status?} shape
        if field.field_type == FieldType.REST:
            rest_errors = self._validate_rest_field(field, value, label, is_required)
            if trace is not None:
                trace.record(
                    fid,
                    CheckId.FIELD_REST,
                    CheckOutcome.FAIL if rest_errors else CheckOutcome.PASS,
                    message=rest_errors[0] if rest_errors else None,
                )
            return rest_errors

        # FEAT-649: a spoken answer on any field type arrives as a VoiceEvidenceEnvelope —
        # validate its scalar with this field's normal rules (unwrap -> validate -> re-fold at sanitize time).
        if self._is_evidence_envelope_value(field, value):
            if isinstance(value, dict):
                try:
                    VoiceEvidenceEnvelope.model_validate(value)
                except PydanticValidationError:
                    if trace is not None:
                        trace.record(
                            fid,
                            CheckId.FIELD_VOICE_ENVELOPE,
                            CheckOutcome.FAIL,
                            message=f"{label} has an invalid voice answer",
                        )
                    _skip_rest(SkipReason.EARLY_RETURN)
                    return [f"{label} has an invalid voice answer"]
            if trace is not None:
                trace.record(fid, CheckId.FIELD_VOICE_ENVELOPE, CheckOutcome.PASS)
            return await self.validate_field(
                field,
                value.get("answer") if isinstance(value, dict) else value.answer,
                all_data=all_data,
                locale=locale,
                auth_context=auth_context,
                required=required,
                trace=trace,
            )

        # Required check. FEAT-488: a dict answer needs its own emptiness
        # rule — `is_empty` used to only recognise None and blank strings, so
        # a required field accepting application/json was satisfied by `{}`
        # or by an envelope whose answer was blank.
        is_empty = (
            value is None
            or (isinstance(value, str) and not value.strip())
            or (isinstance(value, dict) and self._is_empty_dict_answer(value, field))
        )
        if trace is not None:
            if is_required:
                trace.record(
                    fid,
                    CheckId.FIELD_REQUIRED,
                    CheckOutcome.FAIL if is_empty else CheckOutcome.PASS,
                    bound="required=True",
                    message=f"{label} is required" if is_empty else None,
                )
            else:
                trace.record(fid, CheckId.FIELD_REQUIRED, CheckOutcome.SKIP, skip_reason=SkipReason.NOT_APPLICABLE)
        if is_required and is_empty:
            errors.append(f"{label} is required")
            _skip_rest(SkipReason.EARLY_RETURN)
            return errors

        # If not required and empty, skip further validation
        if is_empty:
            _skip_rest(SkipReason.EMPTY_OPTIONAL)
            return errors

        # Relation shape validation (FEAT-456) — reference-mode only,
        # shape-only, no I/O (no existence checks — the target system's
        # job). Runs BEFORE type coercion: coercion is deliberately lossy
        # for SELECT/MULTI_SELECT-family types (e.g. MULTI_SELECT silently
        # wraps a bare scalar into a single-item list) and would mask the
        # exact shape mismatches this check exists to catch. Embed-mode
        # relations are untouched — their values flow through the existing
        # ARRAY recursive path below.
        if field.relation is not None and field.relation.mode == "reference":
            relation_errors = self._validate_relation_shape(field, value, label)
            if relation_errors:
                if trace is not None:
                    trace.record(
                        fid,
                        CheckId.FIELD_RELATION_SHAPE,
                        CheckOutcome.FAIL,
                        bound=f"cardinality={field.relation.cardinality}",
                        message=relation_errors[0],
                    )
                _skip_rest(SkipReason.EARLY_RETURN)
                return relation_errors
            if trace is not None:
                trace.record(
                    fid,
                    CheckId.FIELD_RELATION_SHAPE,
                    CheckOutcome.PASS,
                    bound=f"cardinality={field.relation.cardinality}",
                )

        # Type coercion
        m = len(errors)
        try:
            coerced = self._coerce_value(value, field)
        except (ValueError, TypeError) as exc:
            errors.append(str(exc))
            _rec(CheckId.FIELD_COERCE, m, bound=f"type={field.field_type.value}")
            _skip_rest(SkipReason.EARLY_RETURN)
            return errors
        _rec(CheckId.FIELD_COERCE, m, bound=f"type={field.field_type.value}")

        # Apply FieldConstraints.
        #
        # FEAT-488: the length/pattern checks below are gated on `str`, so a
        # dict answer would skip them entirely. For a declared voice envelope
        # the text the author meant to constrain is the transcript, so use it
        # here — otherwise adding accept_content_types to an existing
        # TEXT_AREA would silently drop its max_length/pattern guarantees.
        # Arbitrary JSON has no such text and is left alone.
        text_value = self._constrainable_text(coerced, field)
        if field.constraints:
            c = field.constraints
            m = len(errors)
            if c.min_length is not None and text_value is not None:
                if len(text_value) < c.min_length:
                    errors.append(f"{label} must be at least {c.min_length} characters")
            _rec(
                CheckId.CONSTRAINT_MIN_LENGTH,
                m,
                declared=c.min_length is not None,
                applies=text_value is not None,
                bound=f"min_length={c.min_length}",
            )
            m = len(errors)
            if c.max_length is not None and text_value is not None:
                if len(text_value) > c.max_length:
                    errors.append(f"{label} must be at most {c.max_length} characters")
            _rec(
                CheckId.CONSTRAINT_MAX_LENGTH,
                m,
                declared=c.max_length is not None,
                applies=text_value is not None,
                bound=f"max_length={c.max_length}",
            )
            m = len(errors)
            if c.min_value is not None and isinstance(coerced, (int, float)):
                if coerced < c.min_value:
                    errors.append(f"{label} must be at least {c.min_value}")
            _rec(
                CheckId.CONSTRAINT_MIN_VALUE,
                m,
                declared=c.min_value is not None,
                applies=isinstance(coerced, (int, float)),
                bound=f"min_value={c.min_value}",
            )
            m = len(errors)
            if c.max_value is not None and isinstance(coerced, (int, float)):
                if coerced > c.max_value:
                    errors.append(f"{label} must be at most {c.max_value}")
            _rec(
                CheckId.CONSTRAINT_MAX_VALUE,
                m,
                declared=c.max_value is not None,
                applies=isinstance(coerced, (int, float)),
                bound=f"max_value={c.max_value}",
            )
            m = len(errors)
            if c.pattern is not None and text_value is not None:
                if not re.fullmatch(c.pattern, text_value):
                    msg = _resolve_localized(c.pattern_message, locale)
                    errors.append(msg or f"{label} format is invalid")
            _rec(
                CheckId.CONSTRAINT_PATTERN,
                m,
                declared=c.pattern is not None,
                applies=text_value is not None,
                bound=f"pattern={c.pattern}",
            )
            m = len(errors)
            if c.min_items is not None and isinstance(coerced, list):
                if len(coerced) < c.min_items:
                    errors.append(f"{label} must have at least {c.min_items} items")
            _rec(
                CheckId.CONSTRAINT_MIN_ITEMS,
                m,
                declared=c.min_items is not None,
                applies=isinstance(coerced, list),
                bound=f"min_items={c.min_items}",
            )
            m = len(errors)
            if c.max_items is not None and isinstance(coerced, list):
                if len(coerced) > c.max_items:
                    errors.append(f"{label} must have at most {c.max_items} items")
            _rec(
                CheckId.CONSTRAINT_MAX_ITEMS,
                m,
                declared=c.max_items is not None,
                applies=isinstance(coerced, list),
                bound=f"max_items={c.max_items}",
            )
            m = len(errors)
            mime = None
            if (
                c.allowed_mime_types
                and field.field_type in (FieldType.FILE, FieldType.IMAGE)
                and not _is_file_envelope_shaped(coerced)
            ):
                # FileEnvelope values (FEAT-460) carry content_type directly —
                # the {field_id}__mime side-channel is only needed for legacy
                # string values, which have no MIME of their own.
                mime = all_data.get(f"{field.field_id}__mime") if all_data else None
                # `file_type_allowed`, not `mime not in [...]`: the Designer's
                # presets are wildcards (`image/*`), and an exact test refuses
                # every real file against one. The upload endpoints had the same
                # defect (2026-09-16); this is the submit-time twin of it. No
                # file name reaches here, so a bare-extension pattern simply
                # does not match — as it did not before.
                if mime and not file_type_allowed(c.allowed_mime_types, mime, None):
                    errors.append(f"{label} must be one of: {', '.join(c.allowed_mime_types)}")
            mime_declared = bool(c.allowed_mime_types) and field.field_type in (FieldType.FILE, FieldType.IMAGE)
            if _is_file_envelope_shaped(coerced):
                _rec(
                    CheckId.CONSTRAINT_ALLOWED_MIME_TYPES,
                    m,
                    declared=mime_declared,
                    applies=False,
                    bound=f"allowed_mime_types={','.join(c.allowed_mime_types or [])}",
                    skip_reason=SkipReason.NOT_APPLICABLE,
                )
            elif mime is None:
                _rec(
                    CheckId.CONSTRAINT_ALLOWED_MIME_TYPES,
                    m,
                    declared=mime_declared,
                    applies=False,
                    bound=f"allowed_mime_types={','.join(c.allowed_mime_types or [])}",
                    skip_reason=SkipReason.NO_MIME_SIDECHANNEL,
                )
            else:
                _rec(
                    CheckId.CONSTRAINT_ALLOWED_MIME_TYPES,
                    m,
                    declared=mime_declared,
                    bound=f"allowed_mime_types={','.join(c.allowed_mime_types or [])}",
                )

        # Built-in type validation
        m = len(errors)
        type_errors = self._validate_by_type(coerced, field, label)
        errors.extend(type_errors)
        _rec(CheckId.FIELD_TYPE, m, bound=f"type={field.field_type.value}")

        # SELECT/MULTI_SELECT option validation
        m = len(errors)
        if field.options and field.field_type == FieldType.SELECT:
            allowed = {opt.value for opt in field.options}
            if str(coerced) not in allowed:
                errors.append(f"{label} must be one of: {', '.join(allowed)}")
        elif field.options and field.field_type == FieldType.MULTI_SELECT:
            allowed = {opt.value for opt in field.options}
            selected = coerced if isinstance(coerced, list) else [str(coerced)]
            invalid = [v for v in selected if v not in allowed]
            if invalid:
                errors.append(f"{label} contains invalid choices: {', '.join(invalid)}")
        _rec(
            CheckId.FIELD_OPTION_SET,
            m,
            declared=bool(field.options) and field.field_type in (FieldType.SELECT, FieldType.MULTI_SELECT),
            bound=f"options={len(field.options or [])}",
        )

        # Cross-field validation via meta
        m = len(errors)
        if field.meta and all_data:
            cross_errors = await self._run_cross_field_validation(field, coerced, all_data, label, locale)
            errors.extend(cross_errors)
        cross_validators = field.meta.get("cross_field_validators", []) if field.meta else []
        _rec(
            CheckId.FIELD_CROSS_FIELD,
            m,
            declared=bool(cross_validators),
            applies=bool(all_data),
            bound=",".join(callable_identity(fn) for fn in cross_validators),
            skip_reason=SkipReason.NOT_APPLICABLE,
        )

        # Async remote validation via meta
        m = len(errors)
        if field.meta and "async_validator" in field.meta:
            remote_errors = await self._run_async_validator(field, coerced, all_data, label, locale)
            errors.extend(remote_errors)
        async_validator = field.meta.get("async_validator") if field.meta else None
        _rec(
            CheckId.FIELD_ASYNC_VALIDATOR,
            m,
            declared=bool(field.meta and "async_validator" in field.meta),
            bound=callable_identity(async_validator) if async_validator is not None else None,
        )

        return errors

    _BOUNDED_CONSTRAINTS: tuple[tuple[str, CheckId], ...] = (
        ("min_length", CheckId.CONSTRAINT_MIN_LENGTH),
        ("max_length", CheckId.CONSTRAINT_MAX_LENGTH),
        ("min_value", CheckId.CONSTRAINT_MIN_VALUE),
        ("max_value", CheckId.CONSTRAINT_MAX_VALUE),
        ("pattern", CheckId.CONSTRAINT_PATTERN),
        ("min_items", CheckId.CONSTRAINT_MIN_ITEMS),
        ("max_items", CheckId.CONSTRAINT_MAX_ITEMS),
    )

    def _declared_checks(self, field: FormField) -> list[tuple[CheckId, str | None]]:
        """Return the checks ``validate_field`` would evaluate for a field."""
        if field.field_type == FieldType.REMOTE_RESPONSE:
            return [(CheckId.FIELD_REMOTE_RESPONSE, None)]
        if field.field_type == FieldType.REST:
            return [(CheckId.FIELD_REST, None)]

        checks: list[tuple[CheckId, str | None]] = [(CheckId.FIELD_REQUIRED, None)]
        if field.relation is not None and field.relation.mode == "reference":
            checks.append((CheckId.FIELD_RELATION_SHAPE, f"cardinality={field.relation.cardinality}"))
        checks.append((CheckId.FIELD_COERCE, f"type={field.field_type.value}"))
        if field.constraints:
            for attr, check in self._BOUNDED_CONSTRAINTS:
                value = getattr(field.constraints, attr)
                if value is not None:
                    checks.append((check, f"{attr}={value}"))
            if field.constraints.allowed_mime_types and field.field_type in (FieldType.FILE, FieldType.IMAGE):
                checks.append(
                    (
                        CheckId.CONSTRAINT_ALLOWED_MIME_TYPES,
                        f"allowed_mime_types={','.join(field.constraints.allowed_mime_types)}",
                    )
                )
        checks.append((CheckId.FIELD_TYPE, f"type={field.field_type.value}"))
        if field.options and field.field_type in (FieldType.SELECT, FieldType.MULTI_SELECT):
            checks.append((CheckId.FIELD_OPTION_SET, f"options={len(field.options)}"))
        meta = field.meta or {}
        cross_validators = meta.get("cross_field_validators", [])
        if cross_validators:
            checks.append((CheckId.FIELD_CROSS_FIELD, ",".join(callable_identity(fn) for fn in cross_validators)))
        if "async_validator" in meta:
            checks.append((CheckId.FIELD_ASYNC_VALIDATOR, callable_identity(meta["async_validator"])))
        return checks

    def _validate_relation_shape(self, field: FormField, value: Any, label: str) -> list[str]:
        """Shape-check a reference-mode relational field's submitted value
        (FEAT-456, Module 6).

        ``cardinality="one"`` expects a scalar ID (``str``/``int``);
        ``cardinality="many"`` expects a list of scalar IDs. Shape only —
        no existence checks, no I/O (resolved in the brainstorm: verifying
        a referenced ID actually exists is the target system's job).

        Args:
            field: The relational ``FormField`` (``field.relation.mode ==
                "reference"``).
            value: The submitted value (already known non-empty by the
                caller).
            label: Resolved field label for error messages.

        Returns:
            List of error messages (empty list if the shape is valid).
        """
        relation = field.relation
        cardinality = relation.cardinality if relation else None

        if cardinality == "one":
            if isinstance(value, (list, dict)):
                return [f"{label} must be a single ID, not a list"]
            if not isinstance(value, (str, int)):
                return [f"{label} must be a valid ID"]
            return []

        # cardinality == "many"
        if not isinstance(value, list):
            return [f"{label} must be a list of IDs"]
        if any(not isinstance(v, (str, int)) for v in value):
            return [f"{label} must be a list of scalar IDs"]
        return []

    @staticmethod
    def _is_voice_envelope_field(field: FormField) -> bool:
        """Whether `field` declares its dict answer as a VoiceAnswerEnvelope."""
        return field.answer_envelope == "voice" and field.field_type in (FieldType.TEXT, FieldType.TEXT_AREA)

    _EVIDENCE_KEYS = frozenset(
        {
            "source",
            "confidence",
            "audio_mime",
            "duration_ms",
            "language",
            "plausibility",
            "normalized_by",
            "llm_confidence",
        }
    )

    @classmethod
    def _scalar_view(cls, fields: list[FormField], data: dict[str, Any]) -> dict[str, Any]:
        """Return ``data`` with FEAT-649 spoken-answer envelopes replaced by their ``answer``."""
        view = dict(data)
        for field in fields:
            raw = data.get(field.field_id)
            if cls._is_evidence_envelope_value(field, raw):
                view[field.field_id] = raw.get("answer") if isinstance(raw, dict) else raw.answer
        return view

    @classmethod
    def _is_evidence_envelope_value(cls, field: FormField, value: Any) -> bool:
        """Whether `value` is a FEAT-649 spoken-answer envelope on a field outside the FEAT-488 TEXT path.

        FEAT-488 declared TEXT/TEXT_AREA envelope fields keep their own handling; every other field
        type answered by voice carries a VoiceEvidenceEnvelope whose ``answer`` is validated as the scalar.
        """
        return is_voice_envelope(value) and not cls._is_voice_envelope_field(field)

    def _is_empty_dict_answer(self, value: dict[str, Any], field: FormField) -> bool:
        """Whether a dict answer counts as "not answered" for the required check.

        Args:
            value: The raw submitted dict.
            field: The field being validated.

        Returns:
            True when the dict carries no answer. An empty dict is always
            empty. A voice envelope is empty when its transcript is blank
            *and* it references no audio — a recorded note with an empty
            transcript is still an answer.
        """
        if not value:
            return True
        if not self._is_voice_envelope_field(field):
            return False
        answer = value.get("answer")
        has_text = isinstance(answer, str) and bool(answer.strip())
        has_audio = bool(value.get("blob_ref")) or bool(value.get("data_url"))
        return not (has_text or has_audio)

    def _constrainable_text(self, coerced: Any, field: FormField) -> str | None:
        """The string that length/pattern constraints should apply to.

        Args:
            coerced: The value returned by `_coerce_value`.
            field: The field being validated.

        Returns:
            `coerced` itself for a plain string; the transcript for a declared
            voice envelope; None when there is no text to constrain (arbitrary
            JSON, numbers, lists, ...), in which case the caller skips the
            text constraints as before.
        """
        if isinstance(coerced, str):
            return coerced
        if isinstance(coerced, dict) and self._is_voice_envelope_field(field):
            answer = coerced.get("answer")
            if isinstance(answer, str):
                return answer
        return None

    def _coerce_value(self, value: Any, field: FormField) -> Any:
        """Coerce a value to the appropriate Python type for the field.

        Args:
            value: Raw submitted value.
            field: FormField definition.

        Returns:
            Coerced value.

        Raises:
            ValueError: If the value cannot be coerced.
        """
        if value is None:
            return None

        ft = field.field_type

        # FEAT-488: a TEXT/TEXT_AREA field that explicitly opts into
        # "application/json" may carry a structured answer (e.g. a
        # VoiceAnswerEnvelope) instead of a plain string; pass those dicts
        # through unchanged, since str() would flatten them to a repr.
        # Parsing responsibility belongs to the consumer.
        #
        # Deliberately narrow: scoping to these two field types keeps the
        # per-type normalisation below intact for everything else (PLACE's
        # ISO/country rules, the upload types' legacy -> FileEnvelope
        # mapping, and the types that reject a dict outright), and requiring
        # "application/json" means an accept list such as ["image/png"] does
        # not silently disable coercion. See spec Module 3.
        if (
            ft in (FieldType.TEXT, FieldType.TEXT_AREA)
            and isinstance(value, dict)
            and field.accept_content_types is not None
            and "application/json" in field.accept_content_types
        ):
            if field.answer_envelope == "voice":
                # The field declared a typed envelope, so the shape IS
                # checkable — enforce it and return the canonical dump so
                # consumers always see blob_ref/data_url present.
                model = VoiceEvidenceEnvelope if self._EVIDENCE_KEYS & value.keys() else VoiceAnswerEnvelope
                try:
                    return model.model_validate(value).model_dump()
                except PydanticValidationError as exc:
                    raise ValueError(
                        f"{field.field_id} expects a voice answer envelope "
                        f"({{answer, blob_ref?, data_url?}}): "
                        f"{_summarize_pydantic_errors(exc)}"
                    ) from exc
            # No declared envelope: arbitrary JSON, passed through as-is.
            return value

        if ft in (
            FieldType.TEXT,
            FieldType.TEXT_AREA,
            FieldType.EMAIL,
            FieldType.URL,
            FieldType.PHONE,
            FieldType.PASSWORD,
            FieldType.COLOR,
            FieldType.HIDDEN,
            FieldType.SELECT,
        ):
            return str(value).strip()

        elif ft in (FieldType.NUMBER, FieldType.INTEGER):
            try:
                if isinstance(value, (int, float)):
                    number = value
                else:
                    s = str(value).strip()
                    number = int(s) if ft == FieldType.INTEGER else float(s)
                if isinstance(number, float) and not math.isfinite(number):
                    raise ValueError("not finite")
                return int(number) if ft == FieldType.INTEGER else number
            except (ValueError, TypeError):
                raise ValueError(f"'{value}' is not a valid number") from None

        elif ft == FieldType.BOOLEAN:
            if isinstance(value, bool):
                return value
            return str(value).lower() in ("true", "1", "yes", "on")

        elif ft in (FieldType.DATE, FieldType.DATETIME, FieldType.TIME):
            return str(value).strip()

        elif ft == FieldType.MULTI_SELECT:
            if isinstance(value, list):
                return [str(v).strip() for v in value]
            elif isinstance(value, str):
                return [v.strip() for v in value.split(",") if v.strip()]
            return [str(value)]

        elif ft == FieldType.ARRAY:
            if isinstance(value, list):
                return value
            return [value]

        # Phase 2 — new field types (FEAT-167)
        elif ft == FieldType.DYNAMIC_SELECT:
            return str(value).strip()

        elif ft == FieldType.TRANSFER_LIST:
            if isinstance(value, list):
                return [str(v).strip() for v in value]
            elif isinstance(value, str):
                return [v.strip() for v in value.split(",") if v.strip()]
            return [str(value)]

        elif ft == FieldType.TAGS:
            if isinstance(value, list):
                return [str(v).strip() for v in value if str(v).strip()]
            elif isinstance(value, str):
                return [v.strip() for v in value.split(",") if v.strip()]
            return [str(value)]

        elif ft in (FieldType.NPS, FieldType.LIKERT, FieldType.RANKING):
            if isinstance(value, int):
                return value
            try:
                return int(str(value).strip())
            except (ValueError, TypeError):
                raise ValueError(f"'{value}' is not a valid integer") from None

        elif ft == FieldType.LOCATION:
            return str(value).strip().upper()

        # FEAT-448 (TASK-2335) — PLACE is the granular Country/State/City
        # cascade; LOCATION (above) is untouched. 'country' delegates to
        # is_valid_iso_country_code so the two types cannot disagree about
        # a country code.
        elif ft == FieldType.PLACE:
            if not isinstance(value, dict):
                raise ValueError("Place value must be an object with a 'country' key")
            country = value.get("country")
            if not isinstance(country, str):
                raise ValueError("Place 'country' is required and must be a string")
            return {
                "country": country.strip().upper(),
                "state": value.get("state"),
                "city": value.get("city"),
            }

        # FEAT-448 (TASK-2336) — SIGNATURE accepts a PNG data-URL string.
        # {svg, png} had zero producers and zero consumers anywhere in the
        # monorepo; a vector signature is a DIFFERENT type to be named if
        # someone needs one, not this type widened back to an optional key.
        elif ft == FieldType.SIGNATURE:
            if isinstance(value, str):
                return value.strip()
            raise ValueError("Signature must be a PNG data URL string")

        elif ft == FieldType.AVAILABILITY:
            if isinstance(value, list):
                return value
            raise ValueError("Availability must be a list of slot dicts")

        # Phase 3 — FEAT-170
        elif ft == FieldType.REST:
            if isinstance(value, dict):
                return value
            raise ValueError("REST field value must be a dict with 'answer' and 'blob_ref' keys")

        # FEAT-448 — client-absorbed field types (TASK-2333; CREDIT_CARD is TASK-2334)
        elif ft == FieldType.SEARCH:
            if isinstance(value, str):
                return value.strip()
            raise ValueError("Search value must be a string")

        elif ft == FieldType.MASKED:
            if isinstance(value, str):
                return value.strip()
            raise ValueError("Masked value must be a string")

        elif ft == FieldType.COLOR_PICKER:
            if isinstance(value, str):
                return value.strip()
            raise ValueError("Color picker value must be a string")

        elif ft == FieldType.EMOJI:
            if isinstance(value, str):
                return value.strip()
            raise ValueError("Emoji value must be a string")

        elif ft == FieldType.CRON:
            if isinstance(value, str):
                return value.strip()
            raise ValueError("Cron value must be a string")

        elif ft == FieldType.TREE_SELECT:
            if isinstance(value, list):
                return [str(v).strip() for v in value]
            elif isinstance(value, str):
                return value.strip()
            raise ValueError("Tree select value must be a string or a list of strings")

        elif ft == FieldType.SIGNATURE_PAD:
            if isinstance(value, str):
                return value.strip()
            raise ValueError("Signature pad value must be a PNG data URL string")

        # FEAT-460 — FILE/IMAGE dual-read: legacy string values pass through
        # unchanged; FileEnvelope dicts pass through for structural
        # validation in _validate_by_type.
        elif ft in (FieldType.FILE, FieldType.IMAGE):
            if isinstance(value, str):
                return value
            if isinstance(value, dict):
                return value
            raise ValueError(f"{ft.value} value must be a string or a FileEnvelope object")

        elif ft == FieldType.IMAGE_DROPZONE:
            # FEAT-460 — map a *complete* legacy {name,type,size,dataUrl}
            # dict to a FileEnvelope-shaped dict. Incomplete/unknown dicts
            # are left as-is so _validate_by_type's legacy-key check still
            # flags what's missing (backward-compatible error reporting).
            if isinstance(value, dict):
                if not _is_file_envelope_shaped(value) and all(k in value for k in _IMAGE_DROPZONE_KEYS):
                    return _map_legacy_dropzone(value)
                return value
            if isinstance(value, list):
                return [
                    (
                        _map_legacy_dropzone(item)
                        if isinstance(item, dict)
                        and not _is_file_envelope_shaped(item)
                        and all(k in item for k in _IMAGE_DROPZONE_KEYS)
                        else item
                    )
                    for item in value
                ]
            raise ValueError("Image dropzone value must be a dict or a list of dicts")

        elif ft == FieldType.MULTI_UPLOAD:
            # FEAT-460 — map each *complete* legacy {answer,blob_ref,display}
            # item to a FileEnvelope-shaped dict; leave incomplete/unknown
            # items as-is for _validate_by_type's legacy-key check.
            if isinstance(value, list):
                return [
                    (
                        _map_legacy_multi_upload_item(item)
                        if isinstance(item, dict)
                        and not _is_file_envelope_shaped(item)
                        and all(k in item for k in _MULTI_UPLOAD_KEYS)
                        else item
                    )
                    for item in value
                ]
            raise ValueError("Multi upload value must be a list of upload envelopes")

        elif ft == FieldType.AI_CAPTURE:
            # Unconstrained third-party API response — accept any JSON-serialisable
            # value (nested object, list, or scalar) and stop there.
            try:
                json.dumps(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"AI capture value must be JSON-serialisable: {exc}") from exc
            return value

        # FEAT-448 (TASK-2334) — credit_card REJECTS cardholder data, it does
        # not sanitize it. cvv and the full PAN ('number') are errors, not
        # keys to strip: stripping would satisfy "not stored" while leaving
        # every client free to keep sending them over the wire and into
        # request logs. Do not echo the offending value in any message here.
        elif ft == FieldType.CREDIT_CARD:
            if not isinstance(value, dict):
                raise ValueError("Credit card value must be an object with brand, last4, name and expiry")
            if "cvv" in value:
                raise ValueError(
                    "Credit card value must not include a CVV — " "card verification values are never stored"
                )
            if "number" in value:
                raise ValueError("Credit card value must not include the full card number — " "send 'last4' only")
            last4 = value.get("last4")
            if not (isinstance(last4, str) and re.fullmatch(r"\d{4}", last4)):
                raise ValueError("Credit card 'last4' must be exactly 4 digits")
            # codex F7 — the published contract requires all four properties,
            # and only `last4` was checked, so a bare {"last4": "4242"} was
            # accepted and stored. A validator laxer than its own advertised
            # shape is the same class of defect as the catalog divergence this
            # feature exists to close, just pointing inward.
            missing = [k for k in ("brand", "name", "expiry") if not value.get(k)]
            if missing:
                raise ValueError(
                    "Credit card value is missing required "
                    f"{'property' if len(missing) == 1 else 'properties'}: " + ", ".join(missing)
                )
            return value

        return value

    def _validate_by_type(
        self,
        value: Any,
        field: FormField,
        label: str,
    ) -> list[str]:
        """Apply built-in type-specific validation rules.

        Args:
            value: Coerced value.
            field: FormField definition.
            label: Resolved field label for error messages.

        Returns:
            List of error messages.
        """
        errors: list[str] = []
        ft = field.field_type

        if ft == FieldType.EMAIL and isinstance(value, str):
            if not EMAIL_PATTERN.match(value):
                errors.append(f"{label} must be a valid email address")

        elif ft == FieldType.URL and isinstance(value, str):
            if not URL_PATTERN.match(value):
                errors.append(f"{label} must be a valid URL")

        elif ft == FieldType.PHONE and isinstance(value, str):
            if not PHONE_PATTERN.match(value):
                errors.append(f"{label} must be a valid phone number")

        # FEAT-448 (TASK-2336) — SIGNATURE: a PNG data-URL string, not a
        # {svg, png} object.
        elif ft == FieldType.SIGNATURE:
            if isinstance(value, str) and not _PNG_DATA_URL_PATTERN.match(value):
                errors.append(f"{label} must be a PNG data URL")

        elif ft == FieldType.DYNAMIC_SELECT:
            # Same validation as SELECT — option values checked upstream
            pass

        elif ft == FieldType.TRANSFER_LIST:
            # Same validation as MULTI_SELECT — option values checked upstream
            if not isinstance(value, list):
                errors.append(f"{label} must be a list of strings")

        elif ft == FieldType.AVAILABILITY:
            if not isinstance(value, list):
                errors.append(f"{label} must be a list of availability slots")
            else:
                allow_overlap = (field.meta or {}).get("allow_overlap", False)
                slots = []
                for i, slot in enumerate(value):
                    if not isinstance(slot, dict) or "start" not in slot or "end" not in slot:
                        errors.append(f"{label} slot {i} must have 'start' and 'end' keys")
                        continue
                    try:
                        start = (
                            datetime.fromisoformat(str(slot["start"]))
                            if isinstance(slot["start"], str)
                            else slot["start"]
                        )
                        end = datetime.fromisoformat(str(slot["end"])) if isinstance(slot["end"], str) else slot["end"]
                        if end <= start:
                            errors.append(f"{label} slot {i}: 'end' must be after 'start'")
                        slots.append((start, end))
                    except (ValueError, TypeError):
                        errors.append(f"{label} slot {i} has invalid datetime format")
                if not allow_overlap and len(slots) > 1:
                    sorted_slots = sorted(slots, key=lambda s: s[0])
                    for j in range(len(sorted_slots) - 1):
                        if sorted_slots[j][1] > sorted_slots[j + 1][0]:
                            errors.append(f"{label} contains overlapping availability slots")
                            break

        elif ft == FieldType.LOCATION:
            if not isinstance(value, str) or len(value) != 2:
                errors.append(f"{label} must be a 2-character ISO 3166 country code")
            elif not _validate_location(value):
                errors.append(f"{label} '{value}' is not a valid ISO 3166 country code")

        # FEAT-448 (TASK-2335) — PLACE: 'country' delegates to
        # is_valid_iso_country_code (same message shape as LOCATION above);
        # 'state'/'city' are optional and unconstrained.
        elif ft == FieldType.PLACE:
            country = value.get("country") if isinstance(value, dict) else None
            if not isinstance(country, str) or len(country) != 2:
                errors.append(f"{label} must include a 2-character ISO 3166 country code")
            elif not is_valid_iso_country_code(country):
                errors.append(f"{label} '{country}' is not a valid ISO 3166 country code")

        elif ft == FieldType.TAGS:
            if not isinstance(value, list):
                errors.append(f"{label} must be a list of strings")

        elif ft == FieldType.NPS:
            if isinstance(value, int):
                c = field.constraints
                scale_min = c.scale_min if c and c.scale_min is not None else 0
                scale_max = c.scale_max if c and c.scale_max is not None else 10
                if not (scale_min <= value <= scale_max):
                    errors.append(f"{label} must be between {scale_min} and {scale_max}")

        elif ft == FieldType.LIKERT:
            if isinstance(value, int):
                c = field.constraints
                if c and c.scale_min is not None and c.scale_max is not None:
                    if not (c.scale_min <= value <= c.scale_max):
                        errors.append(f"{label} must be between {c.scale_min} and {c.scale_max}")
                else:
                    errors.append(f"{label} requires scale_min and scale_max constraints")

        elif ft == FieldType.RANKING:
            if isinstance(value, int):
                c = field.constraints
                scale_max = c.scale_max if c and c.scale_max is not None else 5
                scale_min = c.scale_min if c and c.scale_min is not None else 0
                if not (scale_min <= value <= scale_max):
                    errors.append(f"{label} must be between {scale_min} and {scale_max}")

        # FEAT-448 — client-absorbed field types (TASK-2333)
        elif ft == FieldType.COLOR_PICKER:
            if isinstance(value, str) and not _HEX_COLOR_PATTERN.match(value):
                errors.append(f"{label} must be a lowercase hex color, e.g. '#1a2b3c'")

        elif ft == FieldType.CRON:
            if isinstance(value, str) and len(value.split()) != _CRON_FIELD_COUNT:
                errors.append(f"{label} must be a 5-field cron expression")

        elif ft == FieldType.SIGNATURE_PAD:
            if isinstance(value, str) and not _PNG_DATA_URL_PATTERN.match(value):
                errors.append(f"{label} must be a PNG data URL")

        # FEAT-460 — FileEnvelope dicts for FILE/IMAGE; plain strings need no
        # structural check (legacy passthrough).
        elif ft in (FieldType.FILE, FieldType.IMAGE) and isinstance(value, dict):
            missing = [k for k in _FILE_ENVELOPE_REQUIRED_KEYS if k not in value]
            if missing:
                errors.append(f"{label} is missing keys: {', '.join(missing)}")

        elif ft == FieldType.IMAGE_DROPZONE:
            if isinstance(value, dict):
                required_keys = (
                    _FILE_ENVELOPE_REQUIRED_KEYS if _is_file_envelope_shaped(value) else _IMAGE_DROPZONE_KEYS
                )
                missing = [k for k in required_keys if k not in value]
                if missing:
                    errors.append(f"{label} is missing keys: {', '.join(missing)}")
            elif isinstance(value, list):
                for i, item in enumerate(value):
                    if not isinstance(item, dict):
                        errors.append(f"{label} item {i} must be an object")
                        continue
                    required_keys = (
                        _FILE_ENVELOPE_REQUIRED_KEYS if _is_file_envelope_shaped(item) else _IMAGE_DROPZONE_KEYS
                    )
                    missing = [k for k in required_keys if k not in item]
                    if missing:
                        errors.append(f"{label} item {i} is missing keys: {', '.join(missing)}")

        elif ft == FieldType.MULTI_UPLOAD:
            if isinstance(value, list):
                for i, item in enumerate(value):
                    if not isinstance(item, dict):
                        errors.append(f"{label} item {i} must be an object")
                        continue
                    required_keys = (
                        _FILE_ENVELOPE_REQUIRED_KEYS if _is_file_envelope_shaped(item) else _MULTI_UPLOAD_KEYS
                    )
                    missing = [k for k in required_keys if k not in item]
                    if missing:
                        errors.append(f"{label} item {i} is missing keys: {', '.join(missing)}")

        # FEAT-1045 — photo_uuid format, any upload shape.
        if ft in UPLOAD_FIELD_TYPES:
            errors.extend(_photo_uuid_errors(value, label))

        return errors

    async def _validate_remote_response(
        self,
        field: FormField,
        value: Any,
        label: str,
        *,
        auth_context: AuthContext | None = None,
    ) -> list[str]:
        """Validate a REMOTE_RESPONSE field by calling the configured external API.

        Parses ``RemoteResponseSpec`` from ``field.meta``, calls
        ``RemoteResponseResolver.resolve()``, and stores the resolved value.
        If ``response_schema`` is set in the spec, the resolved value is checked
        against the required top-level keys (informational — 2xx always succeeds).

        Args:
            field: FormField of type REMOTE_RESPONSE.
            value: Submitted content sent as the API request body.
            label: Resolved label for error messages.
            auth_context: Optional runtime auth context for header injection.

        Returns:
            List of error strings (empty means valid and resolved value stored).
        """
        errors: list[str] = []
        meta = field.meta or {}

        # Extract only known RemoteResponseSpec fields from meta to avoid
        # extra keys that are not part of the spec.
        spec_fields = {
            "endpoint",
            "http_method",
            "content_field",
            "prompt",
            "auth_ref",
            "timeout_seconds",
            "response_schema",
        }
        spec_kwargs = {k: v for k, v in meta.items() if k in spec_fields}

        if not spec_kwargs.get("endpoint"):
            errors.append(f"{label}: REMOTE_RESPONSE field must have 'endpoint' in meta")
            return errors

        try:
            spec = RemoteResponseSpec(**spec_kwargs)
        except Exception as exc:
            errors.append(f"{label}: invalid REMOTE_RESPONSE spec in meta: {exc}")
            return errors

        resolver = RemoteResponseResolver()
        result = await resolver.resolve(spec, value, auth_context=auth_context)

        if not result.success:
            errors.append(f"{label}: remote response failed" + (f": {result.error}" if result.error else ""))
            return errors

        # Optional response_schema key presence check (informational only)
        if spec.response_schema and result.value is not None:
            required_keys = spec.response_schema.get("required", [])
            if required_keys and isinstance(result.value, dict):
                missing = [k for k in required_keys if k not in result.value]
                if missing:
                    self.logger.warning(
                        "REMOTE_RESPONSE field '%s': response missing required schema keys: %s",
                        field.field_id,
                        missing,
                    )

        # Store the resolved value back into the field for downstream use
        # (sanitized_data is populated by the caller)
        field._resolved_remote_value = result.value  # type: ignore[attr-defined]

        return errors

    def _validate_rest_field(
        self,
        field: FormField,
        value: Any,
        label: str,
        required: bool | None = None,
    ) -> list[str]:
        """Validate a REST field submission at form-submit time.

        Enforces the shape ``{answer, blob_ref, status?}``:
        - Rejects non-dict values.
        - Rejects ``status == "in_progress"`` with a structured error.
        - Rejects ``answer is None`` when ``field.required``.
        - Strips ``status`` from the accepted value (callers use the mutated dict).

        Also parses ``field.meta["rest"]`` via ``RestFieldSpec.model_validate``
        so design-time configuration errors surface early.

        Args:
            field: FormField of type REST.
            value: Submitted value (should be a dict).
            label: Resolved field label for error messages.

        Returns:
            List of error strings (empty means valid).
        """
        from pydantic import TypeAdapter

        from parrot_formdesigner.services.rest_field_resolver import RestFieldSpec

        errors: list[str] = []

        # Design-time: parse RestFieldSpec from meta to catch config errors
        meta = field.meta or {}
        rest_meta = meta.get("rest")
        if rest_meta is not None:
            try:
                TypeAdapter(RestFieldSpec).validate_python(rest_meta)
            except Exception as exc:
                errors.append(f"{label}: invalid REST spec in meta['rest']: {exc}")
                return errors

        # Shape check
        if not isinstance(value, dict):
            errors.append(f"{label}: REST field value must be a dict with " "'answer' and 'blob_ref' keys")
            return errors

        # Reject in-flight uploads
        if value.get("status") == "in_progress":
            errors.append(
                f"field_id={field.field_id} status=in_progress: " "cannot submit a field that is still uploading"
            )
            return errors

        # Required check
        is_required = field.required if required is None else required
        if is_required and value.get("answer") is None:
            errors.append(f"{label} is required (answer must not be null)")
            return errors

        # Strip status from the accepted shape so it is not persisted
        value.pop("status", None)

        return errors

    async def _run_cross_field_validation(
        self,
        field: FormField,
        value: Any,
        all_data: dict[str, Any],
        label: str,
        locale: str,
    ) -> list[str]:
        """Run cross-field validation defined in field.meta['cross_field_validators'].

        Each validator is a callable(value, all_data) -> str | None.
        Returns error message on failure, None on success.

        Args:
            field: FormField definition.
            value: Coerced field value.
            all_data: Full submission data.
            label: Resolved label for error messages.
            locale: Locale for messages.

        Returns:
            List of error messages.
        """
        errors: list[str] = []
        validators: list[Callable] = field.meta.get("cross_field_validators", [])
        for validator_fn in validators:
            try:
                import asyncio

                if asyncio.iscoroutinefunction(validator_fn):
                    result = await validator_fn(value, all_data)
                else:
                    result = validator_fn(value, all_data)
                if result:
                    errors.append(result)
            except Exception as exc:
                self.logger.warning("Cross-field validator error for %s: %s", field.field_id, exc)
                errors.append(f"{label} validation failed: {exc}")
        return errors

    async def _run_async_validator(
        self,
        field: FormField,
        value: Any,
        all_data: dict[str, Any] | None,
        label: str,
        locale: str,
    ) -> list[str]:
        """Run async remote validator defined in field.meta['async_validator'].

        The validator is a callable(value) -> str | None.

        Args:
            field: FormField definition.
            value: Coerced field value.
            all_data: Full submission data (for context).
            label: Resolved label for error messages.
            locale: Locale for messages.

        Returns:
            List of error messages.
        """
        errors: list[str] = []
        validator_fn = field.meta.get("async_validator")
        if validator_fn is None:
            return errors
        try:
            import asyncio

            if asyncio.iscoroutinefunction(validator_fn):
                result = await validator_fn(value)
            else:
                result = validator_fn(value)
            if result:
                errors.append(result)
        except Exception as exc:
            self.logger.warning("Async validator error for %s: %s", field.field_id, exc)
            errors.append(f"{label} remote validation failed: {exc}")
        return errors

    def _collect_fields(self, section: FormSection) -> list[FormField]:
        """Recursively collect all fields from a section, including children.

        Flattens through subsections and nested GROUP/ARRAY children.

        Args:
            section: FormSection to traverse.

        Returns:
            Flat list of all FormField instances.
        """
        fields: list[FormField] = []
        for field in section.iter_fields():
            fields.append(field)
            fields.extend(self._collect_nested_fields(field))
        return fields

    def _collect_nested_fields(self, field: FormField) -> list[FormField]:
        """Recursively collect child fields of a GROUP field.

        Deliberately excludes ``item_template`` — it is a template for
        ARRAY *elements*, never a top-level submission key, so it must
        NOT join ``all_fields`` (the per-field validate/coerce loop at
        :meth:`validate`, ``validate_rules``, and the circular-dependency
        pass all share this traversal via ``all_fields`` and would start
        validating/coercing/rule-checking a nonexistent top-level
        "item_template.field_id" key if it did). Use
        :meth:`_declared_field_ids_for_extras` for the FEAT-458
        unknown-fields diff, which needs item_template's field_id in its
        declared set WITHOUT it becoming a real top-level field.

        Args:
            field: FormField to traverse.

        Returns:
            Flat list of nested FormField instances.
        """
        nested: list[FormField] = []
        if field.children:
            for child in field.children:
                nested.append(child)
                nested.extend(self._collect_nested_fields(child))
        return nested

    def _item_template_field_ids(self, field: FormField) -> set[str]:
        """Recursively collect field_ids reachable via ``item_template``
        chains (an ARRAY's element template, which may itself be a GROUP
        or another ARRAY).

        Args:
            field: FormField whose ``item_template`` (if any) to walk.

        Returns:
            The field_id of ``field.item_template``, its GROUP children,
            and any further-nested ``item_template`` — empty when
            ``field.item_template`` is ``None``.
        """
        if field.item_template is None:
            return set()
        template = field.item_template
        ids = {template.field_id}
        ids.update(f.field_id for f in self._collect_nested_fields(template))
        ids.update(self._item_template_field_ids(template))
        return ids

    def _declared_field_ids_for_extras(self, all_fields: list[FormField]) -> set[str]:
        """Return every field_id considered "declared" for the FEAT-458
        unknown-fields diff — ``all_fields`` (GROUP children included)
        plus each ARRAY field's ``item_template`` field_id (and its own
        nested GROUP/ARRAY structure).

        A separate traversal from ``all_fields`` on purpose: unlike a
        GROUP child, an ARRAY's ``item_template`` is a template for
        repeated *elements*, never itself a real top-level submission
        key — it must count as "declared" for the extras diff (spec
        AC9) without joining ``all_fields`` and being validated/coerced
        as an ordinary top-level field (see :meth:`_collect_nested_fields`).

        Args:
            all_fields: The flat field list already built for this
                validation pass (from ``_collect_fields``).

        Returns:
            The declared-field_id set for :func:`compute_extra_data`.
        """
        ids = {f.field_id for f in all_fields}
        for field in all_fields:
            ids.update(self._item_template_field_ids(field))
        return ids

    # ------------------------------------------------------------------
    # Rule-integrity pass (FEAT-234)
    # ------------------------------------------------------------------

    # Field types that support numeric comparison operators and arithmetic ops
    _NUMERIC_FIELD_TYPES: frozenset[FieldType] = frozenset({FieldType.NUMBER, FieldType.INTEGER})
    # Operators that require numeric field types
    _NUMERIC_OPERATORS: frozenset[ConditionOperator] = frozenset(
        {
            ConditionOperator.GT,
            ConditionOperator.LT,
            ConditionOperator.GTE,
            ConditionOperator.LTE,
        }
    )
    # Operation kinds that require numeric operands
    _ARITHMETIC_OPS: frozenset[str] = frozenset({"add", "subtract", "multiply", "divide", "percent"})

    def validate_rules(self, form: FormSchema) -> list[str]:
        """Validate rule integrity for all fields in the form.

        Checks:
        - Every ``field_id`` referenced in ``depends_on.conditions``,
          ``post_depends.conditions``, operation ``operands``, and
          ``post_depends.target`` / operation ``target`` resolves to a real
          field in the form.
        - **Ordering**: ``depends_on`` conditions may only reference fields
          declared *earlier*; ``post_depends.target`` (and set/calc operation
          targets) may only reference fields declared *later*.
        - **Operator/type compatibility** (best-effort): numeric operators
          (``gt/lt/gte/lte``) and arithmetic operations must reference numeric
          field types; unknown field types pass silently.

        Args:
            form: FormSchema to validate.

        Returns:
            List of human-readable error strings (empty when all rules pass).
        """
        errors: list[str] = []

        # Build ordered field list and a fast-lookup dict
        all_fields: list[FormField] = []
        for section in form.sections:
            all_fields.extend(self._collect_fields(section))

        # FEAT-393 (Module 4): lookups are keyed by field_uid (str) — rule
        # references are resolved to field_uid by
        # core.resolution.resolve_rule_references() at every build boundary.
        # Human-facing error strings still report field.field_id.
        field_map: dict[str, FormField] = {str(f.field_uid): f for f in all_fields}
        field_order: dict[str, int] = {str(f.field_uid): i for i, f in enumerate(all_fields)}

        for field in all_fields:
            errors.extend(self._field_rule_errors(field, field_map, field_order))

        root_ids = {field.field_id for field in all_fields}
        for loop in (f for f in form.iter_fields_recursive() if f.repeat is not None):
            if loop.field_id in root_ids:
                errors.extend(self._validate_repeat_rules(form, loop, all_fields))
            else:
                errors.append(f"Field '{loop.field_id}': repeat is not supported inside another repeated entry")

        return errors

    def _validate_repeat_rules(self, form: FormSchema, loop: FormField, root_fields: list[FormField]) -> list[str]:
        """Errors of a Loop: its driving question and the rules of its own questions (FEAT-1083).

        Args:
            form: The form that owns the Loop.
            loop: A root field with a ``repeat`` block.
            root_fields: The fields answered at the root, in declaration order.

        Returns:
            List of error strings (empty when valid).
        """
        errors: list[str] = []
        prefix = f"Field '{loop.field_id}': repeat"
        root_ids = [field.field_id for field in root_fields]
        position = root_ids.index(loop.field_id)

        if loop.repeat.mode == "number":
            driver = find_count_field(form, loop)
            if driver is None:
                errors.append(f"{prefix} count field is unknown")
            elif driver.field_id not in root_ids:
                errors.append(f"{prefix} count field '{driver.field_id}' must not be inside a repeated entry")
            elif driver.field_type != FieldType.INTEGER:
                errors.append(
                    f"{prefix} count field '{driver.field_id}' must be of type integer"
                    f" (got {driver.field_type.value!r})"
                )
            elif root_ids.index(driver.field_id) >= position:
                errors.append(f"{prefix} count field '{driver.field_id}' must be declared before the Loop")

        if loop.item_template.depends_on is not None or loop.item_template.post_depends:
            errors.append(
                f"Field '{loop.item_template.field_id}': a rule on the repeated group is not applied;"
                f" put it on '{loop.field_id}' or on its questions"
            )

        # The questions of an entry count as declared right after their Loop, and see no other Loop's questions.
        children = self._collect_nested_fields(loop.item_template)
        fields = [*root_fields[: position + 1], *children, *root_fields[position + 1 :]]
        field_map = {str(f.field_uid): f for f in fields}
        field_order = {str(f.field_uid): i for i, f in enumerate(fields)}
        for child in children:
            rule = child.depends_on
            checked = child
            if rule is not None and rule.groups:
                # A grouped condition can point into another Loop just like a flat one.
                conditions = [*rule.conditions, *(c for group in rule.groups for c in group.conditions)]
                checked = child.model_copy(update={"depends_on": rule.model_copy(update={"conditions": conditions})})
            errors.extend(self._field_rule_errors(checked, field_map, field_order))
            calculates = (rule is not None and rule.operations) or any(
                post.effect in ("set", "calc", "reload_options") for post in child.post_depends or []
            )
            if calculates:
                errors.append(f"Field '{child.field_id}': calculations are not supported inside a repeated entry")
        return errors

    def _field_rule_errors(
        self, field: FormField, field_map: dict[str, FormField], field_order: dict[str, int]
    ) -> list[str]:
        """Rule-integrity errors of one field.

        Args:
            field: The field whose rules are checked.
            field_map: The fields its rules may reference, keyed by ``field_uid`` string.
            field_order: Declaration order of those fields.

        Returns:
            List of error strings (empty when valid).
        """
        errors: list[str] = []
        fid = field.field_id
        pos = field_order[str(field.field_uid)]

        # --- pre-dependency checks ---
        if field.depends_on:
            rule = field.depends_on
            for cond in rule.conditions:
                # A condition with field_uid=None (source="field") means
                # an unresolved form reached validation — report it,
                # don't crash. Non-field sources (location_variable /
                # visit_context) also have no field_uid and fall through
                # the same "unknown" path (unchanged failure mode).
                ref = str(cond.field_uid) if cond.field_uid else ""
                if ref not in field_map:
                    errors.append(f"Field '{fid}': depends_on condition references unknown" f" field {ref!r}")
                    continue

                # Ordering: depends_on must reference earlier fields
                ref_field = field_map[ref]
                if field_order.get(ref, -1) >= pos:
                    errors.append(
                        f"Field '{fid}': depends_on condition references field"
                        f" '{ref_field.field_id}' which is declared at the same"
                        f" position or later (pre-dependency must reference"
                        f" earlier fields)"
                    )

                # Operator/type compatibility
                if cond.operator in self._NUMERIC_OPERATORS and ref_field.field_type not in self._NUMERIC_FIELD_TYPES:
                    errors.append(
                        f"Field '{fid}': depends_on uses numeric operator"
                        f" '{cond.operator.value}' on non-numeric field"
                        f" '{ref_field.field_id}' (type={ref_field.field_type.value!r})"
                    )

            # Operations on the rule
            for op in rule.operations or []:
                errors.extend(self._validate_operation(op, fid, field_map, field_order, pos))

        # --- post-dependency checks ---
        for post in field.post_depends or []:
            target = post.target  # resolved field_uid string
            if target not in field_map:
                errors.append(f"Field '{fid}': post_depends targets unknown field {target!r}")
            else:
                # Ordering: post_depends.target must be declared later
                if field_order[target] <= pos:
                    target_field = field_map[target]
                    errors.append(
                        f"Field '{fid}': post_depends targets field"
                        f" '{target_field.field_id}' which is declared at the"
                        f" same position or earlier (post-dependency must"
                        f" target a later field)"
                    )

            # Conditions on the post-dependency
            for cond in post.conditions or []:
                ref = str(cond.field_uid) if cond.field_uid else ""
                if ref not in field_map:
                    errors.append(f"Field '{fid}': post_depends condition references" f" unknown field {ref!r}")
                    continue
                ref_field = field_map[ref]
                if cond.operator in self._NUMERIC_OPERATORS and ref_field.field_type not in self._NUMERIC_FIELD_TYPES:
                    errors.append(
                        f"Field '{fid}': post_depends condition uses numeric"
                        f" operator '{cond.operator.value}' on non-numeric field"
                        f" '{ref_field.field_id}' (type={ref_field.field_type.value!r})"
                    )

            # Operation on the post-dependency
            if post.operation:
                errors.extend(self._validate_operation(post.operation, fid, field_map, field_order, pos))

        return errors

    def _validate_operation(
        self,
        op: DependencyOperation,
        owner_fid: str,
        field_map: dict[str, FormField],
        field_order: dict[str, int],
        owner_pos: int,
    ) -> list[str]:
        """Validate a single DependencyOperation for reference existence and type compatibility.

        Args:
            op: The operation to validate.
            owner_fid: The field_id of the field that owns this operation.
            field_map: Mapping of all field_uid strings (FEAT-393) to
                FormField objects.
            field_order: Mapping of field_uid string to 0-based declaration
                order.
            owner_pos: Declaration order of the owning field.

        Returns:
            List of error strings (empty when valid).
        """
        errors: list[str] = []

        # Check operands reference known fields. op.operands/op.target hold
        # resolved field_uid strings (core.resolution.resolve_rule_references,
        # FEAT-393) — an unresolved value simply won't be a known key, which
        # degrades to the same "unknown reference" error as a genuinely
        # unknown reference (no crash).
        for ref in op.operands:
            if ref not in field_map:
                errors.append(f"Field '{owner_fid}': operation '{op.op}' references unknown" f" operand field {ref!r}")
                continue
            # Arithmetic ops: operands must be numeric
            if op.op in self._ARITHMETIC_OPS:
                ref_field = field_map[ref]
                if ref_field.field_type not in self._NUMERIC_FIELD_TYPES:
                    errors.append(
                        f"Field '{owner_fid}': arithmetic operation '{op.op}'"
                        f" references non-numeric operand field '{ref_field.field_id}'"
                        f" (type={ref_field.field_type.value!r})"
                    )

        # Check target references a known field
        if op.target not in field_map:
            errors.append(f"Field '{owner_fid}': operation '{op.op}' targets unknown" f" field {op.target!r}")

        return errors

    def check_schema(self, form: FormSchema) -> list[str]:
        """Check a form schema for structural issues without submitted data.

        Detects circular dependency references (including ``post_depends`` and
        operation edges) and validates rule integrity (references, ordering,
        type compatibility).

        Args:
            form: FormSchema to analyze.

        Returns:
            List of human-readable error strings (empty if no issues found).
        """
        return self._detect_circular_dependencies(form) + self.validate_rules(form)

    def _detect_circular_dependencies(self, form: FormSchema) -> list[str]:
        """Detect circular dependency references across depends_on, post_depends, and operations.

        Builds a directed graph where an edge A -> B means field A has a
        dependency on field B.  Edge sources:

        - ``A.depends_on.conditions``: A depends on condition field B.
        - ``A.post_depends[*].target``: A has a forward effect on target B
          (edge: A -> B, for forward-cycle detection).
        - ``A.depends_on.operations[*].operands``: A's operation reads from B.
        - ``A.post_depends[*].operation.operands``: same for post-dep operations.

        Uses DFS cycle detection.

        Args:
            form: FormSchema to analyze.

        Returns:
            List of error messages describing detected cycles.
        """
        all_fields: list[FormField] = []
        for section in form.sections:
            all_fields.extend(self._collect_fields(section))
        cycles = self._cycle_errors(all_fields)
        for loop in (f for f in all_fields if f.repeat is not None):
            children = self._collect_nested_fields(loop.item_template)
            cycles.extend(self._cycle_errors([*all_fields, *children], only={str(c.field_uid) for c in children}))
        return cycles

    def _cycle_errors(self, fields: list[FormField], *, only: set[str] | None = None) -> list[str]:
        """Cycles of the dependency graph built from the rules of ``fields``.

        Args:
            fields: The nodes of the graph.
            only: When given, report only the cycles that include one of these ``field_uid`` strings.

        Returns:
            List of error messages describing detected cycles.
        """
        # FEAT-393 (Module 4): graph is keyed by field_uid (str) — rule
        # references are resolved to field_uid at build time. field_map is
        # kept alongside purely to translate the UID chain back to
        # human-readable field_id names when reporting a cycle.
        field_map: dict[str, FormField] = {str(f.field_uid): f for f in fields}
        graph: dict[str, set[str]] = {str(f.field_uid): set() for f in fields}
        known: set[str] = set(graph.keys())

        for field in fields:
            field_uid = str(field.field_uid)

            # Pre-dependency conditions: A -> condition.field_uid
            if field.depends_on:
                for condition in field.depends_on.conditions:
                    ref = str(condition.field_uid) if condition.field_uid else None
                    if ref in known:
                        graph[field_uid].add(ref)
                # Pre-dep operations: A -> operand (and target -> A)
                for op in field.depends_on.operations or []:
                    for operand in op.operands:
                        if operand in known:
                            graph[field_uid].add(operand)
                    if op.target in known:
                        # target receives from A's operation: target -> A (reverse edge)
                        graph[op.target].add(field_uid)

            # Post-dependency: A -> target (forward effect)
            for post in field.post_depends or []:
                if post.target in known:
                    graph[field_uid].add(post.target)
                # Post-dep operation operands: A -> operand
                if post.operation:
                    for operand in post.operation.operands:
                        if operand in known:
                            graph[field_uid].add(operand)

        # DFS cycle detection
        UNVISITED, VISITING, VISITED = 0, 1, 2
        state: dict[str, int] = dict.fromkeys(graph, UNVISITED)
        cycles: list[str] = []

        def dfs(node: str, path: list[str]) -> None:
            state[node] = VISITING
            path.append(node)
            for neighbor in graph.get(node, set()):
                if state.get(neighbor) == VISITING:
                    # Found a cycle
                    cycle_start = path.index(neighbor)
                    cycle = path[cycle_start:] + [neighbor]
                    if only is not None and only.isdisjoint(cycle):
                        continue
                    cycle_field_ids = [field_map[uid].field_id for uid in cycle]
                    cycles.append(f"Circular dependency detected: {' -> '.join(cycle_field_ids)}")
                elif state.get(neighbor) == UNVISITED:
                    dfs(neighbor, path)
            path.pop()
            state[node] = VISITED

        for field_uid in list(graph.keys()):
            if state[field_uid] == UNVISITED:
                dfs(field_uid, [])

        return cycles
