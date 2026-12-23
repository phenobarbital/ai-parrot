"""Validation of the entries of an ``ARRAY`` field (FEAT-1083)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from ..core.schema import FormField, FormSchema
from ..core.types import FieldType
from .auth_context import AuthContext
from .rule_evaluator import RuleEvaluator, entry_scope
from .validators import FormValidator, _resolve_localized


_ROWS_PER_YIELD = 100


@dataclass
class EntriesResult:
    """Outcome for one ``ARRAY``.

    Attributes:
        errors: Messages keyed ``"sales"``, ``"sales[0].item"`` or ``"names[0]"`` (0-based).
        entries: Sanitized entries, same length and order as the input.
    """

    errors: dict[str, list[str]]
    entries: list[Any]


def has_validated_rows(field: FormField) -> bool:
    """Whether the rows of ``field`` are validated. A relational ``embed`` ARRAY belongs to its consumer."""
    return (
        field.field_type == FieldType.ARRAY
        and field.item_template is not None
        and not (field.relation is not None and field.relation.mode == "embed")
    )


class EntryValidator:
    """Validates the rows of one ``ARRAY`` with the field checks of its ``FormValidator``."""

    def __init__(self, validator: FormValidator) -> None:
        """Use ``validator`` for every question of every entry."""
        self._validator = validator
        self._evaluator = RuleEvaluator()
        self.logger = logging.getLogger(__name__)

    async def validate(
        self,
        form: FormSchema,
        field: FormField,
        rows: list[Any],
        *,
        answers: dict[str, Any],
        visible: bool,
        expected: int | None,
        locale: str,
        auth_context: AuthContext | None,
        location_vars: dict[str, Any] | None,
        visit_context: dict[str, Any] | None,
    ) -> EntriesResult:
        """Check every entry. ``rows`` is client data: a malformed row is an error, never an exception.

        Args:
            form: The form that owns ``field``.
            field: The ``ARRAY``; see :func:`has_validated_rows`.
            rows: The submitted entries.
            answers: Root answers with voice envelopes already unwrapped.
            visible: Whether the ``ARRAY`` was displayed. If not, nothing in it is required.
            expected: Number of entries the driving question asks for; ``None`` when there is nothing to compare.
            locale: Locale of the messages.
            auth_context: Runtime auth context for REMOTE_RESPONSE questions.
            location_vars: Org-graph location variables for the rules.
            visit_context: Visit-level metadata for the rules.

        Returns:
            The errors by key and the sanitized entries.
        """
        label = _resolve_localized(field.label, locale) or field.field_id
        if expected is not None and expected != len(rows):
            message = f"{label}: {expected} entries expected, {len(rows)} received"
            return EntriesResult(errors={field.field_id: [message]}, entries=rows)

        template = field.item_template
        is_group = template.field_type == FieldType.GROUP
        questions = self._validator._collect_nested_fields(template) if is_group else [template]
        entry_name = self._entry_name(field, locale) or label
        # Only declared answers: each row copies them, so undeclared keys of the body must not grow that work.
        declared = {item.field_id for item in form.iter_fields_recursive()}
        answers = {key: value for key, value in answers.items() if key in declared}
        errors: dict[str, list[str]] = {}
        entries: list[Any] = []
        # Entries and questions are validated one at a time: a REMOTE_RESPONSE answer is kept on the shared field.
        for index, row in enumerate(rows):
            if index and index % _ROWS_PER_YIELD == 0:
                await asyncio.sleep(0)
            key, who = f"{field.field_id}[{index}]", f"{entry_name} {index + 1}"
            if is_group and not isinstance(row, dict):
                errors[key] = [f"{who} is not valid"]
                entries.append(row)
                continue
            values = row if is_group else {template.field_id: row}
            scope = self._validator._scalar_view(questions, entry_scope(questions, answers, values))
            state = await self._evaluator.resolve_entry(
                form, questions, scope, location_vars=location_vars, visit_context=visit_context
            )
            # shortcut: undeclared keys are kept and not reported in extra_data,
            # upgrade when a form with policy "reject" needs it inside entries
            clean = dict(values)
            for question in questions:
                qid = question.field_id
                raw = values.get(qid)
                required = visible and state.visible.get(qid, True) and state.required.get(qid, question.required)
                messages = await self._validator.validate_field(
                    question, raw, all_data=scope, locale=locale, auth_context=auth_context, required=required
                )
                value = None
                if not messages and not self._is_blank(raw):
                    try:
                        value = self._validator._sanitize_value(question, raw)
                        if isinstance(value, str) and isinstance(raw, (dict, list)):
                            value = raw  # Rows were stored as sent before; str() of an object would lose it.
                    except (ValueError, TypeError) as exc:
                        messages = [str(exc)]
                if messages:
                    errors[f"{key}.{qid}" if is_group else key] = [f"{who}: {message}" for message in messages]
                elif value is None:
                    clean.pop(qid, None)
                else:
                    clean[qid] = value
            entries.append(clean if is_group else clean.get(template.field_id))
        return EntriesResult(errors=errors, entries=entries)

    @staticmethod
    def _is_blank(value: Any) -> bool:
        """Whether an answer that passed validation carries nothing to store."""
        return value is None or value == {} or (isinstance(value, str) and not value.strip())

    @staticmethod
    def _entry_name(field: FormField, locale: str) -> str | None:
        """Name of one entry: ``repeat.entry_label``, else the template's label."""
        own = _resolve_localized(field.repeat.entry_label, locale) if field.repeat is not None else None
        return own or _resolve_localized(field.item_template.label, locale)
