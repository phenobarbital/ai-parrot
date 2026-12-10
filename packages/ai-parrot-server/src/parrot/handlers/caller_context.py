"""Bind the authenticated HTTP user to the data-catalog gates for the length of one request."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any

from aiohttp import web
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session import get_session

from parrot.auth.permission import PermissionContext, UserSession
from parrot.datacatalog.caller import request_caller
from parrot.handlers.scope import RequestScope, get_scope_resolver

_COLLECTION_TYPES = (list, tuple, set, frozenset)
logger = logging.getLogger(__name__)


def _strings(raw: Any) -> frozenset[str]:
    """Return non-empty strings from a list/tuple/set/frozenset; ignore any other type."""
    if not isinstance(raw, _COLLECTION_TYPES):
        return frozenset()
    return frozenset(item for item in raw if isinstance(item, str) and item)


async def permission_context_for(request: web.Request, scope: RequestScope) -> PermissionContext | None:
    """Build a ``PermissionContext`` from server-resolved request and session claims only."""
    if not scope.user_id:
        return None

    roles: set[str] = set()
    login: dict[str, str] = {}
    user = getattr(request, "user", None)
    if user is not None:
        roles.update(_strings(getattr(user, "roles", None)))

    try:
        session = await get_session(request)
    except Exception:  # noqa: BLE001 - fail closed without leaking session backend errors
        session = None

    if session is not None:
        try:
            roles.update(_strings(session.get("roles")))
            userinfo = session.get(AUTH_SESSION_OBJECT)
            if isinstance(userinfo, dict):
                roles.update(_strings(userinfo.get("roles")))
                for name in ("username", "email"):
                    value = userinfo.get(name)
                    if isinstance(value, str) and value:
                        login[name] = value
        except Exception:  # noqa: BLE001
            logger.debug("Session roles could not be read", exc_info=True)

    tenant_id = scope.tenant or (next(iter(sorted(scope.tenants))) if scope.tenants else scope.user_id)
    return PermissionContext(
        session=UserSession(
            user_id=scope.user_id,
            tenant_id=tenant_id,
            roles=frozenset(roles),
            metadata={"groups": sorted(scope.groups), "programs": sorted(scope.tenants), **login},
        ),
        channel="http",
    )


def with_request_caller(method: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
    """Run a handler method as the authenticated user, as far as data-catalog access is concerned.

    The identity is always the authenticated one, never a ``user_id`` sent in the request.
    A request whose identity cannot be resolved runs as anonymous.
    """

    @wraps(method)
    async def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            # Views carry their request; function-style handler methods receive it as an argument.
            request = next((item for item in (*args, *kwargs.values()) if isinstance(item, web.BaseRequest)), None)
            request = self.request if request is None else request
            scope = await get_scope_resolver(request.app).resolve(request)
            context = await permission_context_for(request, scope)
        except web.HTTPException:
            raise
        except Exception:  # noqa: BLE001 - identity failures must not widen access
            logger.warning("Catalog caller could not be resolved; continuing as anonymous", exc_info=True)
            context = None
        with request_caller(context):
            return await method(self, *args, **kwargs)

    return wrapper
