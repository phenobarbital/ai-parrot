"""Behavioral unit coverage for FEAT-953 shared admission."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from pydantic import ValidationError

from parrot.handlers.agent_rate_limit import (
    AgentTalkPrincipal,
    AgentTalkRateLimitConfig,
    AgentTalkRateLimitDecision,
    AgentTalkRateLimiter,
    enforce_agent_talk_rate_limit,
    install_agent_talk_rate_limit,
    resolve_agent_talk_principal,
)
from parrot.handlers.scope import RequestScope


def test_config_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Validate environment/model bounds, booleans, fractions and defaults."""
    assert AgentTalkRateLimitConfig() == AgentTalkRateLimitConfig(requests=60, window_seconds=60)
    assert AgentTalkRateLimitConfig(enabled="true").enabled is True
    for value in (True, 1.1, "1.1", "-1", "0", "10001"):
        with pytest.raises(ValidationError):
            AgentTalkRateLimitConfig(requests=value)
    config = AgentTalkRateLimitConfig()
    with pytest.raises(ValidationError):
        config.requests = 10
    with pytest.raises(ValidationError):
        AgentTalkPrincipal(user_id=True, tenant=None)
    with pytest.raises(ValidationError):
        AgentTalkRateLimitDecision(allowed=True, retry_after=1)
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "false")
    app = web.Application()
    install_agent_talk_rate_limit(app)
    assert app["agent_talk_rate_limiter"] is None
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "true")
    install_agent_talk_rate_limit(app)
    assert app["agent_talk_rate_limiter"] is None
    with pytest.raises(RuntimeError):
        install_agent_talk_rate_limit(web.Application())


@pytest.mark.asyncio
async def test_disabled_has_no_backend_or_identity_io(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabled policy is backward-compatible even without identity/backend wiring."""
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "false")
    request = make_mocked_request("POST", "/", app=web.Application())

    async def fail(*args, **kwargs):
        raise AssertionError("disabled admission must not resolve identity")

    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_session", fail)
    await enforce_agent_talk_rate_limit(request)
    assert "agent_talk_rate_limiter" not in request.app


@pytest.mark.asyncio
async def test_trusted_principal_matrix(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify scope precedence, JWT fallback, conflict/malformed IDs and error handling."""
    app = web.Application()
    request = make_mocked_request("POST", "/", app=app)

    async def session_only(req, *args, **kwargs):
        return {"user_id": "alice"}

    class Resolver:
        async def resolve(self, req):
            return RequestScope(user_id="alice", tenant="tenant-a", groups=frozenset())

    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_session", session_only)
    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_scope_resolver", lambda _: Resolver())
    assert await resolve_agent_talk_principal(request) == AgentTalkPrincipal(user_id="alice", tenant="tenant-a")

    jwt_request = make_mocked_request("POST", "/", app=web.Application())
    jwt_request["_agent_talk_validated_token"] = ("tenant-b", {"sub": 42})

    async def no_session(req, *args, **kwargs):
        return None

    class EmptyResolver:
        async def resolve(self, req):
            return RequestScope(user_id=None, tenant=None, groups=frozenset())

    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_session", no_session)
    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_scope_resolver", lambda _: EmptyResolver())
    assert await resolve_agent_talk_principal(jwt_request) == AgentTalkPrincipal(user_id="42", tenant=None)

    # Rotating the unsigned token prefix must never mint a new quota principal.
    for prefix in ("evil-1", "evil-2"):
        rotated = make_mocked_request("GET", "/", app=web.Application())
        rotated["_agent_talk_validated_token"] = (prefix, {"sub": 42})
        assert await resolve_agent_talk_principal(rotated) == AgentTalkPrincipal(user_id="42", tenant=None)

    conflict = make_mocked_request("POST", "/", app=web.Application())
    conflict["_agent_talk_validated_token"] = ("tenant-b", {"sub": "bob"})

    async def alice_session(req, *args, **kwargs):
        return {"user_id": "alice"}

    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_session", alice_session)
    with pytest.raises(web.HTTPUnauthorized):
        await resolve_agent_talk_principal(conflict)

    async def session_failure(req, *args, **kwargs):
        raise OSError("session backend unavailable")

    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_session", session_failure)
    with pytest.raises(web.HTTPServiceUnavailable):
        await resolve_agent_talk_principal(make_mocked_request("POST", "/", app=web.Application()))


@pytest.mark.asyncio
async def test_atomic_call_contract_and_rejections(monkeypatch: pytest.MonkeyPatch) -> None:
    """Observe single-key EVAL, hashed identity, unique members and safe error mapping."""
    redis = type("Redis", (), {"eval": AsyncMock(side_effect=[[1, 0], [0, 4]])})()
    limiter = AgentTalkRateLimiter(redis, AgentTalkRateLimitConfig(enabled=True, requests=2, window_seconds=5))
    principal = AgentTalkPrincipal(user_id="alice", tenant="tenant-a")
    assert (await limiter.acquire(principal)).allowed is True
    decision = await limiter.acquire(principal)
    assert decision == AgentTalkRateLimitDecision(allowed=False, retry_after=4)
    first_call, second_call = redis.eval.await_args_list
    assert first_call.args[2] == second_call.args[2]
    assert "alice" not in first_call.args[2] and "tenant-a" not in first_call.args[2]
    assert first_call.args[-1] != second_call.args[-1]

    malformed = AgentTalkRateLimiter(
        type("Redis", (), {"eval": AsyncMock(return_value=[1, "0"])})(), AgentTalkRateLimitConfig()
    )
    with pytest.raises(ValueError):
        await malformed.acquire(principal)

    async def never_returns(*args, **kwargs):
        await asyncio.sleep(10)

    timeout_limiter = AgentTalkRateLimiter(type("Redis", (), {"eval": never_returns})(), AgentTalkRateLimitConfig())
    with pytest.raises(TimeoutError):
        await timeout_limiter.acquire(principal)

    app = web.Application()
    app["agent_talk_rate_limiter"] = AgentTalkRateLimiter(
        type("Redis", (), {"eval": AsyncMock(return_value=[0, 4])})(), AgentTalkRateLimitConfig()
    )
    request = make_mocked_request("POST", "/", app=app)
    monkeypatch.setattr(
        "parrot.handlers.agent_rate_limit.resolve_agent_talk_principal", AsyncMock(return_value=principal)
    )
    with pytest.raises(web.HTTPTooManyRequests) as limited:
        await enforce_agent_talk_rate_limit(request)
    assert json.loads(limited.value.text) == {
        "error": "rate_limit_exceeded",
        "message": "AgentTalk rate limit exceeded.",
        "retry_after": 4,
    }
    assert limited.value.headers["Retry-After"] == "4"

    unavailable_app = web.Application()
    unavailable_app["agent_talk_rate_limiter"] = AgentTalkRateLimiter(
        type("Redis", (), {"eval": AsyncMock(side_effect=OSError("unavailable"))})(), AgentTalkRateLimitConfig()
    )
    with pytest.raises(web.HTTPServiceUnavailable) as unavailable:
        await enforce_agent_talk_rate_limit(make_mocked_request("POST", "/", app=unavailable_app))
    assert json.loads(unavailable.value.text)["error"] == "rate_limit_unavailable"

    cancelled_limiter = AgentTalkRateLimiter(
        type("Redis", (), {"eval": AsyncMock(side_effect=asyncio.CancelledError())})(), AgentTalkRateLimitConfig()
    )
    with pytest.raises(asyncio.CancelledError):
        await cancelled_limiter.acquire(principal)


@pytest.mark.asyncio
async def test_installation_state_is_authoritative(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing installation fails closed; an installed disabled policy ignores later env changes."""
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "false")
    installed = web.Application()
    install_agent_talk_rate_limit(installed)
    for value in ("true", "not-a-boolean"):
        monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", value)
        await enforce_agent_talk_rate_limit(make_mocked_request("POST", "/", app=installed))
        with pytest.raises(web.HTTPServiceUnavailable) as missing:
            await enforce_agent_talk_rate_limit(make_mocked_request("POST", "/", app=web.Application()))
        assert json.loads(missing.value.text)["error"] == "rate_limit_unavailable"
        assert missing.value.headers["Retry-After"] == "1"


@pytest.mark.asyncio
async def test_token_claims_follow_canonical_attribute(monkeypatch: pytest.MonkeyPatch) -> None:
    """The configured ID claim wins, and malformed configured or nested claims are denied."""

    async def no_session(req, *args, **kwargs):
        return None

    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_session", no_session)
    monkeypatch.setattr("navigator_auth.conf.AUTH_USERID_ATTRIBUTE", "login", raising=False)
    monkeypatch.setattr("navigator_auth.conf.AUTH_SESSION_OBJECT", "session", raising=False)

    request = make_mocked_request("POST", "/", app=web.Application())
    request["_agent_talk_validated_token"] = (None, {"login": "octo", "user_id": 7})
    assert (await resolve_agent_talk_principal(request)).user_id == "octo"

    for payload in ({"login": ["a"]}, {"session": {"user_id": True}}, {"sub": {"id": 1}}, {"sub": ""}):
        denied = make_mocked_request("POST", "/", app=web.Application())
        denied["_agent_talk_validated_token"] = (None, payload)
        with pytest.raises(web.HTTPUnauthorized):
            await resolve_agent_talk_principal(denied)


@pytest.mark.asyncio
async def test_custom_resolver_denial_and_failure() -> None:
    """A host resolver's denial is preserved and its failure is a 503, never an unscoped quota."""
    for raised, expected in ((web.HTTPForbidden(), web.HTTPForbidden), (OSError(), web.HTTPServiceUnavailable)):

        class Resolver:
            async def resolve(self, req, error=raised):
                raise error

        app = web.Application()
        app["scope_resolver"] = Resolver()
        with pytest.raises(expected):
            await resolve_agent_talk_principal(make_mocked_request("POST", "/", app=app))


def test_agent_talk_rate_limit_documentation_contract() -> None:
    """Validate authored API/config/error docs and run the required techwiki command."""
    repository_root = Path(__file__).resolve().parents[4]
    page_path = repository_root / "wiki" / "bots" / "agent-talk-rate-limiting.md"
    page = page_path.read_text(encoding="utf-8")

    api_symbols = (
        "AgentTalkRateLimitConfig",
        "AgentTalkPrincipal",
        "AgentTalkRateLimitDecision",
        "AgentTalkRateLimiter",
        "install_agent_talk_rate_limit",
        "resolve_agent_talk_principal",
        "enforce_agent_talk_rate_limit",
    )
    for symbol in api_symbols:
        assert f"(ref:parrot.handlers.agent_rate_limit.{symbol})" in page

    configuration_contracts = (
        "| `PARROT_AGENT_TALK_RATE_LIMIT_ENABLED` | `false` |",
        "| `PARROT_AGENT_TALK_RATE_LIMIT_REQUESTS` | `60` |",
        "Decimal integer from 1–10000",
        "| `PARROT_AGENT_TALK_RATE_LIMIT_WINDOW_SECONDS` | `60` |",
        "Decimal integer from 1–86400",
    )
    for contract in configuration_contracts:
        assert contract in page

    required_guidance = (
        "Retry-After",
        '"code":"rate_limit_exceeded","status":429',
        '"code":"rate_limit_unavailable","status":503',
        "Identity is server-owned",
        "Accounting happens at admission",
        "Outages fail closed",
        "Redis failover",
        "custom aiohttp host",
        "PARROT_TEST_REDIS_URL",
        "/bots/{bot_id}/stream/sse",
        "/bots/{bot_id}/stream/ndjson",
        "/bots/{bot_id}/stream/chunked",
    )
    for guidance in required_guidance:
        assert guidance in page

    result = subprocess.run(
        [
            "parrot",
            "sdd",
            "techwiki",
            "check",
            "--spec",
            "sdd/specs/agent-talk-ratelimit.spec.md",
            "--root",
            ".",
        ],
        cwd=repository_root,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "FILL IN" not in page
