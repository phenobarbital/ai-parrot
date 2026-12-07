"""Unit tests for WebhookSubscriber.

FEAT-176 — Lifecycle Events System (TASK-1192).

Tests use an in-process aiohttp stub server (via pytest-aiohttp) to verify
POST body, HMAC signature, retry on 5xx, and give-up on 4xx.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import pytest
from aiohttp import web

from parrot.core.events.lifecycle.events import AfterInvokeEvent
from navigator_eventbus.lifecycle.provider import EventProvider
from navigator_eventbus.lifecycle.registry import EventRegistry
from navigator_eventbus.lifecycle.subscribers.webhook import WebhookSubscriber
from navigator_eventbus.lifecycle.trace import TraceContext


# ---------------------------------------------------------------------------
# Stub server fixture
# ---------------------------------------------------------------------------

@pytest.fixture
async def stub_server(aiohttp_server: pytest.FixtureRequest):
    """In-process aiohttp server that records every POST and returns 200."""
    received: list[dict] = []

    async def handler(request: web.Request) -> web.Response:
        body = await request.read()
        received.append({
            "body": body,
            "signature": request.headers.get("X-Parrot-Signature"),
        })
        return web.Response(status=200)

    app = web.Application()
    app.router.add_post("/hook", handler)
    server = await aiohttp_server(app)
    yield server, received


@pytest.fixture
async def retry_server(aiohttp_server: pytest.FixtureRequest):
    """Server that returns 500 twice then 200, recording request count."""
    call_count: list[int] = [0]

    async def handler(request: web.Request) -> web.Response:
        call_count[0] += 1
        if call_count[0] < 3:
            return web.Response(status=500)
        return web.Response(status=200)

    app = web.Application()
    app.router.add_post("/hook", handler)
    server = await aiohttp_server(app)
    yield server, call_count


@pytest.fixture
async def server_404(aiohttp_server: pytest.FixtureRequest):
    """Server that always returns 404 — should not be retried."""
    call_count: list[int] = [0]

    async def handler(request: web.Request) -> web.Response:
        call_count[0] += 1
        return web.Response(status=404)

    app = web.Application()
    app.router.add_post("/hook", handler)
    server = await aiohttp_server(app)
    yield server, call_count


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestWebhookSubscriber:
    def test_protocol_conformance(self) -> None:
        """WebhookSubscriber conforms to EventProvider."""
        assert isinstance(WebhookSubscriber(url="http://example.com"), EventProvider)

    @pytest.mark.asyncio
    async def test_posts_event_body(self, stub_server: tuple) -> None:
        """POST body matches json.dumps(event.to_dict())."""
        server, received = stub_server
        sub = WebhookSubscriber(url=str(server.make_url("/hook")))
        reg = EventRegistry(forward_to_global=False)
        reg.add_provider(sub)
        await reg.emit(AfterInvokeEvent(trace_context=TraceContext.new_root()))
        await sub.aclose()
        assert len(received) == 1
        payload = json.loads(received[0]["body"])
        assert payload["event_class"] == "AfterInvokeEvent"

    @pytest.mark.asyncio
    async def test_hmac_signature(self, stub_server: tuple) -> None:
        """When secret is set, X-Parrot-Signature is sha256=<hmac> of the body."""
        server, received = stub_server
        secret = "topsecret"
        sub = WebhookSubscriber(url=str(server.make_url("/hook")), secret=secret)
        reg = EventRegistry(forward_to_global=False)
        reg.add_provider(sub)
        await reg.emit(AfterInvokeEvent(trace_context=TraceContext.new_root()))
        await sub.aclose()
        body = received[0]["body"]
        expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        assert received[0]["signature"] == expected

    @pytest.mark.asyncio
    async def test_no_signature_without_secret(self, stub_server: tuple) -> None:
        """Without a secret, X-Parrot-Signature header is absent."""
        server, received = stub_server
        sub = WebhookSubscriber(url=str(server.make_url("/hook")))
        reg = EventRegistry(forward_to_global=False)
        reg.add_provider(sub)
        await reg.emit(AfterInvokeEvent(trace_context=TraceContext.new_root()))
        await sub.aclose()
        assert received[0]["signature"] is None

    @pytest.mark.asyncio
    async def test_retry_on_5xx(self, retry_server: tuple) -> None:
        """POST is retried on 5xx until success within max_attempts."""
        server, call_count = retry_server
        sub = WebhookSubscriber(
            url=str(server.make_url("/hook")),
            max_attempts=3,
            timeout_seconds=2.0,
        )
        reg = EventRegistry(forward_to_global=False)
        reg.add_provider(sub)

        # Patch asyncio.sleep to speed up the test (don't actually wait).
        import unittest.mock
        with unittest.mock.patch("navigator_eventbus.lifecycle.subscribers.webhook.asyncio.sleep"):
            await reg.emit(AfterInvokeEvent(trace_context=TraceContext.new_root()))

        await sub.aclose()
        # 2 failures + 1 success = 3 attempts total
        assert call_count[0] == 3

    @pytest.mark.asyncio
    async def test_no_retry_on_4xx(self, server_404: tuple) -> None:
        """4xx responses are NOT retried — exactly one attempt."""
        server, call_count = server_404
        sub = WebhookSubscriber(
            url=str(server.make_url("/hook")),
            max_attempts=3,
        )
        reg = EventRegistry(forward_to_global=False)
        reg.add_provider(sub)
        await reg.emit(AfterInvokeEvent(trace_context=TraceContext.new_root()))
        await sub.aclose()
        assert call_count[0] == 1

    @pytest.mark.asyncio
    async def test_aclose_closes_session(self) -> None:
        """aclose() closes the underlying aiohttp.ClientSession."""
        sub = WebhookSubscriber(url="http://127.0.0.1:9999/never")
        # Force session creation.
        await sub._ensure_session()
        assert sub._session is not None
        assert not sub._session.closed
        await sub.aclose()
        assert sub._session.closed

    @pytest.mark.asyncio
    async def test_event_classes_filter(self, stub_server: tuple) -> None:
        """event_classes restricts which events trigger a POST."""
        from parrot.core.events.lifecycle.events import BeforeInvokeEvent
        server, received = stub_server
        # Only subscribe to BeforeInvokeEvent.
        sub = WebhookSubscriber(
            url=str(server.make_url("/hook")),
            event_classes=[BeforeInvokeEvent],
        )
        reg = EventRegistry(forward_to_global=False)
        reg.add_provider(sub)
        trace = TraceContext.new_root()
        await reg.emit(AfterInvokeEvent(trace_context=trace))   # should NOT POST
        await reg.emit(BeforeInvokeEvent(trace_context=trace))  # should POST
        await sub.aclose()
        assert len(received) == 1
        payload = json.loads(received[0]["body"])
        assert payload["event_class"] == "BeforeInvokeEvent"


@pytest.mark.asyncio
async def test_exported_webhook_redacts_invoke_content(stub_server: tuple) -> None:
    """FEAT-971 AC27: the exported subscriber posts invoke content as null, keeps turn_id and identity."""
    from parrot.core.events.lifecycle import WebhookSubscriber as Exported
    from parrot.core.events.lifecycle.subscribers import WebhookSubscriber as FromSubscribers
    from parrot.core.events.lifecycle.events import BeforeInvokeEvent, InvokeFailedEvent

    assert Exported is FromSubscribers
    server, received = stub_server
    secret = "s"
    sub = Exported(url=str(server.make_url("/hook")), secret=secret)
    reg = EventRegistry(forward_to_global=False)
    reg.add_provider(sub)
    after = AfterInvokeEvent(trace_context=TraceContext.new_root(), question="q", response="r", turn_id="t")
    failed = InvokeFailedEvent(trace_context=TraceContext.new_root(), question="q", turn_id="t")
    before = BeforeInvokeEvent(trace_context=TraceContext.new_root(), question="q")
    for evt in (after, failed, before):
        await reg.emit(evt)
    await sub.aclose()
    bodies = {json.loads(r["body"])["event_class"]: json.loads(r["body"]) for r in received}
    assert bodies["AfterInvokeEvent"]["question"] is None and bodies["AfterInvokeEvent"]["response"] is None
    assert bodies["AfterInvokeEvent"]["turn_id"] == "t"
    assert bodies["AfterInvokeEvent"]["event_id"] == after.event_id
    assert bodies["InvokeFailedEvent"]["question"] is None and bodies["InvokeFailedEvent"]["turn_id"] == "t"
    assert bodies["InvokeFailedEvent"]["event_id"] == failed.event_id
    assert bodies["BeforeInvokeEvent"]["question"] == "q"
    for r in received:
        expected = "sha256=" + hmac.new(secret.encode(), r["body"], hashlib.sha256).hexdigest()
        assert r["signature"] == expected


async def _forward_through_bus(serializer=None) -> dict:
    """Emit an AfterInvokeEvent through a bus-attached registry carrying the exported
    WebhookSubscriber(forward_to_bus=True); return the payload forwarded to the bus."""
    import asyncio
    from unittest.mock import AsyncMock

    from parrot.core.events.lifecycle import WebhookSubscriber as ExportedWebhook

    bus = AsyncMock()
    registry = EventRegistry(forward_to_global=False)
    registry.attach_bus(bus, serializer=serializer)
    sub = ExportedWebhook(url="https://example.invalid", forward_to_bus=True)
    sub._post_with_retry = AsyncMock()
    registry.add_provider(sub)
    await registry.emit(
        AfterInvokeEvent(
            trace_context=TraceContext.new_root(),
            question="private prompt",
            response="private answer",
        )
    )
    await asyncio.sleep(0)
    assert json.loads(sub._post_with_retry.call_args.args[0])["question"] is None
    return bus.emit.call_args.args[1]


async def test_exported_webhook_redacts_bus_forward() -> None:
    """FEAT-971 — forward_to_bus must not publish the question/response either."""
    payload = await _forward_through_bus()
    assert payload["question"] is None
    assert payload["response"] is None


async def test_exported_webhook_bus_forward_keeps_registry_serializer() -> None:
    """The redacting serializer composes with (does not replace) the registry-level one."""
    seen: list = []

    def registry_serializer(event):
        seen.append(event)
        return {**event.to_dict(), "via_registry": True}

    payload = await _forward_through_bus(registry_serializer)
    assert payload["via_registry"] is True
    assert payload["question"] is None and payload["response"] is None
    assert seen and seen[0].question is None
