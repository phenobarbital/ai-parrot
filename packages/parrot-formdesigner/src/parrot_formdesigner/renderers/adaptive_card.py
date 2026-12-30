"""Adaptive Card renderer for FormSchema.

Migrated and extended from parrot/integrations/msteams/dialogs/card_builder.py.
Produces valid Adaptive Card JSON (schema v1.5) from FormSchema + StyleSchema.
"""

from __future__ import annotations

import logging
from typing import Any

from ..core.file_envelope import UPLOAD_FIELD_TYPES
from ..core.schema import (
    FormField,
    FormSchema,
    FormSection,
    FormSubsection,
    RenderedForm,
    RenderWarning,
)
from ..core.style import StyleSchema
from ..core.types import FieldType, LocalizedString
from parrot.outputs.cards.spec import DEFAULT_ADAPTIVE_CARD_VERSION
from .base import AbstractFormRenderer, FallbackRenderer, FieldRenderer, ensure_repeat_supported

logger = logging.getLogger(__name__)


def _extract_display_name(value: Any) -> str:
    """Extract a display name from a legacy or FileEnvelope upload value.

    Args:
        value: Legacy string (URL or base64) or FileEnvelope dict.

    Returns:
        A human-readable filename/label. Empty string if value is falsy.
    """
    if isinstance(value, dict) and "filename" in value:
        return str(value.get("filename") or "")
    if isinstance(value, str):
        return value.rsplit("/", 1)[-1] if "/" in value else value
    return str(value) if value else ""


def _resolve(value: LocalizedString | None, locale: str = "en") -> str:
    """Resolve a LocalizedString to a plain string.

    Args:
        value: str or dict with locale keys.
        locale: BCP 47 locale tag.

    Returns:
        Resolved string, or empty string if None.
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if locale in value:
        return value[locale]
    lang = locale.split("-")[0]
    if lang in value:
        return value[lang]
    if "en" in value:
        return value["en"]
    return next(iter(value.values()), "")


# Map new FieldType to Adaptive Card input element type
_FIELD_TYPE_MAPPING: dict[FieldType, str] = {
    FieldType.TEXT: "Input.Text",
    FieldType.TEXT_AREA: "Input.Text",
    FieldType.NUMBER: "Input.Number",
    FieldType.INTEGER: "Input.Number",
    FieldType.BOOLEAN: "Input.Toggle",
    FieldType.DATE: "Input.Date",
    FieldType.DATETIME: "Input.Date",
    FieldType.TIME: "Input.Time",
    FieldType.SELECT: "Input.ChoiceSet",
    FieldType.MULTI_SELECT: "Input.ChoiceSet",
    FieldType.EMAIL: "Input.Text",
    FieldType.URL: "Input.Text",
    FieldType.PHONE: "Input.Text",
    FieldType.PASSWORD: "Input.Text",
    FieldType.COLOR: "Input.Text",
    FieldType.HIDDEN: "Input.Text",
    FieldType.GROUP: None,
    FieldType.ARRAY: None,
    FieldType.FILE: None,
    FieldType.IMAGE: None,
}


# Field types that produce RenderWarning in Adaptive Card (no native AC equivalent)
_AC_FALLBACK_TYPES = frozenset(
    {
        FieldType.SIGNATURE,
        FieldType.REMOTE_RESPONSE,
        FieldType.AVAILABILITY,
        # Phase 3 — FEAT-170
        FieldType.REST,
        # FEAT-300 — formula fields (evaluator is FEAT-301)
        FieldType.FORMULA,
        # FEAT-448 (TASK-2337) — no Adaptive Card element represents a
        # hierarchical tree, a signature capture, a structured card object, a
        # (multi-)file uploader or an unconstrained third-party payload;
        # credit_card is additionally never rendered as an editable widget
        # (spec §4) — text-placeholder fallback for all seven, same posture as
        # SIGNATURE/REST above.
        FieldType.TREE_SELECT,
        FieldType.SIGNATURE_PAD,
        FieldType.CREDIT_CARD,
        FieldType.IMAGE_DROPZONE,
        FieldType.MULTI_UPLOAD,
        FieldType.AI_CAPTURE,
        FieldType.PLACE,
    }
)


class AdaptiveCardRenderer(AbstractFormRenderer):
    """Renders FormSchema as Adaptive Card JSON for MS Teams.

    Produces Adaptive Card v1.5 JSON that is compatible with the
    Bot Framework and MS Teams card rendering pipeline.

    Supports:
    - Complete form rendering (all sections in one card)
    - Section-by-section wizard rendering
    - Summary/confirmation card
    - Error card
    - Prefilled values
    - Validation error display
    - i18n label resolution

    Example:
        renderer = AdaptiveCardRenderer()
        result = await renderer.render(form_schema)
        card_json = result.content  # dict ready for Teams
    """

    SCHEMA_URL = "http://adaptivecards.io/schemas/adaptive-card.json"
    DEFAULT_VERSION = DEFAULT_ADAPTIVE_CARD_VERSION
    CONTENT_TYPE = "application/vnd.microsoft.card.adaptive"
    RENDERER_NAME: str = "adaptive_card"
    accepts_tenant: bool = False

    def __init__(
        self,
        version: str | None = None,
    ) -> None:
        """Initialize AdaptiveCardRenderer.

        Args:
            version: Adaptive Card schema version. Defaults to "1.5".
        """
        self.version = version or self.DEFAULT_VERSION
        self.logger = logging.getLogger(__name__)
        self._fallback = FallbackRenderer()
        self._registry: dict[FieldType, FieldRenderer] = {}
        self._build_registry()

    def _build_registry(self) -> None:
        """Populate per-type renderer registry for Adaptive Card output.

        Each entry wraps the existing _build_input_element dispatch in an
        async FieldRenderer-compatible callable.
        """

        class _ACInputRenderer:
            """Wraps AdaptiveCardRenderer._build_input_element for a given FieldType."""

            def __init__(self_, renderer: "AdaptiveCardRenderer") -> None:
                self_._r = renderer

            async def render(
                self_, field: FormField, *, locale: str = "en", prefilled: Any = None, error: str | None = None
            ) -> Any:
                return self_._r._build_input_element(field, prefilled, locale)

        renderer_inst = _ACInputRenderer(self)
        self._registry = dict.fromkeys(FieldType, renderer_inst)

    async def render(
        self,
        form: FormSchema,
        style: StyleSchema | None = None,
        *,
        locale: str = "en",
        prefilled: dict[str, Any] | None = None,
        errors: dict[str, str] | None = None,
    ) -> RenderedForm:
        """Render a complete FormSchema as an Adaptive Card.

        In WIZARD layout mode, renders only the first section.
        In all other modes, renders all sections in one card.

        Args:
            form: The form schema.
            style: Style configuration. Defaults to SINGLE_COLUMN layout.
            locale: Locale for i18n label resolution.
            prefilled: Pre-filled field values.
            errors: Field-level error messages.

        Returns:
            RenderedForm with Adaptive Card dict as content.

        Note:
            ``FormField.relation`` (FEAT-456) is intentionally ignored — a
            relational field renders exactly as its ``field_type`` dictates,
            byte-identical to the same field without ``relation``. Only
            ``JsonSchemaRenderer`` surfaces it.
        """
        ensure_repeat_supported(form, "Adaptive Card")
        style = style or StyleSchema()
        prefilled = prefilled or {}
        errors = errors or {}

        body: list[dict[str, Any]] = []

        # Header
        title = _resolve(form.title, locale)
        body.append(self._build_header(title))

        # Form description if present
        if form.description:
            body.append(
                {
                    "type": "TextBlock",
                    "text": _resolve(form.description, locale),
                    "isSubtle": True,
                    "wrap": True,
                    "spacing": "Small",
                }
            )

        # Render all sections
        for i, section in enumerate(form.sections):
            if i > 0:
                body.append({"type": "TextBlock", "text": " ", "separator": True})
            body.extend(self._build_section_body(section, prefilled, errors, locale))

        # Actions
        submit_label = _resolve(style.submit_label, locale) or "Submit"
        cancel_label = _resolve(style.cancel_label, locale) or "Cancel"
        actions = self._build_form_actions(
            show_cancel=form.cancel_allowed,
            submit_label=submit_label,
            cancel_label=cancel_label,
            form=form,
        )

        card = self._wrap_card(body, actions)

        # Emit RenderWarning for field types that used the text fallback (walks
        # subsections the same way _build_section_body does, above).
        warnings: list[RenderWarning] = []
        for section in form.sections:
            for item in section.fields:
                fields = item.fields if isinstance(item, FormSubsection) else [item]
                for field in fields:
                    if field.field_type in _AC_FALLBACK_TYPES:
                        warnings.append(
                            RenderWarning(
                                field_id=field.field_id,
                                field_uid=field.field_uid,
                                field_type=field.field_type.value,
                                renderer=self.RENDERER_NAME,
                                reason=(
                                    f"unsupported {field.field_type.value} in adaptive_card"
                                    " — rendered as text placeholder"
                                ),
                            )
                        )

        return RenderedForm(
            content=card,
            content_type=self.CONTENT_TYPE,
            warnings=warnings,
        )

    async def render_section(
        self,
        form: FormSchema,
        section_index: int,
        style: StyleSchema | None = None,
        *,
        locale: str = "en",
        prefilled: dict[str, Any] | None = None,
        errors: dict[str, str] | None = None,
        show_back: bool = False,
        show_skip: bool = False,
    ) -> RenderedForm:
        """Render a single section as a wizard step Adaptive Card.

        Args:
            form: The form schema.
            section_index: 0-based index of the section to render.
            style: Style configuration.
            locale: Locale for i18n resolution.
            prefilled: Pre-filled field values.
            errors: Field-level error messages.
            show_back: Whether to include a Back button.
            show_skip: Whether to include a Skip button.

        Returns:
            RenderedForm with wizard step card as content.
        """
        ensure_repeat_supported(form, "Adaptive Card")
        style = style or StyleSchema()
        prefilled = prefilled or {}
        errors = errors or {}

        section = form.sections[section_index]
        total = len(form.sections)
        is_last = section_index == total - 1

        body: list[dict[str, Any]] = []

        # Form title header
        form_title = _resolve(form.title, locale)
        body.append(self._build_header(form_title, size="Medium"))

        # Progress indicator for multi-section forms
        if total > 1:
            section_title = _resolve(section.title, locale) if section.title else None
            body.append(
                self._build_progress_indicator(
                    current=section_index + 1,
                    total=total,
                    section_title=section_title,
                )
            )

        # Section body
        body.extend(self._build_section_body(section, prefilled, errors, locale))

        # Wizard actions
        cancel_label = _resolve(style.cancel_label, locale) or "Cancel"
        actions = self._build_wizard_actions(
            is_first=section_index == 0,
            is_last=is_last,
            show_back=show_back,
            show_cancel=form.cancel_allowed,
            show_skip=show_skip,
            cancel_label=cancel_label,
            form=form,
        )

        card = self._wrap_card(body, actions)
        return RenderedForm(
            content=card,
            content_type=self.CONTENT_TYPE,
        )

    async def render_summary(
        self,
        form: FormSchema,
        form_data: dict[str, Any],
        *,
        locale: str = "en",
        summary_text: str | None = None,
    ) -> RenderedForm:
        """Render a summary/confirmation card with submitted data.

        Args:
            form: The form schema.
            form_data: All collected form data.
            locale: Locale for i18n resolution.
            summary_text: Optional LLM-generated summary text.

        Returns:
            RenderedForm with summary confirmation card.
        """
        body: list[dict[str, Any]] = []

        body.append(self._build_header("Confirm Submission", size="Medium"))
        form_title = _resolve(form.title, locale)
        body.append(
            {
                "type": "TextBlock",
                "text": form_title,
                "weight": "Bolder",
                "size": "Large",
                "wrap": True,
            }
        )

        if summary_text:
            body.append(
                {
                    "type": "Container",
                    "style": "emphasis",
                    "items": [{"type": "TextBlock", "text": summary_text, "wrap": True}],
                    "spacing": "Medium",
                }
            )

        # Data as FactSet per section
        for section in form.sections:
            facts = []
            for field in section.iter_fields():
                value = form_data.get(field.field_id)
                if value is not None:
                    label = _resolve(field.label, locale)
                    facts.append(
                        {
                            "title": f"{label}:",
                            "value": self._format_value(field, value, locale),
                        }
                    )
            if facts:
                section_title = _resolve(section.title, locale) or ""
                if section_title:
                    body.append(
                        {
                            "type": "TextBlock",
                            "text": section_title,
                            "weight": "Bolder",
                            "spacing": "Medium",
                            "separator": True,
                        }
                    )
                body.append({"type": "FactSet", "facts": facts})

        actions = [
            {
                "type": "Action.Submit",
                "title": "Confirm",
                "style": "positive",
                "data": {"_action": "confirm", **form_data},
            },
            {"type": "Action.Submit", "title": "Edit", "data": {"_action": "edit", **form_data}},
            {
                "type": "Action.Submit",
                "title": "Cancel",
                "style": "destructive",
                "data": {"_action": "cancel"},
                "associatedInputs": "none",
            },
        ]

        card = self._wrap_card(body, actions)
        return RenderedForm(content=card, content_type=self.CONTENT_TYPE)

    async def render_error(
        self,
        title: str,
        errors: list[str],
        *,
        locale: str = "en",
        retry_action: bool = True,
    ) -> RenderedForm:
        """Render an error card.

        Args:
            title: Error card title.
            errors: List of error messages to display.
            locale: Locale for i18n.
            retry_action: Whether to include a Try Again button.

        Returns:
            RenderedForm with error card.
        """
        body: list[dict[str, Any]] = [
            {
                "type": "TextBlock",
                "text": f"Error: {title}",
                "weight": "Bolder",
                "size": "Medium",
                "color": "Attention",
            },
            {
                "type": "TextBlock",
                "text": "Please correct the following:",
                "wrap": True,
            },
        ]

        for error in errors:
            body.append(
                {
                    "type": "TextBlock",
                    "text": f"- {error}",
                    "color": "Attention",
                    "wrap": True,
                }
            )

        actions = []
        if retry_action:
            actions.append(
                {
                    "type": "Action.Submit",
                    "title": "Try Again",
                    "data": {"_action": "retry"},
                }
            )

        card = self._wrap_card(body, actions)
        return RenderedForm(content=card, content_type=self.CONTENT_TYPE)

    # =========================================================================
    # Internal builders
    # =========================================================================

    def _wrap_card(
        self,
        body: list[dict[str, Any]],
        actions: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Wrap body and actions into an Adaptive Card structure.

        Args:
            body: Card body elements.
            actions: Card action buttons.

        Returns:
            Complete Adaptive Card dict.
        """
        card: dict[str, Any] = {
            "type": "AdaptiveCard",
            "$schema": self.SCHEMA_URL,
            "version": self.version,
            "body": body,
        }
        if actions:
            card["actions"] = actions
        return card

    def _build_header(self, text: str, size: str = "Large") -> dict[str, Any]:
        """Build a header TextBlock element.

        Args:
            text: Header text.
            size: Font size (Large, Medium, etc.).

        Returns:
            TextBlock dict.
        """
        return {
            "type": "TextBlock",
            "text": text,
            "weight": "Bolder",
            "size": size,
            "wrap": True,
        }

    def _build_progress_indicator(
        self,
        current: int,
        total: int,
        section_title: str | None = None,
    ) -> dict[str, Any]:
        """Build a wizard progress indicator ColumnSet.

        Args:
            current: Current step (1-based).
            total: Total number of steps.
            section_title: Optional section title for the current step.

        Returns:
            ColumnSet dict.
        """
        indicators = []
        for i in range(1, total + 1):
            if i < current:
                indicators.append("[v]")
            elif i == current:
                indicators.append("[*]")
            else:
                indicators.append("[o]")

        progress_text = " ".join(indicators)
        step_text = f"Step {current} of {total}"
        if section_title:
            step_text += f": {section_title}"

        return {
            "type": "ColumnSet",
            "columns": [
                {
                    "type": "Column",
                    "width": "auto",
                    "items": [{"type": "TextBlock", "text": progress_text, "fontType": "Monospace", "size": "Small"}],
                },
                {
                    "type": "Column",
                    "width": "stretch",
                    "items": [
                        {
                            "type": "TextBlock",
                            "text": step_text,
                            "size": "Small",
                            "isSubtle": True,
                            "horizontalAlignment": "Right",
                        }
                    ],
                },
            ],
            "spacing": "Small",
        }

    def _build_section_body(
        self,
        section: FormSection,
        prefilled: dict[str, Any],
        errors: dict[str, str],
        locale: str,
    ) -> list[dict[str, Any]]:
        """Build body elements for a form section.

        Args:
            section: FormSection to render.
            prefilled: Pre-filled values.
            errors: Field error messages.
            locale: Locale for i18n.

        Returns:
            List of Adaptive Card elements.
        """
        elements: list[dict[str, Any]] = []

        if section.title:
            section_title = _resolve(section.title, locale)
            elements.append(
                {
                    "type": "TextBlock",
                    "text": section_title,
                    "weight": "Bolder",
                    "spacing": "Medium",
                }
            )

        if section.description:
            elements.append(
                {
                    "type": "TextBlock",
                    "text": _resolve(section.description, locale),
                    "isSubtle": True,
                    "wrap": True,
                    "spacing": "Small",
                }
            )

        for item in section.fields:
            if isinstance(item, FormSubsection):
                elements.extend(self._build_subsection(item, prefilled, errors, locale))
            else:
                elements.extend(self._build_field(item, prefilled, errors, locale))

        return elements

    def _build_subsection(
        self,
        subsection: FormSubsection,
        prefilled: dict[str, Any],
        errors: dict[str, str],
        locale: str,
    ) -> list[dict[str, Any]]:
        """Build Adaptive Card elements for a subsection container."""
        items: list[dict[str, Any]] = []

        if subsection.title:
            items.append(
                {
                    "type": "TextBlock",
                    "text": _resolve(subsection.title, locale),
                    "weight": "Bolder",
                    "size": "Default",
                    "spacing": "Medium",
                    "separator": True,
                }
            )
        if subsection.description:
            items.append(
                {
                    "type": "TextBlock",
                    "text": _resolve(subsection.description, locale),
                    "isSubtle": True,
                    "wrap": True,
                    "size": "Small",
                    "spacing": "None",
                }
            )

        for field in subsection.fields:
            items.extend(self._build_field(field, prefilled, errors, locale))

        return [
            {
                "type": "Container",
                "items": items,
                "spacing": "Medium",
            }
        ]

    def _build_field(
        self,
        field: FormField,
        prefilled: dict[str, Any],
        errors: dict[str, str],
        locale: str,
    ) -> list[dict[str, Any]]:
        """Build Adaptive Card elements for a single field.

        Args:
            field: FormField to render.
            prefilled: Pre-filled values.
            errors: Field error messages.
            locale: Locale for i18n.

        Returns:
            List of elements (label, input, optional error).
        """
        elements: list[dict[str, Any]] = []
        value = prefilled.get(field.field_id, field.default)
        error = errors.get(field.field_id)

        # Label
        label_text = _resolve(field.label, locale) or field.field_id.replace("_", " ").title()
        if field.required:
            label_text += " *"

        elements.append(
            {
                "type": "TextBlock",
                "text": label_text,
                "weight": "Bolder",
                "size": "Default",
                "spacing": "Medium",
            }
        )

        # Description
        if field.description:
            elements.append(
                {
                    "type": "TextBlock",
                    "text": _resolve(field.description, locale),
                    "isSubtle": True,
                    "size": "Small",
                    "wrap": True,
                    "spacing": "None",
                }
            )

        # Hint (FEAT-649)
        if field.hint:
            elements.append(
                {
                    "type": "TextBlock",
                    "text": _resolve(field.hint, locale),
                    "isSubtle": True,
                    "size": "Small",
                    "wrap": True,
                    "spacing": "None",
                }
            )

        # Input element
        input_elem = self._build_input_element(field, value, locale)
        if input_elem:
            elements.append(input_elem)

        # Error message
        if error:
            elements.append(
                {
                    "type": "TextBlock",
                    "text": f"Error: {error}",
                    "color": "Attention",
                    "size": "Small",
                    "spacing": "None",
                }
            )

        return elements

    def _build_input_element(
        self,
        field: FormField,
        value: Any,
        locale: str,
    ) -> dict[str, Any] | None:
        """Build the Adaptive Card input element for a field.

        Args:
            field: FormField definition.
            value: Pre-filled value.
            locale: Locale for i18n.

        Returns:
            Adaptive Card input element dict, or None for unsupported types.
        """
        base: dict[str, Any] = {
            "id": field.field_id,
            "isRequired": field.required,
        }

        ft = field.field_type

        # FEAT-448 (TASK-2337) — SEARCH/MASKED/COLOR_PICKER/EMOJI/CRON are
        # plain scalar strings; native Input.Text is a recorded choice, the
        # same posture as TEXT/COLOR above (no dedicated Adaptive Card
        # element exists for search, masking, color-swatch, emoji-picker or
        # cron-builder UI).
        if ft in (
            FieldType.TEXT,
            FieldType.EMAIL,
            FieldType.URL,
            FieldType.PHONE,
            FieldType.COLOR,
            FieldType.HIDDEN,
            FieldType.PASSWORD,
            FieldType.SEARCH,
            FieldType.MASKED,
            FieldType.COLOR_PICKER,
            FieldType.EMOJI,
            FieldType.CRON,
        ):
            elem: dict[str, Any] = {
                **base,
                "type": "Input.Text",
                "placeholder": _resolve(field.placeholder, locale) if field.placeholder else "",
                "value": str(value) if value is not None else "",
            }
            if ft == FieldType.EMAIL:
                elem["style"] = "Email"
            elif ft == FieldType.URL:
                elem["style"] = "Url"
            elif ft == FieldType.PASSWORD:
                elem["style"] = "Password"
            if field.constraints:
                if field.constraints.max_length:
                    elem["maxLength"] = field.constraints.max_length
                if field.constraints.pattern:
                    elem["regex"] = field.constraints.pattern
            return elem

        elif ft == FieldType.TEXT_AREA:
            return {
                **base,
                "type": "Input.Text",
                "isMultiline": True,
                "placeholder": _resolve(field.placeholder, locale) if field.placeholder else "",
                "value": str(value) if value is not None else "",
            }

        elif ft in (FieldType.NUMBER, FieldType.INTEGER):
            elem = {
                **base,
                "type": "Input.Number",
                "placeholder": _resolve(field.placeholder, locale) if field.placeholder else "",
            }
            if value is not None:
                elem["value"] = value
            if field.constraints:
                if field.constraints.min_value is not None:
                    elem["min"] = field.constraints.min_value
                if field.constraints.max_value is not None:
                    elem["max"] = field.constraints.max_value
            return elem

        elif ft == FieldType.BOOLEAN:
            title = _resolve(field.description, locale) if field.description else _resolve(field.label, locale)
            return {
                **base,
                "type": "Input.Toggle",
                "title": title,
                "value": "true" if value else "false",
                "valueOn": "true",
                "valueOff": "false",
            }

        elif ft == FieldType.DATE:
            elem = {**base, "type": "Input.Date"}
            if value:
                elem["value"] = str(value)
            return elem

        elif ft == FieldType.DATETIME:
            elem = {**base, "type": "Input.Date"}
            if value:
                v = str(value)
                elem["value"] = v.split("T")[0] if "T" in v else v
            return elem

        elif ft == FieldType.TIME:
            elem = {**base, "type": "Input.Time"}
            if value:
                elem["value"] = str(value)
            return elem

        elif ft == FieldType.SELECT:
            choices = self._build_choices(field, locale)
            elem = {
                **base,
                "type": "Input.ChoiceSet",
                "style": "compact",
                "choices": choices,
            }
            if value:
                elem["value"] = str(value)
            return elem

        elif ft == FieldType.MULTI_SELECT:
            choices = self._build_choices(field, locale)
            elem = {
                **base,
                "type": "Input.ChoiceSet",
                "isMultiSelect": True,
                "style": "expanded",
                "choices": choices,
            }
            if value:
                if isinstance(value, list):
                    elem["value"] = ",".join(str(v) for v in value)
                else:
                    elem["value"] = str(value)
            return elem

        # GROUP and ARRAY are rendered as sub-containers (simplified)
        elif ft == FieldType.GROUP and field.children:
            items: list[dict[str, Any]] = []
            for child in field.children:
                items.extend(self._build_field(child, {}, {}, locale))
            return {
                "type": "Container",
                "items": items,
                "spacing": "Small",
            }

        # DYNAMIC_SELECT — Input.ChoiceSet (single)
        elif ft == FieldType.DYNAMIC_SELECT:
            choices = self._build_choices(field, locale)
            elem = {
                **base,
                "type": "Input.ChoiceSet",
                "style": "compact",
                "choices": choices,
                "placeholder": "(loading options...)",
            }
            if value:
                elem["value"] = str(value)
            return elem

        # TRANSFER_LIST — Input.ChoiceSet multi
        elif ft == FieldType.TRANSFER_LIST:
            choices = self._build_choices(field, locale)
            elem = {
                **base,
                "type": "Input.ChoiceSet",
                "isMultiSelect": True,
                "style": "expanded",
                "choices": choices,
            }
            if value:
                if isinstance(value, list):
                    elem["value"] = ",".join(str(v) for v in value)
                else:
                    elem["value"] = str(value)
            return elem

        # LOCATION — Input.ChoiceSet with country options
        elif ft == FieldType.LOCATION:
            choices: list[dict[str, str]] = []
            try:
                import pycountry

                countries = sorted(pycountry.countries, key=lambda c: c.name)
                for c in countries:
                    choices.append({"title": c.name, "value": c.alpha_2})
            except ImportError:
                _FALLBACK = [("US", "United States"), ("GB", "United Kingdom"), ("ES", "Spain"), ("VE", "Venezuela")]
                for code, name in _FALLBACK:
                    choices.append({"title": name, "value": code})
            elem = {
                **base,
                "type": "Input.ChoiceSet",
                "style": "compact",
                "choices": choices,
            }
            if value:
                elem["value"] = str(value).upper()
            return elem

        # TAGS — Input.Text (comma-separated)
        elif ft == FieldType.TAGS:
            if isinstance(value, list):
                tag_str = ", ".join(str(v) for v in value)
            else:
                tag_str = str(value) if value is not None else ""
            return {
                **base,
                "type": "Input.Text",
                "placeholder": "tag1, tag2, tag3",
                "value": tag_str,
            }

        # NPS — Input.ChoiceSet 0–10
        elif ft == FieldType.NPS:
            choices = [{"title": str(i), "value": str(i)} for i in range(11)]
            elem = {
                **base,
                "type": "Input.ChoiceSet",
                "style": "expanded",
                "choices": choices,
            }
            if value is not None:
                elem["value"] = str(value)
            return elem

        # LIKERT — Input.ChoiceSet scale
        elif ft == FieldType.LIKERT:
            c = field.constraints
            scale_min = c.scale_min if c and c.scale_min is not None else 0
            scale_max = c.scale_max if c and c.scale_max is not None else 4
            anchor_labels = {}
            if c and c.anchor_labels:
                anchor_labels = c.anchor_labels
            choices = []
            for i in range(scale_min, scale_max + 1):
                label = anchor_labels.get(i, str(i))
                choices.append({"title": str(label), "value": str(i)})
            elem = {
                **base,
                "type": "Input.ChoiceSet",
                "style": "expanded",
                "choices": choices,
            }
            if value is not None:
                elem["value"] = str(value)
            return elem

        # RANKING — Input.Number
        elif ft == FieldType.RANKING:
            c = field.constraints
            elem = {
                **base,
                "type": "Input.Number",
                "placeholder": "Enter rank",
                "min": c.scale_min if c and c.scale_min is not None else 0,
                "max": c.scale_max if c and c.scale_max is not None else 5,
            }
            if value is not None:
                elem["value"] = value
            return elem

        # FEAT-460 — FILE/IMAGE/IMAGE_DROPZONE/MULTI_UPLOAD: no native
        # Adaptive Card upload element exists (spec §4), so these still use
        # the text-placeholder fallback — but show the FileEnvelope's
        # filename (and, for images, a thumbnail_url link) instead of the
        # raw dict repr / URL.
        elif ft in UPLOAD_FIELD_TYPES:
            return self._build_upload_element(field, value, locale)

        # Fallback for unsupported types (includes SIGNATURE, REMOTE_RESPONSE, AVAILABILITY)
        else:
            logger.debug("No AC input element for field type %s, using text fallback", ft)
            return {
                **base,
                "type": "Input.Text",
                "placeholder": _resolve(field.placeholder, locale) if field.placeholder else "",
                "value": str(value) if value is not None else "",
            }

    def _submit_action_data(self, form: FormSchema | None, *, terminal: bool) -> dict[str, Any]:
        """Return the ``data`` payload of a Submit action.

        Default is byte-identical to the historical literal ``{"_action": "submit"}``.
        Subclasses may add routing keys but MUST keep ``_action``.

        Args:
            form: The form being rendered (``None`` when a builder is called standalone).
            terminal: ``True`` for the final Submit; ``False`` never reaches the default.
        """
        return {"_action": "submit"}

    def _build_upload_element(self, field: FormField, value: Any, locale: str) -> dict[str, Any] | None:
        """Element for FILE/IMAGE/IMAGE_DROPZONE/MULTI_UPLOAD fields (text-placeholder fallback).

        Body moved verbatim from the former ``elif ft in UPLOAD_FIELD_TYPES`` branch.
        """
        base: dict[str, Any] = {"id": field.field_id, "isRequired": field.required}
        display_name = _extract_display_name(value)
        display_value = display_name
        if isinstance(value, dict) and value.get("thumbnail_url"):
            display_value = f"{display_name} ({value['thumbnail_url']})" if display_name else value["thumbnail_url"]
        return {
            **base,
            "type": "Input.Text",
            "placeholder": _resolve(field.placeholder, locale) if field.placeholder else "",
            "value": display_value,
        }

    def _build_choices(
        self,
        field: FormField,
        locale: str,
    ) -> list[dict[str, str]]:
        """Build choices array for Input.ChoiceSet.

        Args:
            field: FormField with options.
            locale: Locale for i18n option labels.

        Returns:
            List of {title, value} dicts.
        """
        if not field.options:
            return []
        return [
            {
                "title": _resolve(opt.label, locale) or opt.value,
                "value": opt.value,
            }
            for opt in field.options
        ]

    def _build_form_actions(
        self,
        show_cancel: bool = True,
        submit_label: str = "Submit",
        cancel_label: str = "Cancel",
        *,
        form: FormSchema | None = None,
    ) -> list[dict[str, Any]]:
        """Build action buttons for a complete form.

        Args:
            show_cancel: Whether to include the cancel button.
            submit_label: Submit button label.
            cancel_label: Cancel button label.

        Returns:
            List of Action.Submit dicts.
        """
        actions = [
            {
                "type": "Action.Submit",
                "title": submit_label,
                "style": "positive",
                "data": self._submit_action_data(form, terminal=True),
            },
        ]
        if show_cancel:
            actions.append(
                {
                    "type": "Action.Submit",
                    "title": cancel_label,
                    "style": "destructive",
                    "data": {"_action": "cancel"},
                    "associatedInputs": "none",
                }
            )
        return actions

    def _build_wizard_actions(
        self,
        is_first: bool,
        is_last: bool,
        show_back: bool = True,
        show_cancel: bool = True,
        show_skip: bool = False,
        cancel_label: str = "Cancel",
        *,
        form: FormSchema | None = None,
    ) -> list[dict[str, Any]]:
        """Build action buttons for a wizard step.

        Args:
            is_first: Whether this is the first step.
            is_last: Whether this is the last step.
            show_back: Whether to show a Back button.
            show_cancel: Whether to show a Cancel button.
            show_skip: Whether to show a Skip button.
            cancel_label: Cancel button label.

        Returns:
            List of Action.Submit dicts.
        """
        actions: list[dict[str, Any]] = []

        if not is_first and show_back:
            actions.append(
                {
                    "type": "Action.Submit",
                    "title": "Back",
                    "data": {"_action": "back"},
                    "associatedInputs": "none",
                }
            )

        if show_skip:
            actions.append(
                {
                    "type": "Action.Submit",
                    "title": "Skip",
                    "data": {"_action": "skip"},
                    "associatedInputs": "none",
                }
            )

        if show_cancel:
            actions.append(
                {
                    "type": "Action.Submit",
                    "title": cancel_label,
                    "style": "destructive",
                    "data": {"_action": "cancel"},
                    "associatedInputs": "none",
                }
            )

        if is_last:
            actions.append(
                {
                    "type": "Action.Submit",
                    "title": "Submit",
                    "style": "positive",
                    "data": self._submit_action_data(form, terminal=True),
                }
            )
        else:
            actions.append(
                {
                    "type": "Action.Submit",
                    "title": "Next",
                    "style": "positive",
                    "data": {"_action": "next"},
                }
            )

        return actions

    def _format_value(
        self,
        field: FormField,
        value: Any,
        locale: str,
    ) -> str:
        """Format a field value for display in summary.

        Args:
            field: FormField definition.
            value: The value to format.
            locale: Locale for i18n.

        Returns:
            Human-readable value string.
        """
        if value is None:
            return "Not provided"

        if field.field_type == FieldType.BOOLEAN:
            return "Yes" if value in (True, "true", "True", "1") else "No"

        if field.field_type == FieldType.MULTI_SELECT:
            if isinstance(value, str):
                return value.replace(",", ", ")
            elif isinstance(value, list):
                return ", ".join(str(v) for v in value)

        if field.field_type == FieldType.SELECT and field.options:
            for opt in field.options:
                if opt.value == str(value):
                    return _resolve(opt.label, locale)

        return str(value)
