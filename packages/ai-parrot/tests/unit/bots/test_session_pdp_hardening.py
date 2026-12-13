"""FEAT-1005 — ``session()`` takes fresh, assurance-aware PDP decisions against a real PDP."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT

import parrot.bots.abstract as abstract_module

from .test_session_authorized_identity import _app, _enter, _identity
from .test_turn_publish_after_save import _bot

ALLOW_ROLE_ADMIN = """\
version: "1.0"
defaults:
  effect: deny
policies:
  - name: allow_role_admin
    effect: allow
    resources: ["agent:alpha"]
    actions: ["agent:chat"]
    subjects:
      roles: ["agent_admin"]
    priority: 1
"""

ALLOW_MFA_ONLY = """\
version: "1.0"
defaults:
  effect: deny
policies:
  - name: allow_mfa_only
    effect: allow
    resources: ["agent:alpha"]
    actions: ["agent:chat"]
    subjects:
      groups: ["*"]
    conditions:
      context:
        mfa: true
    priority: 1
"""

ALLOW_AUTH_METHOD = """\
version: "1.0"
defaults:
  effect: deny
policies:
  - name: allow_strong_auth
    effect: allow
    resources: ["agent:alpha"]
    actions: ["agent:chat"]
    subjects:
      groups: ["*"]
    conditions:
      context:
        auth_method: [totp, webauthn]
    priority: 1
"""

ALLOW_AMR = """\
version: "1.0"
defaults:
  effect: deny
policies:
  - name: allow_passkey
    effect: allow
    resources: ["agent:alpha"]
    actions: ["agent:chat"]
    subjects:
      groups: ["*"]
    conditions:
      context:
        amr: [hwk, otp]
    priority: 1
"""

DENY_WITH_MFA = """\
version: "1.0"
defaults:
  effect: allow
policies:
  - name: deny_with_mfa
    effect: deny
    resources: ["agent:alpha"]
    actions: ["agent:chat"]
    subjects:
      groups: ["*"]
    conditions:
      context:
        mfa: true
    priority: 1
"""


@pytest.fixture
async def bot():
    return await _bot()


def _session_request(app: web.Application, **userinfo: Any):
    """Build a request whose HTTP session carries ``userinfo``."""
    request = make_mocked_request("POST", "/api/v1/agents/chat/alpha", app=app)
    request[SESSION_OBJECT] = {AUTH_SESSION_OBJECT: {"username": "sess", "user_id": 1, "groups": ["staff"], **userinfo}}
    return request


async def test_http_role_revocation_not_cached(bot, tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, ALLOW_ROLE_ADMIN)
    assert await _enter(bot, request=_session_request(app, roles=["agent_admin"]), app=app) is True
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=_session_request(app, roles=[]), app=app)


async def test_http_role_grant_not_cached(bot, tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, ALLOW_ROLE_ADMIN)
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=_session_request(app, roles=[]), app=app)
    assert await _enter(bot, request=_session_request(app, roles=["agent_admin"]), app=app) is True


async def test_http_role_revocation_with_unhashable_groups(bot, tmp_path, monkeypatch):
    """The evaluator files such a decision under "anonymous"; it must still not be reused."""
    app = _app(tmp_path, monkeypatch, ALLOW_ROLE_ADMIN)
    groups = [{"name": "staff"}]
    assert await _enter(bot, request=_session_request(app, roles=["agent_admin"], groups=groups), app=app) is True
    assert app["abac"]._evaluator.get_stats()["cache_size"] == 0
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=_session_request(app, roles=[], groups=groups), app=app)


async def test_http_assurance_denial_survives_null_userinfo(bot, tmp_path, monkeypatch):
    """A session whose auth object is ``None`` is still denied; logging must not fail open."""
    app = _app(tmp_path, monkeypatch, ALLOW_MFA_ONLY)
    request = _session_request(app)
    request[SESSION_OBJECT] = {AUTH_SESSION_OBJECT: None}
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=request, app=app)


async def test_http_policy_denial_survives_null_userinfo(bot, tmp_path, monkeypatch, caplog):
    """A plain policy deny on a session whose auth object is ``None`` stays a 401 (issue:623000fa9d5f)."""
    app = _app(tmp_path, monkeypatch, ALLOW_ROLE_ADMIN)
    request = _session_request(app)
    request[SESSION_OBJECT] = {AUTH_SESSION_OBJECT: None}
    with caplog.at_level(logging.INFO), pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=request, app=app)
    assert "PBAC: access denied for user=unknown agent=alpha" in caplog.text
    assert "failing open" not in caplog.text


async def test_http_session_leaves_no_cache_entry(bot, tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, ALLOW_ROLE_ADMIN)
    evaluator = app["abac"]._evaluator
    baseline = evaluator.get_stats()["cache_size"]

    assert await _enter(bot, request=_session_request(app, roles=["agent_admin"]), app=app) is True
    assert evaluator.get_stats()["cache_size"] == baseline

    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=_session_request(app, roles=[]), app=app)
    assert evaluator.get_stats()["cache_size"] == baseline

    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("evaluator down")

    monkeypatch.setattr(evaluator, "check_access", boom)
    assert await _enter(bot, request=_session_request(app, roles=["agent_admin"]), app=app) is True
    assert evaluator.get_stats()["cache_size"] == baseline


async def test_http_mfa_required_denied_without_mfa(bot, tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, ALLOW_MFA_ONLY)
    with pytest.raises(web.HTTPUnauthorized) as denied:
        await _enter(bot, request=_session_request(app), app=app)
    assert denied.value.reason == "Access denied to agent 'alpha'"
    assert "allow_mfa_only" not in denied.value.reason


async def test_http_mfa_required_allowed_with_mfa(bot, tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, ALLOW_MFA_ONLY)
    assert await _enter(bot, request=_session_request(app, mfa=True), app=app) is True


async def test_http_auth_method_condition(bot, tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, ALLOW_AUTH_METHOD)
    assert await _enter(bot, request=_session_request(app, auth_method="totp"), app=app) is True
    for userinfo in ({"auth_method": "password"}, {}):
        with pytest.raises(web.HTTPUnauthorized) as denied:
            await _enter(bot, request=_session_request(app, **userinfo), app=app)
        assert denied.value.reason == "Access denied to agent 'alpha'"


async def test_http_amr_condition(bot, tmp_path, monkeypatch, caplog):
    """``amr`` lives only in the session userinfo; a matching method satisfies the policy."""
    app = _app(tmp_path, monkeypatch, ALLOW_AMR)
    with caplog.at_level(logging.WARNING, logger="parrot.bots.abstract"):
        assert await _enter(bot, request=_session_request(app, amr=["pwd", "hwk"]), app=app) is True
    assert "failing open" not in caplog.text  # allowed by the policy, not by an evaluator error
    for userinfo in ({"amr": ["pwd"]}, {"amr": "hwk"}, {}):
        with pytest.raises(web.HTTPUnauthorized) as denied:
            await _enter(bot, request=_session_request(app, **userinfo), app=app)
        assert denied.value.reason == "Access denied to agent 'alpha'"


@pytest.mark.parametrize("raw", ["false", "true", 1])
async def test_http_mfa_needs_literal_true(bot, tmp_path, monkeypatch, raw):
    """A session ``mfa`` that is not the boolean ``True`` does not satisfy ``mfa: true``."""
    app = _app(tmp_path, monkeypatch, ALLOW_MFA_ONLY)
    with pytest.raises(web.HTTPUnauthorized) as denied:
        await _enter(bot, request=_session_request(app, mfa=raw), app=app)
    assert denied.value.reason == "Access denied to agent 'alpha'"


@pytest.mark.parametrize("with_request", [True, False], ids=["request", "no-request"])
async def test_explicit_identity_never_satisfies_amr(bot, tmp_path, monkeypatch, with_request):
    app = _app(tmp_path, monkeypatch, ALLOW_AMR)
    request = _session_request(app, amr=["hwk"]) if with_request else None
    with pytest.raises(web.HTTPUnauthorized) as denied:
        await _enter(
            bot,
            request=request,
            app=app,
            authorized_identity=_identity(groups=("staff",), amr=["hwk"], mfa=True),
        )
    assert denied.value.reason == "Access denied to agent 'alpha'"


@pytest.mark.parametrize("with_request", [True, False], ids=["request", "no-request"])
async def test_explicit_identity_never_satisfies_assurance(bot, tmp_path, monkeypatch, with_request):
    app = _app(tmp_path, monkeypatch, ALLOW_MFA_ONLY)
    request = _session_request(app, mfa=True) if with_request else None
    with pytest.raises(web.HTTPUnauthorized) as denied:
        await _enter(
            bot,
            request=request,
            app=app,
            authorized_identity=_identity(groups=("staff",)),
        )
    assert denied.value.reason == "Access denied to agent 'alpha'"


async def test_deny_policy_with_assurance_unchanged(bot, tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, DENY_WITH_MFA)
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=_session_request(app, mfa=True), app=app)


async def test_inspection_error_follows_branch_fail_mode(bot, tmp_path, monkeypatch, caplog):
    app = _app(tmp_path, monkeypatch, ALLOW_MFA_ONLY)

    def boom(*args: Any, **kwargs: Any) -> tuple[str, ...]:
        raise RuntimeError("policy index unavailable")

    monkeypatch.setattr(abstract_module, "unmet_assurance_conditions", boom)
    with caplog.at_level(logging.WARNING, logger="parrot.bots.abstract"):
        assert await _enter(bot, request=_session_request(app, mfa=True), app=app) is True
    assert "failing open" in caplog.text

    with pytest.raises(web.HTTPUnauthorized) as denied:
        await _enter(
            bot,
            request=_session_request(app, mfa=True),
            app=app,
            authorized_identity=_identity(groups=("staff",)),
        )
    assert denied.value.reason == "Access denied to agent 'alpha'"


async def test_no_pdp_still_fail_open(bot):
    app = web.Application()
    request = _session_request(app)
    assert await _enter(bot, request=request, app=app) is True
    assert await _enter(bot, request=request, app=app, authorized_identity=_identity(groups=("staff",))) is True
