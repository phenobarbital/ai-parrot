"""Fetch a caller-supplied URL without reaching private networks (SSRF guard).

``set_binary_field`` / ``attach_document`` accept an ``http(s)`` source that a model may choose. A bare
GET would let it read cloud metadata endpoints or internal services and store the bytes in Odoo, so:

* the host is judged exactly as aiohttp will connect to it — parsed by ``yarl`` (which applies IDNA/NFKC:
  ``①②⑦.0.0.1`` and ``127。0。0。1`` are ``127.0.0.1``), never by ``urllib``;
* names are resolved by ``PublicOnlyResolver`` inside the connector, so the connection uses exactly the
  checked addresses (no DNS-rebinding gap); IP-literal hosts, which aiohttp never resolves, are checked
  before the request;
* "public" unwraps IPv4 embedded in IPv6 (mapped, 6to4, NAT64) and refuses site-local, Teredo and the
  6to4 relay range, which ``is_global`` alone lets through;
* redirects are followed by hand, at most ``MAX_REDIRECTS``, each hop re-checked the same way;
* environment proxies are never used; the whole chain has ONE deadline (``DEADLINE_S``), not one per hop,
  and the body a size cap.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket

import aiohttp
from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.resolver import DefaultResolver
from yarl import URL

MAX_BYTES = 20 * 1024 * 1024
MAX_REDIRECTS = 3
DEADLINE_S = 30.0  # the whole redirect chain plus the body
CONNECT_TIMEOUT_S = 10.0
_CHUNK = 64 * 1024
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_NAT64_WELL_KNOWN = ipaddress.ip_network("64:ff9b::/96")  # IPv4 in the last 32 bits (RFC 6052)
_DENIED = (
    ipaddress.ip_network("64:ff9b:1::/48"),  # local-use NAT64: the IPv4 position depends on the prefix length
    ipaddress.ip_network("::ffff:0:0:0/96"),  # IPv4-translated (SIIT)
    ipaddress.ip_network("fec0::/10"),  # deprecated site-local
    ipaddress.ip_network("192.88.99.0/24"),  # 6to4 relay anycast
    ipaddress.ip_network("2001::/32"),  # Teredo: tunnels to an arbitrary IPv4
    ipaddress.ip_network("::/96"),  # deprecated IPv4-compatible IPv6
)


class UnsafeSourceError(ValueError):
    """The URL is not fetchable under the guard (scheme, private address, redirects or size)."""


def _embedded_ipv4(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address an IPv6 address carries (mapped, 6to4 or NAT64), if any."""
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address.sixtofour is not None:
        return address.sixtofour
    if address in _NAT64_WELL_KNOWN:
        return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return None


def is_public_address(host: str) -> bool:
    """True when *host* is an IP address that is globally routable, not multicast, not a tunnel to a private one."""
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        embedded = _embedded_ipv4(address)
        if embedded is not None:
            return is_public_address(str(embedded))
    if any(address in net for net in _DENIED if net.version == address.version):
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


def check_url(url: str | URL) -> str:
    """Return the host aiohttp will connect to after the static checks; raise ``UnsafeSourceError``.

    The URL is parsed with ``yarl`` — the parser aiohttp uses — so the host judged here is the host used.
    """
    try:
        parsed = url if isinstance(url, URL) else URL(url)
    except (ValueError, TypeError) as exc:
        raise UnsafeSourceError("the URL cannot be parsed") from exc
    host = parsed.host
    if parsed.scheme not in ("http", "https") or not host:
        raise UnsafeSourceError("only http(s) URLs with a host can be fetched")
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return host  # a name: checked by PublicOnlyResolver at connect time
    if not is_public_address(host):
        raise UnsafeSourceError("the URL points to a non-public address")
    return host


async def _read_body(resp: aiohttp.ClientResponse, max_bytes: int) -> bytes:
    """Read the body, refusing anything over *max_bytes* (declared or streamed)."""
    if resp.content_length is not None and resp.content_length > max_bytes:
        raise UnsafeSourceError(f"the source is larger than {max_bytes} bytes")
    data = bytearray()
    async for chunk in resp.content.iter_chunked(_CHUNK):
        data.extend(chunk)
        if len(data) > max_bytes:
            raise UnsafeSourceError(f"the source is larger than {max_bytes} bytes")
    return bytes(data)


def _next_hop(resp: aiohttp.ClientResponse) -> URL:
    """The absolute URL a redirect points to; a missing or unparsable ``Location`` is ``UnsafeSourceError``."""
    location = resp.headers.get("Location")
    if not location:
        raise UnsafeSourceError("redirect without a Location header")
    try:
        return resp.url.join(URL(location))
    except (ValueError, TypeError) as exc:
        raise UnsafeSourceError("redirect with an unparsable Location header") from exc


async def read_capped(
    session: aiohttp.ClientSession, url: str, max_bytes: int = MAX_BYTES, *, guard: bool = False
) -> bytes:
    """GET *url*, following at most ``MAX_REDIRECTS`` redirects by hand, with a size cap.

    With ``guard`` every hop's URL goes through ``check_url``; together with ``PublicOnlyResolver`` in the
    session's connector that covers every address a connection can be opened to (IP literals here, names
    there). The connected peer is deliberately not re-read: aiohttp releases the connection of a response
    whose body arrived with its headers, so it is not observable reliably.
    """
    current = URL(url)
    for _ in range(MAX_REDIRECTS + 1):
        if guard:
            check_url(current)
        async with session.get(current, allow_redirects=False) as resp:
            if resp.status in _REDIRECTS:
                current = _next_hop(resp)
                continue
            resp.raise_for_status()
            return await _read_body(resp, max_bytes)
    raise UnsafeSourceError(f"more than {MAX_REDIRECTS} redirects")


async def fetch_public_url(url: str, max_bytes: int = MAX_BYTES) -> bytes:
    """Download *url* only from public addresses (every hop), within the timeout and size cap."""
    check_url(url)
    connector = aiohttp.TCPConnector(resolver=PublicOnlyResolver())
    # A name resolving only to private addresses fails inside the connector (OSError from
    # PublicOnlyResolver, surfaced by aiohttp as a connection error): nothing is ever sent to it.
    timeout = aiohttp.ClientTimeout(total=DEADLINE_S, connect=CONNECT_TIMEOUT_S)  # read at call time, like the deadline
    async with aiohttp.ClientSession(connector=connector, timeout=timeout, trust_env=False) as session:
        async with asyncio.timeout(DEADLINE_S):  # one deadline for every hop and the body
            return await read_capped(session, url, max_bytes, guard=True)
