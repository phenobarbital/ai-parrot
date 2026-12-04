"""Actual Redis and real ingress evidence for FEAT-953; no live LLM calls."""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from redis.asyncio import Redis

from parrot.handlers.agent import AgentTalk
from parrot.handlers.agent_rate_limit import (
    AgentTalkPrincipal,
    AgentTalkRateLimitConfig,
    AgentTalkRateLimiter,
    install_agent_talk_rate_limit,
)
from parrot.handlers.stream import StreamHandler


class _TrackingRedis(Redis):
    """Record only keys and EVAL calls issued through this independently owned client."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.owned_keys: set[str] = set()
        self.eval_calls: list[tuple[Any, ...]] = []

    async def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> Any:
        """Delegate the production Lua unchanged while retaining cleanup evidence."""
        call = (script, numkeys, *keys_and_args)
        self.eval_calls.append(call)
        if numkeys and keys_and_args:
            self.owned_keys.add(str(keys_and_args[0]))
        return await super().eval(script, numkeys, *keys_and_args)


class _SyntheticSession(dict[str, Any]):
    """Minimal already-loaded Navigator session for real decorated HTTP views."""

    def decode(self, key: str) -> None:
        """Return no hydrated user object; trusted quota identity comes from scope."""
        return None


class _Scope:
    """Trusted identity returned by the host-installed scope resolver."""

    def __init__(self, user_id: str, tenant: str | None) -> None:
        self.user_id = user_id
        self.tenant = tenant
        self.is_superuser = False


class _ScopeResolver:
    """Return one server-owned principal independently of request payload fields."""

    def __init__(self, user_id: str, tenant: str | None) -> None:
        self._scope = _Scope(user_id, tenant)

    async def resolve(self, request: web.Request) -> _Scope:
        """Resolve the synthetic authenticated request to its fixed server scope."""
        return self._scope


class _StreamingBot:
    """Record real WebSocket dispatch while yielding deterministic local output."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    @asynccontextmanager
    async def session(self, **kwargs: Any) -> AsyncIterator["_StreamingBot"]:
        """Hold no per-turn resources; the handler enters this around every stream."""
        yield self

    async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[str]:
        """Yield one deterministic response without contacting a provider."""
        self.calls.append((prompt, kwargs))
        yield "answer"


class _BotManager:
    """Resolve the same local bot under every synthetic agent route."""

    def __init__(self, bot: _StreamingBot) -> None:
        self._bot = bot

    async def get_user_bot(self, request: web.Request, bot_id: str) -> None:
        """Keep the integration path on the system-bot lookup."""
        return None

    async def get_bot(self, bot_id: str) -> _StreamingBot:
        """Return the deterministic bot for any route-level agent identifier."""
        return self._bot


class _UnavailableRedis:
    """Fail only the injected client handle without touching the Redis service."""

    async def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> Any:
        """Model a client/backend admission failure before agent dispatch."""
        raise OSError("injected Redis client failure")


@web.middleware
async def _synthetic_auth(request: web.Request, handler: Any) -> web.StreamResponse:
    """Mark requests authenticated and attach an already-loaded local session."""
    request["authenticated"] = True
    request["NAV_SESSION"] = _SyntheticSession(user_id="session-user")
    return await handler(request)


def _set_rate_limit_environment(requests: int, window_seconds: int) -> dict[str, str | None]:
    """Set deterministic installation settings and return values to restore."""
    values = {
        "PARROT_AGENT_TALK_RATE_LIMIT_ENABLED": "true",
        "PARROT_AGENT_TALK_RATE_LIMIT_REQUESTS": str(requests),
        "PARROT_AGENT_TALK_RATE_LIMIT_WINDOW_SECONDS": str(window_seconds),
    }
    previous = {name: os.environ.get(name) for name in values}
    os.environ.update(values)
    return previous


def _restore_environment(previous: dict[str, str | None]) -> None:
    """Restore rate-limit variables exactly after a real application test."""
    for name, value in previous.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def _base_app(redis: Redis, bot: _StreamingBot) -> web.Application:
    """Build a real aiohttp app with trusted identity and a local bot manager."""
    app = web.Application(middlewares=[_synthetic_auth])
    app["redis"] = redis
    app["scope_resolver"] = _ScopeResolver(user_id="quota-user", tenant="quota-tenant")
    app["bot_manager"] = _BotManager(bot)
    return app


def _http_dispatch_mock() -> AsyncMock:
    """Return a downstream-only stub that creates a fresh HTTP response per call."""

    def response(*args: Any, **kwargs: Any) -> web.Response:
        """Return one fresh deterministic response for admitted HTTP work."""
        return web.json_response({"answer": "ok"})

    return AsyncMock(side_effect=response)


@pytest.fixture
async def redis_clients() -> AsyncIterator[tuple[Redis, Redis]]:
    """Own two independent clients to explicit test Redis; clean owned keys only."""
    url = os.environ.get("PARROT_TEST_REDIS_URL")
    if not url:
        pytest.fail("PARROT_TEST_REDIS_URL is required for actual Redis rate-limit evidence")

    first = _TrackingRedis.from_url(url, decode_responses=True)
    second = _TrackingRedis.from_url(url, decode_responses=True)
    try:
        await asyncio.wait_for(asyncio.gather(first.ping(), second.ping()), timeout=2)
    except Exception as exc:
        await asyncio.gather(first.aclose(), second.aclose(), return_exceptions=True)
        pytest.fail(f"PARROT_TEST_REDIS_URL is not reachable ({type(exc).__name__})")

    try:
        yield first, second
    finally:
        keys = first.owned_keys | second.owned_keys
        try:
            if keys:
                await asyncio.wait_for(first.delete(*sorted(keys)), timeout=2)
        finally:
            await asyncio.gather(first.aclose(), second.aclose(), return_exceptions=True)


@pytest.mark.asyncio
async def test_redis_concurrent_admission_is_shared(redis_clients: tuple[Redis, Redis]) -> None:
    """Two independent limiter instances admit exactly N of more than N concurrent calls."""
    first, second = redis_clients
    config = AgentTalkRateLimitConfig(enabled=True, requests=5, window_seconds=30)
    limiters = (AgentTalkRateLimiter(first, config), AgentTalkRateLimiter(second, config))
    principal = AgentTalkPrincipal(user_id=f"shared-{uuid.uuid4()}", tenant=f"tenant-{uuid.uuid4()}")

    decisions = await asyncio.gather(*(limiters[index % 2].acquire(principal) for index in range(18)))

    assert sum(decision.allowed for decision in decisions) == config.requests
    shared_keys = first.owned_keys & second.owned_keys
    assert len(shared_keys) == 1
    shared_key = next(iter(shared_keys))
    assert await first.zcard(shared_key) == config.requests

    other_user = AgentTalkPrincipal(user_id=f"other-{uuid.uuid4()}", tenant=principal.tenant)
    other_tenant = AgentTalkPrincipal(user_id=principal.user_id, tenant=f"other-{uuid.uuid4()}")
    assert (await limiters[0].acquire(other_user)).allowed is True
    assert (await limiters[1].acquire(other_tenant)).allowed is True
    assert len(first.owned_keys | second.owned_keys) == 3


@pytest.mark.asyncio
async def test_redis_rolling_window_ttl_and_replay(redis_clients: tuple[Redis, Redis]) -> None:
    """Execute original Lua and verify cutoff, TTL, retry delay and UUID replay semantics."""
    first, second = redis_clients
    config = AgentTalkRateLimitConfig(enabled=True, requests=3, window_seconds=10)
    limiter = AgentTalkRateLimiter(first, config)
    principal = AgentTalkPrincipal(user_id=f"replay-{uuid.uuid4()}", tenant=f"tenant-{uuid.uuid4()}")

    assert (await limiter.acquire(principal)).allowed is True
    captured_call = first.eval_calls[-1]
    script, numkeys, key, window_ms, limit, member = captured_call
    assert await second.eval(*captured_call) == [1, 0]
    assert await first.zcard(key) == 1

    await first.delete(key)
    seconds, microseconds = await first.time()
    now_ms = seconds * 1000 + microseconds // 1000
    expired_member = f"expired-{uuid.uuid4()}"
    active_members = (f"active-a-{uuid.uuid4()}", f"active-b-{uuid.uuid4()}")
    active_score = now_ms - 4000
    await first.zadd(
        key,
        {
            expired_member: now_ms - window_ms,
            active_members[0]: active_score,
            active_members[1]: active_score,
        },
    )
    await first.pexpire(key, window_ms)

    admitted_member = f"admitted-{uuid.uuid4()}"
    assert await second.eval(script, numkeys, key, window_ms, limit, admitted_member) == [1, 0]
    assert await first.zscore(key, expired_member) is None
    assert await first.zscore(key, active_members[0]) == await first.zscore(key, active_members[1])
    assert await first.zcard(key) == limit
    ttl_before_denial = await first.pttl(key)
    assert 0 < ttl_before_denial <= window_ms

    denied = await second.eval(script, numkeys, key, window_ms, limit, f"denied-{uuid.uuid4()}")
    ttl_after_denial = await first.pttl(key)
    assert denied[0] == 0
    assert 5 <= denied[1] <= 6
    assert 0 < ttl_after_denial <= ttl_before_denial
    assert await first.zcard(key) == limit
    assert member != admitted_member


@pytest.mark.asyncio
async def test_http_and_websocket_share_quota_across_apps(redis_clients: tuple[Redis, Redis]) -> None:
    """Real ingress on two apps consumes one canonical principal budget."""
    first, second = redis_clients
    previous_environment = _set_rate_limit_environment(requests=2, window_seconds=30)
    bot = _StreamingBot()
    http_app = _base_app(first, bot)
    ws_app = _base_app(second, bot)
    install_agent_talk_rate_limit(http_app)
    http_app.router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)
    StreamHandler().configure_routes(ws_app)
    http_client = TestClient(TestServer(http_app))
    ws_client = TestClient(TestServer(ws_app))
    dispatch = _http_dispatch_mock()
    original_dispatch = AgentTalk._run_agent_request
    AgentTalk._run_agent_request = dispatch

    try:
        await asyncio.gather(http_client.start_server(), ws_client.start_server())
        response = await http_client.post(
            "/api/v1/agents/chat/http-agent",
            json={
                "query": "hello",
                "user_id": "forged-http-user",
                "tenant": "forged-http-tenant",
                "session_id": "forged-http-session",
            },
        )
        assert response.status == 200
        assert await response.json() == {"answer": "ok"}
        assert dispatch.await_count == 1

        socket = await ws_client.ws_connect("/bots/ws-agent/stream/ws")
        assert (await socket.receive_json(timeout=2))["type"] == "connection"
        await socket.send_json(
            {
                "type": "stream_request",
                "prompt": "hello",
                "user_id": "forged-ws-user",
                "tenant": "forged-ws-tenant",
                "session_id": "forged-ws-session",
            }
        )
        assert (await socket.receive_json(timeout=2))["type"] == "stream_start"
        assert (await socket.receive_json(timeout=2)) == {"type": "content", "data": "answer"}
        assert (await socket.receive_json(timeout=2))["type"] == "stream_complete"
        await socket.close()

        reconnected = await ws_client.ws_connect("/bots/other-agent/stream/ws")
        assert (await reconnected.receive_json(timeout=2))["type"] == "connection"
        await reconnected.send_json(
            {
                "type": "stream_request",
                "prompt": "evade",
                "user_id": "different-forged-user",
                "tenant": "different-forged-tenant",
                "session_id": "different-forged-session",
            }
        )
        rejection = await reconnected.receive_json(timeout=2)
        assert rejection == {
            "type": "error",
            "code": "rate_limit_exceeded",
            "status": 429,
            "message": "AgentTalk rate limit exceeded.",
            "retry_after": rejection["retry_after"],
            "session_id": "different-forged-session",
            "turn_id": rejection["turn_id"],
        }
        assert rejection["retry_after"] >= 1
        assert isinstance(rejection["turn_id"], str) and rejection["turn_id"]
        await reconnected.send_json({"type": "ping"})
        assert await reconnected.receive_json(timeout=2) == {"type": "pong"}
        await reconnected.close()

        # Only the admitted prompt reaches the bot. Which payload fields are forwarded to it is
        # not part of the quota contract, so this evidence must not pin client-supplied identity.
        assert [prompt for prompt, _ in bot.calls] == ["hello"]
    finally:
        AgentTalk._run_agent_request = original_dispatch
        await asyncio.gather(http_client.close(), ws_client.close(), return_exceptions=True)
        _restore_environment(previous_environment)


@pytest.mark.asyncio
async def test_backend_failure_blocks_work_and_recovery_retains_quota(redis_clients: tuple[Redis, Redis]) -> None:
    """Injected client failure never dispatches, and restored client still sees consumed slots."""
    first, second = redis_clients
    previous_environment = _set_rate_limit_environment(requests=1, window_seconds=30)
    config = AgentTalkRateLimitConfig(enabled=True, requests=1, window_seconds=30)
    app = _base_app(first, _StreamingBot())
    install_agent_talk_rate_limit(app)
    app.router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)
    client = TestClient(TestServer(app))
    dispatch = _http_dispatch_mock()
    original_dispatch = AgentTalk._run_agent_request
    AgentTalk._run_agent_request = dispatch

    try:
        await client.start_server()
        admitted = await client.post("/api/v1/agents/chat/agent", json={"query": "first"})
        assert admitted.status == 200
        assert await admitted.json() == {"answer": "ok"}
        assert dispatch.await_count == 1

        app["agent_talk_rate_limiter"] = AgentTalkRateLimiter(_UnavailableRedis(), config)
        unavailable = await client.post("/api/v1/agents/chat/agent", json={"query": "must-not-dispatch"})
        assert unavailable.status == 503
        assert (await unavailable.json())["error"] == "rate_limit_unavailable"
        assert dispatch.await_count == 1

        app["agent_talk_rate_limiter"] = AgentTalkRateLimiter(second, config)
        retained = await client.post("/api/v1/agents/chat/other-agent", json={"query": "still-limited"})
        assert retained.status == 429
        assert (await retained.json())["error"] == "rate_limit_exceeded"
        assert dispatch.await_count == 1
    finally:
        AgentTalk._run_agent_request = original_dispatch
        await client.close()
        _restore_environment(previous_environment)
