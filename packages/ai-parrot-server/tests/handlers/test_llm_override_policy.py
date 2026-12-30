"""FEAT-956 TASK-6008 — who may override a bot's provider/model over HTTP.

Covers the policy helpers in ``parrot.handlers.client_input``, their wiring in
``AgentTalk`` and ``ChatHandler``, the ``AbstractBot.allow_custom_llm`` opt-in, and
the ``sanitize_search_params`` wiring of both handlers.
"""

from __future__ import annotations

import inspect
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from types import MethodType, SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from parrot.auth.permission import build_principal_context
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_session.conf import SESSION_OBJECT

from ..conftest import identify, navigator_pdp

client_input = pytest.importorskip("parrot.handlers.client_input")
scope_module = pytest.importorskip("parrot.handlers.scope")

_HANDLERS = Path(__file__).resolve().parents[2] / "src" / "parrot" / "handlers"
_SECRET_LLM = "openai:secret-model-name"


class _Resolver:
    """Scope resolver double that counts calls and can fail."""

    def __init__(self, *, superuser: Any = False, error: Exception | None = None) -> None:
        self.superuser = superuser
        self.error = error
        self.calls = 0

    async def resolve(self, request: Any) -> Any:
        """Return a fixed scope, or raise the configured error."""
        self.calls += 1
        if self.error is not None:
            raise self.error
        return scope_module.RequestScope(user_id="user-1", tenant=None, groups=frozenset(), is_superuser=self.superuser)


def _post(view: type) -> Any:
    """Return the view's ``post`` without its authentication decorators."""
    return inspect.unwrap(view.post)


def _request(resolver: Any = None) -> SimpleNamespace:
    """Build the narrow request double the policy helpers need."""
    app: dict[str, Any] = {}
    if resolver is not None:
        app["scope_resolver"] = resolver
    return SimpleNamespace(app=app)


def _bot(allow: Any = False) -> SimpleNamespace:
    return SimpleNamespace(name="bot-1", allow_custom_llm=allow)


# --------------------------------------------------------------------------- helpers


def test_override_keys_cover_provider_model_and_client_config() -> None:
    assert client_input.LLM_OVERRIDE_KEYS == ("llm", "model", "llm_config")


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({}, False),
        ({"query": "hi", "temperature": 0.1}, False),
        ({"llm": None, "model": None}, False),
        ({"llm": "openai"}, True),
        ({"model": "gpt"}, True),
        ({"llm_config": {"temperature": 2}}, True),
    ],
)
def test_has_llm_override(data: dict[str, Any], expected: bool) -> None:
    assert client_input.has_llm_override(data) is expected


@pytest.mark.asyncio
async def test_opted_in_bot_allows_override_without_resolving_scope() -> None:
    resolver = _Resolver(superuser=False)
    assert await client_input.llm_override_allowed(_request(resolver), _bot(True)) is True
    assert resolver.calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(("superuser", "expected"), [(True, True), (False, False), ("yes", False), (1, False)])
async def test_superuser_flag_must_be_exactly_true(superuser: Any, expected: bool) -> None:
    resolver = _Resolver(superuser=superuser)
    assert await client_input.llm_override_allowed(_request(resolver), _bot()) is expected
    assert resolver.calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("allow", ["true", 1, None, MagicMock()])
async def test_opt_in_flag_must_be_exactly_true(allow: Any) -> None:
    """A truthy non-bool flag (a YAML string, a MagicMock attribute) is not an opt-in."""
    assert await client_input.llm_override_allowed(_request(_Resolver()), _bot(allow)) is False


@pytest.mark.asyncio
async def test_bot_without_the_attribute_is_not_opted_in() -> None:
    assert await client_input.llm_override_allowed(_request(_Resolver()), object()) is False


@pytest.mark.asyncio
async def test_failing_resolver_never_grants_the_override() -> None:
    resolver = _Resolver(error=RuntimeError("backend down"))
    assert await client_input.llm_override_allowed(_request(resolver), _bot()) is False


@pytest.mark.asyncio
async def test_resolver_http_error_propagates() -> None:
    resolver = _Resolver(error=web.HTTPForbidden(reason="denied"))
    with pytest.raises(web.HTTPForbidden):
        await client_input.llm_override_allowed(_request(resolver), _bot())


@pytest.mark.asyncio
@pytest.mark.parametrize(("flag", "expected"), [(True, True), (False, False), ("true", False), (None, False)])
async def test_default_session_resolver_reads_the_superuser_flag(monkeypatch, flag: Any, expected: bool) -> None:
    """No host resolver installed: the real SessionScopeResolver decides."""
    session = {scope_module.AUTH_SESSION_OBJECT: {"superuser": flag, "user_id": "user-1"}}
    monkeypatch.setattr(scope_module, "get_session", AsyncMock(return_value=session))
    monkeypatch.setattr(scope_module, "resolve_user_id", lambda request, sess: "user-1")
    assert await client_input.llm_override_allowed(_request(), _bot()) is expected


def test_drop_llm_override_removes_keys_and_never_logs_values(caplog) -> None:
    data = {"query": "hi", "llm": _SECRET_LLM, "model": None, "llm_config": {"api_key": "sk-leak"}}
    with caplog.at_level(logging.WARNING, logger=client_input.logger.name):
        client_input.drop_llm_override(data, "bot-1")
    assert data == {"query": "hi"}
    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert "llm, llm_config" in message and "bot-1" in message
    assert _SECRET_LLM not in message and "sk-leak" not in message


def test_drop_llm_override_is_silent_when_nothing_was_set(caplog) -> None:
    data = {"query": "hi", "model": None}
    with caplog.at_level(logging.WARNING, logger=client_input.logger.name):
        client_input.drop_llm_override(data, "bot-1")
    assert data == {"query": "hi"}
    assert not caplog.records


@pytest.mark.asyncio
async def test_restrict_drops_everything_for_a_plain_user() -> None:
    data = {"query": "hi", "llm": _SECRET_LLM, "model": "m", "llm_config": {"x": 1}, "temperature": 0.2}
    await client_input.restrict_llm_override(_request(_Resolver()), _bot(), data)
    assert data == {"query": "hi", "temperature": 0.2}


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["superuser", "opt-in"])
async def test_restrict_keeps_the_override_when_allowed(who: str) -> None:
    data = {"query": "hi", "llm": _SECRET_LLM, "model": "m", "llm_config": {"x": 1}}
    resolver = _Resolver(superuser=who == "superuser")
    await client_input.restrict_llm_override(_request(resolver), _bot(who == "opt-in"), data)
    assert data == {"query": "hi", "llm": _SECRET_LLM, "model": "m", "llm_config": {"x": 1}}


@pytest.mark.asyncio
async def test_restrict_costs_nothing_without_an_override() -> None:
    resolver = _Resolver()
    data = {"query": "hi"}
    await client_input.restrict_llm_override(_request(resolver), _bot(), data)
    assert data == {"query": "hi"}
    assert resolver.calls == 0


# --------------------------------------------------------------------------- AbstractBot flag


def _flag_from_init(cls: type, **kwargs: Any) -> Any:
    """Run only the FEAT-956 statement of ``AbstractBot.__init__`` against ``cls``."""
    import ast
    import textwrap

    source = (Path(__file__).resolve().parents[3] / "ai-parrot" / "src" / "parrot" / "bots" / "abstract.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Attribute)
            and node.target.attr == "allow_custom_llm"
        ):
            statement = textwrap.dedent(ast.get_source_segment(source, node) or "")
            instance = cls()
            exec(statement, {}, {"self": instance, "kwargs": kwargs})  # noqa: S102 - our own source line
            return instance.allow_custom_llm
    raise AssertionError("AbstractBot.__init__ does not set allow_custom_llm")


def test_bot_flag_defaults_to_false_and_accepts_only_true() -> None:
    class _Plain:
        pass

    class _OptedIn:
        allow_custom_llm = True

    assert _flag_from_init(_Plain) is False
    assert _flag_from_init(_Plain, allow_custom_llm=True) is True
    assert _flag_from_init(_Plain, allow_custom_llm="true") is False
    assert _flag_from_init(_OptedIn) is True
    assert _flag_from_init(_OptedIn, allow_custom_llm=False) is False


# --------------------------------------------------------------------------- AgentTalk wiring


def test_agenttalk_restricts_before_it_reads_the_llm() -> None:
    source = (_HANDLERS / "agent.py").read_text(encoding="utf-8")
    restrict = source.index("await restrict_llm_override(self.request, agent, data)")
    pop = source.index('llm = data.pop("llm", None)')
    assert restrict < pop
    assert source.count('data.pop("llm"') == 1
    # Nothing between the restriction and the first ask() may re-read the raw payload keys.
    assert 'data.get("llm")' not in source and 'data["llm"]' not in source


def _agenttalk(data: dict[str, Any]) -> tuple[Any, Any]:
    agent_module = pytest.importorskip("parrot.handlers.agent")
    handler = SimpleNamespace(
        request=SimpleNamespace(match_info={}, app={}),
        logger=MagicMock(),
        query_parameters=lambda request: {},
        _check_pbac_agent_access=AsyncMock(return_value=None),
        _turn_context=build_principal_context("user-1", channel="http", tenant_id="acme"),
        handle_upload=AsyncMock(return_value=({}, data)),
        _get_user_session=AsyncMock(side_effect=_ReachedIdentity()),
    )
    handler._post_admitted = MethodType(agent_module.AgentTalk._post_admitted, handler)
    return agent_module, handler


class _ReachedIdentity(Exception):
    """Raised by the stub right after AgentTalk.post sanitized the payload."""


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad",
    [
        {"search_kwargs": {"metadata_filters": {"a'; DROP": 1}}},
        {"search_kwargs": {"metadata_filters": {"a": "x' OR '1'='1"}}},
        {"search_kwargs": "not-a-dict"},
        {"limit": "0"},
        {"score_threshold": "nan"},
        {"ensemble_config": {"final_limit": -1}},
    ],
)
async def test_agenttalk_post_rejects_unsafe_search_arguments(bad: dict[str, Any]) -> None:
    agent_module, handler = _agenttalk({"query": "hi", **bad})
    with pytest.raises(web.HTTPBadRequest):
        await _post(agent_module.AgentTalk)(handler)
    handler._get_user_session.assert_not_awaited()


@pytest.mark.asyncio
async def test_agenttalk_post_normalizes_search_arguments_before_anything_else() -> None:
    data = {
        "query": "hi",
        "limit": "5000",
        "score_threshold": None,
        "search_kwargs": {"k": 7, "table": "other.table", "metadata_filters": {"kind": "a"}},
    }
    agent_module, handler = _agenttalk(data)
    with pytest.raises(_ReachedIdentity):
        await _post(agent_module.AgentTalk)(handler)
    assert data == {"query": "hi", "limit": 100, "search_kwargs": {"k": 7, "metadata_filters": {"kind": "a"}}}


# --------------------------------------------------------------------------- ChatHandler wiring


class _ChatBot:
    """Chatbot double: records the session and ask arguments."""

    def __init__(self, allow: Any = False) -> None:
        self.name = "bot-1"
        self.allow_custom_llm = allow
        self.session_kwargs: dict[str, Any] = {}
        self.ask_kwargs: dict[str, Any] = {}

    @asynccontextmanager
    async def session(self, **kwargs: Any):
        self.session_kwargs = kwargs
        yield self

    async def ask(self, **kwargs: Any) -> dict[str, Any]:
        self.ask_kwargs = kwargs
        return {"answer": "ok"}


def _chat(
    monkeypatch,
    data: dict[str, Any],
    *,
    qs: dict[str, Any],
    superuser: bool,
    bot: _ChatBot,
    method_name: str | None = None,
    override_resolver: Any = None,
) -> tuple[Any, Any]:
    """Build a ``ChatHandler`` behind the real chat gate: validated session, granting PDP.

    Authorization reads the caller from the session through the default scope resolver.
    ``handler.override_scope_lookups`` records only the resolver lookups of the override policy.
    """
    chat_module = pytest.importorskip("parrot.handlers.chat")
    monkeypatch.setattr(chat_module, "studio_scope_kwargs", AsyncMock(return_value={}))
    real_lookup = client_input.get_scope_resolver
    lookups = MagicMock(side_effect=lambda app_: override_resolver or real_lookup(app_))
    monkeypatch.setattr(client_input, "get_scope_resolver", lookups)
    app = web.Application()
    app["bot_manager"] = SimpleNamespace(get_user_bot=AsyncMock(return_value=None), get_bot=AsyncMock(return_value=bot))
    app["abac"] = navigator_pdp()
    request = make_mocked_request(
        "POST",
        "/api/v1/chat/bot-1",
        app=app,
        match_info={"chatbot_name": "bot-1", "method_name": method_name},
    )
    identify(request, "user-1", superuser=superuser)
    request.session = request[SESSION_OBJECT]
    handler = chat_module.ChatHandler(request)
    handler.logger = MagicMock()
    handler.query_parameters = lambda req: qs
    handler.handle_upload = AsyncMock(return_value=({}, data))
    handler.error = MagicMock(side_effect=AssertionError("ChatHandler.error called"))
    handler.override_scope_lookups = lookups
    return chat_module, handler


_OVERRIDE = {"llm": _SECRET_LLM, "model": "other-model", "llm_config": {"temperature": 2}}


@pytest.mark.asyncio
@pytest.mark.parametrize("qs", [{"llm": "1"}, {}])
async def test_chat_plain_user_cannot_switch_provider_or_model(monkeypatch, qs: dict[str, Any]) -> None:
    bot = _ChatBot()
    chat_module, handler = _chat(monkeypatch, {"query": "hi", **_OVERRIDE}, qs=qs, superuser=False, bot=bot)
    response = await _post(chat_module.ChatHandler)(handler)
    assert response.status == 200
    assert bot.session_kwargs["llm"] is None
    assert bot.ask_kwargs["llm"] is None and bot.ask_kwargs["model"] is None
    assert "llm_config" not in bot.ask_kwargs
    assert _SECRET_LLM not in repr(bot.ask_kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize(("superuser", "allow"), [(True, False), (False, True)])
async def test_chat_superuser_or_opted_in_bot_keeps_the_override(monkeypatch, superuser: bool, allow: bool) -> None:
    bot = _ChatBot(allow)
    chat_module, handler = _chat(
        monkeypatch, {"query": "hi", **_OVERRIDE}, qs={"llm": "1"}, superuser=superuser, bot=bot
    )
    response = await _post(chat_module.ChatHandler)(handler)
    assert response.status == 200
    assert bot.session_kwargs["llm"] == _SECRET_LLM
    assert bot.ask_kwargs["llm"] == _SECRET_LLM
    assert bot.ask_kwargs["model"] == "other-model"
    assert bot.ask_kwargs["llm_config"] == {"temperature": 2}


@pytest.mark.asyncio
async def test_chat_without_override_does_not_resolve_scope(monkeypatch) -> None:
    bot = _ChatBot()
    chat_module, handler = _chat(monkeypatch, {"query": "hi"}, qs={}, superuser=False, bot=bot)
    response = await _post(chat_module.ChatHandler)(handler)
    assert response.status == 200
    handler.override_scope_lookups.assert_not_called()
    assert bot.ask_kwargs["question"] == "hi"


@pytest.mark.asyncio
async def test_chat_post_rejects_unsafe_search_arguments(monkeypatch) -> None:
    bot = _ChatBot()
    data = {"query": "hi", "search_kwargs": {"metadata_filters": {"a": "x' OR '1'='1"}}}
    chat_module, handler = _chat(monkeypatch, data, qs={}, superuser=False, bot=bot)
    with pytest.raises(web.HTTPBadRequest):
        await _post(chat_module.ChatHandler)(handler)
    assert bot.ask_kwargs == {}


@pytest.mark.asyncio
async def test_chat_post_forwards_only_sanitized_search_arguments(monkeypatch) -> None:
    bot = _ChatBot()
    data = {"query": "hi", "limit": "5000", "search_kwargs": {"k": 3, "table": "other.table"}}
    chat_module, handler = _chat(monkeypatch, data, qs={}, superuser=False, bot=bot)
    response = await _post(chat_module.ChatHandler)(handler)
    assert response.status == 200
    assert bot.ask_kwargs["limit"] == 100
    assert bot.ask_kwargs["search_kwargs"] == {"k": 3}


@pytest.mark.asyncio
async def test_chat_method_invocation_of_ask_cannot_carry_an_override(monkeypatch) -> None:
    """``ask`` is reachable through ``method_name``: the override must be gone there too."""
    bot = _ChatBot()
    data = {"question": "hi", **_OVERRIDE}
    chat_module, handler = _chat(monkeypatch, data, qs={}, superuser=False, bot=bot, method_name="ask")
    response = await _post(chat_module.ChatHandler)(handler)
    assert response.status == 200
    assert bot.ask_kwargs == {"question": "hi"}


@pytest.mark.asyncio
async def test_chat_method_invocation_keeps_the_override_for_a_superuser(monkeypatch) -> None:
    bot = _ChatBot()
    data = {"question": "hi", **_OVERRIDE}
    chat_module, handler = _chat(monkeypatch, data, qs={}, superuser=True, bot=bot, method_name="ask")
    await _post(chat_module.ChatHandler)(handler)
    assert bot.ask_kwargs == {"question": "hi", **_OVERRIDE}


@pytest.mark.asyncio
async def test_chat_failing_resolver_drops_the_override_with_one_warning(monkeypatch, caplog) -> None:
    bot = _ChatBot()
    resolver = _Resolver(error=RuntimeError("backend down"))
    chat_module, handler = _chat(
        monkeypatch,
        {"query": "hi", **_OVERRIDE},
        qs={"llm": "1"},
        superuser=True,
        bot=bot,
        override_resolver=resolver,
    )
    with caplog.at_level(logging.WARNING, logger=client_input.logger.name):
        response = await _post(chat_module.ChatHandler)(handler)
    assert response.status == 200
    assert bot.session_kwargs["llm"] is None
    assert bot.ask_kwargs["llm"] is None and bot.ask_kwargs["model"] is None
    assert "llm_config" not in bot.ask_kwargs
    warnings = [r.getMessage() for r in caplog.records if r.name == client_input.logger.name]
    assert len(warnings) == 1
    assert _SECRET_LLM not in warnings[0]
    assert resolver.calls == 1
    handler.logger.warning.assert_not_called()


@pytest.mark.asyncio
async def test_chat_llm_flag_in_query_without_llm_in_body_is_not_an_error(monkeypatch) -> None:
    bot = _ChatBot()
    chat_module, handler = _chat(monkeypatch, {"query": "hi"}, qs={"llm": "1"}, superuser=False, bot=bot)
    response = await _post(chat_module.ChatHandler)(handler)
    assert response.status == 200
    assert bot.ask_kwargs["llm"] is None


def test_agenttalk_restricts_before_the_method_branch() -> None:
    """Agent methods are reached through ``_execute_agent_method``; the restriction precedes it."""
    source = (_HANDLERS / "agent.py").read_text(encoding="utf-8")
    body = source[source.index("async def _post_with_agent(") :]
    restrict = body.index("await restrict_llm_override(self.request, agent, data)")
    assert restrict < body.index("return await self._execute_agent_method(")
