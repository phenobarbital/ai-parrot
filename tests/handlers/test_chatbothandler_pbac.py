"""Unit tests for ChatbotHandler PBAC filtering (TASK-712, FEAT-1089).

Listing and reading agents requires an explicit ``agent:list`` grant. Missing
identity, scope, PDP or a malformed decision never falls back to allowing.
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_BEARER_CONTEXT_KEY
from navigator_session.conf import SESSION_OBJECT

from parrot.auth.permission import PermissionContext, UserSession

def _identity_patches(context_user: str = "testuser"):
    """Validated identity and a usable evaluation context; the PDP itself is the handler's double."""
    context = PermissionContext(session=UserSession(user_id=context_user, tenant_id="acme", roles=frozenset()))
    return (
        patch("parrot.handlers.navigator_access.navigator_request_identity", AsyncMock(return_value=context)),
        patch(
            "parrot.handlers.navigator_access.build_eval_context",
            AsyncMock(return_value=SimpleNamespace(userinfo={"username": context_user}, user=None)),
        ),
    )


@pytest.fixture
def validated_identity():
    """Apply the identity doubles for one test."""
    identity, evaluation = _identity_patches()
    with identity, evaluation:
        yield


def _request(evaluator, *, scopes: list[str] | None = None, has_pdp: bool = True):
    """A real aiohttp request carrying the PDP, and delegated scopes when given."""
    app = web.Application()
    if has_pdp:
        app["abac"] = SimpleNamespace(evaluator=evaluator)
    request = make_mocked_request("GET", "/api/v1/catalog", app=app)
    request[SESSION_OBJECT] = {"session": {}}  # read by the ``user_session`` view decorator
    if scopes is not None:
        request[AUTH_BEARER_CONTEXT_KEY] = {"scopes": scopes}
    return request


class TestChatbotHandlerPBAC:
    """Tests for ChatbotHandler PBAC filtering."""

    def _make_handler(self, has_pdp: bool = True, evaluator_allows: bool = True):
        """Create a mock ChatbotHandler with configurable PDP state."""
        from parrot.handlers.bots import ChatbotHandler

        handler = MagicMock(spec=ChatbotHandler)
        handler.logger = MagicMock()

        evaluator = MagicMock()
        evaluator.check_access = MagicMock(return_value=SimpleNamespace(allowed=evaluator_allows))
        evaluator.filter_resources = MagicMock(
            return_value=SimpleNamespace(allowed=["bot_a"] if evaluator_allows else [])
        )
        handler.request = _request(evaluator, has_pdp=has_pdp)
        handler.evaluator = evaluator

        # Bind real methods
        handler._get_one = ChatbotHandler._get_one.__get__(handler, ChatbotHandler)
        handler._get_all = ChatbotHandler._get_all.__get__(handler, ChatbotHandler)

        return handler

    @staticmethod
    def _with_agents(handler, *names: str) -> None:
        """Stub the database, registry and response layers with ``names``."""
        agents = [SimpleNamespace(name=name) for name in names]
        handler._get_db_agents = AsyncMock(return_value=agents)
        handler._get_db_agent = AsyncMock(return_value=agents[0] if agents else None)
        handler._bot_model_to_dict = MagicMock(side_effect=lambda agent: {"name": agent.name})
        handler._registry = None
        handler.query_parameters = MagicMock(return_value={})
        handler.json_response = MagicMock(return_value={"status": 200})

    @pytest.mark.asyncio
    async def test_get_one_allowed(self, validated_identity):
        """_get_one returns the agent on an explicit grant for that name."""
        handler = self._make_handler()
        self._with_agents(handler, "test_bot")

        with patch("parrot.handlers.bots.llm_override_allowed", AsyncMock(return_value=False)):
            await handler._get_one("test_bot")

        handler.json_response.assert_called_once()
        assert handler.evaluator.check_access.call_args[0][2:] == ("test_bot", "agent:list")

    @pytest.mark.asyncio
    async def test_get_one_denied(self, validated_identity):
        """_get_one raises 403 before any lookup when the PDP denies."""
        handler = self._make_handler(evaluator_allows=False)
        self._with_agents(handler, "restricted_bot")

        with pytest.raises(web.HTTPForbidden):
            await handler._get_one("restricted_bot")

        handler._get_db_agent.assert_not_awaited()
        handler.json_response.assert_not_called()

    @pytest.mark.asyncio
    async def test_get_one_no_pbac(self, validated_identity):
        """Without a PDP the agent is not returned."""
        handler = self._make_handler(has_pdp=False)
        self._with_agents(handler, "public_bot")

        with pytest.raises(web.HTTPServiceUnavailable):
            await handler._get_one("public_bot")

        handler.json_response.assert_not_called()

    @pytest.mark.asyncio
    async def test_catalog_rejects_missing_pdp(self, validated_identity) -> None:
        """Sin PDP no se devuelve el listado de agentes."""
        handler = self._make_handler(has_pdp=False)
        self._with_agents(handler, "bot_a")

        with pytest.raises(web.HTTPServiceUnavailable):
            await handler._get_all()

        handler.json_response.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "decision",
        [None, SimpleNamespace(), SimpleNamespace(allowed=None), SimpleNamespace(allowed="bot_a")],
    )
    async def test_catalog_rejects_malformed_decision(self, validated_identity, decision) -> None:
        """A result without a proper allowed collection is an infrastructure error."""
        handler = self._make_handler()
        handler.evaluator.filter_resources.return_value = decision
        self._with_agents(handler, "bot_a")

        with pytest.raises(web.HTTPServiceUnavailable):
            await handler._get_all()

        handler.json_response.assert_not_called()

    @pytest.mark.asyncio
    async def test_get_one_rejects_truthy_non_boolean(self, validated_identity) -> None:
        """A truthy but non-boolean decision never grants."""
        handler = self._make_handler()
        handler.evaluator.check_access.return_value = SimpleNamespace(allowed="yes")
        self._with_agents(handler, "bot_a")

        with pytest.raises(web.HTTPServiceUnavailable):
            await handler._get_one("bot_a")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("context", [None, SimpleNamespace(userinfo={}, user=None)])
    async def test_catalog_rejects_unusable_context(self, context) -> None:
        """A missing or subject-less evaluation context is a 503."""
        handler = self._make_handler()
        self._with_agents(handler, "bot_a")
        identity, _ = _identity_patches()

        with identity, patch("parrot.handlers.navigator_access.build_eval_context", AsyncMock(return_value=context)):
            with pytest.raises(web.HTTPServiceUnavailable):
                await handler._get_all()

        handler.evaluator.filter_resources.assert_not_called()

    @pytest.mark.asyncio
    async def test_catalog_rejects_anonymous(self) -> None:
        """A request without Navigator evidence is 401."""
        handler = self._make_handler()
        self._with_agents(handler, "bot_a")

        with pytest.raises(web.HTTPUnauthorized):
            await handler._get_all()
        with pytest.raises(web.HTTPUnauthorized):
            await handler._get_one("bot_a")

        handler.json_response.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("scopes", [["default"], ["read"]])
    async def test_delegated_listing_needs_baseline_and_read(self, validated_identity, scopes) -> None:
        """A delegated token without both scopes is 403."""
        handler = self._make_handler()
        handler.request = _request(handler.evaluator, scopes=scopes)
        self._with_agents(handler, "bot_a")

        with pytest.raises(web.HTTPForbidden):
            await handler._get_all()

    @pytest.mark.asyncio
    async def test_delegated_listing_with_read(self, validated_identity) -> None:
        """The baseline plus read is enough to list."""
        handler = self._make_handler()
        handler.request = _request(handler.evaluator, scopes=["default", "read"])
        self._with_agents(handler, "bot_a")

        await handler._get_all()

        assert handler.json_response.call_args[0][0]["total"] == 1

    @pytest.mark.asyncio
    async def test_get_all_filters_denied(self, validated_identity):
        """_get_all keeps only the explicitly allowed agents."""
        handler = self._make_handler()
        self._with_agents(handler, "bot_a", "bot_b")

        await handler._get_all()

        assert handler.json_response.call_args[0][0]["agents"] == [{"name": "bot_a"}]

    @pytest.mark.asyncio
    async def test_get_all_deny_all_returns_empty(self, validated_identity):
        """allowed=[] means deny all, never "return everything"."""
        handler = self._make_handler(evaluator_allows=False)
        self._with_agents(handler, "bot_a", "bot_b")

        await handler._get_all()

        result = handler.json_response.call_args[0][0]
        assert result["agents"] == [], "deny-all must return empty list, not all agents"
        assert result["total"] == 0
