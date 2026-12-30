"""Access HTTP requests using identity validated by Navigator."""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Sequence

from aiohttp import hdrs, web
from navconfig import config
from navigator_auth import conf as auth_conf
from navigator_auth.abac.policies.resources import ResourceType
from navigator_auth.backends.oauth2.models import is_oauth_user_token
from navigator_auth.conf import AUTH_BEARER_CONTEXT_KEY, AUTH_MECHANISM_KEY
from navigator_auth.exclusions import is_excluded
from navigator_auth.scopes import enforce_scopes, request_token_scopes
from navigator_session import get_session
from navigator_session.conf import SESSION_NAME

from parrot.auth.eval_context import build_eval_context
from parrot.auth.permission import PermissionContext, UserSession
from parrot.handlers.caller_context import permission_context_for
from parrot.handlers.scope import RequestScope, get_scope_resolver

#: Exact ``(route name, method)`` pairs allowed to present an API key. Empty in production.
TECHNICAL_APIKEY_ROUTES: frozenset[tuple[str, str]] = frozenset()

logger = logging.getLogger(__name__)

#: NavConfig key naming the OAuth resource identifier of this service's agent HTTP surface.
_RESOURCE_URL_KEY = "PARROT_AUTH_RESOURCE_URL"

#: NavConfig key listing the exact client ids whose resource-less device tokens the agent HTTP routes accept.
_DEVICE_CLIENTS_KEY = "PARROT_AUTH_DEVICE_CLIENTS"

#: Protected action -> (PDP resource type, scope a delegated credential needs on top of the baseline).
_PROTECTED_ACTIONS: dict[str, tuple[ResourceType, str]] = {
    "agent:list": (ResourceType.AGENT, "read"),
    "agent:chat": (ResourceType.AGENT, "write"),
    "agent:configure": (ResourceType.AGENT, "write"),
    "tool:list": (ResourceType.TOOL, "read"),
    "tool:execute": (ResourceType.TOOL, "write"),
}

_APIKEY_HEADER = "X-API-KEY"
_URL_KEY_NAMES = frozenset({"apikey", "api_key"})
MCP_METADATA_CHALLENGES = web.AppKey("mcp_metadata_challenges", dict[str, str])
_AUTH_FIELD_PART = re.compile(r'(?:[^",]+|"(?:[^"\\]|\\.)*")+')
_AUTH_PARAM = re.compile(r"([!#$%&'*+.^_`|~0-9A-Za-z-]+)[ \t]*=")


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
    for name in ("user_id", "id", "userid", "username"):
        user_id = _text(_value(user, name))
        if user_id:
            return user_id
    return None


def _raise_unavailable(error: Exception) -> None:
    """Raise a sanitized 503 for an unavailable local authorization dependency."""
    raise web.HTTPServiceUnavailable(reason="Navigator authorization is temporarily unavailable") from error


def _add_mcp_metadata_challenge(response: web.StreamResponse, metadata_url: str) -> None:
    """Set the mount's Bearer metadata URL while preserving other challenge parameters."""
    link = f'resource_metadata="{metadata_url}"'
    headers = response.headers
    updated = []
    found_bearer = False
    for field in headers.getall(hdrs.WWW_AUTHENTICATE, []):
        parts: list[str] = []
        bearer = False
        field_has_bearer = False
        for match in _AUTH_FIELD_PART.finditer(field):
            part = match[0].strip()
            param = _AUTH_PARAM.match(part)
            if param:
                if not (bearer and param[1].lower() == "resource_metadata"):
                    parts.append(part)
                continue

            scheme = part.split(None, 1)
            bearer = bool(scheme and scheme[0].lower() == "bearer")
            if bearer:
                field_has_bearer = True
                parts.append(f"{scheme[0]} {link}")
                if len(scheme) == 2:
                    first_param = _AUTH_PARAM.match(scheme[1])
                    if not (first_param and first_param[1].lower() == "resource_metadata"):
                        parts.append(scheme[1])
            else:
                parts.append(part)
        found_bearer = found_bearer or field_has_bearer
        updated.append(", ".join(parts) if field_has_bearer else field)

    if not found_bearer:
        updated.append(f"Bearer {link}")
    headers.popall(hdrs.WWW_AUTHENTICATE, None)
    for field in updated:
        headers.add(hdrs.WWW_AUTHENTICATE, field)


@web.middleware
async def guard_navigator_credentials(
    request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
) -> web.StreamResponse:
    """Reject ambiguous credential transport before Navigator's authentication runs.

    It only refuses forbidden shapes and channels: it never authenticates, creates a
    session or reads a token. Excluded routes (independent protocols that check their
    own credentials) and ``OPTIONS`` requests pass untouched. Mounted MCP
    transport 401s advertise the metadata URL registered during setup.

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
    if keys:
        if not keys[0].strip():
            raise web.HTTPBadRequest(reason="Empty API key")
        if authorization or SESSION_NAME in request.cookies:
            raise web.HTTPBadRequest(reason="Conflicting credentials")
        if (request.match_info.route.name, request.method) not in TECHNICAL_APIKEY_ROUTES:
            raise web.HTTPForbidden(reason="API keys are not allowed on this resource")

    metadata_url = request.app.get(MCP_METADATA_CHALLENGES, {}).get(request.path)
    if not metadata_url:
        return await handler(request)
    try:
        response = await handler(request)
    except web.HTTPUnauthorized as error:
        _add_mcp_metadata_challenge(error, metadata_url)
        raise
    if response.status == 401:
        _add_mcp_metadata_challenge(response, metadata_url)
    return response


async def navigator_request_identity(
    request: web.Request,
    *,
    resource: str | None,
    channel: str,
    single_tenant: str | None = None,
    device_clients: frozenset[str] = frozenset(),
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
        device_clients: Exact client ids, chosen by the host, whose OAuth tokens may carry the
            resource-less ``aud="user"`` of the device flow. Empty admits none.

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
            device = _value(claims, "aud") == "user" and client_id in device_clients
            if not device and (resource is None or not _resource_audience(claims, resource)):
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


def navigator_bearer_identity(request: web.Request, *, resource: str | None) -> dict[str, object]:
    """Read the Bearer identity Navigator's middleware validated, without delegation rules.

    For independently configured servers: no tenant, grant or scope requirement. A
    delegated OAuth token is still accepted only for the resource it was issued for.

    Args:
        request: The request the authentication middleware has processed.
        resource: The server's OAuth resource identifier, when it configures one.

    Returns:
        ``user_id``, ``credential_type`` and, for an OAuth token, ``client_id`` and ``scopes``.

    Raises:
        web.HTTPUnauthorized: The middleware published no valid Bearer user identity.
    """
    if request.get("authenticated") is not True or request.get(AUTH_MECHANISM_KEY) != "bearer":
        raise web.HTTPUnauthorized(reason="A validated Navigator Bearer credential is required")
    bearer_context = request.get(AUTH_BEARER_CONTEXT_KEY)
    claims = request.get("userdata")
    if not callable(getattr(bearer_context, "get", None)) or not callable(getattr(claims, "get", None)):
        raise web.HTTPUnauthorized(reason="Navigator bearer evidence is missing")
    user_id = _text(_value(bearer_context, "user_id"))
    if not _same_identity(user_id, _value(claims, "user_id")):
        raise web.HTTPUnauthorized(reason="Navigator bearer subject is invalid")

    oauth = is_oauth_user_token(claims)
    if (oauth or (_value(claims, "aud") is not None and resource is not None)) and (
        resource is None or not _resource_audience(claims, resource)
    ):
        raise web.HTTPUnauthorized(reason="Navigator resource audience is invalid")
    if not oauth:
        if _value(bearer_context, "client_id") not in (None, ""):
            raise web.HTTPUnauthorized(reason="Navigator machine credential is not a user identity")
        return {"user_id": user_id, "credential_type": "session"}

    client_id = _text(_value(claims, "client_id"))
    if not _same_identity(client_id, _value(bearer_context, "client_id")):
        raise web.HTTPUnauthorized(reason="Navigator OAuth client evidence is invalid")
    return {
        "user_id": user_id,
        "credential_type": "oauth",
        "client_id": client_id,
        "scopes": sorted(request_token_scopes(request) or ()),
    }


async def _admit_protected_action(
    request: web.Request, action: str
) -> tuple[PermissionContext, ResourceType, object, object]:
    """Check identity, scopes and PDP availability for ``action``, in that order.

    Returns:
        The permission context, the PDP resource type, the evaluator and its evaluation context.

    Raises:
        ValueError: ``action`` is not a protected action.
        web.HTTPUnauthorized: Navigator identity evidence is invalid.
        web.HTTPForbidden: Tenant membership or delegated scope is insufficient.
        web.HTTPServiceUnavailable: The PDP or its evaluation context is unavailable.
    """
    if action not in _PROTECTED_ACTIONS:
        raise ValueError(f"Unknown protected action: {action!r}")
    resource_type, scope = _PROTECTED_ACTIONS[action]
    listed = (config.get(_DEVICE_CLIENTS_KEY) or "").split(",")
    context = await navigator_request_identity(
        request,
        resource=config.get(_RESOURCE_URL_KEY) or None,
        channel="http",
        device_clients=frozenset(client.strip() for client in listed if client.strip()),
    )
    # First-party sessions carry no scopes and pass; delegated tokens need the baseline plus the action scope.
    enforce_scopes(request, *auth_conf.OAUTH_UNDECLARED_HANDLER_SCOPES, scope)

    try:
        evaluator = getattr(request.app.get("abac"), "evaluator", None)
        eval_context = None if evaluator is None else await build_eval_context(request)
    except Exception as error:  # noqa: BLE001 - a broken PDP never grants access
        _raise_unavailable(error)
    if evaluator is None or eval_context is None:
        _raise_unavailable(RuntimeError("PDP or evaluation context is missing"))
    if not getattr(eval_context, "userinfo", None) and not getattr(eval_context, "user", None):
        _raise_unavailable(RuntimeError("Evaluation context has no subject"))
    return context, resource_type, evaluator, eval_context


async def authorize_protected_action(request: web.Request, *, action: str, resource_name: str) -> PermissionContext:
    """Authorize one resolved resource and the scopes of the presented credential.

    Args:
        request: The authenticated aiohttp request.
        action: One of ``agent:list``, ``agent:chat``, ``agent:configure``, ``tool:list`` or ``tool:execute``.
        resource_name: The resolved agent or tool name.

    Returns:
        The request-local permission context, only when access is granted.

    Raises:
        ValueError: ``action`` is not a protected action.
        web.HTTPUnauthorized: Navigator identity evidence is invalid.
        web.HTTPForbidden: Membership, scope or policy denies the resource.
        web.HTTPServiceUnavailable: The PDP is missing, fails or answers with a malformed result.
    """
    context, resource_type, evaluator, eval_context = await _admit_protected_action(request, action)
    if not isinstance(resource_name, str) or resource_name in ("", "*"):
        raise web.HTTPForbidden(reason="Access denied")
    try:
        allowed = evaluator.check_access(eval_context, resource_type, resource_name, action).allowed
    except Exception as error:  # noqa: BLE001 - evaluation failures are unavailable, not allowed
        _raise_unavailable(error)
    if not isinstance(allowed, bool):
        _raise_unavailable(TypeError("Malformed PDP decision"))
    if not allowed:
        raise web.HTTPForbidden(reason="Access denied")
    return context


async def filter_protected_resources(
    request: web.Request, *, action: str, resource_names: Sequence[str]
) -> frozenset[str]:
    """Return the subset of ``resource_names`` the PDP explicitly allows for a catalog.

    Admission is checked even for an empty catalog; an empty result means "deny all".

    Args:
        request: The authenticated aiohttp request.
        action: One of the protected actions, normally ``agent:list`` or ``tool:list``.
        resource_names: The candidate names.

    Returns:
        The explicitly allowed names, never a name outside ``resource_names``.

    Raises:
        ValueError: ``action`` is not a protected action.
        web.HTTPUnauthorized: Navigator identity evidence is invalid.
        web.HTTPForbidden: Membership or delegated scope is insufficient.
        web.HTTPServiceUnavailable: The PDP is missing, fails or answers with a malformed result.
    """
    _, resource_type, evaluator, eval_context = await _admit_protected_action(request, action)
    names = [name for name in dict.fromkeys(resource_names) if isinstance(name, str) and name]
    if not names:
        return frozenset()
    try:
        allowed = evaluator.filter_resources(eval_context, resource_type, names, action).allowed
    except Exception as error:  # noqa: BLE001 - never emit a partial or unfiltered catalog
        _raise_unavailable(error)
    if not isinstance(allowed, (list, tuple, set, frozenset)) or not all(isinstance(name, str) for name in allowed):
        _raise_unavailable(TypeError("Malformed PDP filter result"))
    return frozenset(allowed).intersection(names)


class ToolGate:
    """``protected_dispatch`` check of one turn: every tool needs ``tool:execute`` for the admitted caller.

    Args:
        request: The request that opened the turn.
        context: The identity admitted for it. ``None`` (no recorded admission) refuses every tool.
    """

    def __init__(self, request: web.Request, context: PermissionContext | None) -> None:
        self.request = request
        self._admitted = context is not None
        # A turn without an admitted identity still binds the check, so nothing it dispatches runs.
        self.context = context or PermissionContext(session=UserSession(user_id="", tenant_id="", roles=frozenset()))
        #: The first refusal; the handler answers with it instead of the model's text.
        self.denial: web.HTTPException | None = None

    async def __call__(self, tool_name: str) -> None:
        """Authorize one dispatch.

        Args:
            tool_name: The effective tool name.

        Raises:
            web.HTTPException: This or an earlier dispatch of the turn was refused.
        """
        if self.denial is None and not self._admitted:
            self.denial = web.HTTPForbidden(reason="Access denied")
        if self.denial is None:
            try:
                current = await authorize_protected_action(self.request, action="tool:execute", resource_name=tool_name)
                if (current.user_id, current.tenant_id) != (self.context.user_id, self.context.tenant_id):
                    raise web.HTTPForbidden(reason="Access denied")
            except web.HTTPException as error:
                self.denial = error
            except Exception as error:  # noqa: BLE001 - authorization failures fail closed
                logger.warning("Tool authorization failed (%s)", type(error).__name__)
                self.denial = web.HTTPServiceUnavailable(reason="Navigator authorization is temporarily unavailable")
        if self.denial is not None:
            raise self.denial

    @property
    def denial_status(self) -> int:
        """Client status of the refusal: 401 and 503 pass through, anything else is 403."""
        return self.denial.status if self.denial is not None and self.denial.status in (401, 503) else 403


#: Framework methods a chat user may call by name; every other inherited method changes or manages the agent.
_CONVERSATION_METHODS = frozenset({"ask", "ask_stream", "conversation", "invoke", "followup"})


def _is_framework_class(cls: type) -> bool:
    """Whether ``cls`` ships with AI-Parrot rather than with the host (``parrot.agents.*`` is the host's)."""
    module = cls.__module__
    return module.split(".")[0] == "parrot" and not module.startswith("parrot.agents.")


def method_invocation_action(bot: object, method_name: str) -> str:
    """Return the protected action needed to call ``method_name`` of ``bot`` over HTTP.

    Args:
        bot: The resolved agent.
        method_name: The requested method.

    Returns:
        ``agent:chat`` for conversation calls and methods only the host's classes define,
        ``agent:configure`` for every other one, including host overrides of framework methods.
    """
    if method_name in _CONVERSATION_METHODS:
        return "agent:chat"
    owners = [cls for cls in type(bot).__mro__ if method_name in vars(cls)]
    if owners and not any(_is_framework_class(cls) for cls in owners):
        return "agent:chat"
    return "agent:configure"
