"""Unit tests for ToolList PBAC filtering (TASK-713, FEAT-1089)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_BEARER_CONTEXT_KEY
from navigator_session.conf import SESSION_OBJECT

from parrot.auth.permission import PermissionContext, UserSession

def _fake_resolver(mapping, host=None):
    """Fake ToolkitResolver exposing ``mapping`` (slug -> dotted path) plus optional host (walk/host) entries."""
    from parrot.tools.resolver import ToolkitEntry

    resolver = MagicMock()
    entries = [ToolkitEntry(slug=k, dotted_path=v, source="parrot_tools") for k, v in mapping.items()]
    entries += [ToolkitEntry(slug=k, dotted_path=v, source=src) for k, (v, src) in (host or {}).items()]
    resolver.entries.return_value = entries
    resolver.resolve.return_value = None
    return resolver


def _identity_patches(context_user: str = "user"):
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


class TestToolListPBAC:
    """Tests for ToolList.get() PBAC filtering."""

    def _make_handler(self, has_pdp: bool = True, allowed_tools=None):
        """Create a ToolList mock with configurable PDP state."""
        from parrot.handlers.bots import ToolList

        handler = MagicMock(spec=ToolList)
        handler.logger = MagicMock()  # instance attr — not on class spec, must be set explicitly

        evaluator = MagicMock()
        # None = every candidate allowed; a list = exactly those names.
        evaluator.filter_resources = MagicMock(
            side_effect=lambda _ctx, _type, names, _action: SimpleNamespace(
                allowed=list(names) if allowed_tools is None else allowed_tools
            )
        )
        handler.request = _request(evaluator, has_pdp=has_pdp)
        handler.evaluator = evaluator

        handler.get = ToolList.get.__get__(handler, ToolList)
        handler.json_response = MagicMock(return_value={"status": 200})
        handler.error = MagicMock(return_value={"status": 400})

        return handler

    @staticmethod
    async def _get(handler, tools: dict):
        """Run ``get()`` over the given catalog."""
        with patch("parrot.handlers.bots.get_toolkit_resolver", return_value=_fake_resolver(tools)):
            return await handler.get()

    @pytest.mark.asyncio
    async def test_get_no_pbac_returns_all(self, validated_identity):
        """Without a PDP no tool is listed (503)."""
        handler = self._make_handler(has_pdp=False)

        with pytest.raises(web.HTTPServiceUnavailable):
            await self._get(handler, {"tool_a": "path.a", "tool_b": "path.b"})

        handler.json_response.assert_not_called()

    @pytest.mark.asyncio
    async def test_get_filters_denied_tools(self, validated_identity):
        """get() filters out tools denied by PBAC."""
        handler = self._make_handler(allowed_tools=["tool_a", "not_in_catalog"])

        await self._get(handler, {"tool_a": "path.a", "tool_b": "path.b"})

        assert set(handler.json_response.call_args[0][0]["tools"]) == {"tool_a"}
        assert handler.evaluator.filter_resources.call_args[0][3] == "tool:list"

    @pytest.mark.asyncio
    async def test_get_empty_tools(self, validated_identity):
        """get() handles empty tool list gracefully."""
        handler = self._make_handler()

        await self._get(handler, {})

        assert handler.json_response.call_args[0][0]["tools"] == {}

    @pytest.mark.asyncio
    async def test_get_evaluator_error_fails_open(self, validated_identity):
        """An evaluator failure is a 503, never an unfiltered catalog."""
        handler = self._make_handler()
        handler.evaluator.filter_resources.side_effect = RuntimeError("Evaluator crashed")

        with pytest.raises(web.HTTPServiceUnavailable):
            await self._get(handler, {"tool_a": "path.a", "tool_b": "path.b"})

        handler.json_response.assert_not_called()
        handler.error.assert_not_called()

    @pytest.mark.asyncio
    async def test_tool_list_failed_evaluation(self, validated_identity) -> None:
        """A malformed result does not release the catalog either."""
        handler = self._make_handler()
        handler.evaluator.filter_resources.side_effect = None
        handler.evaluator.filter_resources.return_value = SimpleNamespace()

        with pytest.raises(web.HTTPServiceUnavailable):
            await self._get(handler, {"tool_a": "path.a"})

        handler.json_response.assert_not_called()

    @pytest.mark.asyncio
    async def test_get_anonymous_is_unauthorized(self) -> None:
        """A request without Navigator evidence is 401, not a wrapped 400."""
        handler = self._make_handler()

        with pytest.raises(web.HTTPUnauthorized):
            await self._get(handler, {"tool_a": "path.a"})

        handler.error.assert_not_called()

    @pytest.mark.asyncio
    async def test_get_delegated_without_read_is_forbidden(self, validated_identity) -> None:
        """A delegated token needs read to list tools."""
        handler = self._make_handler()
        handler.request = _request(handler.evaluator, scopes=["default"])

        with pytest.raises(web.HTTPForbidden):
            await self._get(handler, {"tool_a": "path.a"})

    @pytest.mark.asyncio
    async def test_get_deny_all_returns_empty(self, validated_identity):
        """allowed=[] means deny all; the catalog is not repopulated."""
        handler = self._make_handler(allowed_tools=[])

        await self._get(handler, {"tool_a": "path.a", "tool_b": "path.b"})

        assert handler.json_response.call_args[0][0]["tools"] == {}, "deny-all must return empty dict, not all tools"


class TestToolListHostEntries:
    """Pins ``ToolList.get`` behaviour on dev (F7): host/walk entries are never listed, built-ins are."""

    @pytest.mark.asyncio
    async def test_host_and_walk_entries_are_not_listed(self, validated_identity):
        handler = TestToolListPBAC()._make_handler()
        resolver = _fake_resolver(
            {"tool_a": "path.a"},
            host={"acme_declared": ("plugins.tools.a.A", "host"), "acme_walked": (None, "walk")},
        )
        with patch("parrot.handlers.bots.get_toolkit_resolver", return_value=resolver):
            await handler.get()

        tools = handler.json_response.call_args[0][0]["tools"]
        assert set(tools) == {"tool_a"}
        assert tools["tool_a"] == {"tool_name": "tool_a", "module_path": "path.a"}

    @pytest.mark.asyncio
    async def test_builtin_entries_are_listed_from_their_class(self, validated_identity):
        from parrot.tools.resolver import ToolkitEntry

        class Fake:
            name = "wiki_tool"
            __doc__ = "A wiki."

        handler = TestToolListPBAC()._make_handler()
        resolver = MagicMock()
        resolver.entries.return_value = [ToolkitEntry(slug="wiki", dotted_path=None, source="builtin")]
        resolver.resolve.return_value = Fake
        with patch("parrot.handlers.bots.get_toolkit_resolver", return_value=resolver):
            await handler.get()

        tools = handler.json_response.call_args[0][0]["tools"]
        assert tools["wiki"]["tool_name"] == "wiki_tool"
        assert tools["wiki"]["module_path"].endswith("Fake")
        assert tools["wiki"]["description"] == "A wiki."
