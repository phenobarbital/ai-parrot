"""SSRF guard for URL sources of set_binary_field / attach_document (parrot_tools.odoo.safe_fetch)."""

from __future__ import annotations

import asyncio
import socket
from typing import Any

import aiohttp
import pytest
from aiohttp import web
from aiohttp.abc import AbstractResolver
from aiohttp.test_utils import TestServer

from parrot_tools.odoo import safe_fetch
from parrot_tools.odoo.safe_fetch import PublicOnlyResolver, UnsafeSourceError, check_url, read_capped
from parrot_tools.odoo.toolkit import OdooToolkit


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",  # cloud metadata
        "http://127.0.0.1:8069/web",
        "http://10.0.0.5/x",
        "http://192.168.1.1/x",
        "http://[::1]/x",
        "http://[::ffff:127.0.0.1]/x",
        "http://0.0.0.0/x",
        "http://①②⑦.0.0.1/x",  # yarl (aiohttp's parser) normalizes these to 127.0.0.1 ...
        "http://127。0。0。1/x",  # ... urllib does not: the host must be judged as aiohttp sees it
        "http://１６９.２５４.１６９.２５４/x",
        "http://[64:ff9b::7f00:1]/x",  # NAT64 wrapping loopback
        "http://[2002:7f00:1::]/x",  # 6to4 wrapping loopback
        "http://[fec0::1]/x",  # site-local
        "http://192.88.99.1/x",  # 6to4 relay
        "http://[2001:0:4136:e378:8000:63bf:3fff:fdd2]/x",  # Teredo
        "http://[::127.0.0.1]/x",  # IPv4-compatible IPv6
        "http://[64:ff9b:1:7f00:0:108:808:808]/x",  # local-use NAT64 /48 carrying 127.0.0.1 (not the low 32 bits)
        "http://[::ffff:0:7f00:1]/x",  # IPv4-translated (SIIT)
        "ftp://example.com/x",
        "file:///etc/passwd",
        "https:///nohost",
    ],
)
def test_check_url_refuses_non_public_targets(url: str) -> None:
    with pytest.raises(UnsafeSourceError):
        check_url(url)


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("https://example.com/p.png", "example.com"),  # name: the resolver decides
        ("http://8.8.8.8/p.png", "8.8.8.8"),
        ("http://[2606:4700:4700::1111]/p.png", "2606:4700:4700::1111"),
        ("http://[64:ff9b::808:808]/p.png", "64:ff9b::808:808"),  # well-known NAT64 of a public IPv4
        ("http://[2002:808:808::1]/p.png", "2002:808:808::1"),  # 6to4 of a public IPv4
        ("http://[::ffff:8.8.8.8]/p.png", "::ffff:8.8.8.8"),
    ],
)
def test_check_url_lets_names_and_public_literals_through(url: str, host: str) -> None:
    """Guard against over-denial: ordinary public IPv4/IPv6 (incl. public embeddings) must pass."""
    assert check_url(url) == host


class _FakeResolver(AbstractResolver):
    def __init__(self, hosts: list[str]) -> None:
        self.hosts = hosts

    async def resolve(self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET) -> Any:
        return [
            {"hostname": host, "host": h, "port": port, "family": family, "proto": 0, "flags": 0} for h in self.hosts
        ]

    async def close(self) -> None:
        return None


async def test_resolver_drops_private_addresses() -> None:
    resolver = PublicOnlyResolver(_FakeResolver(["10.0.0.1", "93.184.216.34", "169.254.169.254"]))
    assert [r["host"] for r in await resolver.resolve("mixed.example")] == ["93.184.216.34"]


async def test_resolver_refuses_a_name_with_only_private_addresses() -> None:
    resolver = PublicOnlyResolver(_FakeResolver(["127.0.0.1", "::1"]))
    with pytest.raises(OSError):
        await resolver.resolve("rebind.example")


async def test_private_name_never_gets_a_connection() -> None:
    """End to end through aiohttp: a name resolving to loopback is refused before any byte is sent."""
    hits: list[int] = []

    async def handler(request: web.Request) -> web.Response:
        hits.append(1)
        return web.Response(body=b"secret")

    app = web.Application()
    app.router.add_get("/x", handler)
    async with TestServer(app, host="127.0.0.1") as server:
        connector = aiohttp.TCPConnector(resolver=PublicOnlyResolver(_FakeResolver(["127.0.0.1"])))
        async with aiohttp.ClientSession(connector=connector) as session:
            with pytest.raises(aiohttp.ClientError):
                await read_capped(session, f"http://internal.example:{server.port}/x")
    assert hits == []


async def _serve(handler: Any) -> TestServer:
    app = web.Application()
    app.router.add_get("/x", handler)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    return server


async def test_normalized_loopback_literal_never_reaches_a_real_listener() -> None:
    """The reviewer's bypass, end to end: a circled-digit host is 127.0.0.1 to aiohttp."""
    hits: list[int] = []

    async def handler(request: web.Request) -> web.Response:
        hits.append(1)
        return web.Response(body=b"secret")

    app = web.Application()
    app.router.add_get("/x", handler)
    async with TestServer(app, host="127.0.0.1") as server:
        with pytest.raises(UnsafeSourceError):
            await safe_fetch.fetch_public_url(f"http://①②⑦.0.0.1:{server.port}/x")
    assert hits == []


async def test_guarded_fetch_happy_path_small_body_and_two_hops(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unpatched guard path: loopback stands in for a public host; small bodies and redirects must work."""
    monkeypatch.setattr(safe_fetch, "is_public_address", lambda host: host.split("%")[0] in ("127.0.0.1", "8.8.8.8"))

    async def small(request: web.Request) -> web.Response:
        return web.Response(body=b"img")

    async def hop1(request: web.Request) -> web.Response:
        raise web.HTTPFound("/hop2")

    async def hop2(request: web.Request) -> web.Response:
        raise web.HTTPMovedPermanently("/small")

    async def to_private(request: web.Request) -> web.Response:
        raise web.HTTPFound("http://10.0.0.1/x")

    app = web.Application()
    for path, handler in (("/small", small), ("/hop1", hop1), ("/hop2", hop2), ("/private", to_private)):
        app.router.add_get(path, handler)
    async with TestServer(app, host="127.0.0.1") as server:
        base = f"http://127.0.0.1:{server.port}"
        assert await safe_fetch.fetch_public_url(f"{base}/small") == b"img"
        assert await safe_fetch.fetch_public_url(f"{base}/hop1") == b"img"
        with pytest.raises(UnsafeSourceError, match="non-public"):
            await safe_fetch.fetch_public_url(f"{base}/private")


async def test_one_deadline_covers_the_whole_redirect_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    """Three slow hops each under the deadline must still hit it together."""
    monkeypatch.setattr(safe_fetch, "is_public_address", lambda host: host.split("%")[0] == "127.0.0.1")
    monkeypatch.setattr(safe_fetch, "DEADLINE_S", 0.6)

    async def slow_hop(request: web.Request) -> web.Response:
        await asyncio.sleep(0.25)
        step = int(request.match_info["n"])
        if step < 3:
            raise web.HTTPFound(f"/hop/{step + 1}")
        return web.Response(body=b"img")

    app = web.Application()
    app.router.add_get("/hop/{n}", slow_hop)
    async with TestServer(app, host="127.0.0.1") as server:
        with pytest.raises(TimeoutError):
            await safe_fetch.fetch_public_url(f"http://127.0.0.1:{server.port}/hop/0")


async def test_hostile_location_is_a_clean_refusal() -> None:
    async def bad(request: web.Request) -> web.Response:
        return web.Response(status=302, headers={"Location": "http://[::1/x"})

    server = await _serve(bad)
    try:
        async with aiohttp.ClientSession() as session:
            with pytest.raises(UnsafeSourceError, match="Location"):
                await read_capped(session, str(server.make_url("/x")))
    finally:
        await server.close()


async def test_redirects_are_followed_and_rechecked(monkeypatch: pytest.MonkeyPatch) -> None:
    async def hop(request: web.Request) -> web.Response:
        raise web.HTTPFound("/final")

    async def final(request: web.Request) -> web.Response:
        return web.Response(body=b"img")

    async def to_metadata(request: web.Request) -> web.Response:
        raise web.HTTPFound("http://169.254.169.254/latest/meta-data/")

    async def loop(request: web.Request) -> web.Response:
        raise web.HTTPFound("/loop")

    async def no_location(request: web.Request) -> web.Response:
        return web.Response(status=302)

    app = web.Application()
    for path, handler in (
        ("/x", hop),
        ("/final", final),
        ("/meta", to_metadata),
        ("/loop", loop),
        ("/bare", no_location),
    ):
        app.router.add_get(path, handler)
    async with TestServer(app, host="127.0.0.1") as server:
        async with aiohttp.ClientSession() as session:
            assert await read_capped(session, str(server.make_url("/x"))) == b"img"  # old callers keep working
            with pytest.raises(UnsafeSourceError, match="redirects"):
                await read_capped(session, str(server.make_url("/loop")))
            with pytest.raises(UnsafeSourceError, match="Location"):
                await read_capped(session, str(server.make_url("/bare")))
            # guarded: the local test host is allowed so that the HOP check is what refuses
            monkeypatch.setattr(safe_fetch, "check_url", lambda url: "test" if "127.0.0.1" in str(url) else _real(url))
            with pytest.raises(UnsafeSourceError, match="non-public"):
                await read_capped(session, str(server.make_url("/meta")), guard=True)


_real = safe_fetch.check_url


async def test_read_capped_refuses_oversize_bodies() -> None:
    async def big(request: web.Request) -> web.Response:
        return web.Response(body=b"a" * 2048)

    async def streamed(request: web.Request) -> web.StreamResponse:
        resp = web.StreamResponse()  # chunked: no Content-Length to trust
        await resp.prepare(request)
        for _ in range(4):
            await resp.write(b"b" * 1024)
        return resp

    async def ok(request: web.Request) -> web.Response:
        return web.Response(body=b"img")

    for handler, expected in ((big, "larger"), (streamed, "larger"), (ok, None)):
        server = await _serve(handler)
        try:
            async with aiohttp.ClientSession() as session:
                url = str(server.make_url("/x"))
                if expected is None:
                    assert await read_capped(session, url, max_bytes=1500) == b"img"
                else:
                    with pytest.raises(UnsafeSourceError, match=expected):
                        await read_capped(session, url, max_bytes=1500)
        finally:
            await server.close()


async def test_toolkit_binary_source_refuses_metadata_url_without_fetching(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_session(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("no HTTP session may be opened for a refused URL")

    monkeypatch.setattr(safe_fetch.aiohttp, "ClientSession", no_session)
    with pytest.raises(UnsafeSourceError):
        await OdooToolkit._resolve_binary_source("http://169.254.169.254/latest/meta-data/iam")
