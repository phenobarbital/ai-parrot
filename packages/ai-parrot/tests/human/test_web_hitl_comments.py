"""FEAT-996: web payload comment fields and the respond endpoint's comment handling."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.handlers.web_hitl import HITLResponseHandler
from parrot.human import get_default_human_manager, set_default_human_manager
from parrot.human.channels.web import WebHumanChannel
from parrot.human.models import ChoiceOption, HitlCommentRequired, HumanInteraction, InteractionType

INTERACTION_ID = "iid-996"
RESPONDENT = "user:996"


@pytest.fixture(autouse=True)
def reset_default_manager():
    """Restore the global default manager between tests."""
    original = get_default_human_manager()
    yield
    set_default_human_manager(original)


@pytest.fixture
def mock_manager():
    """Mock manager (pattern: tests/handlers/test_web_hitl_reject.py::mock_manager)."""
    manager = AsyncMock()
    manager.is_valid_respondent = AsyncMock(return_value=True)
    manager.receive_response = AsyncMock()
    manager.get_result = AsyncMock(return_value=MagicMock())
    manager.has_pending = MagicMock(return_value=True)
    manager._pending_futures = {INTERACTION_ID: MagicMock()}
    return manager


def _make_request(body: dict, user_id: str = RESPONDENT) -> MagicMock:
    request = MagicMock()
    request.json = AsyncMock(return_value=body)
    request.session = {"user_id": user_id}
    return request


def test_web_payload_comment_fields() -> None:
    """Payload and options carry the comment fields (AC23)."""
    channel = WebHumanChannel(socket_manager=MagicMock())
    interaction = HumanInteraction(
        question="?",
        interaction_type=InteractionType.SINGLE_CHOICE,
        comment_enforcement="strict",
        options=[ChoiceOption(key="issues", label="Issues", comment="required")],
    )

    payload = channel._build_question_payload(interaction)

    assert payload["comment_mode"] == "none"
    assert payload["comment_enforcement"] == "strict"
    assert payload["comment_max_length"] == 1000
    assert payload["options"][0]["comment"] == "required"


async def test_web_respond_passes_comment(mock_manager) -> None:
    """The body comment reaches the manager (AC24)."""
    set_default_human_manager(mock_manager)
    request = _make_request(
        {
            "interaction_id": INTERACTION_ID,
            "value": False,
            "response_type": "approval",
            "comment": "over budget",
        }
    )

    response = await HITLResponseHandler(request).post()

    assert response.status == 200
    submitted = mock_manager.receive_response.await_args.args[0]
    assert submitted.comment == "over budget"


async def test_web_respond_comment_required_422(mock_manager) -> None:
    """HitlCommentRequired → 422 {"error": "comment_required"} (AC24)."""
    mock_manager.receive_response = AsyncMock(side_effect=HitlCommentRequired(INTERACTION_ID, False))
    set_default_human_manager(mock_manager)
    request = _make_request(
        {
            "interaction_id": INTERACTION_ID,
            "value": False,
            "response_type": "approval",
        }
    )

    response = await HITLResponseHandler(request).post()

    assert response.status == 422
    raw_body = response.body
    if isinstance(raw_body, bytes):
        raw_body = raw_body.decode()
    elif hasattr(raw_body, "decode"):
        raw_body = raw_body.decode()
    else:
        raw_body = str(raw_body)
    assert json.loads(raw_body) == {
        "error": "comment_required",
        "interaction_id": INTERACTION_ID,
    }
