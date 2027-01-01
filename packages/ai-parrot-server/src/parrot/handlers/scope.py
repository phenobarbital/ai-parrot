"""Neutral request scope seam shared by UI surfaces and Agent Studio (FEAT-605 M1)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from aiohttp import web
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session import get_session
from navigator_session.data import SessionData
from parrot.auth.session_identity import resolve_user_id

logger = logging.getLogger(__name__)

SCOPE_RESOLVER_APP_KEY = "scope_resolver"
LEGACY_SCOPE_RESOLVER_APP_KEY = "ui_surfaces_scope_resolver"
SUPERUSER_GROUP = "superuser"
VISIBILITY_LEVELS: frozenset[str] = frozenset({"private", "tenant", "groups"})
VisibilityLevel = Literal["private", "tenant", "groups"]
ActiveProgramSelector = Callable[[str, str], Awaitable[str | None]]
NAVIGATOR_ACTIVE_PROGRAM_SELECTOR = web.AppKey[ActiveProgramSelector]("navigator_active_program_selector")
_SELECTOR_TIMEOUT_SECONDS = 5.0

__all__ = [
    "ActiveProgramSelector",
    "EMPTY_SCOPE",
    "LEGACY_SCOPE_RESOLVER_APP_KEY",
    "NAVIGATOR_ACTIVE_PROGRAM_SELECTOR",
    "NavigatorTenantResolver",
    "RequestScope",
    "SCOPE_RESOLVER_APP_KEY",
    "SUPERUSER_GROUP",
    "ScopeResolver",
    "SessionScopeResolver",
    "VISIBILITY_LEVELS",
    "VisibilityLevel",
    "get_scope_resolver",
    "has_installed_resolver",
    "install_navigator_tenant_resolver",
    "is_superuser_session",
    "normalize_visibility",
    "resolve_request_tenant",
    "scope_grants",
    "scope_grants_read",
]


@dataclass(frozen=True)
class RequestScope:
    """Caller identity + host-computed gates for one request.

    Changing only ``tenant`` with ``dataclasses.replace`` carries over the
    existing ``tenants`` set, even when setting ``tenant=None``. To switch the
    active tenant and limit read membership to B, use
    ``replace(scope, tenant="B", tenants=frozenset())``. Normalization adds B
    to the empty set. To clear both the active tenant and all read memberships,
    use ``replace(scope, tenant=None, tenants=frozenset())``.

    Attributes:
        user_id: Authenticated caller id, or ``None``.
        tenant: The caller's single tenant, or ``None``.
        groups: Opaque group memberships.
        is_superuser: Sees every record of ``tenant`` regardless of visibility.
        may_author: Host gate for authoring operations. Defaults to ``True`` for
            backward compatibility, which grants authoring to every caller of the
            scope; a host that installs a ``ScopeResolver`` MUST set it explicitly
            (the metric, surface and studio write lanes trust it as-is).
        may_administer: Host gate granting tenant-wide administration.
        studio_enabled: Host gate for the Agent Studio surface.
        tenants: Non-empty tenant memberships for opt-in reads; always includes
            a non-empty tenant. Writes and partitions continue to use tenant.
    """

    user_id: str | None
    tenant: str | None
    groups: frozenset[str]
    is_superuser: bool = False
    may_author: bool = True
    may_administer: bool = False
    studio_enabled: bool = True
    tenants: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        """Normalize membership and include the non-empty single tenant.

        Accept a non-string iterable of strings and store a frozenset; drop
        empty strings. Preserve the existing single tenant without changes.

        Raises:
            TypeError: Membership is str/bytes or contains a non-string.
        """
        if isinstance(self.tenants, (str, bytes)):
            raise TypeError("tenants must be a non-string iterable of strings")

        normalized: set[str] = set()
        for tenant in self.tenants:
            if not isinstance(tenant, str):
                raise TypeError("tenants must contain only strings")
            if tenant:
                normalized.add(tenant)

        if isinstance(self.tenant, str) and self.tenant:
            normalized.add(self.tenant)

        object.__setattr__(self, "tenants", frozenset(normalized))


#: Scope of an unauthenticated/unresolvable caller.
EMPTY_SCOPE = RequestScope(user_id=None, tenant=None, groups=frozenset(), is_superuser=False)
RequestScope.EMPTY = EMPTY_SCOPE  # type: ignore[attr-defined]  # FEAT-535 `SurfaceScope.EMPTY`


class ScopeResolver(Protocol):
    """Host-pluggable resolver installed at ``app["scope_resolver"]``."""

    async def resolve(self, request: web.Request) -> RequestScope:
        """Resolve the caller's scope for this request."""
        ...


def is_superuser_session(userinfo: dict, user: Any = None) -> bool:
    """Derive admin/superuser status, mirroring ``navigator_auth.decorators._check_superuser``.

    Args:
        userinfo: The session's ``AUTH_SESSION_OBJECT`` dict.
        user: The decoded session user object, if any.

    Returns:
        True when ``superuser``/``is_superuser`` is True, or the caller belongs to the superuser group.
    """
    if userinfo.get("superuser") is True or userinfo.get("is_superuser") is True:
        return True
    groups = userinfo.get("groups")
    # Membership only on a real collection: `in` on a str is substring matching.
    if isinstance(groups, (list, tuple, set, frozenset)) and SUPERUSER_GROUP in groups:
        return True
    if user is not None and hasattr(user, "groups"):
        for group in user.groups:
            name = getattr(group, "group", None) or getattr(group, "group_name", None)
            if name == SUPERUSER_GROUP:
                return True
    return False


def _session_memberships(session: SessionData | None) -> tuple[list[str], frozenset[str], bool]:
    """Read Navigator programs, groups and superuser status without choosing a tenant."""
    userinfo = session.get(AUTH_SESSION_OBJECT) if session is not None else None
    if not isinstance(userinfo, dict):
        return [], frozenset(), False

    programs = userinfo.get("programs")
    programs_list = [p for p in programs if isinstance(p, str)] if isinstance(programs, (list, tuple)) else []
    groups_raw = userinfo.get("groups")
    groups = (
        frozenset(g for g in groups_raw if isinstance(g, str)) if isinstance(groups_raw, (list, tuple)) else frozenset()
    )
    superuser_raw = userinfo.get("superuser")
    return programs_list, groups, superuser_raw if isinstance(superuser_raw, bool) else False


class SessionScopeResolver:
    """Default resolver: reads the navigator-auth session.

    Resolves ``tenant`` from ``session[AUTH_SESSION_OBJECT]["programs"]``
    ONLY when that list has exactly one entry — never ``programs[0]`` for a
    multi-program session. All non-empty string programs populate ``tenants``;
    the single-tenant computation and early returns retain their existing
    behavior. Every value read from the session ``Mapping`` is type-checked,
    never truth-checked.
    """

    async def resolve(self, request: web.Request) -> RequestScope:
        """Resolve the caller's scope from the navigator-auth session.

        Args:
            request: The incoming aiohttp request.

        Returns:
            A :class:`RequestScope`; owner-only (no tenant) on any failure.
        """
        try:
            session = await get_session(request)
        except Exception:  # noqa: BLE001 - fail closed, never let a broken
            # session backend (or a test double lacking `.get()`) leak past
            # this resolver as an exception; an EMPTY_SCOPE is always safe.
            session = None

        user_id = resolve_user_id(request, session)

        programs_list, groups, is_superuser = _session_memberships(session)
        tenant = programs_list[0] if len(programs_list) == 1 else None

        return RequestScope(
            user_id=user_id,
            tenant=tenant,
            groups=groups,
            is_superuser=is_superuser,
            tenants=frozenset(p for p in programs_list if p),
        )


class NavigatorTenantResolver:
    """Resolve the active program from server state for the current user and session.

    The async selector receives only the authenticated user ID and Navigator
    session ID. Return None for no selection. A stale selection must remain
    explicit so that it cannot silently switch the user to another program.
    """

    def __init__(self, selector: ActiveProgramSelector) -> None:
        """Bind the host's session-specific active program lookup."""
        self._selector = selector
        self._selections = web.RequestKey("navigator_active_program", dict[tuple[str, str], str | None])

    async def resolve(self, request: web.Request) -> RequestScope:
        """Validate the selected program before RequestScope adds it to memberships.

        Raises:
            web.HTTPForbidden: The explicit selection is outside current membership.
            web.HTTPServiceUnavailable: The session or active program lookup failed, or the
                selector missed its deadline.
            web.HTTPException: Any HTTP response raised by the lookup, unchanged.
        """
        stage = "session"
        try:
            session = await get_session(request)
            user_id = resolve_user_id(request, session)
            if user_id is None:
                return EMPTY_SCOPE
            programs, groups, is_superuser = _session_memberships(session)
            tenants = frozenset(program for program in programs if program.strip())
            selected = None
            if session is not None:
                # Authorization and dispatch can resolve the same HTTP request independently.
                # Pin the first decision, but recheck membership on every use. A WebSocket
                # reuses its handshake request for every turn, so it is never pinned.
                websocket = request.headers.get("Upgrade", "").lower() == "websocket"
                selections = {} if websocket else request.setdefault(self._selections, {})
                key = (user_id, session.session_id)
                if key not in selections:
                    proposed = None
                    if tenants:
                        stage = "selection"
                        async with asyncio.timeout(_SELECTOR_TIMEOUT_SECONDS):
                            proposed = await self._selector(*key)
                    if proposed is None and len(tenants) == 1:
                        proposed = next(iter(tenants))
                    selections.setdefault(key, proposed)
                selected = selections[key]
        except web.HTTPException:
            raise
        except Exception as error:
            # Class name only: provider messages may carry user or credential data.
            logger.error("Navigator tenant lookup failed during %s (%s)", stage, type(error).__name__)
            raise web.HTTPServiceUnavailable(reason="Navigator tenant lookup unavailable") from error

        if selected is not None and (not isinstance(selected, str) or selected not in tenants):
            raise web.HTTPForbidden(reason="Navigator active program is not permitted")

        return RequestScope(
            user_id=user_id,
            tenant=selected,
            groups=groups,
            is_superuser=is_superuser,
            tenants=tenants,
        )


_DEFAULT_RESOLVER = SessionScopeResolver()


def _app_get(app: Any, key: str) -> Any:
    try:
        return app.get(key)
    except AttributeError:
        return None


def has_installed_resolver(app: Any) -> bool:
    """True when the host installed a resolver under either key ("opted-in host")."""
    return _app_get(app, SCOPE_RESOLVER_APP_KEY) is not None or _app_get(app, LEGACY_SCOPE_RESOLVER_APP_KEY) is not None


def install_navigator_tenant_resolver(app: web.Application) -> None:
    """Install active program selection before serving requests, preserving host resolvers.

    Set the exported aiohttp key ``NAVIGATOR_ACTIVE_PROGRAM_SELECTOR`` before
    configuring authentication. Read only validated server-side session state,
    keyed by both subject and session. Return None only for no selection.
    For example, given a server-owned mapping of active programs::

        async def select_program(user_id: str, session_id: str) -> str | None:
            return active_programs.get((user_id, session_id))

        app[NAVIGATOR_ACTIVE_PROGRAM_SELECTOR] = select_program
        install_navigator_tenant_resolver(app)

    Without this setting the default session resolver remains implicit.

    Installing the adapter makes :func:`has_installed_resolver` true, which changes more than
    chat authorization:

    * Agent Studio storage is partitioned by the selected program. Global records are no longer
      visible, and a caller with no tenant is refused, superusers included. Studio tenants must
      match the storage slug rule (lowercase letters, digits, ``_`` and ``-``).
    * Memberships come only from the server-side session. Programs or tenants carried as token
      claims are ignored.
    * The AgentTalk rate limiter takes the caller from this resolver. A validated token with no
      identity on the request or session is refused, and a token claim naming another user is
      no longer compared with that identity.
    * Rate-limit quota is counted per (selected program, user), so switching programs draws on a
      separate quota. A WebSocket keeps the quota of the program chosen at the handshake, while
      authorization follows the current selection.
    """
    if has_installed_resolver(app):
        return
    selector = app.get(NAVIGATOR_ACTIVE_PROGRAM_SELECTOR)
    if selector is not None:
        app[SCOPE_RESOLVER_APP_KEY] = NavigatorTenantResolver(selector)


def get_scope_resolver(app: Any) -> ScopeResolver:
    """``app["scope_resolver"]`` → ``app["ui_surfaces_scope_resolver"]`` → module default."""
    return _app_get(app, SCOPE_RESOLVER_APP_KEY) or _app_get(app, LEGACY_SCOPE_RESOLVER_APP_KEY) or _DEFAULT_RESOLVER


async def resolve_request_tenant(app: Any, request: web.Request) -> str | None:
    """Return the server-resolved tenant for ``request``, never client input.

    Returns:
        The installed resolver's :attr:`RequestScope.tenant`, or ``None`` when
        no resolver is installed, the resolver reports no tenant (``None`` or
        an empty string), or the resolver fails unexpectedly. ``None`` means
        the global skill view.

    Raises:
        web.HTTPException: Re-raised unchanged when the resolver denies the
            request (for example ``HTTPUnauthorized`` / ``HTTPForbidden``), so a
            denied request never proceeds with the global skill view.
    """
    if not has_installed_resolver(app):
        return None
    try:
        tenant = (await get_scope_resolver(app).resolve(request)).tenant
    except web.HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - a broken resolver falls back to the global view
        logger.debug("Unable to resolve request tenant: %s", exc)
        return None
    return tenant or None


def normalize_visibility(value: Any) -> str:
    """Return ``value`` (str or enum with ``.value``) as a known visibility level; else ``"private"``."""
    raw = getattr(value, "value", value)
    if isinstance(raw, str) and raw in VISIBILITY_LEVELS:
        return raw
    return "private"


def scope_grants(*, tenant: str | None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope) -> bool:
    """Pure grant rule; ignores ownership.

    Args:
        tenant: The record's tenant.
        visibility: The record's visibility level.
        allowed_groups: Groups permitted to access a groups-visible record.
        scope: The caller's request scope.

    Returns:
        True when both tenants are non-None and equal, and the caller is a
        superuser or administrator, visibility is tenant, or visibility is
        groups with an intersection. The tenant gate applies before either
        privilege bypass. Ownership is not checked.
    """
    if scope.tenant is None or tenant is None or tenant != scope.tenant:
        return False
    if scope.is_superuser or scope.may_administer:
        return True
    level = normalize_visibility(visibility)
    if level == "tenant":
        return True
    if level == "groups":
        return bool(scope.groups & set(allowed_groups))
    return False


def scope_grants_read(
    *, tenant: str | None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope
) -> bool:
    """Pure multi-tenant READ grant rule; ignore ownership, never authorize writes.

    Args:
        tenant: The record's tenant.
        visibility: The record's visibility level.
        allowed_groups: Groups permitted to access a groups-visible record.
        scope: The caller's request scope.

    Returns:
        True for a record in the caller's tenant memberships when the caller
        is a superuser, an administrator of the active tenant, or visibility
        is tenant or groups with an intersection. Membership is checked before
        either privilege bypass; administrators bypass visibility only for
        the active tenant. Ownership is not checked and writes are not granted.
    """
    if tenant is None or tenant not in scope.tenants:
        return False
    if scope.is_superuser:
        return True
    if scope.may_administer and tenant == scope.tenant:
        return True
    level = normalize_visibility(visibility)
    if level == "tenant":
        return True
    if level == "groups":
        return bool(scope.groups & set(allowed_groups))
    return False
