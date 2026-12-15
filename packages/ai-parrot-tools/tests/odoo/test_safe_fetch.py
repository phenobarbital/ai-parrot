"""SSRF guard for URL sources of set_binary_field / attach_document (parrot_tools.odoo.safe_fetch)."""

from __future__ import annotations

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
        "ftp://example.com/x",
        "file:///etc/passwd",
        "https:///nohost",
    ],
)
def test_check_url_refuses_non_public_targets(url: str) -> None:
    with pytest.raises(UnsafeSourceError):
        check_url(url)


def test_check_url_lets_names_and_public_literals_through() -> None:
    assert check_url("https://example.com/p.png") == "example.com"  # name: resolver decides
    assert check_url("http://8.8.8.8/p.png") == "8.8.8.8"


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


async def test_read_capped_refuses_redirects_and_oversize_bodies() -> None:
    async def redirect(request: web.Request) -> web.Response:
        raise web.HTTPFound("http://169.254.169.254/")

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

    for handler, expected in ((redirect, "redirect"), (big, "larger"), (streamed, "larger"), (ok, None)):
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
