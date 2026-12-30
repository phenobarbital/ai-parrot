"""Navigator policy checks at the HTTP entry points for analysts and web resumes."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from parrot.handlers.agents import data
from parrot.handlers.deeplink import DeepLinkResumeHandler
from parrot.outputs.a2ui.deeplink import DeepLinkService
from parrot.tools import tool
from parrot.tools.manager import ToolManager

from ..conftest import identify, navigator_middleware, navigator_pdp
from ..test_deeplink_resume_web import FakeRedis, _action_envelope


@pytest.mark.parametrize("case", ["chat", "alias", "registered", "managed", "race", "allowed"])
async def test_analyst_registration(aiohttp_client: Any, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    """Only configure grants allow a new registration, including after a concurrent insert."""
    app = web.Application(middlewares=[navigator_middleware("owner")])
    resource = "agent:demo" if case == "alias" else "agent:*"
    app["abac"] = navigator_pdp([(resource, "agent:chat" if case == "chat" else "agent:configure")])
    manager = MagicMock()
    bots = {"key": object()} if case == "managed" else {}
    manager.get_bots.return_value = bots
    app["bot_manager"] = manager
    registry = MagicMock()
    registry.has.return_value = case == "registered"
    monkeypatch.setattr(data, "agent_registry", registry)
    constructor = MagicMock()
    constructor.return_value.configure = AsyncMock()
    if case == "race":
        constructor.return_value.configure.side_effect = lambda _: bots.update(key=object())
    monkeypatch.setattr(data, "PandasAgent", constructor)
    app.router.add_view("/analyst", data.DataAnalystHandler)
    client = await aiohttp_client(app)
    response = await client.post("/analyst", json={"name": "demo", "chatbot_id": "key"})
    if case == "allowed":
        assert response.status == 200
        registry.register_instance.assert_called_once_with(name="key", instance=constructor.return_value, replace=False)
        manager.add_agent.assert_called_once_with(constructor.return_value)
    else:
        assert response.status == (403 if case in {"alias", "chat"} else 409)
        registry.register_instance.assert_not_called()
        manager.add_agent.assert_not_called()
        if case != "race":
            constructor.assert_not_called()


@pytest.mark.parametrize("case", ["user", "tenant", "legacy", "channel", "revoked", "allowed", "tool"])
async def test_web_resume_binding(case: str) -> None:
    """Only the authenticated owner may spend a web token and invoke the agent."""
    service = DeepLinkService(FakeRedis())
    link = await service.mint(
        session_id="sess",
        user_id="owner",
        tenant_id=None if case == "legacy" else "acme",
        agent_id="demo",
        channel="telegram" if case == "channel" else "web",
        action_payload=_action_envelope(),
    )
    app = web.Application()
    app["abac"] = navigator_pdp([] if case == "revoked" else [("agent:demo", "agent:chat")])
    request = make_mocked_request("POST", f"/resume?token={link.token_id}", app=app)
    identify(request, "other" if case == "user" else "owner", tenant="other" if case == "tenant" else "acme")
    calls = []

    @tool
    def restricted() -> str:
        """Record an invocation that should be refused."""
        calls.append(True)
        return "unexpected"

    async def invoke(**kwargs: Any) -> str:
        """Simulate a provider returning text after swallowing a tool denial."""
        if case == "tool":
            manager = ToolManager()
            manager.register_tool(restricted)
            try:
                await manager.execute_tool("restricted", {})
            except web.HTTPForbidden:
                pass
        return "result"

    invoker = AsyncMock(side_effect=invoke)
    handler = DeepLinkResumeHandler(service, invoker)
    if case == "allowed":
        assert (await handler.resume(request)).status == 200
        assert (await handler.resume(request)).status == 410
        invoker.assert_awaited_once()
    else:
        with pytest.raises(web.HTTPForbidden):
            await handler.resume(request)
        if case != "tool":
            invoker.assert_not_awaited()
            assert (await service.peek(link.token_id)).user_id == "owner"
        assert not calls


async def test_web_deeplink_invoker_returns_json_serializable_text():
    """The resume route answers with JSON, so the invoker cannot return the AIMessage itself."""
    import json
    from types import SimpleNamespace

    from parrot.manager.manager import BotManager
    from parrot.models.responses import AIMessage

    reply = AIMessage(input="q", output="resumed text", model="m", provider="p", usage={})

    async def ask(**kwargs):
        return reply

    async def get_bot(name):
        return SimpleNamespace(ask=ask)

    result = await BotManager._a2ui_deeplink_invoker(
        SimpleNamespace(get_bot=get_bot), agent_name="a", query="q", session_id="s", user_id="u"
    )

    assert json.loads(json.dumps(result)) == "resumed text"
