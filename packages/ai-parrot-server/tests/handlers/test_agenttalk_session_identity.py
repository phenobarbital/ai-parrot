"""FEAT-975 M6/M8 — AgentTalk identity seam and the dispatcher guard of both handlers."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.abac import pdp as pdp_module
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT

from parrot.auth.pbac import setup_pbac
from parrot.auth.permission import PermissionContext, UserSession
from parrot.bots.abstract import AbstractBot
from parrot.handlers.chat import ChatHandler

from ..conftest import host_method, identify, navigator_pdp
from .test_agenttalk_sse_stream import _post_handler, agent_module
from .test_request_tenant_binding import _chat_handler, _unwrap

AgentTalk = agent_module.AgentTalk
CLIENT_IDENTITY = {"session": {"user_id": "1", "metadata": {"groups": ["rb_editors"]}}}
SESSION_KWARGS = {"request", "app", "user_id", "session_id", "authorized_identity", "llm"}

POLICY = """\
version: "1.0"
defaults:
  effect: deny
policies:
  - name: allow_rb_editors
    effect: allow
    resources: ["agent:alpha"]
    actions: ["agent:chat"]
    subjects:
      groups: ["rb_editors"]
    priority: 1
"""


def _identity(groups=("rb_editors",)) -> PermissionContext:
    return PermissionContext(
        session=UserSession(user_id="42", tenant_id="t", roles=frozenset(), metadata={"groups": list(groups)})
    )


def _record_session(bot: Any) -> list:
    """Replace ``bot.session`` with a context manager that stores the kwargs of every call."""
    calls: list = []

    @asynccontextmanager
    async def session(*args: Any, **kwargs: Any):
        calls.append(kwargs)
        yield bot

    bot.session = session
    return calls


def _payload(stream: bool) -> dict:
    payload: dict[str, Any] = {"query": "q"}
    if stream:
        payload["stream"] = True
    return payload


def _authorized_chat_handler(method_name: str):
    """``_chat_handler`` behind the real chat gate: a validated session and a granting PDP."""
    handler, bot, request = _chat_handler(method_name=method_name)
    del handler._check_pbac_chatbot_access
    identify(request, "u-test")
    request.session = request[SESSION_OBJECT]
    request.app["abac"] = navigator_pdp()
    return handler, bot, request


STREAMING = pytest.mark.parametrize("stream", [False, True], ids=["sync", "stream"])


async def _drive(monkeypatch, payload: dict, *, handler_cls: Any = None, stream: bool = False):
    accept = "text/event-stream" if stream else ""
    handler, bot = _post_handler(monkeypatch, payload, accept=accept)
    if handler_cls is not None:
        handler.__class__ = handler_cls
    calls = _record_session(bot)
    await handler.post()
    return handler, bot, calls


# ---------------------------------------------------------------------------
# M6 — the seam
# ---------------------------------------------------------------------------


@STREAMING
async def test_default_hook_passes_none(monkeypatch, stream):
    _, _, calls = await _drive(monkeypatch, _payload(stream), stream=stream)
    assert len(calls) == 1
    assert "authorized_identity" in calls[0] and calls[0]["authorized_identity"] is None


@STREAMING
async def test_subclass_hook_identity_reaches_session(monkeypatch, stream):
    pc = _identity()

    class HostTalk(AgentTalk):
        async def _session_identity(self):
            return pc

    _, _, calls = await _drive(monkeypatch, _payload(stream), handler_cls=HostTalk, stream=stream)
    assert calls[0]["authorized_identity"] is pc


@STREAMING
async def test_body_identity_ignored(monkeypatch, stream):
    payload = {**_payload(stream), "authorized_identity": CLIENT_IDENTITY}
    _, _, calls = await _drive(monkeypatch, payload, stream=stream)
    assert calls[0]["authorized_identity"] is None


# ---------------------------------------------------------------------------
# FEAT-1058 — StreamHandler and BotConfigTestHandler session-entry hooks
# ---------------------------------------------------------------------------


def _stream_bot_session_setup(identity: Any):
    """Build a StreamHandler instance with a recording bot session and a fixed hook result."""
    from parrot.handlers.stream import StreamHandler

    handler = StreamHandler()
    calls: list = []

    @asynccontextmanager
    async def session(**kwargs: Any):
        calls.append(kwargs)
        yield MagicMock(name="bot")

    bot = MagicMock()
    bot.session = session
    context = SimpleNamespace(
        connection=SimpleNamespace(bot=bot, identity=_identity()),
        ask_kwargs={"user_id": "u1"},
        session_id="s1",
    )
    request = make_mocked_request("POST", "/api/v1/agents/stream/sse/offline")
    handler._session_identity = AsyncMock(return_value=identity)
    return handler, request, context, calls


async def test_stream_handler_default_hook_passes_none():
    """StreamHandler._bot_session forwards the default (None) trusted identity."""
    from parrot.handlers.stream import StreamHandler

    handler, request, context, calls = _stream_bot_session_setup(None)
    handler._session_identity = StreamHandler._session_identity.__get__(handler, StreamHandler)
    async with handler._bot_session(request, context):
        pass
    assert len(calls) == 1
    assert calls[0]["authorized_identity"] is None


async def test_stream_handler_override_identity_reaches_session():
    """A host override of the stream hook reaches authorized_identity."""
    pc = _identity()
    handler, request, context, calls = _stream_bot_session_setup(pc)
    async with handler._bot_session(request, context):
        pass
    assert calls[0]["authorized_identity"] is pc


async def test_stream_handler_denial_precedes_output():
    """A session denial maps to HTTP 403 before any stream bytes are prepared."""
    from parrot.handlers.stream import StreamHandler

    handler, request, context, _ = _stream_bot_session_setup(None)

    @asynccontextmanager
    async def denying_session(**kwargs: Any):
        raise web.HTTPUnauthorized(reason="denied")
        yield  # pragma: no cover - unreachable

    context.connection.bot.session = denying_session
    with pytest.raises(web.HTTPForbidden):
        async with handler._bot_session(request, context):
            pass


def _test_handler(monkeypatch, identity: Any):
    """Build a BotConfigTestHandler with a recording agent session and a fixed hook result."""
    from parrot.handlers.testing_handler import BotConfigTestHandler

    handler = BotConfigTestHandler.__new__(BotConfigTestHandler)
    handler.logger = MagicMock()
    calls: list = []

    @asynccontextmanager
    async def session(**kwargs: Any):
        calls.append(kwargs)
        yield bot

    bot = MagicMock()
    bot.name = "test-agent-tmp"
    bot.session = session
    bot.ask = AsyncMock(return_value=SimpleNamespace(content="ok", metadata={}))

    manager = MagicMock()
    manager._bots = {"test-agent-tmp": bot}

    user_session = {"_test_agent_alpha": "test-agent-tmp"}
    request = SimpleNamespace(
        match_info={"agent_name": "alpha"},
        app={"bot_manager": manager},
        json=AsyncMock(return_value={"query": "hi", "authorized_identity": CLIENT_IDENTITY}),
        session=user_session,
    )
    handler._request = request
    handler._session_identity = AsyncMock(return_value=identity)
    return handler, calls


async def test_testing_handler_default_hook_passes_none(monkeypatch):
    """BotConfigTestHandler.post forwards the default (None) trusted identity."""
    from parrot.handlers.testing_handler import BotConfigTestHandler

    handler, calls = _test_handler(monkeypatch, None)
    handler._session_identity = BotConfigTestHandler._session_identity.__get__(handler, BotConfigTestHandler)
    response = await BotConfigTestHandler.post.__wrapped__(handler)
    assert response.status == 200
    assert len(calls) == 1
    assert calls[0]["authorized_identity"] is None


async def test_testing_handler_override_identity_reaches_session(monkeypatch):
    """A host override of the test-handler hook reaches authorized_identity."""
    from parrot.handlers.testing_handler import BotConfigTestHandler

    pc = _identity()
    handler, calls = _test_handler(monkeypatch, pc)
    response = await BotConfigTestHandler.post.__wrapped__(handler)
    assert response.status == 200
    assert calls[0]["authorized_identity"] is pc


@pytest.mark.parametrize(
    ("session_groups", "hook_groups", "expected"),
    [
        (["rb_editors"], None, "runs"),
        (["rb_editors"], ("viewers",), "bot_session_denies"),
        (["viewers"], ("rb_editors",), "route_denies"),
    ],
    ids=["no-hook", "host-identity-denied", "host-identity-cannot-override-route"],
)
async def test_agenttalk_identity_reaches_real_pdp(monkeypatch, tmp_path, session_groups, hook_groups, expected):
    """The join: ``bot.session`` evaluates the host identity on the real PDP, after the route's own gate."""
    (tmp_path / "agent.yaml").write_text(POLICY, encoding="utf-8")
    monkeypatch.setattr(pdp_module, "AuditLog", MagicMock)
    app = web.Application()
    pdp, _, _ = setup_pbac(app, policy_dir=str(tmp_path))
    assert pdp is not None

    class HostTalk(AgentTalk):
        async def _session_identity(self):
            return _identity(hook_groups)

    handler, bot = _post_handler(monkeypatch, {"query": "q"})
    bot.name = "alpha"
    bot.logger = logging.getLogger("test-real-session")
    bot._semaphore = asyncio.Semaphore(1)
    bot.session = AbstractBot.session.__get__(bot, type(bot))
    request = make_mocked_request(
        "POST", "/api/v1/agents/chat/alpha", app=app, headers={"Accept": ""}, match_info={"agent_id": "alpha"}
    )
    identify(request, "sess", groups=session_groups)
    handler._request = request
    # The real route gate, not the offline one installed by ``_post_handler``.
    del handler._check_pbac_agent_access
    if hook_groups:
        handler.__class__ = HostTalk

    if expected == "bot_session_denies":
        with pytest.raises(web.HTTPUnauthorized):
            await handler.post()
        bot.ask.assert_not_awaited()
        return
    response = await handler.post()
    if expected == "route_denies":
        assert response.status == 403
        bot.ask.assert_not_awaited()
    else:
        bot.ask.assert_awaited()


# ---------------------------------------------------------------------------
# M8 — dispatcher guard
# ---------------------------------------------------------------------------


def _check_methods_refuse_session() -> None:
    bot = MagicMock()
    bot.session = lambda **kwargs: None
    talk = AgentTalk.__new__(AgentTalk)
    with pytest.raises(AttributeError):
        talk._check_methods(bot, "session")
    chat = ChatHandler.__new__(ChatHandler)
    with pytest.raises(AttributeError):
        chat._check_methods(bot, "session")


@pytest.mark.parametrize("handler_kind", ["agenttalk", "chat"])
async def test_dispatch_refuses_session(monkeypatch, handler_kind):
    _check_methods_refuse_session()
    body = {"query": "q", "x": 1, "authorized_identity": CLIENT_IDENTITY}
    if handler_kind == "agenttalk":
        handler, bot = _post_handler(monkeypatch, {})
        calls = _record_session(bot)
        # direct path: no outer call at all
        response = await handler._execute_agent_method(
            bot, "session", data=dict(body), attachments={}, use_background=False
        )
        assert response.status == 400
        assert calls == []
        # through post(): method_name from the body, then from the query
        for source in ("body", "query"):
            handler, bot = _post_handler(monkeypatch, {"query": "q", "x": 1, "authorized_identity": CLIENT_IDENTITY,
                                                       **({"method_name": "session"} if source == "body" else {})})
            if source == "query":
                handler.query_parameters = lambda request: {"method_name": "session"}
            calls = _record_session(bot)
            await handler.post()
            assert len(calls) == 1  # the outer call only
            assert set(calls[0]) <= SESSION_KWARGS and calls[0]["authorized_identity"] is None
            assert "x" not in calls[0]
    else:
        handler, bot, request = _authorized_chat_handler("session")
        calls = _record_session(bot)
        request.json = AsyncMock(return_value=body)
        with contextlib.suppress(web.HTTPException):  # status is not part of the contract here
            await _unwrap(ChatHandler.post)(handler)
        assert len(calls) == 1
        assert "x" not in calls[0] and "authorized_identity" not in calls[0]


class _Part:
    """Stand-in for a multipart file part."""


async def _record_method(sink: list):
    async def record(
        authorized_identity: Any = "DEFAULT",
        persist_turn: Any = "DEFAULT",
        permission_context: Any = "DEFAULT",
        tenant: Any = "DEFAULT",
        tenant_id: Any = "DEFAULT",
        user_id: Any = "DEFAULT",
        **kwargs: Any,
    ) -> dict:
        assert (permission_context, tenant, tenant_id, user_id) == ("DEFAULT",) * 4
        sink.append({"authorized_identity": authorized_identity, "persist_turn": persist_turn, **kwargs})
        return {"ok": True}

    return record


@pytest.mark.parametrize("handler_kind", ["agenttalk", "chat"])
@pytest.mark.parametrize("value", [CLIENT_IDENTITY, None], ids=["object", "null"])
async def test_dispatch_strips_authorized_identity(monkeypatch, caplog, handler_kind, value):
    sink: list = []
    record = await _record_method(sink)
    body = {"x": 1, "authorized_identity": value}
    if handler_kind == "agenttalk":
        handler, bot = _post_handler(monkeypatch, {"query": "q", "method_name": "record", **body})
        host_method(bot, "record", record)
        await handler.post()
        warnings = [call.args[0] % call.args[1:] for call in handler.logger.warning.call_args_list]
        assert any("authorized_identity" in w for w in warnings)
    else:
        handler, bot, request = _authorized_chat_handler("record")
        host_method(bot, "record", record)
        request.json = AsyncMock(return_value={"query": "q", **body})
        with caplog.at_level(logging.WARNING):
            await _unwrap(ChatHandler.post)(handler)
        assert "Ignoring client-supplied 'authorized_identity'" in caplog.text
    assert sink, "the method was reached"
    assert sink[-1]["authorized_identity"] == "DEFAULT"  # it sees its own default
    assert sink[-1]["x"] == 1


@pytest.mark.parametrize(
    "key", ["authorized_identity", "persist_turn", "permission_context", "tenant", "tenant_id", "user_id"]
)
@pytest.mark.parametrize("handler_kind", ["agenttalk", "chat"])
async def test_dispatch_strips_authorized_identity_attachment(monkeypatch, caplog, handler_kind, key):
    sink: list = []
    record = await _record_method(sink)
    attachments = {key: [_Part()]}
    if handler_kind == "agenttalk":
        handler, bot = _post_handler(monkeypatch, {})
        host_method(bot, "record", record)
        handler.handle_upload = AsyncMock(return_value=(attachments, {"query": "q", "method_name": "record"}))
        await handler.post()
        warnings = [call.args[0] % call.args[1:] for call in handler.logger.warning.call_args_list]
        assert any(f"'{key}'" in w for w in warnings)
    else:
        handler, bot, request = _authorized_chat_handler("record")
        host_method(bot, "record", record)
        handler.handle_upload = AsyncMock(return_value=(attachments, {"query": "q"}))
        with caplog.at_level(logging.WARNING):
            await _unwrap(ChatHandler.post)(handler)
        if key in {"authorized_identity", "persist_turn"}:
            assert f"Ignoring client-supplied '{key}'" in caplog.text
    assert sink, "the method was reached"
    assert sink[-1]["authorized_identity"] == "DEFAULT"
    assert sink[-1]["persist_turn"] == "DEFAULT"  # a named parameter: the attachment must not reach it
