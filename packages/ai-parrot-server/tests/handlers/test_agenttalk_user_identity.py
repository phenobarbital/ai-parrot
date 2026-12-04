"""FEAT-954 TASK-5997 — AgentTalk resolves user_id from the authenticated identity."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web

agent_module = pytest.importorskip("parrot.handlers.agent")
from parrot.handlers.scope import SCOPE_RESOLVER_APP_KEY, RequestScope  # noqa: E402

_WARNING = "Ignoring client-supplied user_id for agent request"


class _Request(dict):
    """Mapping-style request double carrying the attributes the handler reads."""

    def __init__(self, *, user: Any = None, app: dict | None = None, **items: Any) -> None:
        super().__init__(**items)
        self.user = user
        self.app = app if app is not None else {}
        # Non-empty so the handler does not fall through to navigator_session.get_session().
        self.session = {"created": True}


class _Resolver:
    """Scope resolver double that counts calls and may raise."""

    def __init__(self, *, is_superuser: bool = False, error: Exception | None = None) -> None:
        self.is_superuser = is_superuser
        self.error = error
        self.calls = 0

    async def resolve(self, request: Any) -> RequestScope:
        """Return a scope for the caller or raise the configured error."""
        self.calls += 1
        if self.error is not None:
            raise self.error
        return RequestScope(user_id="42", tenant=None, groups=frozenset(), is_superuser=self.is_superuser)


def _handler(resolver: Any = None, *, identity: Any = 42, **items: Any) -> Any:
    """Build an AgentTalk without running the view constructor."""
    resolver = resolver or _Resolver()
    user = SimpleNamespace(id=identity) if identity is not None else None
    handler = object.__new__(agent_module.AgentTalk)
    handler._request = _Request(user=user, app={SCOPE_RESOLVER_APP_KEY: resolver}, **items)
    handler.logger = logging.getLogger("test.agenttalk.identity")
    return handler


@pytest.mark.asyncio
async def test_authenticated_identity_is_used_without_client_value() -> None:
    """With no client user_id the authenticated id is returned as a string."""
    resolver = _Resolver()
    user_id, session_id = await _handler(resolver)._get_user_session({})

    assert user_id == "42"
    assert isinstance(session_id, str) and len(session_id) == 32
    assert resolver.calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("client_value", [42, "42"])
async def test_own_user_id_is_accepted_silently(client_value: Any, caplog: pytest.LogCaptureFixture) -> None:
    """A client that sends its own id triggers no warning and no scope lookup."""
    resolver = _Resolver()
    data = {"user_id": client_value}
    with caplog.at_level(logging.WARNING):
        user_id, _ = await _handler(resolver)._get_user_session(data)

    assert user_id == "42"
    assert "user_id" not in data
    assert resolver.calls == 0
    assert _WARNING not in caplog.text


@pytest.mark.asyncio
async def test_foreign_user_id_is_ignored_for_non_superuser(caplog: pytest.LogCaptureFixture) -> None:
    """A non-superuser cannot act as another user; the attempt is logged without the value."""
    resolver = _Resolver(is_superuser=False)
    data = {"user_id": "victim-7", "session_id": "conv-1"}
    with caplog.at_level(logging.WARNING):
        user_id, session_id = await _handler(resolver)._get_user_session(data)

    assert user_id == "42"
    assert session_id == "conv-1"
    assert data == {}
    assert resolver.calls == 1
    assert caplog.text.count(_WARNING) == 1
    assert "victim-7" not in caplog.text


@pytest.mark.asyncio
async def test_foreign_user_id_is_honoured_for_superuser() -> None:
    """A superuser may run the turn as another user."""
    user_id, _ = await _handler(_Resolver(is_superuser=True))._get_user_session({"user_id": 7})

    assert user_id == "7"


@pytest.mark.asyncio
async def test_resolver_failure_fails_closed() -> None:
    """A broken scope resolver never grants the override."""
    resolver = _Resolver(is_superuser=True, error=RuntimeError("boom"))
    user_id, _ = await _handler(resolver)._get_user_session({"user_id": "victim-7"})

    assert user_id == "42"


@pytest.mark.asyncio
async def test_resolver_http_denial_propagates() -> None:
    """An HTTP denial raised by the resolver is not swallowed."""
    resolver = _Resolver(error=web.HTTPForbidden(reason="denied"))
    with pytest.raises(web.HTTPForbidden):
        await _handler(resolver)._get_user_session({"user_id": "victim-7"})


@pytest.mark.asyncio
async def test_client_value_is_not_used_without_identity() -> None:
    """With no resolvable identity a non-superuser client value is still ignored."""
    data = {"user_id": "victim-7"}
    user_id, _ = await _handler(_Resolver(), identity=None)._get_user_session(data)

    assert user_id is None
    assert data == {}


@pytest.mark.asyncio
async def test_host_middleware_user_id_wins_over_identity() -> None:
    """``request["user_id"]`` set server-side stays the trusted identity."""
    resolver = _Resolver()
    handler = _handler(resolver, user_id="host-9")
    user_id, _ = await handler._get_user_session({})

    assert user_id == "host-9"
    assert resolver.calls == 0


@pytest.mark.asyncio
async def test_superuser_flag_must_be_a_real_boolean() -> None:
    """A truthy non-bool ``is_superuser`` from a custom resolver grants nothing."""

    class _Truthy:
        async def resolve(self, request: Any) -> Any:
            return SimpleNamespace(is_superuser="yes")

    user_id, _ = await _handler(_Truthy())._get_user_session({"user_id": "victim-7"})

    assert user_id == "42"


@pytest.mark.asyncio
@pytest.mark.parametrize(("flag", "expected"), [(True, "victim-7"), ("true", "42"), (None, "42")])
async def test_default_session_resolver_decides_the_override(
    flag: Any, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a host resolver, only a boolean ``superuser`` session flag grants the override."""
    import parrot.handlers.scope as scope_module

    userinfo = {} if flag is None else {"superuser": flag}

    async def _get_session(request: Any) -> dict:
        return {scope_module.AUTH_SESSION_OBJECT: userinfo}

    monkeypatch.setattr(scope_module, "get_session", _get_session)
    handler = _handler()
    handler._request.app = {}

    user_id, _ = await handler._get_user_session({"user_id": "victim-7"})

    assert user_id == expected
