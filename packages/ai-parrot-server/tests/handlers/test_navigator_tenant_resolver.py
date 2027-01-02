"""Navigator server-side active program resolution against current membership."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.data import SessionData

from parrot.handlers.scope import (
    EMPTY_SCOPE,
    LEGACY_SCOPE_RESOLVER_APP_KEY,
    NAVIGATOR_ACTIVE_PROGRAM_SELECTOR,
    SCOPE_RESOLVER_APP_KEY,
    NavigatorTenantResolver,
    RequestScope,
    SessionScopeResolver,
    get_scope_resolver,
    install_navigator_tenant_resolver,
)
from parrot.handlers.studio._base import StudioBaseView


def _request(programs: object, user_id: str | None = "alice") -> web.Request:
    """Supply Navigator session data alongside untrusted tenant hints."""
    request = make_mocked_request("POST", "/?tenant=A&program=A", headers={"X-Tenant": "A"})
    info = {"user_id": user_id, "programs": programs, "groups": ["staff", 1], "superuser": True}
    request["NAV_SESSION"] = SessionData(data={AUTH_SESSION_OBJECT: info})
    request["userdata"] = {"client_id": "A", "tenant": "A"}
    return request


@pytest.mark.parametrize(
    ("programs", "selection", "expected", "memberships"),
    [
        (["A", "B"], "B", "B", {"A", "B"}),
        (("B", "A"), "B", "B", {"A", "B"}),
        (["A", "B"], None, None, {"A", "B"}),
        (["B", "A"], None, None, {"A", "B"}),
        (["A"], None, "A", {"A"}),
        (["A", "A", "", "  ", 2, None], None, "A", {"A"}),
        (["A", "A", "B"], "A", "A", {"A", "B"}),
        ([], None, None, set()),
        (["", " ", None, 1], None, None, set()),
        ("A", None, None, set()),
    ],
)
async def test_current_memberships(
    programs: object, selection: str | None, expected: str | None, memberships: set[str]
) -> None:
    """Normalize membership separately from the legacy single-entry rule."""
    request = _request(programs)
    selector = AsyncMock(return_value=selection)
    scope = await NavigatorTenantResolver(selector).resolve(request)
    assert scope == RequestScope(
        "alice", expected, frozenset({"staff"}), is_superuser=True, tenants=frozenset(memberships)
    )
    if memberships:
        selector.assert_awaited_once_with("alice", request["NAV_SESSION"].session_id)
    else:
        selector.assert_not_awaited()


@pytest.mark.parametrize("selection", ["B", "", " ", 1, ["A"]])
async def test_contradictory_selection_does_not_fall_back(selection: object) -> None:
    """Invalid or revoked selections deny access even for a single-program superuser."""
    selector = AsyncMock(return_value=selection)
    with pytest.raises(web.HTTPForbidden):
        await NavigatorTenantResolver(selector).resolve(_request(["A"]))


async def test_revocation_and_session_input() -> None:
    """Read fresh memberships each time and never write a selected program into them."""
    request = _request(["A", "B"])
    userinfo = request["NAV_SESSION"][AUTH_SESSION_OBJECT]
    selector = AsyncMock(side_effect=["B", "A"])
    resolver = NavigatorTenantResolver(selector)
    assert (await resolver.resolve(request)).tenant == "B"
    assert (await resolver.resolve(request)).tenant == "B"
    assert userinfo["programs"] == ["A", "B"]
    userinfo["programs"] = ["A"]
    with pytest.raises(web.HTTPForbidden):
        await resolver.resolve(request)
    assert userinfo["programs"] == ["A"]
    selector.assert_awaited_once()
    another_request = _request(["A", "B"])
    another_request["NAV_SESSION"] = request["NAV_SESSION"]
    assert (await resolver.resolve(another_request)).tenant == "A"
    assert selector.await_count == 2


async def test_websocket_turns_read_the_current_selection() -> None:
    """A handshake request is reused across turns, so no turn keeps an earlier selection."""
    request = make_mocked_request("GET", "/", headers={"Upgrade": "websocket"})
    request["NAV_SESSION"] = _request(["A", "B"])["NAV_SESSION"]
    resolver = NavigatorTenantResolver(AsyncMock(side_effect=["A", "B", None, "Z"]))
    assert (await resolver.resolve(request)).tenant == "A"
    assert (await resolver.resolve(request)).tenant == "B"
    assert (await resolver.resolve(request)).tenant is None
    with pytest.raises(web.HTTPForbidden):
        await resolver.resolve(request)


_SUPERUSER_SOURCES = [
    ({"superuser": True}, None, True, True),
    ({"is_superuser": True}, None, False, True),
    ({"groups": ["superuser"]}, None, False, True),
    ({}, SimpleNamespace(groups=[SimpleNamespace(group="superuser")]), False, True),
    ({"groups": "superuser"}, None, False, False),
    ({"superuser": "true", "is_superuser": 1, "groups": ["superusers"]}, None, False, False),
]


@pytest.mark.parametrize(("flags", "user", "everywhere", "in_studio"), _SUPERUSER_SOURCES)
async def test_broader_superuser_rule_is_studio_only(
    flags: dict, user: object, everywhere: bool, in_studio: bool
) -> None:
    """The adapter honours only the ``superuser`` flag; Studio keeps its own rule on top of it."""
    app = web.Application()
    resolver = NavigatorTenantResolver(AsyncMock(return_value=None))
    app["scope_resolver"] = resolver
    request = make_mocked_request("GET", "/", app=app)
    info = {"user_id": "alice", "programs": ["A"], **flags}
    request["NAV_SESSION"] = SessionData(data={AUTH_SESSION_OBJECT: info})
    view = StudioBaseView(request)
    view.session = request["NAV_SESSION"]
    with patch.object(SessionData, "decode", return_value=user):
        assert (await resolver.resolve(request)).is_superuser is everywhere
        assert (await view._scope()).is_superuser is in_studio


async def test_studio_leaves_other_host_resolvers_authoritative() -> None:
    """A host resolver that denies superuser is not overridden by the session."""
    app = web.Application()
    app["scope_resolver"] = SimpleNamespace(
        resolve=AsyncMock(return_value=RequestScope("alice", "A", frozenset(), is_superuser=False))
    )
    request = make_mocked_request("GET", "/", app=app)
    view = StudioBaseView(request)
    view.session = SessionData(data={AUTH_SESSION_OBJECT: {"user_id": "alice", "is_superuser": True}})
    assert (await view._scope()).is_superuser is False


async def test_studio_leaves_resolver_subclasses_authoritative() -> None:
    """A host subclass that restricts superuser is not overridden by the session."""

    class _Restricted(NavigatorTenantResolver):
        async def resolve(self, request: web.Request) -> RequestScope:
            return RequestScope("alice", "A", frozenset(), is_superuser=False)

    app = web.Application()
    app["scope_resolver"] = _Restricted(AsyncMock())
    request = make_mocked_request("GET", "/", app=app)
    view = StudioBaseView(request)
    view.session = SessionData(data={AUTH_SESSION_OBJECT: {"user_id": "alice", "is_superuser": True}})
    assert (await view._scope()).is_superuser is False


async def test_missing_user_skips_selection() -> None:
    """An unidentified user receives no programs or privilege flags."""
    selector = AsyncMock()
    assert await NavigatorTenantResolver(selector).resolve(_request(["A"], user_id=None)) == EMPTY_SCOPE
    selector.assert_not_awaited()


_SCOPE_LOGGER = "parrot.handlers.scope"
_SECRET = "sentinel-secret-7f3a"


def _lookup_messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the resolver's log lines, after checking that none carries a traceback."""
    records = [record for record in caplog.records if record.name == _SCOPE_LOGGER]
    assert all(record.exc_info is None and record.levelname == "ERROR" for record in records)
    return [record.getMessage() for record in records]


async def test_dependency_outages(caplog: pytest.LogCaptureFixture) -> None:
    """Differentiate failed reads from a successful read of zero programs."""
    failure = RuntimeError(_SECRET)
    resolver = NavigatorTenantResolver(AsyncMock(side_effect=failure))
    with pytest.raises(web.HTTPServiceUnavailable) as raised:
        await resolver.resolve(_request(["A"]))
    assert raised.value.reason == "Navigator tenant lookup unavailable"
    assert raised.value.__cause__ is failure
    assert _SECRET not in f"{raised.value.reason} {raised.value.text}"
    assert _lookup_messages(caplog) == ["Navigator tenant lookup failed during selection (RuntimeError)"]
    assert _SECRET not in caplog.text

    caplog.clear()
    missing_backend = make_mocked_request("GET", "/")
    with pytest.raises(web.HTTPServiceUnavailable) as raised:
        await resolver.resolve(missing_backend)
    cause = type(raised.value.__cause__).__name__
    assert _lookup_messages(caplog) == [f"Navigator tenant lookup failed during session ({cause})"]
    assert await SessionScopeResolver().resolve(missing_backend) == EMPTY_SCOPE


async def test_selector_deadline(caplog: pytest.LogCaptureFixture) -> None:
    """A suspended selection fails closed and leaves the request retryable."""
    never = asyncio.Event()
    calls: list[str] = []

    async def select(user_id: str, session_id: str) -> str:
        """Hang on the first lookup only."""
        calls.append(user_id)
        if len(calls) == 1:
            await never.wait()
        return "B"

    resolver = NavigatorTenantResolver(select)
    request = _request(["A", "B"])
    with patch("parrot.handlers.scope._SELECTOR_TIMEOUT_SECONDS", 0.01):
        async with asyncio.timeout(2):
            with pytest.raises(web.HTTPServiceUnavailable) as raised:
                await resolver.resolve(request)
    assert isinstance(raised.value.__cause__, TimeoutError)
    assert _lookup_messages(caplog) == ["Navigator tenant lookup failed during selection (TimeoutError)"]
    assert (await resolver.resolve(request)).tenant == "B"
    assert len(calls) == 2


async def test_failure_caches_no_fallback() -> None:
    """A failed lookup for a single-program user is retried, never replaced by that program."""
    selector = AsyncMock(side_effect=[RuntimeError("unavailable"), None])
    resolver = NavigatorTenantResolver(selector)
    request = _request(["A"])
    with pytest.raises(web.HTTPServiceUnavailable):
        await resolver.resolve(request)
    assert (await resolver.resolve(request)).tenant == "A"
    assert selector.await_count == 2


@pytest.mark.parametrize("stage", ["session", "selection"])
async def test_lookup_http_errors(stage: str, caplog: pytest.LogCaptureFixture) -> None:
    """Session and selector HTTP responses reach the caller unmodified."""
    error_type = web.HTTPUnauthorized if stage == "session" else web.HTTPTooManyRequests
    error = error_type(headers={"Retry-After": "7"})
    request = _request(["A"])
    selector = AsyncMock(side_effect=error if stage == "selection" else None, return_value=None)
    resolver = NavigatorTenantResolver(selector)
    session_error = error if stage == "session" else None
    lookup = AsyncMock(side_effect=session_error, return_value=request["NAV_SESSION"])
    with patch("parrot.handlers.scope.get_session", lookup):
        with pytest.raises(error_type) as raised:
            await resolver.resolve(request)
    assert raised.value is error
    assert raised.value.status == error_type.status_code
    assert raised.value.headers["Retry-After"] == "7"
    assert _lookup_messages(caplog) == []


async def test_selector_cancellation(caplog: pytest.LogCaptureFixture) -> None:
    """Caller cancellation does not trigger provider recovery."""
    started = asyncio.Event()
    never = asyncio.Event()
    calls: list[str] = []

    async def select(user_id: str, session_id: str) -> None:
        """Signal the first lookup and hang it until cancelled."""
        calls.append(user_id)
        if len(calls) == 1:
            started.set()
            await never.wait()

    resolver = NavigatorTenantResolver(select)
    request = _request(["A"])
    task = asyncio.create_task(resolver.resolve(request))
    async with asyncio.timeout(2):
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert _lookup_messages(caplog) == []
    assert (await resolver.resolve(request)).tenant == "A"
    assert len(calls) == 2


@pytest.mark.parametrize("key", [SCOPE_RESOLVER_APP_KEY, LEGACY_SCOPE_RESOLVER_APP_KEY])
async def test_host_resolver_can_still_deny_authoring(key: str) -> None:
    """Installation keeps a host resolver, and its authoring gate, under either key."""
    denied = RequestScope("alice", "A", frozenset(), may_author=False)
    host = SimpleNamespace(resolve=AsyncMock(return_value=denied))
    app = web.Application()
    app[key] = host
    app[NAVIGATOR_ACTIVE_PROGRAM_SELECTOR] = AsyncMock()
    install_navigator_tenant_resolver(app)
    assert get_scope_resolver(app) is host
    assert (await get_scope_resolver(app).resolve(_request(["A"]))).may_author is False


async def test_concurrent_sessions() -> None:
    """Share one resolver across overlapping calls for different subjects and sessions."""
    requests = [_request(["A", "B"], user) for user in ("alice", "bob", "alice")]
    selections = {
        ("alice", requests[0]["NAV_SESSION"].session_id): "B",
        ("bob", requests[1]["NAV_SESSION"].session_id): "A",
        ("alice", requests[2]["NAV_SESSION"].session_id): "A",
    }

    async def select(user_id: str, session_id: str) -> str:
        """Yield once to allow other callers to reach the lookup."""
        await asyncio.sleep(0)
        return selections[user_id, session_id]

    resolver = NavigatorTenantResolver(select)
    scopes = await asyncio.gather(*(resolver.resolve(request) for request in requests))
    assert [(scope.user_id, scope.tenant) for scope in scopes] == [("alice", "B"), ("bob", "A"), ("alice", "A")]
