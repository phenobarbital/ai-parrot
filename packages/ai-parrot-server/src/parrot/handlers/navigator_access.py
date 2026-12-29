"""Access HTTP requests using identity validated by Navigator."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from aiohttp import hdrs, web
from navigator_auth.backends.oauth2.models import is_oauth_user_token
from navigator_auth.conf import AUTH_BEARER_CONTEXT_KEY, AUTH_MECHANISM_KEY
from navigator_auth.exclusions import is_excluded
from navigator_auth.scopes import request_token_scopes
from navigator_session import get_session
from navigator_session.conf import SESSION_NAME

from parrot.auth.permission import PermissionContext, UserSession
from parrot.handlers.caller_context import permission_context_for
from parrot.handlers.scope import RequestScope, get_scope_resolver

#: Exact ``(route name, method)`` pairs allowed to present an API key. Empty in production.
TECHNICAL_APIKEY_ROUTES: frozenset[tuple[str, str]] = frozenset()

_APIKEY_HEADER = "X-API-KEY"
_URL_KEY_NAMES = frozenset({"apikey", "api_key"})


def _value(holder: object, name: str) -> object:
    """Read a value from a mapping-like object or a trusted identity object."""
    if holder is None:
        return None
    getter = getattr(holder, "get", None)
    if callable(getter):
        try:
            return getter(name)
        except (AttributeError, KeyError, TypeError):
            return None
    return getattr(holder, name, None)


def _text(value: object) -> str | None:
    """Return a non-empty textual value, or ``None``."""
    if isinstance(value, str) and value:
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def _same_identity(left: object, right: object) -> bool:
    """Compare identity values after Navigator's normal string normalization."""
    left_text = _text(left)
    right_text = _text(right)
    return left_text is not None and right_text is not None and left_text == right_text


def _resource_audience(claims: object, resource: str | None) -> bool:
    """Check the exact ``user`` plus resource audience published by Navigator."""
    audience = _value(claims, "aud")
    return (
        isinstance(audience, (list, tuple)) and len(audience) == 2 and audience[0] == "user" and audience[1] == resource
    )


def _session_user_id(session: object) -> str | None:
    """Read a session user id without treating request data as an identity source."""
    for holder in (session, _value(session, "session")):
        user_id = _text(_value(holder, "user_id"))
        if user_id:
            return user_id
    return None


def _request_user_id(request: web.Request) -> str | None:
    """Read the user object attached by Navigator's authentication middleware."""
    user = getattr(request, "user", None)
    if user is None:
        user = _value(request, "user")
    for name in ("id", "user_id", "userid", "username"):
        user_id = _text(_value(user, name))
        if user_id:
            return user_id
    return None


def _raise_unavailable(error: Exception) -> None:
    """Raise a sanitized 503 for an unavailable local authorization dependency."""
    raise web.HTTPServiceUnavailable(reason="Navigator authorization is temporarily unavailable") from error


@web.middleware
async def guard_navigator_credentials(
    request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
) -> web.StreamResponse:
    """Reject ambiguous credential transport before Navigator's authentication runs.

    It only refuses forbidden shapes and channels: it never authenticates, creates a
    session or reads a token. Excluded routes (independent protocols that check their
    own credentials) and ``OPTIONS`` requests pass untouched.

    Install it in ``app.middlewares`` before ``AuthHandler.setup``.

    Args:
        request: The incoming request.
        handler: The next handler in the chain.

    Returns:
        The downstream response.

    Raises:
        web.HTTPBadRequest: A key travels in the URL, is empty or is mixed with another
            credential, or an authentication header is repeated.
        web.HTTPForbidden: An API key is presented on a route outside the technical list.
    """
    if request.method == hdrs.METH_OPTIONS or is_excluded(request):
        return await handler(request)

    if any(name.lower() in _URL_KEY_NAMES for name in request.query):
        raise web.HTTPBadRequest(reason="API keys are not accepted in the URL")
    authorization = request.headers.getall(hdrs.AUTHORIZATION, [])
    keys = request.headers.getall(_APIKEY_HEADER, [])
    if len(authorization) > 1 or len(keys) > 1:
        raise web.HTTPBadRequest(reason="Repeated authentication header")
    if not keys:
        return await handler(request)
    if not keys[0].strip():
        raise web.HTTPBadRequest(reason="Empty API key")
    if authorization or SESSION_NAME in request.cookies:
        raise web.HTTPBadRequest(reason="Conflicting credentials")
    if (request.match_info.route.name, request.method) not in TECHNICAL_APIKEY_ROUTES:
        raise web.HTTPForbidden(reason="API keys are not allowed on this resource")
    return await handler(request)


async def navigator_request_identity(
    request: web.Request, *, resource: str | None, channel: str, single_tenant: str | None = None
) -> PermissionContext:
    """Require Navigator identity, resource authorization, and tenant membership.

    The authentication middleware remains responsible for decoding, signature,
    expiry, issuer, revocation, and credential-generation checks. This function
    consumes only the request-local evidence that middleware published.

    Args:
        request: The authenticated aiohttp request.
        resource: The exact resource audience required for OAuth delegation.
        channel: The channel to preserve in the resulting permission context.
        single_tenant: Optional server-selected tenant for a single-tenant mount.

    Returns:
        A request-local permission context with session roles and token scopes.

    Raises:
        web.HTTPUnauthorized: Navigator evidence, subject, or audience is invalid.
        web.HTTPForbidden: Membership or OAuth scope is insufficient.
        web.HTTPServiceUnavailable: The local session or scope dependency is unavailable.
    """
    if request.get("authenticated") is not True:
        raise web.HTTPUnauthorized(reason="Navigator authentication is required")

    mechanism = request.get(AUTH_MECHANISM_KEY)
    if mechanism not in {"cookie", "bearer"}:
        raise web.HTTPUnauthorized(reason="Navigator authentication evidence is missing")

    try:
        session = await get_session(request)
    except Exception as error:  # noqa: BLE001 - dependency failures must not become authorization grants
        _raise_unavailable(error)

    bearer_context = request.get(AUTH_BEARER_CONTEXT_KEY)
    claims = request.get("userdata")
    oauth = False
    scopes = frozenset()
    client_id: str | None = None

    if mechanism == "cookie":
        headers = getattr(request, "headers", None) or {}
        if headers.get(hdrs.AUTHORIZATION, "").lower().split(None, 1)[:1] == ["bearer"]:
            raise web.HTTPUnauthorized(reason="Navigator bearer credential was not validated")
        if bearer_context is not None or claims is not None or session is None:
            raise web.HTTPUnauthorized(reason="Invalid Navigator session")
    else:
        if not callable(getattr(bearer_context, "get", None)) or not callable(getattr(claims, "get", None)):
            raise web.HTTPUnauthorized(reason="Navigator bearer evidence is missing")

        context_user_id = _text(_value(bearer_context, "user_id"))
        claims_user_id = _text(_value(claims, "user_id"))
        if context_user_id is None or claims_user_id is None or not _same_identity(context_user_id, claims_user_id):
            raise web.HTTPUnauthorized(reason="Navigator bearer subject is invalid")

        oauth = is_oauth_user_token(claims)
        if oauth:
            client_id = _text(_value(claims, "client_id"))
            context_client_id = _text(_value(bearer_context, "client_id"))
            if client_id is None or not _same_identity(client_id, context_client_id):
                raise web.HTTPUnauthorized(reason="Navigator OAuth client evidence is invalid")
            if resource is None or not _resource_audience(claims, resource):
                raise web.HTTPUnauthorized(reason="Navigator resource audience is invalid")
            scopes = request_token_scopes(request)
            if scopes is None:
                raise web.HTTPUnauthorized(reason="Navigator scope evidence is missing")
            if not scopes:
                raise web.HTTPForbidden(reason="Navigator OAuth scope is insufficient")
        elif _value(bearer_context, "client_id") not in (None, ""):
            raise web.HTTPUnauthorized(reason="Navigator machine credential is not a user identity")
        elif _value(claims, "aud") is not None and resource is not None and not _resource_audience(claims, resource):
            raise web.HTTPUnauthorized(reason="Navigator resource audience is invalid")

    try:
        scope: RequestScope = await get_scope_resolver(request.app).resolve(request)
    except web.HTTPException:
        raise
    except Exception as error:  # noqa: BLE001 - resolver outages are not authorization denials
        _raise_unavailable(error)

    scope_user_id = _text(scope.user_id)
    if scope_user_id is None:
        raise web.HTTPUnauthorized(reason="Navigator subject is unavailable")
    if session_user_id := _session_user_id(session):
        if not _same_identity(session_user_id, scope_user_id):
            raise web.HTTPUnauthorized(reason="Navigator session subject is inconsistent")
    if request_user_id := _request_user_id(request):
        if not _same_identity(request_user_id, scope_user_id):
            raise web.HTTPUnauthorized(reason="Navigator request subject is inconsistent")
    if mechanism == "bearer" and not _same_identity(_value(bearer_context, "user_id"), scope_user_id):
        raise web.HTTPUnauthorized(reason="Navigator bearer subject is inconsistent")

    memberships = getattr(scope, "tenants", frozenset())
    if not isinstance(memberships, (set, frozenset, list, tuple)):
        memberships = frozenset()
    memberships = frozenset(value for value in memberships if isinstance(value, str) and value)
    selected_tenant = _text(scope.tenant)
    if single_tenant is not None:
        if not single_tenant or single_tenant not in memberships:
            raise web.HTTPForbidden(reason="Navigator tenant membership is insufficient")
        selected_tenant = single_tenant
    elif selected_tenant is None:
        raise web.HTTPForbidden(reason="Navigator tenant membership is ambiguous or missing")

    if oauth:
        claimed_tenant = _value(claims, "tenant_id")
        if claimed_tenant is None:
            claimed_tenant = _value(claims, "tenant")
        if claimed_tenant is not None and not _same_identity(claimed_tenant, selected_tenant):
            raise web.HTTPUnauthorized(reason="Navigator tenant claim is inconsistent")

    try:
        context = await permission_context_for(request, scope)
    except web.HTTPException:
        raise
    except Exception as error:  # noqa: BLE001 - permission dependency failures are unavailable, not allowed
        _raise_unavailable(error)
    if context is None or not _same_identity(context.user_id, scope_user_id):
        raise web.HTTPUnauthorized(reason="Navigator permission context is unavailable")

    normalized_session = UserSession(
        user_id=scope_user_id,
        tenant_id=selected_tenant,
        roles=frozenset(context.roles),
        metadata=dict(context.session.metadata),
    )
    return PermissionContext(
        session=normalized_session,
        request_id=context.request_id,
        channel=channel,
        trace_context=context.trace_context,
        extra={
            "credential_type": "oauth" if oauth else "session",
            "scopes": frozenset(scopes),
            **({"client_id": client_id} if oauth else {}),
        },
        channel_user_id=context.channel_user_id,
    )
