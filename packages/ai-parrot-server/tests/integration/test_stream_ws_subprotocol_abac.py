"""URI-level ABAC for a subprotocol-only WebSocket stream request (issue:99fa5ea8c0e9).

A browser WebSocket cannot send an ``Authorization`` header, so
``/bots/{bot_id}/stream/ws`` also accepts ``Sec-WebSocket-Protocol: jwt, <token>``.
The subprotocol adapter feeds native bearer authentication before URI ABAC.
These tests use the real authentication middleware and PDP and substitute only
session/user storage, so every policy evaluation must see the token identity.
"""

from __future__ import annotations

from typing import Any
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from navigator_auth import AuthHandler
from navigator_auth import auth as auth_module
from navigator_auth.abac import pdp as pdp_module
from navigator_session.conf import SESSION_OBJECT
from navigator_auth.conf import AUTH_SESSION_OBJECT, exclude_list
from parrot.auth.pbac import setup_pbac
from parrot.handlers import stream as stream_module
from parrot.handlers.stream import StreamHandler

WS_PATH = "/bots/bot-1/stream/ws"

POLICIES = """\
version: "1.0"
defaults:
  effect: deny
policies:
  - name: allow_uri_authenticated
    effect: allow
    description: "Any authenticated user may reach HTTP endpoints."
    resources:
      - "uri:*"
    actions:
      - "uri:read"
      - "uri:write"
      - "uri:create"
      - "uri:delete"
    subjects:
      groups:
        - "*"
    priority: 1
    enforcing: false

  - name: deny_contractors_uri
    effect: deny
    description: "Contractors may not reach any HTTP endpoint."
    resources:
      - "uri:*"
    actions:
      - "uri:read"
      - "uri:write"
      - "uri:create"
      - "uri:delete"
    subjects:
      groups:
        - "contractors"
    priority: 90
    enforcing: true

  - name: allow_staff_agent
    effect: allow
    resources: ["agent:*"]
    actions: ["agent:chat"]
    subjects:
      groups: ["staff"]
    priority: 1
"""


GROUP_SCOPED_ALLOW = POLICIES.replace('- "*"\n    priority: 1', '- "staff"\n    priority: 1')


class _FakeSession(dict):
    """Session stand-in: dict access plus navigator-session's ``decode``."""

    def decode(self, key: str) -> Any:
        return self.get(f"__decoded_{key}__")


@pytest.fixture(autouse=True)
def _clean_exclude_list():
    """``exclude_list`` is shared, mutable, process-global state."""
    before = list(exclude_list)
    yield
    exclude_list[:] = before


def _build_app(tmp_path, monkeypatch, policies: str, *, auth_first: bool = True) -> web.Application:
    """Real auth stack, real stream routes and a real PDP loaded with ``policies``.

    ``app["calls"]`` records the subject of every ``PDP.authorize`` evaluation.
    ``app["groups"]`` sets the groups of the user the token resolves to.
    """
    (tmp_path / "uri.yaml").write_text(policies, encoding="utf-8")
    # Keep the real PDP and auth middleware while replacing external audit IO.
    monkeypatch.setattr(pdp_module, "AuditLog", MagicMock)
    app = web.Application()
    if auth_first:
        AuthHandler(app_name="auth").setup(app)
    bot_manager = MagicMock()
    bot_manager.get_bot = AsyncMock(return_value=None)
    bot_manager.get_user_bot = AsyncMock(return_value=None)
    app["bot_manager"] = bot_manager
    StreamHandler().configure_routes(app)
    pdp, _evaluator, _guardian = setup_pbac(app, policy_dir=str(tmp_path))
    assert pdp is not None
    if not auth_first:
        AuthHandler(app_name="auth").setup(app)
    # Policies are loaded above; session/user storage is supplied below. These
    # tests must never start configured production database or vault services.
    app.on_startup.clear()
    app.on_cleanup.clear()
    monkeypatch.setattr(app["auth"], "_token_is_revoked", AsyncMock(return_value=False))

    app["groups"] = ["staff"]
    app["calls"] = []
    original_authorize = pdp.authorize

    async def recording_authorize(request, session=None, user=None, **kwargs):
        try:
            userinfo = session[AUTH_SESSION_OBJECT]
        except (KeyError, TypeError):
            userinfo = None
        app["calls"].append(list(userinfo.get("groups", [])) if userinfo else None)
        return await original_authorize(request=request, session=session, user=user, **kwargs)

    monkeypatch.setattr(pdp, "authorize", recording_authorize)

    async def fake_get_session(request, *args, **kwargs):
        if not args or args[0] is None:
            return request.get(SESSION_OBJECT)
        userinfo = {"user_id": 7, "username": "tester", "groups": list(app["groups"]), "programs": ["acme"]}
        session = _FakeSession({AUTH_SESSION_OBJECT: userinfo, "user_id": 7})
        request[SESSION_OBJECT] = session
        return session

    async def fake_get_session_user(session):
        user = MagicMock()
        user.user_id = 7
        user.username = "tester"
        return user

    # Only the token's user lookup is substituted: the token itself is a real
    # JWT, validated by the real IdP in both the middleware and the handler.
    monkeypatch.setattr(stream_module, "get_session", fake_get_session)
    monkeypatch.setattr(auth_module, "get_session", fake_get_session)
    monkeypatch.setattr(app["auth"], "get_session_user", fake_get_session_user)
    return app


@pytest.fixture
def pdp_app(tmp_path, monkeypatch):
    """A wildcard URI allow plus a URI deny for the ``contractors`` group."""
    return _build_app(tmp_path, monkeypatch, POLICIES)


@pytest.fixture(params=[True, False], ids=["auth-first", "policy-first"])
def group_allow_app(tmp_path, monkeypatch, request):
    """The only URI allow names the ``staff`` group (no wildcard)."""
    assert GROUP_SCOPED_ALLOW != POLICIES
    return _build_app(tmp_path, monkeypatch, GROUP_SCOPED_ALLOW, auth_first=request.param)


def _token(app: web.Application) -> str:
    token, *_ = app["auth"]._idp.create_token(data={"username": "tester", "user_id": 7}, expiration=3600)
    return token


class TestSubprotocolOnlyUriPolicy:
    async def test_group_deny_applies_to_a_subprotocol_only_client(self, aiohttp_client, pdp_app):
        pdp_app["groups"] = ["contractors"]
        client = await aiohttp_client(pdp_app)

        resp = await client.get(WS_PATH, headers={"Sec-WebSocket-Protocol": f"jwt, {_token(pdp_app)}"})

        assert resp.status == 403
        # The middleware rejects the real subject before the route runs.
        assert pdp_app["calls"] == [["contractors"]]
        pdp_app["bot_manager"].get_bot.assert_not_awaited()

    async def test_allowed_group_passes_the_uri_policy(self, aiohttp_client, pdp_app):
        pdp_app["groups"] = ["staff"]
        client = await aiohttp_client(pdp_app)

        resp = await client.get(WS_PATH, headers={"Sec-WebSocket-Protocol": f"jwt, {_token(pdp_app)}"})

        assert resp.status == 404
        assert pdp_app["calls"] == [["staff"], ["staff"]]

    async def test_invalid_token_is_rejected_before_any_policy_evaluation(self, aiohttp_client, pdp_app):
        pdp_app["groups"] = ["contractors"]
        client = await aiohttp_client(pdp_app)

        resp = await client.get(WS_PATH, headers={"Sec-WebSocket-Protocol": "jwt, not-a-real-token"})

        assert resp.status == 401
        assert pdp_app["calls"] == []

    async def test_no_second_evaluation_without_a_subprotocol_token(self, aiohttp_client, pdp_app):
        client = await aiohttp_client(pdp_app)

        resp = await client.get(WS_PATH)

        assert resp.status == 401
        assert pdp_app["calls"] == []

    async def test_group_scoped_allow_accepts_the_token_identity(self, aiohttp_client, group_allow_app):
        """The first URI evaluation sees the group from the token session."""
        group_allow_app["groups"] = ["staff"]
        client = await aiohttp_client(group_allow_app)

        resp = await client.get(WS_PATH, headers={"Sec-WebSocket-Protocol": f"jwt, {_token(group_allow_app)}"})

        assert resp.status == 404
        assert group_allow_app["calls"] == [["staff"], ["staff"]]

    async def test_revoked_token_never_reaches_policy(self, aiohttp_client, group_allow_app, monkeypatch):
        """Revocation is checked before any identity is trusted."""
        monkeypatch.setattr(group_allow_app["auth"], "_token_is_revoked", AsyncMock(return_value=True))
        client = await aiohttp_client(group_allow_app)
        resp = await client.get(WS_PATH, headers={"Sec-WebSocket-Protocol": f"jwt, {_token(group_allow_app)}"})
        assert resp.status == 401
        assert group_allow_app["calls"] == []

    async def test_unresolved_user_never_reaches_policy(self, aiohttp_client, group_allow_app, monkeypatch):
        """A signed token alone does not establish a policy subject."""
        monkeypatch.setattr(group_allow_app["auth"], "get_session_user", AsyncMock(return_value=None))
        monkeypatch.setattr(group_allow_app["auth"]._idp, "get_user", AsyncMock(return_value=None))
        client = await aiohttp_client(group_allow_app)
        resp = await client.get(WS_PATH, headers={"Sec-WebSocket-Protocol": f"jwt, {_token(group_allow_app)}"})
        assert resp.status == 401
        assert group_allow_app["calls"] == []

    async def test_subprotocol_takes_precedence_over_header(self, aiohttp_client, group_allow_app):
        """The native auth path and route both use the same subprotocol identity."""
        client = await aiohttp_client(group_allow_app)
        resp = await client.get(
            WS_PATH,
            headers={
                "Sec-WebSocket-Protocol": f"jwt, {_token(group_allow_app)}",
                "Authorization": "Bearer invalid-other-credential",
            },
        )
        assert resp.status == 404
        assert group_allow_app["calls"] == [["staff"], ["staff"]]


class _Request(dict):
    """Request stand-in: item access, ``app`` and ``user``."""

    def __init__(self, app: dict, **items: Any) -> None:
        super().__init__(items)
        self.app = app
        self.user = "user"


class TestAuthorizeSubprotocolUri:
    async def test_no_op_without_a_policy_decision_point(self):
        await StreamHandler()._authorize_subprotocol_uri(_Request({}))

    async def test_no_op_without_a_guardian(self):
        authorize = AsyncMock()

        await StreamHandler()._authorize_subprotocol_uri(_Request({"abac": SimpleNamespace(authorize=authorize)}))

        authorize.assert_not_awaited()

    async def test_evaluates_the_token_session_and_user(self):
        authorize = AsyncMock()
        app = {"security": object(), "abac": SimpleNamespace(authorize=authorize)}
        request = _Request(app, **{stream_module._WS_TOKEN_SESSION_KEY: "session"})

        await StreamHandler()._authorize_subprotocol_uri(request)

        authorize.assert_awaited_once_with(request=request, session="session", user="user")

    async def test_a_denial_propagates(self):
        authorize = AsyncMock(side_effect=web.HTTPForbidden(reason="Access Denied"))
        app = {"security": object(), "abac": SimpleNamespace(authorize=authorize)}

        with pytest.raises(web.HTTPForbidden):
            await StreamHandler()._authorize_subprotocol_uri(_Request(app))

    @pytest.mark.parametrize("error", [TypeError("no backend"), KeyError("security")])
    async def test_backend_type_and_key_errors_are_ignored_like_the_middleware(self, error):
        authorize = AsyncMock(side_effect=error)
        app = {"security": object(), "abac": SimpleNamespace(authorize=authorize)}

        await StreamHandler()._authorize_subprotocol_uri(_Request(app))
