"""What installing the Navigator tenant adapter changes outside chat authorization.

Covers Agent Studio storage partitioning and the AgentTalk rate-limit identity, including bearer callers. The
adapter is installed through its public installer; only the program selector and Redis are stand-ins. A bearer
caller is modelled by what authentication leaves on the request (identity, token context, session): no
navigator-auth backend runs here.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.data import SessionData

from parrot.handlers.agent_rate_limit import (
    AgentTalkRateLimitConfig,
    AgentTalkRateLimiter,
    resolve_agent_talk_principal,
)
from parrot.handlers.datacatalog import DataCatalogHandler
from parrot.handlers.scope import NAVIGATOR_ACTIVE_PROGRAM_SELECTOR, install_navigator_tenant_resolver
from parrot.handlers.studio._base import StudioBaseView
from parrot.handlers.studio.access import StudioTenantRequired
from parrot.handlers.studio.storage.models import StudioAgentDefinition, StudioPartition
from parrot.handlers.studio.storage.repositories import studio_transaction
from parrot.handlers.studio.storage.testing import InMemoryStudioRepositories

_TOKEN_KEY = "_agent_talk_validated_token"


def _app(selector: AsyncMock | None) -> web.Application:
    """An application configured as a deployment would; ``None`` leaves the adapter off."""
    app = web.Application()
    if selector is not None:
        app[NAVIGATOR_ACTIVE_PROGRAM_SELECTOR] = selector
    install_navigator_tenant_resolver(app)
    return app


def _request(
    app: web.Application,
    *,
    session_info: dict | None = None,
    identity: str | None = None,
    claims: dict | None = None,
    headers: dict | None = None,
) -> web.Request:
    """A request carrying a session and, for bearer callers, the authenticated identity and token claims."""
    request = make_mocked_request("POST", "/", app=app, headers=headers or {})
    data = {} if session_info is None else {AUTH_SESSION_OBJECT: session_info}
    request["NAV_SESSION"] = SessionData(data=data)
    if identity is not None:
        request["user"] = SimpleNamespace(id=identity)
    if claims is not None:
        request[_TOKEN_KEY] = (None, claims)
    return request


def _view(request: web.Request) -> StudioBaseView:
    view = StudioBaseView(request)
    view.session = request["NAV_SESSION"]
    return view


# Catalog administration, a consumer outside Studio


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ({"superuser": True}, True),
        ({"is_superuser": True}, False),
        ({"groups": ["superuser"]}, False),
        ({"superuser": "true"}, False),
    ],
)
async def test_catalog_adapter_admin(flags: dict[str, object], expected: bool) -> None:
    """Only the strict session Boolean confers catalog administration."""
    app = _app(AsyncMock(return_value="B"))
    info = {"user_id": "alice", "programs": ["A", "B"], **flags}
    view = SimpleNamespace(request=_request(app, session_info=info))

    scope = await DataCatalogHandler._scope(view)

    assert scope.tenant == "B"
    assert DataCatalogHandler._is_admin(view, scope) is expected


# Agent Studio partitioning


async def test_studio_stays_global_without_a_selector() -> None:
    """A deployment that does not opt in keeps the single global partition."""
    request = _request(_app(None), session_info={"user_id": "alice", "programs": ["A", "B"]})
    assert await _view(request)._studio_partition() == StudioPartition.GLOBAL


async def test_studio_hides_global_and_other_tenant_records_once_installed() -> None:
    """Records written before opting in are not in any tenant partition."""
    repos = InMemoryStudioRepositories()
    async with studio_transaction(repos.pool) as conn:
        for tenant, name in ((None, "global-agent"), ("acme", "a-agent"), ("globex", "b-agent")):
            await repos.agents.insert(
                conn,
                StudioPartition(tenant),
                name=name,
                owner="alice",
                definition=StudioAgentDefinition(),
                visibility="private",
                allowed_groups=(),
            )
    request = _request(
        _app(AsyncMock(return_value="acme")), session_info={"user_id": "alice", "programs": ["acme", "globex"]}
    )

    partition = await _view(request)._studio_partition()

    assert partition == StudioPartition("acme")
    assert await repos.agents.get(partition, "a-agent") is not None
    assert await repos.agents.get(partition, "global-agent") is None
    assert await repos.agents.get(partition, "b-agent") is None


@pytest.mark.parametrize("superuser", [False, True])
async def test_studio_requires_a_tenant_even_for_superusers(superuser: bool) -> None:
    """Several programs and no selection leave no partition to use."""
    info = {"user_id": "alice", "programs": ["A", "B"], "superuser": superuser}
    request = _request(_app(AsyncMock(return_value=None)), session_info=info)
    with pytest.raises(StudioTenantRequired):
        await _view(request)._studio_partition()


async def test_studio_bearer_caller_uses_its_session_programs() -> None:
    """A bearer identity gets the selected partition; token claims do not choose it."""
    selector = AsyncMock(return_value="B")
    request = _request(
        _app(selector),
        session_info={"programs": ["A", "B"]},
        identity="token-user",
        claims={"user_id": "token-user", "programs": ["A"], "tenant": "A"},
    )
    view = _view(request)

    assert await view._studio_partition() == StudioPartition("B")
    assert (await view._scope()).user_id == "token-user"
    selector.assert_awaited_once_with("token-user", request["NAV_SESSION"].session_id)


async def test_studio_bearer_caller_without_session_programs_has_no_partition() -> None:
    """Programs that exist only as token claims are not memberships."""
    selector = AsyncMock(return_value="A")
    request = _request(
        _app(selector), identity="token-user", claims={"user_id": "token-user", "programs": ["A"], "tenant": "A"}
    )
    with pytest.raises(StudioTenantRequired):
        await _view(request)._studio_partition()
    selector.assert_not_awaited()


# AgentTalk rate-limit identity


async def test_rate_limit_uses_the_selected_program_not_token_claims() -> None:
    """With the adapter the principal is the resolver's; a different ID claim is ignored."""
    request = _request(
        _app(AsyncMock(return_value="B")),
        session_info={"programs": ["A", "B"]},
        identity="token-user",
        claims={"user_id": "someone-else"},
    )
    principal = await resolve_agent_talk_principal(request)
    assert (principal.tenant, principal.user_id) == ("B", "token-user")


async def test_rate_limit_conflicting_claim_is_still_rejected_without_the_adapter() -> None:
    """The same request is refused on the default path, so opting in removes that check."""
    request = _request(
        _app(None),
        session_info={"programs": ["A"]},
        identity="token-user",
        claims={"user_id": "someone-else"},
    )
    with pytest.raises(web.HTTPUnauthorized):
        await resolve_agent_talk_principal(request)


async def test_rate_limit_claim_only_caller_is_admitted_only_without_the_adapter() -> None:
    """A validated token with no identity on the request or session is refused once opted in."""
    claims = {"user_id": "token-only"}
    principal = await resolve_agent_talk_principal(_request(_app(None), claims=claims))
    assert (principal.tenant, principal.user_id) == (None, "token-only")

    selector = AsyncMock()
    with pytest.raises(web.HTTPUnauthorized):
        await resolve_agent_talk_principal(_request(_app(selector), claims=claims))
    selector.assert_not_awaited()


async def test_rate_limit_stale_selection_is_denied() -> None:
    """A selection outside the current programs is a 403, not a fallback bucket."""
    request = _request(_app(AsyncMock(return_value="Z")), session_info={"user_id": "alice", "programs": ["A"]})
    with pytest.raises(web.HTTPForbidden):
        await resolve_agent_talk_principal(request)


async def test_rate_limit_quota_is_counted_per_selected_program() -> None:
    """One user switching programs draws on a separate quota for each, and for having none selected."""
    redis = SimpleNamespace(eval=AsyncMock(return_value=[1, 0]))
    limiter = AgentTalkRateLimiter(redis, AgentTalkRateLimitConfig(enabled=True, requests=1, window_seconds=60))
    app = _app(AsyncMock(side_effect=["A", "B", None, "A"]))
    info = {"user_id": "alice", "programs": ["A", "B"]}

    for _ in range(4):
        await limiter.acquire(await resolve_agent_talk_principal(_request(app, session_info=info)))

    keys = [call.args[2] for call in redis.eval.await_args_list]
    assert len(set(keys[:3])) == 3
    assert keys[3] == keys[0]


async def test_rate_limit_keeps_the_handshake_program_for_a_websocket() -> None:
    """The quota principal stays pinned on the connection although the selection changes."""
    selector = AsyncMock(side_effect=["A", "B"])
    request = _request(
        _app(selector),
        session_info={"user_id": "alice", "programs": ["A", "B"]},
        headers={"Upgrade": "websocket"},
    )
    assert (await resolve_agent_talk_principal(request)).tenant == "A"
    assert (await resolve_agent_talk_principal(request)).tenant == "A"
    selector.assert_awaited_once()
