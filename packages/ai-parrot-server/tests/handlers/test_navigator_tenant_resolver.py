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

from parrot.handlers.scope import EMPTY_SCOPE, NavigatorTenantResolver, RequestScope, SessionScopeResolver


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


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ({"superuser": True}, True),
        ({"is_superuser": True}, True),
        ({"groups": ["superuser"]}, True),
        ({"groups": "superuser"}, False),
        ({"superuser": "true", "is_superuser": 1, "groups": ["superusers"]}, False),
    ],
)
async def test_superuser_status_matches_studio(flags: dict, expected: bool) -> None:
    """Installing the adapter keeps every superuser source Studio accepts."""
    request = make_mocked_request("GET", "/")
    info = {"user_id": "alice", "programs": ["A"], **flags}
    request["NAV_SESSION"] = SessionData(data={AUTH_SESSION_OBJECT: info})
    scope = await NavigatorTenantResolver(AsyncMock(return_value=None)).resolve(request)
    assert scope.is_superuser is expected


async def test_superuser_from_session_user_groups() -> None:
    """The decoded session user's groups count, as they do in Studio."""
    request = _request(["A"])
    request["NAV_SESSION"][AUTH_SESSION_OBJECT]["superuser"] = False
    user = SimpleNamespace(groups=[SimpleNamespace(group="superuser")])
    with patch.object(SessionData, "decode", return_value=user):
        scope = await NavigatorTenantResolver(AsyncMock(return_value=None)).resolve(request)
    assert scope.is_superuser is True


async def test_missing_user_skips_selection() -> None:
    """An unidentified user receives no programs or privilege flags."""
    selector = AsyncMock()
    assert await NavigatorTenantResolver(selector).resolve(_request(["A"], user_id=None)) == EMPTY_SCOPE
    selector.assert_not_awaited()


async def test_dependency_outages() -> None:
    """Differentiate failed reads from a successful read of zero programs."""
    selector = AsyncMock(side_effect=RuntimeError("unavailable"))
    resolver = NavigatorTenantResolver(selector)
    with pytest.raises(web.HTTPServiceUnavailable):
        await resolver.resolve(_request(["A"]))
    missing_backend = make_mocked_request("GET", "/")
    with pytest.raises(web.HTTPServiceUnavailable):
        await resolver.resolve(missing_backend)
    assert await SessionScopeResolver().resolve(missing_backend) == EMPTY_SCOPE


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
