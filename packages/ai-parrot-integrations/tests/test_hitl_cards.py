"""
Unit tests for the Teams HITL card renderer (TASK-003 / FEAT-205).

Covers:
  - All six InteractionType values embed ``interaction_id`` in submit data.
  - Policy-bound interactions with render_reject_button → escalate action.
  - Disabled/expired card variant builder.
  - FORM schema → Input.* field mapping (OQ-5).
"""
from __future__ import annotations

from datetime import datetime

import pytest

from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.models import (
    ChoiceOption,
    EscalationPolicy,
    HumanInteraction,
    InteractionType,
    PromptState,
)
from parrot.integrations.msteams.hitl_cards import TeamsCardRenderer


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def renderer() -> TeamsCardRenderer:
    """Return a renderer with reject-button enabled."""
    return TeamsCardRenderer(render_reject_button=True)


def _make_interaction(
    itype: InteractionType,
    interaction_id: str = "test-id-001",
    question: str = "¿Apruebas esto?",
    options: list | None = None,
    form_schema: dict | None = None,
    policy: str | None = None,
) -> HumanInteraction:
    """Build a minimal HumanInteraction for testing.

    Args:
        itype: The interaction type.
        interaction_id: UUID for correlation.
        question: Card header text.
        options: Choice options (required for SINGLE/MULTI/POLL).
        form_schema: Form schema (required for FORM).
        policy: Optional policy ID string to make the interaction policy-bound.
            Converted to an EscalationPolicy object internally.

    Returns:
        A constructed HumanInteraction.
    """
    kwargs: dict = {
        "interaction_id": interaction_id,
        "question": question,
        "interaction_type": itype,
    }
    if options is not None:
        kwargs["options"] = options
    if form_schema is not None:
        kwargs["form_schema"] = form_schema
    if policy is not None:
        # HumanInteraction.policy is Optional[EscalationPolicy], not str.
        kwargs["policy"] = EscalationPolicy(policy_id=policy, name=policy)
    return HumanInteraction(**kwargs)


def _default_options() -> list[ChoiceOption]:
    return [
        ChoiceOption(key="opt_a", label="Opción A"),
        ChoiceOption(key="opt_b", label="Opción B"),
    ]


def _collect_all_submit_data(card: dict) -> list[dict]:
    """Recursively collect all Action.Submit data dicts from a card.

    Args:
        card: The Adaptive Card dict.

    Returns:
        List of ``data`` dicts found in ``Action.Submit`` elements.
    """
    results = []

    def _walk(obj):
        if isinstance(obj, dict):
            if obj.get("type") == "Action.Submit" and "data" in obj:
                results.append(obj["data"])
            for v in obj.values():
                _walk(v)
        elif isinstance(obj, list):
            for item in obj:
                _walk(item)

    _walk(card)
    return results


def _body_text_blocks(card: dict) -> list[dict]:
    """Return top-level body TextBlock elements in render order.

    Args:
        card: The Adaptive Card dict.

    Returns:
        Top-level TextBlock dictionaries from the card body.
    """
    return [element for element in card.get("body", []) if element.get("type") == "TextBlock"]


# ── Parametrised: all InteractionTypes embed interaction_id ───────────────────

INTERACTION_TYPES_AND_EXTRAS = [
    (InteractionType.FREE_TEXT, {}, None),
    (InteractionType.APPROVAL, {}, None),
    (InteractionType.SINGLE_CHOICE, {"options": _default_options()}, None),
    (InteractionType.MULTI_CHOICE, {"options": _default_options()}, None),
    (
        InteractionType.FORM,
        {
            "form_schema": {
                "properties": {
                    "name": {"type": "string", "label": "Name"},
                    "count": {"type": "integer", "label": "Count"},
                }
            }
        },
        None,
    ),
    (InteractionType.POLL, {"options": _default_options()}, None),
]


@pytest.mark.parametrize("itype,extras,_", INTERACTION_TYPES_AND_EXTRAS)
def test_card_embeds_interaction_id(
    renderer: TeamsCardRenderer,
    itype: InteractionType,
    extras: dict,
    _,
) -> None:
    """Every Action.Submit data must carry interaction_id for all types.

    Args:
        renderer: The card renderer fixture.
        itype: The interaction type being tested.
        extras: Additional HumanInteraction constructor kwargs.
        _: Unused third parameter from parametrize tuple.
    """
    interaction = _make_interaction(itype, **extras)
    card = renderer.render(interaction)

    submit_data = _collect_all_submit_data(card)
    assert submit_data, f"No Action.Submit found for {itype!r}"

    for data in submit_data:
        assert "interaction_id" in data, (
            f"interaction_id missing from submit data for {itype!r}: {data!r}"
        )
        assert data["interaction_id"] == interaction.interaction_id
        assert data.get("hitl") is True, (
            f"hitl flag missing from submit data for {itype!r}: {data!r}"
        )


@pytest.mark.parametrize("itype,extras,_", INTERACTION_TYPES_AND_EXTRAS)
def test_card_has_body_and_actions(
    renderer: TeamsCardRenderer,
    itype: InteractionType,
    extras: dict,
    _,
) -> None:
    """Every rendered card has a body and at least one action.

    Args:
        renderer: The card renderer fixture.
        itype: The interaction type being tested.
        extras: Additional HumanInteraction constructor kwargs.
        _: Unused third parameter from parametrize tuple.
    """
    interaction = _make_interaction(itype, **extras)
    card = renderer.render(interaction)

    assert card["type"] == "AdaptiveCard"
    assert isinstance(card.get("body"), list) and len(card["body"]) > 0
    assert isinstance(card.get("actions"), list)


# ── Escalate action ───────────────────────────────────────────────────────────

def test_escalate_action_when_policy_bound(renderer: TeamsCardRenderer) -> None:
    """Policy-bound APPROVAL renders an additional escalate action."""
    interaction = _make_interaction(
        InteractionType.APPROVAL,
        policy="tier-1-escalation",
    )
    card = renderer.render(interaction)

    escalate_actions = [
        a for a in card.get("actions", [])
        if a.get("type") == "Action.Submit"
        and a.get("data", {}).get("value") == ESCALATE_OPTION_KEY
    ]
    assert escalate_actions, (
        "No escalate Action.Submit found in policy-bound APPROVAL card"
    )
    escalate_data = escalate_actions[0]["data"]
    assert escalate_data["value"] == ESCALATE_OPTION_KEY
    assert escalate_data["interaction_id"] == interaction.interaction_id
    assert escalate_data.get("hitl") is True


def test_no_escalate_when_not_policy_bound(renderer: TeamsCardRenderer) -> None:
    """Non-policy-bound interactions must NOT have an escalate action."""
    interaction = _make_interaction(InteractionType.APPROVAL)
    card = renderer.render(interaction)

    escalate_actions = [
        a for a in card.get("actions", [])
        if a.get("data", {}).get("value") == ESCALATE_OPTION_KEY
    ]
    assert not escalate_actions, (
        "Escalate action present in non-policy-bound card — should not be."
    )


def test_no_escalate_when_render_reject_button_disabled() -> None:
    """render_reject_button=False → no escalate even if policy-bound."""
    renderer_no_escalate = TeamsCardRenderer(render_reject_button=False)
    interaction = _make_interaction(
        InteractionType.APPROVAL, policy="tier-1-escalation"
    )
    card = renderer_no_escalate.render(interaction)

    escalate_actions = [
        a for a in card.get("actions", [])
        if a.get("data", {}).get("value") == ESCALATE_OPTION_KEY
    ]
    assert not escalate_actions


# ── Disabled card variant ─────────────────────────────────────────────────────

def test_disabled_card_variant(renderer: TeamsCardRenderer) -> None:
    """render_disabled builds a card with no actions and an expiry message."""
    interaction_id = "expired-interaction-id"
    card = renderer.render_disabled(interaction_id, reason="timeout")

    assert card["type"] == "AdaptiveCard"
    assert card.get("actions") == []

    body_text = " ".join(
        el.get("text", "") for el in card.get("body", []) if el.get("type") == "TextBlock"
    )
    assert interaction_id in body_text, "interaction_id not found in disabled card body"
    assert "This request is no longer active (timeout)." in body_text


@pytest.mark.parametrize("state", list(PromptState))
def test_render_resolved_has_no_actions(
    renderer: TeamsCardRenderer,
    state: PromptState,
) -> None:
    """Every PromptState renders without actions and with its headline."""
    card = renderer.render_resolved("resolved-id", state)

    assert card["actions"] == []
    body = _body_text_blocks(card)
    assert [element["text"] for element in body] == [
        renderer.text(f"state_{state.value}"),
        "ID: resolved-id",
    ]
    assert body[-1]["size"] == "Small"
    assert body[-1]["isSubtle"] is True


def test_render_resolved_shows_question_respondent_time(
    renderer: TeamsCardRenderer,
) -> None:
    """Optional resolution details appear in order and the time is UTC."""
    decided_at = datetime.fromisoformat("2026-12-08T15:30:00+02:00")
    card = renderer.render_resolved(
        "resolved-id",
        PromptState.APPROVED,
        question="Approve this request?",
        respondent="Ada Lovelace",
        decided_at=decided_at,
    )

    body = _body_text_blocks(card)
    assert [element["text"] for element in body] == [
        "Approve this request?",
        "Approved",
        "Decided by Ada Lovelace",
        "Decided at 2026-12-08T13:30:00+00:00",
        "ID: resolved-id",
    ]
    assert body[0]["weight"] == "Bolder"
    assert body[0]["size"] == "Medium"


_DECISION_STATES = (PromptState.APPROVED, PromptState.REJECTED, PromptState.COMPLETED)
_NON_DECISION_STATES = (
    PromptState.EXPIRED,
    PromptState.CANCELLED,
    PromptState.ESCALATED,
    PromptState.RECORDED,
)


@pytest.mark.parametrize("state", _DECISION_STATES)
def test_render_resolved_decision_states_keep_supplied_metadata(
    renderer: TeamsCardRenderer,
    state: PromptState,
) -> None:
    """Decision states render both supplied decision lines after the headline."""
    card = renderer.render_resolved(
        "resolved-id",
        state,
        question="Approve this request?",
        respondent="Ada Lovelace",
        decided_at=datetime(2026, 12, 8, 13, 30),
    )

    body = _body_text_blocks(card)
    assert [element["text"] for element in body] == [
        "Approve this request?",
        renderer.text(f"state_{state.value}"),
        "Decided by Ada Lovelace",
        "Decided at 2026-12-08T13:30:00+00:00",
        "ID: resolved-id",
    ]
    assert card["actions"] == []


@pytest.mark.parametrize("state", _NON_DECISION_STATES)
def test_render_resolved_non_decision_states_omit_supplied_metadata(
    renderer: TeamsCardRenderer,
    state: PromptState,
) -> None:
    """Expired/Cancelled/Escalated/Recorded omit both decision lines even when supplied."""
    card = renderer.render_resolved(
        "resolved-id",
        state,
        question="Approve this request?",
        respondent="Ada Lovelace",
        decided_at=datetime(2026, 12, 8, 13, 30),
    )

    body = _body_text_blocks(card)
    assert [element["text"] for element in body] == [
        "Approve this request?",
        renderer.text(f"state_{state.value}"),
        "ID: resolved-id",
    ]
    assert card["actions"] == []


@pytest.mark.parametrize("state", list(PromptState))
def test_render_resolved_metadata_gating_covers_all_states(
    renderer: TeamsCardRenderer,
    state: PromptState,
) -> None:
    """Across all seven states, decision lines appear exactly for decision states."""
    card = renderer.render_resolved(
        "resolved-id",
        state,
        respondent="Ada Lovelace",
        decided_at=datetime(2026, 12, 8, 13, 30),
    )

    texts = [element["text"] for element in _body_text_blocks(card)]
    decision_lines = [text for text in texts if text.startswith("Decided ")]
    if state in _DECISION_STATES:
        assert decision_lines == [
            "Decided by Ada Lovelace",
            "Decided at 2026-12-08T13:30:00+00:00",
        ]
    else:
        assert decision_lines == []


def test_render_resolved_treats_naive_time_as_utc(
    renderer: TeamsCardRenderer,
) -> None:
    """Naive resolution times are rendered deterministically as UTC."""
    card = renderer.render_resolved(
        "resolved-id",
        PromptState.COMPLETED,
        decided_at=datetime(2026, 12, 8, 13, 30),
    )

    assert _body_text_blocks(card)[1]["text"] == ("Decided at 2026-12-08T13:30:00+00:00")


def test_default_texts_are_english_and_overridable() -> None:
    """Live labels are English, known overrides apply, and unknown keys fail."""
    expected_titles = {
        InteractionType.FREE_TEXT: ["Submit"],
        InteractionType.APPROVAL: ["Approve", "Reject"],
        InteractionType.SINGLE_CHOICE: ["Confirm"],
        InteractionType.MULTI_CHOICE: ["Confirm selection"],
        InteractionType.FORM: ["Submit form"],
        InteractionType.POLL: ["Vote"],
    }
    renderer = TeamsCardRenderer()
    for interaction_type, extras, _ in INTERACTION_TYPES_AND_EXTRAS:
        card = renderer.render(_make_interaction(interaction_type, **extras))
        assert [action["title"] for action in card["actions"]] == expected_titles[interaction_type]

    overridden = TeamsCardRenderer(
        texts={
            "approve": "Accept",
            "reply_recorded": "Saved.",
            "reason_withdrawn": "retirada",
            "unknown": "Ignored",
        }
    )
    approval = overridden.render(_make_interaction(InteractionType.APPROVAL))
    assert [action["title"] for action in approval["actions"]] == [
        "Accept",
        "Reject",
    ]
    assert overridden.text("reply_recorded") == "Saved."
    assert overridden.text("reply_not_recorded") == "Response not recorded."
    assert overridden.text("reason_withdrawn") == "retirada"
    with pytest.raises(KeyError):
        overridden.text("unknown")

    assert renderer.text("approve") == "Approve"
    assert renderer.text("reason_withdrawn") == "withdrawn"
    assert TeamsCardRenderer().text("approve") == "Approve"
    assert TeamsCardRenderer().text("reason_withdrawn") == "withdrawn"


def test_configured_live_texts_cover_placeholder_disabled_and_escalate() -> None:
    """Placeholder, disabled text, and escalation title use configured values."""
    renderer = TeamsCardRenderer(
        texts={
            "free_text_placeholder": "Write here",
            "disabled": "Closed: {reason}",
            "escalate": "Raise",
        }
    )

    free_text = renderer.render(_make_interaction(InteractionType.FREE_TEXT))
    free_text_input = next(element for element in free_text["body"] if element.get("type") == "Input.Text")
    assert free_text_input["placeholder"] == "Write here"

    disabled = renderer.render_disabled("disabled-id", reason=renderer.text("reason_withdrawn"))
    assert _body_text_blocks(disabled)[0]["text"] == "Closed: withdrawn"

    policy_bound = renderer.render(_make_interaction(InteractionType.APPROVAL, policy="tier-1"))
    escalate = next(action for action in policy_bound["actions"] if action["data"].get("value") == ESCALATE_OPTION_KEY)
    assert escalate["title"] == "Raise"


# ── APPROVAL card details ─────────────────────────────────────────────────────

def test_approval_has_approve_and_reject(renderer: TeamsCardRenderer) -> None:
    """APPROVAL renders Approve (value=approve) and Reject (value=reject) actions."""
    interaction = _make_interaction(InteractionType.APPROVAL)
    card = renderer.render(interaction)

    values = {
        a["data"]["value"]
        for a in card.get("actions", [])
        if a.get("type") == "Action.Submit" and "value" in a.get("data", {})
    }
    assert "approve" in values, f"approve missing from APPROVAL actions: {values!r}"
    assert "reject" in values, f"reject missing from APPROVAL actions: {values!r}"


# ── FORM field mapping ────────────────────────────────────────────────────────

def test_form_renders_input_fields(renderer: TeamsCardRenderer) -> None:
    """FORM renders Input.* elements for each schema property."""
    schema = {
        "properties": {
            "employee_name": {"type": "string", "label": "Name"},
            "days_off": {"type": "integer", "label": "Days off"},
            "confirmed": {"type": "boolean", "label": "Confirmed"},
            "start_date": {"type": "date", "label": "Start date"},
        }
    }
    interaction = _make_interaction(InteractionType.FORM, form_schema=schema)
    card = renderer.render(interaction)

    # Collect all input types from nested Containers
    def _collect_types(obj, types=None):
        if types is None:
            types = set()
        if isinstance(obj, dict):
            t = obj.get("type", "")
            if t.startswith("Input."):
                types.add(t)
            for v in obj.values():
                _collect_types(v, types)
        elif isinstance(obj, list):
            for item in obj:
                _collect_types(item, types)
        return types

    input_types = _collect_types(card)
    assert "Input.Text" in input_types, f"Input.Text not found: {input_types}"
    assert "Input.Number" in input_types, f"Input.Number not found: {input_types}"
    assert "Input.Toggle" in input_types, f"Input.Toggle not found: {input_types}"
    assert "Input.Date" in input_types, f"Input.Date not found: {input_types}"


def test_form_submit_has_interaction_id(renderer: TeamsCardRenderer) -> None:
    """FORM submit action data includes interaction_id."""
    schema = {"properties": {"notes": {"type": "text", "label": "Notes"}}}
    interaction = _make_interaction(InteractionType.FORM, form_schema=schema)
    card = renderer.render(interaction)

    submit_data = _collect_all_submit_data(card)
    assert submit_data
    for data in submit_data:
        if data.get("value") == ESCALATE_OPTION_KEY:
            continue
        assert data["interaction_id"] == interaction.interaction_id


# ── FREE_TEXT details ─────────────────────────────────────────────────────────

def test_free_text_has_multiline_input(renderer: TeamsCardRenderer) -> None:
    """FREE_TEXT card includes an isMultiline Input.Text."""
    interaction = _make_interaction(InteractionType.FREE_TEXT)
    card = renderer.render(interaction)

    def _find_input_text(obj):
        if isinstance(obj, dict):
            if obj.get("type") == "Input.Text" and obj.get("isMultiline") is True:
                return True
            return any(_find_input_text(v) for v in obj.values())
        if isinstance(obj, list):
            return any(_find_input_text(item) for item in obj)
        return False

    assert _find_input_text(card), "No multiline Input.Text found in FREE_TEXT card"
