"""Unit tests for AgentTalk HITL resume branch (FEAT-204 / TASK-1383).

Tests exercise _handle_hitl_resume via mocked manager and store objects,
verifying the three-state check and authentication logic.
"""
from __future__ import annotations

import pytest
import pytest_asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT

from parrot.handlers.agent import AgentTalk, PausedEnvelope
from parrot.handlers.navigator_access import authorize_protected_action
from parrot.human.suspended_store import SuspendedExecution


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_suspended(interaction_id: str = "iid-1") -> SuspendedExecution:
    return SuspendedExecution(
        interaction_id=interaction_id,
        session_id="sess-1",
        user_id="user-1",
        tenant_id="acme",
        agent_name="test-agent",
        tool_call_id="tc-1",
        messages=[{"role": "user", "content": "approve?"}],
        created_at=datetime.now(timezone.utc),
    )


def _mock_interaction(interaction_id: str = "iid-1"):
    """Return a minimal mock HumanInteraction."""
    from parrot.human.models import HumanInteraction, InteractionType
    interaction = MagicMock()
    interaction.interaction_id = interaction_id
    interaction.interaction_type = InteractionType.FREE_TEXT
    interaction.target_humans = ["user-1"]
    # A pre-audit interaction carries no original-message context.
    interaction.correlation_id = None
    return interaction


class _FakeRequest:
    """Minimal fake aiohttp request."""
    def __init__(self, session_user_id="user-1"):
        self.session = {"user_id": session_user_id}
        self.match_info = {}


class _FakeAgentTalk:
    """Minimal AgentTalk-like object for testing _handle_hitl_resume."""
    logger = MagicMock()

    async def _session_identity(self):
        """Default trusted-identity hook (FEAT-1058): no host override."""
        return None

    def _format_response(
        self,
        ai_message,
        output_format,
        format_kwargs,
        user_id=None,
        user_session=None,
        response_time_ms=None,
        agent_name=None,
        session_id=None,
        client_message_id=None,
    ):
        """Stub: return a fake success web.Response.

        Signature matches the real AgentTalk._format_response so that any
        mismatch between the call site and this stub causes an immediate
        TypeError rather than a silent attribute lookup failure.
        """
        from aiohttp import web
        import json
        return web.json_response({
            "status": "success",
            "content": str(ai_message),
        }, status=200)

    # Re-expose the methods under test
    _handle_hitl_resume = AgentTalk._handle_hitl_resume
    _handle_hitl_resume_inner = AgentTalk._handle_hitl_resume_inner


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_agent():
    agent = MagicMock()
    agent.name = "test-agent"
    session_ctx = MagicMock()
    session_ctx.__aenter__ = AsyncMock(return_value=MagicMock(
        resume=AsyncMock(return_value="AI reply")
    ))
    session_ctx.__aexit__ = AsyncMock(return_value=False)
    agent.session = MagicMock(return_value=session_ctx)
    return agent


@pytest.fixture
def fake_manager():
    from parrot.human.models import PromptState

    m = MagicMock()
    m.get_result = AsyncMock(return_value=None)
    m._load_interaction = AsyncMock(return_value=_mock_interaction())
    m.is_valid_respondent = AsyncMock(return_value=True)
    m.receive_response = AsyncMock(return_value=PromptState.COMPLETED)
    m._get_redis = AsyncMock(return_value=MagicMock())
    return m


@pytest.fixture
def fake_request_session():
    return {"user_id": "user-1"}


class _Grants:
    """PDP double: allows only the named resources, per action."""

    def __init__(self, grants: dict[str, set[str]]) -> None:
        self.grants = grants

    def check_access(self, ctx: Any, resource_type: Any, resource_name: str, action: str) -> SimpleNamespace:
        """Decide one resource; anything not granted is denied."""
        return SimpleNamespace(allowed=resource_name in self.grants.get(action, set()))


def _authorized_request(agent_name: str, tools: tuple[str, ...] = (), **kwargs: Any) -> Any:
    """A server request with a validated cookie session, tenant membership and per-resource grants."""
    app = web.Application()
    app["abac"] = SimpleNamespace(evaluator=_Grants({"agent:chat": {agent_name}, "tool:execute": set(tools)}))
    request = make_mocked_request(kwargs.pop("method", "POST"), "/api/v1/agents/chat", app=app, **kwargs)
    request["authenticated"] = True
    request[AUTH_MECHANISM_KEY] = "cookie"
    request[SESSION_OBJECT] = {
        "user_id": "user-1",
        AUTH_SESSION_OBJECT: {"user_id": "user-1", "username": "user-1", "programs": ["acme"]},
    }
    return request


@pytest.fixture
def view() -> _FakeAgentTalk:
    """A view whose server request is authorized for the interaction's user, tenant and agent."""
    talk = _FakeAgentTalk()
    talk.request = _authorized_request("test-agent")
    return talk


# ---------------------------------------------------------------------------
# 3-state check tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_view_request_is_authorized_for_its_agent_only(view) -> None:
    """The view grants the suspended agent to user-1 and denies others or a missing context."""
    context = await authorize_protected_action(view.request, action="agent:chat", resource_name="test-agent")
    assert (context.user_id, context.tenant_id) == (_make_suspended().user_id, "acme")
    with pytest.raises(web.HTTPForbidden):
        await authorize_protected_action(view.request, action="agent:chat", resource_name="other-agent")

    view.request["authenticated"] = False
    with pytest.raises(web.HTTPUnauthorized):
        await authorize_protected_action(view.request, action="agent:chat", resource_name="test-agent")


@pytest.mark.asyncio
async def test_expired_when_neither_key(view, fake_agent, fake_manager, fake_request_session):
    """When no interaction AND no result → return 'expired'."""
    fake_manager._load_interaction.return_value = None
    fake_manager.get_result.return_value = None

    hitl_resp = {"turn_id": "iid-1", "value": "yes"}

    with patch("parrot.human.get_default_human_manager", return_value=fake_manager), \
         patch("parrot.human.suspended_store.SuspendedExecutionStore") as MockStore:
        response = await view._handle_hitl_resume(
            hitl_response=hitl_resp,
            agent=fake_agent,
            session_id="sess-1",
            user_id="user-1",
            request_session=fake_request_session,
        )

    body = response.body  # bytes
    import json
    data = json.loads(body)
    assert data["status"] == "expired"
    fake_agent.session.assert_not_called()  # resume must NOT be called


@pytest.mark.asyncio
async def test_already_answered_tombstone(view, fake_agent, fake_manager, fake_request_session):
    """When hitl:result exists (tombstone) → return 'already_answered', no resume."""
    from parrot.human.models import InteractionResult, InteractionStatus
    fake_manager.get_result.return_value = InteractionResult(
        interaction_id="iid-1",
        status=InteractionStatus.COMPLETED,
        consolidated_value="yes",
    )

    hitl_resp = {"turn_id": "iid-1", "value": "yes"}

    with patch("parrot.human.get_default_human_manager", return_value=fake_manager), \
         patch("parrot.human.suspended_store.SuspendedExecutionStore"):
        response = await view._handle_hitl_resume(
            hitl_response=hitl_resp,
            agent=fake_agent,
            session_id="sess-1",
            user_id="user-1",
            request_session=fake_request_session,
        )

    import json
    data = json.loads(response.body)
    assert data["status"] == "already_answered"
    fake_agent.session.assert_not_called()


@pytest.mark.asyncio
async def test_cross_session_rejected(view, fake_agent, fake_manager, fake_request_session):
    """is_valid_respondent returning False → 403 forbidden."""
    fake_manager.is_valid_respondent.return_value = False

    hitl_resp = {"turn_id": "iid-1", "value": "yes"}

    with patch("parrot.human.get_default_human_manager", return_value=fake_manager), \
         patch("parrot.human.suspended_store.SuspendedExecutionStore"):
        response = await view._handle_hitl_resume(
            hitl_response=hitl_resp,
            agent=fake_agent,
            session_id="sess-1",
            user_id="user-1",
            request_session=fake_request_session,
        )

    assert response.status == 403
    fake_manager.receive_response.assert_not_called()


@pytest.mark.asyncio
async def test_unauthenticated_rejected(view, fake_agent, fake_manager):
    """Missing user_id in session → 403."""
    hitl_resp = {"turn_id": "iid-1", "value": "yes"}
    bad_session = {"user_id": "unknown"}

    with patch("parrot.human.get_default_human_manager", return_value=fake_manager):
        response = await view._handle_hitl_resume(
            hitl_response=hitl_resp,
            agent=fake_agent,
            session_id="sess-1",
            user_id="user-1",
            request_session=bad_session,
        )

    assert response.status == 403


@pytest.mark.asyncio
async def test_alive_records_then_resumes(view, fake_agent, fake_manager, fake_request_session):
    """Alive interaction → receive_response called THEN agent.resume called."""
    from parrot.human.models import InteractionResult, InteractionStatus

    suspended = _make_suspended()
    # No tombstone before the submission; a terminal result once it is recorded.
    winner = InteractionResult(interaction_id="iid-1", status=InteractionStatus.COMPLETED)
    fake_manager.get_result = AsyncMock(side_effect=[None, winner])

    hitl_resp = {"turn_id": "iid-1", "value": "approved"}

    with patch("parrot.human.get_default_human_manager", return_value=fake_manager), \
         patch("parrot.human.suspended_store.SuspendedExecutionStore") as MockStore:
        store_instance = MagicMock()
        store_instance.load = AsyncMock(return_value=suspended)
        store_instance.delete = AsyncMock(return_value=None)
        MockStore.return_value = store_instance

        response = await view._handle_hitl_resume(
            hitl_response=hitl_resp,
            agent=fake_agent,
            session_id="sess-1",
            user_id="user-1",
            request_session=fake_request_session,
        )

    # receive_response must have been called
    fake_manager.receive_response.assert_called_once()
    # agent.session must have been called (resume path)
    fake_agent.session.assert_called_once()
    # the default hook forwards None as the trusted identity
    assert fake_agent.session.call_args.kwargs["authorized_identity"] is None
    # suspended state must have been deleted BEFORE resume
    store_instance.delete.assert_called_once_with("iid-1")


@pytest.mark.asyncio
async def test_resume_forwards_trusted_identity(view, fake_agent, fake_manager, fake_request_session):
    """A host override reaches authorized_identity in both resume branches (FEAT-1058)."""
    from parrot.human.models import InteractionResult, InteractionStatus

    trusted = object()
    view._session_identity = AsyncMock(return_value=trusted)
    suspended = _make_suspended()
    winner = InteractionResult(interaction_id="iid-1", status=InteractionStatus.COMPLETED)
    hitl_resp = {"turn_id": "iid-1", "value": "approved"}

    for with_context in (False, True):
        fake_agent.session.reset_mock()
        fake_manager.get_result = AsyncMock(side_effect=[None, winner])
        interaction = _mock_interaction()
        if with_context:
            interaction.correlation_id = "corr-1"
            interaction.source_message_id = "msg-1"
            interaction.source_message_received_at = datetime.now(timezone.utc)
            interaction.source_agent = "origin-agent"
            interaction.originator = "user-1"
            interaction.session_id = "sess-1"
            interaction.channel = "web"
            interaction.question = "approve?"
            fake_manager.get_event_journal = AsyncMock(return_value=MagicMock())
        fake_manager._load_interaction = AsyncMock(return_value=interaction)

        with (
            patch("parrot.human.get_default_human_manager", return_value=fake_manager),
            patch("parrot.human.suspended_store.SuspendedExecutionStore") as MockStore,
            patch("parrot.handlers.agent.hitl_message_scope") as mock_scope,
        ):
            store_instance = MagicMock()
            store_instance.load = AsyncMock(return_value=suspended)
            store_instance.delete = AsyncMock(return_value=None)
            MockStore.return_value = store_instance
            scope_ctx = MagicMock()
            scope_ctx.__aenter__ = AsyncMock(return_value=None)
            scope_ctx.__aexit__ = AsyncMock(return_value=False)
            mock_scope.return_value = scope_ctx

            response = await view._handle_hitl_resume(
                hitl_response=hitl_resp,
                agent=fake_agent,
                session_id="sess-1",
                user_id="user-1",
                request_session=fake_request_session,
            )

        assert response.status == 200
        # one authorization, taken before anything is consumed and held through the resume
        fake_agent.session.assert_called_once()
        assert fake_agent.session.call_args.kwargs["authorized_identity"] is trusted
        assert fake_agent.session.call_args.kwargs["request"] is view.request


@pytest.mark.asyncio
async def test_failed_hook_leaves_suspended_state(view, fake_agent, fake_manager, fake_request_session):
    """A failing _session_identity hook must not consume the one-shot suspended state."""
    from parrot.human.models import InteractionResult, InteractionStatus

    view._session_identity = AsyncMock(side_effect=RuntimeError("hook exploded"))
    suspended = _make_suspended()
    winner = InteractionResult(interaction_id="iid-1", status=InteractionStatus.COMPLETED)
    fake_manager.get_result = AsyncMock(side_effect=[None, winner])

    hitl_resp = {"turn_id": "iid-1", "value": "approved"}

    with (
        patch("parrot.human.get_default_human_manager", return_value=fake_manager),
        patch("parrot.human.suspended_store.SuspendedExecutionStore") as MockStore,
    ):
        store_instance = MagicMock()
        store_instance.load = AsyncMock(return_value=suspended)
        store_instance.delete = AsyncMock(return_value=None)
        MockStore.return_value = store_instance

        with pytest.raises(RuntimeError, match="hook exploded"):
            await view._handle_hitl_resume(
                hitl_response=hitl_resp,
                agent=fake_agent,
                session_id="sess-1",
                user_id="user-1",
                request_session=fake_request_session,
            )

    # The hook is resolved before any one-shot state is consumed.
    fake_manager.receive_response.assert_not_called()
    store_instance.delete.assert_not_called()
    fake_agent.session.assert_not_called()


@pytest.mark.asyncio
async def test_missing_turn_id_returns_400(view, fake_agent, fake_manager, fake_request_session):
    """hitl_response without turn_id → 400."""
    hitl_resp = {"value": "yes"}  # no turn_id

    with patch("parrot.human.get_default_human_manager", return_value=fake_manager):
        response = await view._handle_hitl_resume(
            hitl_response=hitl_resp,
            agent=fake_agent,
            session_id="sess-1",
            user_id="user-1",
            request_session=fake_request_session,
        )

    assert response.status == 400


@pytest.mark.asyncio
async def test_duplicate_response_id_cannot_resume_twice(
    view: _FakeAgentTalk, fake_agent: MagicMock, fake_manager: MagicMock
) -> None:
    """A replay may observe the same terminal result even though its submission lost."""
    from parrot.human.models import HumanResponse, InteractionResult, InteractionStatus, InteractionType

    winner = HumanResponse(
        interaction_id="iid-1",
        response_id="same",
        respondent="user-1",
        response_type=InteractionType.FREE_TEXT,
        value="yes",
    )
    result = InteractionResult(interaction_id="iid-1", status=InteractionStatus.COMPLETED, responses=[winner])
    fake_manager.get_result.side_effect = [None, result]
    fake_manager.receive_response.return_value = None
    with (
        patch("parrot.human.get_default_human_manager", return_value=fake_manager),
        patch("parrot.human.suspended_store.SuspendedExecutionStore") as store,
    ):
        store.return_value.load = AsyncMock(return_value=_make_suspended())
        store.return_value.delete = AsyncMock()
        response = await view._handle_hitl_resume(
            hitl_response={"turn_id": "iid-1", "value": "yes", "response_id": "same"},
            agent=fake_agent,
            session_id="sess-1",
            user_id="user-1",
            request_session={AUTH_SESSION_OBJECT: {"user_id": "user-1"}},
        )
    assert response.status == 200 and b"already_answered" in response.body
    fake_manager.receive_response.assert_awaited_once()
    store.return_value.delete.assert_not_awaited()
    fake_agent.session.assert_not_called()
