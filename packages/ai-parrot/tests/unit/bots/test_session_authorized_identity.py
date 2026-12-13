"""FEAT-975 Part B — ``session()`` evaluates a host-authorized identity against a real PDP.

Harness: a real navigator-auth PDP + ``PolicyEvaluator`` installed by ``setup_pbac`` from a YAML in
``tmp_path`` (only the audit log is replaced), a real ``BaseBot``, a real aiohttp request carrying the
HTTP session the way ``navigator_session.get_session`` reads it, and real ``PermissionContext`` identities.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import MagicMock

import navigator_session
import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.abac import context as abac_context
from navigator_auth.abac import pdp as pdp_module
from navigator_auth.abac.policies import PolicyEffect
from navigator_auth.abac.policies.resource_policy import ResourcePolicy
from navigator_auth.abac.policies.resources import ResourceType
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT

from parrot.auth.pbac import setup_pbac
from parrot.auth.permission import (
    PermissionContext,
    UserSession,
    identity_eval_context,
    permission_userinfo,
    to_eval_context,
)
from parrot.bots.abstract import AbstractBot
from parrot.utils.helpers import current_context

from .test_turn_publish_after_save import _bot

ALLOW_RB = """\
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

ALLOW_GROUP_R = ALLOW_RB.replace('["rb_editors"]', '["r"]')  # a character of "rb_editors"
ALLOW_ROLE_R = ALLOW_RB.replace('groups: ["rb_editors"]', 'roles: ["r"]')
ALLOW_ANY_GROUP = ALLOW_RB.replace('["rb_editors"]', '["*"]')  # allows whoever passes validation
ALLOW_ROLE_ADMIN = ALLOW_RB.replace('groups: ["rb_editors"]', 'roles: ["agent_admin"]')


def _app(tmp_path, monkeypatch, policy: str = ALLOW_RB) -> web.Application:
    (tmp_path / "agent.yaml").write_text(policy, encoding="utf-8")
    monkeypatch.setattr(pdp_module, "AuditLog", MagicMock)  # no audit I/O; the PDP itself stays real
    app = web.Application()
    pdp, _evaluator, _guardian = setup_pbac(app, policy_dir=str(tmp_path))
    assert pdp is not None
    return app


@pytest.fixture
def pdp_app(tmp_path, monkeypatch) -> web.Application:
    return _app(tmp_path, monkeypatch)


def _request(app: web.Application, groups: Optional[list] = None, headers: Optional[dict] = None):
    request = make_mocked_request("POST", "/api/v1/agents/chat/alpha", app=app, headers=headers or {})
    request[SESSION_OBJECT] = {AUTH_SESSION_OBJECT: {"username": "sess", "user_id": 1, "groups": list(groups or [])}}
    return request


def _identity(groups=("rb_editors",), roles=frozenset(), user_id="42", **metadata: Any) -> PermissionContext:
    meta = {"groups": list(groups), **metadata}
    return PermissionContext(session=UserSession(user_id=user_id, tenant_id="t", roles=roles, metadata=meta))


async def _enter(bot, **kwargs: Any) -> bool:
    ran = False
    async with bot.session(**kwargs):
        ran = True
    return ran


@pytest.fixture
async def bot():
    return await _bot()


def _record_get_session(monkeypatch) -> list:
    calls: list = []
    original = navigator_session.get_session

    async def recording(*args: Any, **kwargs: Any):
        calls.append(1)
        return await original(*args, **kwargs)

    monkeypatch.setattr(navigator_session, "get_session", recording)
    return calls


# ---------------------------------------------------------------------------
# Default branch (identity omitted) and explicit branch decisions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("groups,allowed", [(["rb_editors"], True), (["viewers"], False)], ids=["allowed", "denied"])
async def test_baseline_http_session_decides(bot, pdp_app, groups, allowed):
    request = _request(pdp_app, groups)
    if allowed:
        assert await _enter(bot, request=request, app=pdp_app) is True
    else:
        with pytest.raises(web.HTTPUnauthorized):
            await _enter(bot, request=request, app=pdp_app)


async def test_identity_allows_when_session_would_deny(bot, pdp_app):
    request = _request(pdp_app, ["viewers"])
    assert await _enter(bot, request=request, app=pdp_app, authorized_identity=_identity()) is True


async def test_identity_denies_when_session_would_allow(bot, pdp_app):
    request = _request(pdp_app, ["rb_editors"])
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=request, app=pdp_app, authorized_identity=_identity(groups=("viewers",)))


@pytest.mark.parametrize("groups,allowed", [(("rb_editors",), True), (("viewers",), False)], ids=["allowed", "denied"])
async def test_identity_without_request_is_evaluated(bot, pdp_app, groups, allowed):
    identity = _identity(groups=groups)
    if allowed:
        assert await _enter(bot, request=None, app=pdp_app, authorized_identity=identity) is True
    else:
        with pytest.raises(web.HTTPUnauthorized):
            await _enter(bot, request=None, app=pdp_app, authorized_identity=identity)


async def test_identity_session_not_read(bot, pdp_app, monkeypatch):
    calls = _record_get_session(monkeypatch)
    request = _request(pdp_app, ["rb_editors"])
    await _enter(bot, request=request, app=pdp_app, authorized_identity=_identity())
    assert calls == []
    await _enter(bot, request=request, app=pdp_app)
    assert len(calls) == 1


async def test_no_pdp_stays_fail_open_with_identity(bot):
    app = web.Application()
    request = _request(app)
    assert await _enter(bot, request=request, app=app, authorized_identity=_identity(groups=("viewers",))) is True


async def test_evaluator_error_fails_closed_only_with_identity(bot, pdp_app, monkeypatch):
    def boom(*args: Any, **kwargs: Any):
        raise RuntimeError("evaluator down")

    monkeypatch.setattr(pdp_app["abac"]._evaluator, "check_access", boom)
    request = _request(pdp_app, ["viewers"])
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=request, app=pdp_app, authorized_identity=_identity())
    assert await _enter(bot, request=request, app=pdp_app) is True  # today's fail-open, unchanged


@pytest.mark.parametrize(
    "bad",
    [
        {"session": {"user_id": "1"}},
        "rb_editors",
        UserSession(user_id="1", tenant_id="t", roles=frozenset()),
        SimpleNamespace(session=SimpleNamespace(user_id="1")),
    ],
    ids=["dict", "str", "UserSession", "SimpleNamespace"],
)
async def test_identity_type_checked(bot, monkeypatch, bad):
    calls = _record_get_session(monkeypatch)
    app = web.Application()  # no PDP: the check must precede any lookup
    with pytest.raises(TypeError):
        await _enter(bot, request=_request(app), app=app, authorized_identity=bad)
    assert calls == []


# ---------------------------------------------------------------------------
# Helper validation (direct) — no 401 is used as type-validation evidence
# ---------------------------------------------------------------------------


def _bad_identities():
    return {
        "container-str": PermissionContext(
            session=UserSession("42", "t", frozenset(), metadata={"groups": "rb_editors"})
        ),
        "container-dict": PermissionContext(
            session=UserSession("42", "t", frozenset(), metadata={"groups": {"rb_editors": 1}})
        ),
        "element-int": PermissionContext(
            session=UserSession("42", "t", frozenset(), metadata={"groups": ["rb_editors", 1]})
        ),
        "element-none": PermissionContext(session=UserSession("42", "t", frozenset(), metadata={"groups": [None]})),
        "programs-container-str": PermissionContext(
            session=UserSession("42", "t", frozenset(), metadata={"programs": "p"})
        ),
        "programs-element-int": PermissionContext(
            session=UserSession("42", "t", frozenset(), metadata={"programs": ["p", 1]})
        ),
        "roles-element-int": PermissionContext(session=UserSession("42", "t", frozenset({1}), metadata={})),
        "tenant-half": PermissionContext(session=UserSession("42", "t", frozenset(), metadata={"org_id": 2})),
        "tenant-str": PermissionContext(
            session=UserSession("42", "t", frozenset(), metadata={"org_id": "2", "client_id": "2"})
        ),
        "tenant-bool": PermissionContext(
            session=UserSession("42", "t", frozenset(), metadata={"org_id": True, "client_id": 2})
        ),
    }


@pytest.mark.parametrize("case", list(_bad_identities()))
@pytest.mark.parametrize("with_request", [True, False], ids=["request", "no-request"])
def test_identity_eval_context_rejects(pdp_app, case, with_request):
    request = _request(pdp_app) if with_request else None
    with pytest.raises(TypeError):
        identity_eval_context(_bad_identities()[case], request)


@pytest.mark.parametrize("roles", ["reader", b"reader"], ids=["str", "bytes"])
def test_user_session_rejects_str_roles(roles):
    with pytest.raises(TypeError):
        UserSession(user_id="42", tenant_id="t", roles=roles)


@pytest.mark.parametrize(
    "roles", [frozenset({"a", "b"}), ["a", "b"], {"a", "b"}, frozenset()], ids=["frozenset", "list", "set", "empty"]
)
def test_user_session_roles_unchanged(roles):
    session = UserSession(user_id="42", tenant_id="t", roles=roles)
    assert session.roles == frozenset(roles)
    assert isinstance(session.roles, frozenset)
    if isinstance(roles, frozenset):
        assert session.roles is roles


async def test_str_roles_never_reach_the_pdp(bot, tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, ALLOW_ROLE_R)
    with pytest.raises(TypeError):  # the host cannot obtain such an identity
        UserSession(user_id="42", tenant_id="t", roles="reader")
    # a permissive real policy: only the helper's validation (fail closed) can stop this identity
    (tmp_path / "open").mkdir()
    open_app = _app(tmp_path / "open", monkeypatch, ALLOW_ANY_GROUP)
    malformed = PermissionContext(session=UserSession("42", "t", frozenset({1}), metadata={"groups": ["staff"]}))
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=_request(open_app), app=open_app, authorized_identity=malformed)
    well_formed = PermissionContext(session=UserSession("42", "t", frozenset({"x"}), metadata={"groups": ["staff"]}))
    assert await _enter(bot, request=_request(open_app), app=open_app, authorized_identity=well_formed) is True


async def test_malformed_groups_fail_closed_adversarial(bot, tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, ALLOW_GROUP_R)
    identity = PermissionContext(session=UserSession("42", "t", frozenset(), metadata={"groups": "rb_editors"}))
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=_request(app), app=app, authorized_identity=identity)


# ---------------------------------------------------------------------------
# Cache and tenant
# ---------------------------------------------------------------------------


async def test_explicit_identity_role_revocation_not_cached(bot, tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, ALLOW_ROLE_ADMIN)
    request = _request(app)
    granted = _identity(groups=("staff",), roles=frozenset({"agent_admin"}))
    assert await _enter(bot, request=request, app=app, authorized_identity=granted) is True
    revoked = _identity(groups=("staff",), roles=frozenset())
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=request, app=app, authorized_identity=revoked)


async def test_http_session_resolved_tenant_denial(bot, pdp_app) -> None:
    """HTTP userinfo tenant scopes the real evaluator decision."""
    _tenant_deny(pdp_app, 2, 2)
    request = _request(pdp_app, ["rb_editors"])
    request[SESSION_OBJECT][AUTH_SESSION_OBJECT].update(org_id=2, client_id=2)
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=request, app=pdp_app)


@pytest.mark.parametrize("pair", ["0-0", "3-3", "no-pair-default"], ids=["zero", "three", "missing"])
async def test_http_session_tenant_pair(bot, pdp_app, pair: str) -> None:
    """HTTP userinfo tenant pairs (including zeros) reach the real evaluator."""
    _tenant_deny(pdp_app, 0, 0)
    _tenant_deny(pdp_app, 3, 3)
    request = _request(pdp_app, ["rb_editors"])
    if pair != "no-pair-default":
        request[SESSION_OBJECT][AUTH_SESSION_OBJECT].update(org_id=int(pair[0]), client_id=int(pair[2]))
    if pair == "no-pair-default":
        assert await _enter(bot, request=request, app=pdp_app) is True
    else:
        with pytest.raises(web.HTTPUnauthorized):
            await _enter(bot, request=request, app=pdp_app)


@pytest.mark.parametrize("trust", [True, False], ids=["trusted", "untrusted"])
async def test_http_session_tenant_header_precedence(bot, pdp_app, monkeypatch, trust: bool) -> None:
    """navigator-auth header trust stays authoritative; userinfo wins when untrusted."""
    _tenant_deny(pdp_app, 2, 2)
    _tenant_deny(pdp_app, 3, 3)
    monkeypatch.setattr(abac_context, "_ABAC_TENANT_TRUST_HEADERS", trust)
    monkeypatch.setattr(abac_context, "_ABAC_TENANT_HEADER_ORG", "X-Org-Id")
    monkeypatch.setattr(abac_context, "_ABAC_TENANT_HEADER_CLIENT", "X-Client-Id")
    request = _request(pdp_app, ["rb_editors"], headers={"X-Org-Id": "2", "X-Client-Id": "2"})
    request[SESSION_OBJECT][AUTH_SESSION_OBJECT].update(org_id=3, client_id=3)
    evaluator = pdp_app["abac"]._evaluator
    tenants: list = []
    original_check = evaluator.check_access

    def recording_check(*args, **kwargs):
        tenants.append((kwargs["org_id"], kwargs["client_id"]))
        return original_check(*args, **kwargs)

    monkeypatch.setattr(evaluator, "check_access", recording_check)
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=request, app=pdp_app)
    assert tenants == [(2, 2) if trust else (3, 3)]


async def test_explicit_decision_never_cached_for_http(bot, tmp_path, monkeypatch) -> None:
    """Same user/groups/tenant: explicit and HTTP checks never share a cached decision."""
    app = _app(tmp_path, monkeypatch, ALLOW_ROLE_ADMIN)
    request = _request(app)  # username "42", no groups, no roles
    admin = _identity(groups=("staff",), roles=frozenset({"agent_admin"}))
    plain = _identity(groups=("staff",), roles=frozenset())
    # explicit-admin allow must not leak into the later HTTP no-role check
    assert await _enter(bot, request=request, app=app, authorized_identity=admin) is True
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=request, app=app)
    # explicit-no-role deny must not leak into the later HTTP admin check
    request[SESSION_OBJECT][AUTH_SESSION_OBJECT]["roles"] = ["agent_admin"]
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=request, app=app, authorized_identity=plain)
    assert await _enter(bot, request=request, app=app) is True


@pytest.mark.parametrize("bad", ["", "   ", None, 42], ids=["empty", "whitespace", "none", "non-string"])
async def test_explicit_malformed_username_denies_before_cache_access(bot, pdp_app, monkeypatch, bad) -> None:
    """Malformed explicit usernames fail closed before any invalidation or evaluation."""
    evaluator = pdp_app["abac"]._evaluator
    calls: list = []
    original_invalidate = evaluator.invalidate_cache
    original_check = evaluator.check_access

    def recording_invalidate(*args, **kwargs):
        calls.append("invalidate")
        return original_invalidate(*args, **kwargs)

    def recording_check(*args, **kwargs):
        calls.append("check")
        return original_check(*args, **kwargs)

    monkeypatch.setattr(evaluator, "invalidate_cache", recording_invalidate)
    monkeypatch.setattr(evaluator, "check_access", recording_check)
    assert await _enter(bot, request=_request(pdp_app, ["rb_editors"]), app=pdp_app) is True
    assert calls == ["invalidate", "check", "invalidate"]
    # an unrelated cache entry must survive the malformed attempt; session() leaves none, so seed one directly
    other_ctx, org_id, client_id = identity_eval_context(_identity(user_id="other"), None)
    original_check(other_ctx, ResourceType.AGENT, "alpha", "agent:chat", org_id=org_id, client_id=client_id)
    cached_keys = set(evaluator._cache)
    assert cached_keys
    calls.clear()
    identity = _identity(user_id=bad)
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=_request(pdp_app), app=pdp_app, authorized_identity=identity)
    assert calls == []
    assert set(evaluator._cache) == cached_keys


async def test_explicit_evaluator_error_cleans_up_same_user(bot, pdp_app, monkeypatch) -> None:
    """A failing explicit evaluation still invalidates the same nonempty username and denies."""
    evaluator = pdp_app["abac"]._evaluator
    invalidations: list = []
    original_invalidate = evaluator.invalidate_cache

    def recording_invalidate(user_id=None):
        invalidations.append(user_id)
        return original_invalidate(user_id)

    def boom(*args, **kwargs):
        raise RuntimeError("evaluator down")

    monkeypatch.setattr(evaluator, "invalidate_cache", recording_invalidate)
    monkeypatch.setattr(evaluator, "check_access", boom)
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=_request(pdp_app), app=pdp_app, authorized_identity=_identity())
    assert invalidations == ["42", "42"]


def _tenant_deny(app: web.Application, org: int, client: int) -> None:
    app["abac"]._evaluator.load_policies(
        [
            ResourcePolicy(
                name=f"t{org}{client}_deny",
                effect=PolicyEffect.DENY,
                resources=["agent:alpha"],
                actions=["agent:chat"],
                subjects={"groups": ["rb_editors"]},
                priority=10,
                org_id=org,
                client_id=client,
            )
        ]
    )


@pytest.mark.parametrize("pair", ["2-2", "3-3", "no-pair-default"])
async def test_explicit_identity_tenant_isolation(bot, pdp_app, pair):
    _tenant_deny(pdp_app, 2, 2)
    request = _request(pdp_app)
    meta = {} if pair == "no-pair-default" else {"org_id": int(pair[0]), "client_id": int(pair[2])}
    identity = _identity(**meta)
    if pair == "2-2":
        with pytest.raises(web.HTTPUnauthorized):
            await _enter(bot, request=request, app=pdp_app, authorized_identity=identity)
        with pytest.raises(web.HTTPUnauthorized):
            await _enter(bot, request=None, app=pdp_app, authorized_identity=identity)
    else:
        assert await _enter(bot, request=request, app=pdp_app, authorized_identity=identity) is True


@pytest.mark.parametrize("case", ["identity-pair-request", "identity-pair-no-request", "request-resolved"])
async def test_explicit_identity_tenant_zero(bot, pdp_app, monkeypatch, case):
    _tenant_deny(pdp_app, 0, 0)
    headers = None
    meta = {"org_id": 0, "client_id": 0}
    if case == "request-resolved":
        monkeypatch.setattr(abac_context, "_ABAC_TENANT_TRUST_HEADERS", True)
        monkeypatch.setattr(abac_context, "_ABAC_TENANT_HEADER_ORG", "X-Org-Id")
        monkeypatch.setattr(abac_context, "_ABAC_TENANT_HEADER_CLIENT", "X-Client-Id")
        headers = {"X-Org-Id": "0", "X-Client-Id": "0"}
        meta = {}
    request = None if case == "identity-pair-no-request" else _request(pdp_app, headers=headers)
    identity = _identity(**meta)
    _, org, client = identity_eval_context(identity, request)
    assert (org, client) == (0, 0)
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=request, app=pdp_app, authorized_identity=identity)


# ---------------------------------------------------------------------------
# Plumbing
# ---------------------------------------------------------------------------


async def test_identity_not_in_request_context(bot, pdp_app):
    identity = _identity()
    async with bot.session(request=_request(pdp_app), app=pdp_app, user_id="u-9", authorized_identity=identity):
        ctx = current_context()
        assert "authorized_identity" not in ctx.kwargs
        assert ctx.user_id == "u-9"


def test_identity_is_keyword_only():
    param = inspect.signature(AbstractBot.session).parameters["authorized_identity"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY
    assert param.default is None


def test_to_eval_context_output_unchanged(pdp_app):
    pc = PermissionContext(
        session=UserSession("42", "t", frozenset({"r1"}), metadata={"groups": ["rb_editors"], "programs": ["p1"]})
    )
    ctx = to_eval_context(pc)
    assert list(ctx.keys()) == ["request", "user", "userinfo", "session"]
    assert list(ctx._columns) == ["request", "user", "userinfo", "session"]
    assert ctx.request is None and ctx.session is None
    assert ctx.user == pc.session.user_id
    literal = {
        "username": "42",
        "user_id": "42",
        "tenant_id": "t",
        "groups": ["rb_editors"],
        "roles": ["r1"],
        "programs": ["p1"],
    }
    assert ctx.userinfo == literal == permission_userinfo(pc)
    evaluator = pdp_app["abac"]._evaluator
    from navigator_auth.abac.policies.resources import ResourceType

    allowed = evaluator.check_access(ctx, ResourceType.AGENT, "alpha", "agent:chat")
    other = to_eval_context(
        PermissionContext(session=UserSession("43", "t", frozenset(), metadata={"groups": ["viewers"]}))
    )
    denied = evaluator.check_access(other, ResourceType.AGENT, "alpha", "agent:chat")
    assert allowed.allowed is True and denied.allowed is False
