"""
Adaptive Card renderer for the Teams HITL channel.

Maps every :class:`~parrot.human.models.InteractionType` value to an
Adaptive Card dict that includes ``interaction_id`` in every
``Action.Submit.data`` payload and echoes the interaction snapshot's
``delivery_id``.  The cards are designed for
deterministic correlation: even when multiple pending interactions
exist in the same 1:1 chat, the ``interaction_id`` field uniquely
binds each card submit to its originating interaction.

Card structure (all cards):
- Header ``TextBlock`` with the question.
- Type-specific input controls.
- One or more ``Action.Submit`` buttons where every ``data`` payload
  carries at minimum::

      {
          "hitl": true,
          "interaction_id": "<uuid>",
          "delivery_id": "<delivery-attempt-id>",
          # type-specific fields
      }

Policy-bound interactions can optionally include an "Escalate" action
(``data.value == ESCALATE_OPTION_KEY``) when the channel's
``render_reject_button`` flag is ``True``.

OQ-5 resolution -- ``form_schema`` -> ``Input.*`` mapping:
  - ``"string"`` -> ``Input.Text`` (single-line unless ``multiline: true``)
  - ``"text"`` or ``"textarea"`` -> ``Input.Text`` (multiline)
  - ``"integer"`` or ``"number"`` -> ``Input.Number``
  - ``"boolean"`` -> ``Input.Toggle``
  - ``"choice"`` or ``"select"`` -> ``Input.ChoiceSet`` (compact, single)
  - ``"multi_choice"`` or ``"multi_select"`` -> ``Input.ChoiceSet`` (multi)
  - ``"date"`` -> ``Input.Date``
  - ``"time"`` -> ``Input.Time``
  - unknown / unrecognised -> ``Input.Text`` (fallback)
  Field ``required`` and ``placeholder`` keys are forwarded if present.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.models import COMMENT_MAX_LENGTH, ChoiceOption, HumanInteraction, InteractionType, PromptState
from parrot.outputs.cards import (
    DEFAULT_ADAPTIVE_CARD_VERSION,
    ActionShowCard,
    ActionSubmit,
    CardSpec,
    FormFieldSpec,
    InputChoice,
    InputChoiceSet,
    InputText,
    RawElementsSection,
    TextBlock,
    render as render_card,
)
from parrot.outputs.cards.actions import ACAction
from parrot.outputs.cards.sections import CardSection
from parrot.outputs.cards.sections import FormSection as CardFormSection

_AC_VERSION = DEFAULT_ADAPTIVE_CARD_VERSION
_AC_SCHEMA = "http://adaptivecards.io/schemas/adaptive-card.json"

DEFAULT_TEXTS: Dict[str, str] = {
    "state_approved": "Approved",
    "state_rejected": "Rejected",
    "state_completed": "Completed",
    "state_recorded": "Vote recorded",
    "state_escalated": "Escalated",
    "state_expired": "Expired",
    "state_cancelled": "Cancelled",
    "decided_by": "Decided by {respondent}",
    "decided_at": "Decided at {when}",
    "reason_withdrawn": "withdrawn",
    "disabled": "This request is no longer active ({reason}).",
    "reply_recorded": "Response recorded.",
    "reply_not_recorded": "Response not recorded.",
    "reply_retry": "Response not recorded. Please try again.",
    "submit": "Submit",
    "approve": "Approve",
    "reject": "Reject",
    "confirm": "Confirm",
    "confirm_selection": "Confirm selection",
    "submit_form": "Submit form",
    "vote": "Vote",
    "escalate": "Escalate",
    "free_text_placeholder": "Enter your response",
    "comment_label": "Comment",
    "comment_placeholder": "Add a comment (optional)",
    "comment_required_label": "Reason (required)",
    "comment_required_error": "Please write the reason.",
    "comment_required_for": "Comment (required for: {options})",
    "confirm_reject": "Confirm reject",
    "resolved_comment": "Reason: {comment}",
    "reply_comment_required": "Please write the reason in the card before deciding.",
}
"""English defaults for resolved states, metadata, replies, and live-card labels.

``decided_by``, ``decided_at``, and ``disabled`` retain their named format
placeholders for the renderer to interpolate at the point of use.
``comment_required_for`` keeps ``{options}`` and ``resolved_comment`` keeps
``{comment}``; both are interpolated with ``str.replace`` at the point of use.
"""

_RESOLVED_COMMENT_DISPLAY: int = 500
"""Resolved cards cut the reason for display; the journal keeps up to COMMENT_MAX_LENGTH."""

# Map HITL schema field types to shared-builder field type strings.
_HITL_TYPE_MAP: Dict[str, str] = {
    "string": "text",
    "text": "text_area",
    "textarea": "text_area",
    "integer": "integer",
    "number": "number",
    "boolean": "boolean",
    "choice": "select",
    "select": "select",
    "multi_choice": "multi_select",
    "multi_select": "multi_select",
    "date": "date",
    "time": "time",
}


class TeamsCardRenderer:
    """Pure renderer: :class:`~parrot.human.models.HumanInteraction` -> Adaptive Card dict.

    All methods are synchronous (no I/O).  The returned dict is JSON-
    serialisable and can be passed directly to ``CardFactory.adaptive_card``
    or used in an ``Attachment`` body.

    Args:
        render_reject_button: When ``True``, policy-bound interactions receive
            an "escalate" submit action.  Matches
            ``TeamsHumanChannel.render_reject_button``.
    """

    def __init__(
        self,
        render_reject_button: bool = True,
        texts: Optional[Dict[str, str]] = None,
    ) -> None:
        """Initialize the renderer with isolated text overrides.

        Args:
            render_reject_button: Whether policy-bound interactions receive
                an escalation action.
            texts: Text overrides. Unknown keys are ignored.
        """
        self._render_reject_button = render_reject_button
        self._texts = {
            **DEFAULT_TEXTS,
            **{key: value for key, value in (texts or {}).items() if key in DEFAULT_TEXTS},
        }

    # -- Public API ---------------------------------------------------------

    def render(
        self,
        interaction: HumanInteraction,
        render_reject_button: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Render an Adaptive Card for the given interaction.

        Args:
            interaction: The pending human interaction.
            render_reject_button: Override the instance-level flag for this
                call only.  Defaults to the constructor value.

        Returns:
            An Adaptive Card dict ready for ``CardFactory.adaptive_card``.
        """
        should_escalate = (
            render_reject_button
            if render_reject_button is not None
            else self._render_reject_button
        )
        policy_bound = interaction.policy is not None

        sections, actions = self._render_by_type(interaction)

        if should_escalate and policy_bound:
            actions.append(
                ActionSubmit(
                    title=self.text("escalate"),
                    style="destructive",
                    data={
                        "hitl": True,
                        "interaction_id": interaction.interaction_id,
                        "delivery_id": interaction.delivery_id,
                        "value": ESCALATE_OPTION_KEY,
                    },
                )
            )

        spec = CardSpec(sections=sections, actions=actions)
        return render_card(spec)

    def text(self, key: str) -> str:
        """Return configured text for a known key.

        Args:
            key: Key from :data:`DEFAULT_TEXTS`.

        Returns:
            The configured text.

        Raises:
            KeyError: If ``key`` is not present in :data:`DEFAULT_TEXTS`.
        """
        return self._texts[key]

    def render_resolved(
        self,
        interaction_id: str,
        state: PromptState,
        *,
        question: Optional[str] = None,
        respondent: Optional[str] = None,
        decided_at: Optional[datetime] = None,
        comment: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Render a closed prompt with no available actions.

        Decision metadata (``decided_by`` / ``decided_at``) is rendered only
        for actual decision states (APPROVED, REJECTED, COMPLETED); Expired,
        Cancelled, Escalated and Recorded cards omit both lines even when a
        caller supplies them.

        Args:
            interaction_id: ID of the resolved interaction.
            state: State shown as the resolved-card headline.
            question: Original interaction question, when available.
            respondent: Display name or ID of the person who decided.
            decided_at: Time at which the state was reached.
            comment: Deciding rationale; shown for decision states, cut at 500 characters.

        Returns:
            An Adaptive Card containing the resolution details.
        """
        elements: List[TextBlock] = []
        if question is not None:
            elements.append(self._header_block(question))

        elements.append(
            TextBlock(
                text=self.text(f"state_{state.value}"),
                weight="Bolder",
            )
        )
        if state in (PromptState.APPROVED, PromptState.REJECTED, PromptState.COMPLETED):
            if respondent is not None:
                elements.append(TextBlock(text=self.text("decided_by").format(respondent=respondent)))
            if decided_at is not None:
                if decided_at.tzinfo is None:
                    decided_at = decided_at.replace(tzinfo=timezone.utc)
                when = decided_at.astimezone(timezone.utc).isoformat()
                elements.append(TextBlock(text=self.text("decided_at").format(when=when)))
            if comment:
                shown = (
                    comment
                    if len(comment) <= _RESOLVED_COMMENT_DISPLAY
                    else comment[:_RESOLVED_COMMENT_DISPLAY] + "…"
                )
                elements.append(
                    TextBlock(
                        text=self.text("resolved_comment").replace("{comment}", shown),
                        wrap=True,
                    )
                )
        elements.append(
            TextBlock(
                text=f"ID: {interaction_id}",
                is_subtle=True,
                size="Small",
            )
        )

        spec = CardSpec(
            sections=[RawElementsSection(elements=elements)],
            actions=[],
        )
        card = render_card(spec)
        card["actions"] = []
        return card

    def render_disabled(
        self,
        interaction_id: str,
        reason: str = "expired",
    ) -> Dict[str, Any]:
        """Render a disabled/expired card variant for cancel/update.

        Used by ``TeamsHumanChannel.cancel_interaction`` to replace the
        live card with a tombstone indicating the interaction is no longer
        active.

        Args:
            interaction_id: The ID of the expired interaction.
            reason: Short human-readable reason (e.g. ``"expired"``,
                ``"withdrawn"``, ``"timeout"``).

        Returns:
            An Adaptive Card dict in a greyed-out disabled style.
        """
        spec = CardSpec(
            sections=[
                RawElementsSection(
                    elements=[
                        TextBlock(
                            text=self.text("disabled").format(reason=reason),
                            is_subtle=True,
                            color="Warning",
                        ),
                        TextBlock(
                            text=f"ID: {interaction_id}",
                            is_subtle=True,
                            size="Small",
                        ),
                    ]
                ),
            ],
        )
        card = render_card(spec)
        # Ensure actions key is present for backward compatibility.
        card["actions"] = []
        return card

    # -- Internal renderers per InteractionType -----------------------------

    def _render_by_type(
        self, interaction: HumanInteraction
    ) -> tuple[List[CardSection], List[ActionSubmit]]:
        """Dispatch to the correct renderer by interaction type.

        Args:
            interaction: The interaction to render.

        Returns:
            A tuple ``(card_sections, action_list)``.
        """
        itype = interaction.interaction_type
        dispatch = {
            InteractionType.FREE_TEXT: self._render_free_text,
            InteractionType.APPROVAL: self._render_approval,
            InteractionType.SINGLE_CHOICE: self._render_single_choice,
            InteractionType.MULTI_CHOICE: self._render_multi_choice,
            InteractionType.FORM: self._render_form,
            InteractionType.POLL: self._render_poll,
        }
        renderer = dispatch.get(itype, self._render_free_text)
        return renderer(interaction)  # type: ignore[operator]

    def _header_block(self, question: str) -> TextBlock:
        """Build a header TextBlock for the card body.

        Args:
            question: The interaction question text.

        Returns:
            A TextBlock element.
        """
        return TextBlock(
            text=question,
            weight="Bolder",
            size="Medium",
        )

    def _submit_action(
        self,
        interaction_id: str,
        delivery_id: Optional[str],
        title: Optional[str] = None,
        extra_data: Optional[Dict[str, Any]] = None,
    ) -> ActionSubmit:
        """Build a generic ``Action.Submit`` with HITL correlation data.

        Args:
            interaction_id: The interaction's UUID.
            delivery_id: The immutable per-recipient delivery attempt ID.
            title: Button label.
            extra_data: Additional fields merged into ``data``.

        Returns:
            An ActionSubmit instance.
        """
        data: Dict[str, Any] = {
            "hitl": True,
            "interaction_id": interaction_id,
            "delivery_id": delivery_id,
        }
        if extra_data:
            data.update(extra_data)
        return ActionSubmit(
            title=title if title is not None else self.text("submit"),
            data=data,
        )

    def _choice_entries(
        self, options: Optional[List[ChoiceOption]]
    ) -> List[InputChoice]:
        """Convert ChoiceOption list to InputChoice instances.

        Args:
            options: List of choice options from the interaction.

        Returns:
            List of InputChoice instances.
        """
        if not options:
            return []
        return [InputChoice(title=opt.label, value=opt.key) for opt in options]

    def _render_free_text(
        self, interaction: HumanInteraction
    ) -> tuple[List[CardSection], List[ActionSubmit]]:
        """FREE_TEXT -> multiline Input.Text + Submit.

        Args:
            interaction: The pending interaction.

        Returns:
            ``(card_sections, actions)``.
        """
        sections: List[CardSection] = [
            RawElementsSection(
                elements=[
                    self._header_block(interaction.question),
                    InputText(
                        id="response_text",
                        placeholder=self.text("free_text_placeholder"),
                        is_multiline=True,
                    ),
                ]
            ),
        ]
        actions = [
            self._submit_action(
                interaction.interaction_id,
                interaction.delivery_id,
                extra_data={"field": "response_text"},
            )
        ]
        return sections, actions

    def _render_approval(
        self, interaction: HumanInteraction
    ) -> tuple[List[CardSection], List[ActionSubmit]]:
        """APPROVAL -> Approve / Reject, plus the comment inputs ``comment_mode`` asks for (FEAT-996).

        none: unchanged. optional / required: ``Input.Text id="comment"`` above the buttons
        (``isRequired`` only for required). required_on_reject: optional ``comment`` + direct Approve +
        Reject as ``Action.ShowCard`` holding a required ``reject_comment`` and a "Confirm reject" submit.

        Args:
            interaction: The pending interaction.

        Returns:
            ``(card_sections, actions)``.
        """
        mode = interaction.comment_mode

        def data(value: str) -> Dict[str, Any]:
            return {
                "hitl": True,
                "interaction_id": interaction.interaction_id,
                "delivery_id": interaction.delivery_id,
                "value": value,
            }

        elements: List[Any] = [self._header_block(interaction.question)]
        if mode in ("optional", "required", "required_on_reject"):
            required = mode == "required"
            elements.append(
                InputText(
                    id="comment",
                    is_multiline=True,
                    max_length=COMMENT_MAX_LENGTH,
                    is_required=required,
                    label=self.text("comment_required_label" if required else "comment_label"),
                    placeholder=self.text("comment_placeholder"),
                    error_message=self.text("comment_required_error") if required else None,
                )
            )
        sections: List[CardSection] = [RawElementsSection(elements=elements)]
        approve = ActionSubmit(title=self.text("approve"), style="positive", data=data("approve"))
        if mode != "required_on_reject":
            reject: ACAction = ActionSubmit(title=self.text("reject"), style="destructive", data=data("reject"))
            return sections, [approve, reject]
        reject = ActionShowCard(
            title=self.text("reject"),
            style="destructive",
            card=CardSpec(
                sections=[
                    RawElementsSection(
                        elements=[
                            InputText(
                                id="reject_comment",
                                is_multiline=True,
                                max_length=COMMENT_MAX_LENGTH,
                                is_required=True,
                                label=self.text("comment_required_label"),
                                error_message=self.text("comment_required_error"),
                            )
                        ]
                    )
                ],
                actions=[
                    ActionSubmit(
                        title=self.text("confirm_reject"),
                        style="destructive",
                        data=data("reject"),
                    )
                ],
            ),
        )
        return sections, [approve, reject]

    def _render_single_choice(
        self, interaction: HumanInteraction
    ) -> tuple[List[CardSection], List[ActionSubmit]]:
        """SINGLE_CHOICE -> compact Input.ChoiceSet + Submit.

        Args:
            interaction: The pending interaction.

        Returns:
            ``(card_sections, actions)``.
        """
        elements: List[Any] = [
            self._header_block(interaction.question),
            InputChoiceSet(
                id="selected_option",
                style="compact",
                is_multi_select=False,
                choices=self._choice_entries(interaction.options),
            ),
        ]
        commented = [o for o in (interaction.options or []) if o.comment != "none"]
        if commented:
            required_labels = [o.label for o in commented if o.comment == "required"]
            label = (
                self.text("comment_required_for").replace("{options}", ", ".join(required_labels))
                if required_labels
                else self.text("comment_label")
            )
            elements.append(
                InputText(
                    id="comment",
                    is_multiline=True,
                    max_length=COMMENT_MAX_LENGTH,
                    label=label,
                    placeholder=self.text("comment_placeholder"),
                )
            )
        sections: List[CardSection] = [RawElementsSection(elements=elements)]
        actions = [
            self._submit_action(
                interaction.interaction_id,
                interaction.delivery_id,
                title=self.text("confirm"),
                extra_data={"field": "selected_option"},
            )
        ]
        return sections, actions

    def _render_multi_choice(
        self, interaction: HumanInteraction
    ) -> tuple[List[CardSection], List[ActionSubmit]]:
        """MULTI_CHOICE -> Input.ChoiceSet (isMultiSelect=true) + Submit.

        Args:
            interaction: The pending interaction.

        Returns:
            ``(card_sections, actions)``.
        """
        sections: List[CardSection] = [
            RawElementsSection(elements=[
                self._header_block(interaction.question),
                InputChoiceSet(
                    id="selected_options",
                    style="expanded",
                    is_multi_select=True,
                    choices=self._choice_entries(interaction.options),
                ),
            ]),
        ]
        actions = [
            self._submit_action(
                interaction.interaction_id,
                interaction.delivery_id,
                title=self.text("confirm_selection"),
                extra_data={"field": "selected_options"},
            )
        ]
        return sections, actions

    def _render_form(
        self, interaction: HumanInteraction
    ) -> tuple[List[CardSection], List[ActionSubmit]]:
        """FORM -> form_schema -> FormSection with FormFieldSpec entries + Submit.

        OQ-5 resolution: maps each schema field's ``type`` to the
        appropriate shared-builder ``FormFieldSpec``.  See module
        docstring for the full mapping table.

        Args:
            interaction: The pending interaction (must have ``form_schema``).

        Returns:
            ``(card_sections, actions)``.
        """
        sections: List[CardSection] = [
            RawElementsSection(elements=[
                self._header_block(interaction.question),
            ]),
        ]

        schema = interaction.form_schema or {}
        properties = schema.get("properties", schema)  # support nested or flat

        field_specs: List[FormFieldSpec] = []
        for field_name, field_def in properties.items():
            if not isinstance(field_def, dict):
                continue
            field_specs.append(self._form_field_to_spec(field_name, field_def))

        if field_specs:
            sections.append(CardFormSection(fields=field_specs))

        actions = [
            self._submit_action(
                interaction.interaction_id,
                interaction.delivery_id,
                title=self.text("submit_form"),
            )
        ]
        return sections, actions

    def _form_field_to_spec(
        self, field_id: str, field_def: Dict[str, Any]
    ) -> FormFieldSpec:
        """Convert a single form-schema field to a FormFieldSpec.

        Args:
            field_id: JSON key for the field (used as the Input ``id``).
            field_def: Field definition dict with at least ``type``.

        Returns:
            A FormFieldSpec for the shared card builder.
        """
        field_type = field_def.get("type", "string").lower()
        label = field_def.get("label", field_def.get("title", field_id))
        placeholder = field_def.get("placeholder", "")
        is_required = field_def.get("required", False)

        mapped_type = _HITL_TYPE_MAP.get(field_type, "text")

        # Build options for choice types
        options: List[InputChoice] | None = None
        if mapped_type in ("select", "multi_select"):
            raw_choices = field_def.get("choices", field_def.get("enum", []))
            options = [
                InputChoice(
                    title=(
                        c
                        if isinstance(c, str)
                        else c.get("label", c.get("value", str(c)))
                    ),
                    value=(
                        c if isinstance(c, str) else c.get("value", str(c))
                    ),
                )
                for c in raw_choices
            ]

        return FormFieldSpec(
            field_id=field_id,
            field_type=mapped_type,
            label=label + (" *" if is_required else ""),
            placeholder=placeholder,
            required=is_required,
            options=options,
            is_multiline=mapped_type == "text_area",
        )

    def _render_poll(
        self, interaction: HumanInteraction
    ) -> tuple[List[CardSection], List[ActionSubmit]]:
        """POLL -> compact Input.ChoiceSet + Submit (mirrors SINGLE_CHOICE visually).

        Args:
            interaction: The pending interaction.

        Returns:
            ``(card_sections, actions)``.
        """
        sections: List[CardSection] = [
            RawElementsSection(elements=[
                self._header_block(interaction.question),
                InputChoiceSet(
                    id="poll_choice",
                    style="expanded",
                    is_multi_select=False,
                    choices=self._choice_entries(interaction.options),
                ),
            ]),
        ]
        actions = [
            self._submit_action(
                interaction.interaction_id,
                interaction.delivery_id,
                title=self.text("vote"),
                extra_data={"field": "poll_choice"},
            )
        ]
        return sections, actions
