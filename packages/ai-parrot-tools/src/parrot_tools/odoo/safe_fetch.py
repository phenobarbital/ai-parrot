"""Fetch a caller-supplied URL without reaching private networks (SSRF guard).

``set_binary_field`` / ``attach_document`` accept an ``http(s)`` source that a model may choose. A bare
GET would let it read cloud metadata endpoints or internal services and store the bytes in Odoo, so:

* only ``http``/``https`` URLs with a host are fetched;
* every address the host resolves to must be globally routable — the filter runs inside the
  connector's resolver, so the connection uses exactly the checked addresses (no DNS-rebinding gap);
  IP-literal hosts, which aiohttp never resolves, are checked before the request;
* redirects are refused (each hop would need the same checks);
* the download has a timeout and a size cap.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

import aiohttp
from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.resolver import DefaultResolver

MAX_BYTES = 20 * 1024 * 1024
TIMEOUT = aiohttp.ClientTimeout(total=30, connect=10)
_CHUNK = 64 * 1024


class UnsafeSourceError(ValueError):
    """The URL is not fetchable under the guard (scheme, private address, redirect or size)."""


def is_public_address(host: str) -> bool:
    """True when *host* is an IP address that is globally routable and not multicast."""
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    return address.is_global and not address.is_multicast


class PublicOnlyResolver(AbstractResolver):
    """Resolver that drops every non-public address and fails when none is left."""

    def __init__(self, inner: AbstractResolver | None = None) -> None:
        self._inner = inner or DefaultResolver()

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        """Resolve *host* and keep only globally routable addresses."""
        public = [info for info in await self._inner.resolve(host, port, family) if is_public_address(info["host"])]
        if not public:
            raise OSError(f"{host} resolves to no public address")
        return public

    async def close(self) -> None:
        """Close the wrapped resolver."""
        await self._inner.close()


def check_url(url: str) -> str:
    """Return the URL's host after the static checks (scheme, host, IP literal); raise ``UnsafeSourceError``."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeSourceError("only http(s) URLs with a host can be fetched")
    host = parts.hostname
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return host  # a name: checked by PublicOnlyResolver at connect time
    if not is_public_address(host):
        raise UnsafeSourceError("the URL points to a non-public address")
    return host


async def read_capped(session: aiohttp.ClientSession, url: str, max_bytes: int = MAX_BYTES) -> bytes:
    """GET *url* with *session*, refusing redirects and bodies over *max_bytes*."""
    async with session.get(url, allow_redirects=False) as resp:
        if 300 <= resp.status < 400:
            raise UnsafeSourceError("redirects are not followed")
        resp.raise_for_status()
        if resp.content_length is not None and resp.content_length > max_bytes:
            raise UnsafeSourceError(f"the source is larger than {max_bytes} bytes")
        data = bytearray()
        async for chunk in resp.content.iter_chunked(_CHUNK):
            data.extend(chunk)
            if len(data) > max_bytes:
                raise UnsafeSourceError(f"the source is larger than {max_bytes} bytes")
        return bytes(data)


async def fetch_public_url(url: str, max_bytes: int = MAX_BYTES) -> bytes:
    """Download *url* only from public addresses, without redirects, within the timeout and size cap."""
    check_url(url)
    connector = aiohttp.TCPConnector(resolver=PublicOnlyResolver())
    # A name resolving only to private addresses fails inside the connector (OSError from
    # PublicOnlyResolver, surfaced by aiohttp as a connection error): nothing is ever sent to it.
    async with aiohttp.ClientSession(connector=connector, timeout=TIMEOUT) as session:
        return await read_capped(session, url, max_bytes)
