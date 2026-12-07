"""Permission data models for granular tool/toolkit access control.

This module provides foundational data structures for the permission system:
- UserSession: Immutable session carrying user identity and role claims
- PermissionContext: Request-scoped wrapper with session and metadata
- to_eval_context: Bridge function from PermissionContext to EvalContext

These are lightweight structures that flow through the execution chain,
enabling Layer 1 (filtering) and Layer 2 (enforcement) permission checks.
"""

from dataclasses import dataclass, field
from typing import Any, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from navigator_auth.abac.context import EvalContext
    from aiohttp import web
    from parrot.core.events.lifecycle import TraceContext


@dataclass(frozen=True)
class UserSession:
    """Minimal session carrying identity and role claims.

    Immutable and hashable — safe for use as cache keys in permission resolvers.

    Attributes:
        user_id: Unique identifier for the user.
        tenant_id: Tenant/organization identifier for multi-tenant deployments.
        roles: Set of role claims (e.g., frozenset({'jira.manage', 'github.read'})).
            Uses frozenset for immutability and hashability.
        metadata: Optional additional session metadata (e.g., auth provider info).
            Note: metadata dict contents should be immutable for cache safety.

    Example:
        >>> session = UserSession(
        ...     user_id="user-123",
        ...     tenant_id="acme-corp",
        ...     roles=frozenset({'jira.write', 'github.read'})
        ... )
        >>> 'jira.write' in session.roles
        True
        >>> hash(session)  # Hashable for cache keys
        -1234567890
    """

    user_id: str
    tenant_id: str
    roles: frozenset[str]
    metadata: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)

    def __post_init__(self) -> None:
        """Validate that roles is a frozenset.

        Raises:
            TypeError: ``roles`` is a ``str`` or ``bytes`` (it would be split into characters).
        """
        if isinstance(self.roles, (str, bytes)):
            raise TypeError("UserSession.roles must be a collection of role names, not a string (FEAT-975)")
        if not isinstance(self.roles, frozenset):
            # Convert to frozenset if necessary (for convenience)
            object.__setattr__(self, 'roles', frozenset(self.roles))

    def has_role(self, role: str) -> bool:
        """Check if session has a specific role.

        Args:
            role: Role name to check.

        Returns:
            True if the role is present in the session's roles.
        """
        return role in self.roles

    def has_any_role(self, roles: set[str] | frozenset[str]) -> bool:
        """Check if session has any of the specified roles.

        Args:
            roles: Set of role names to check.

        Returns:
            True if at least one role is present.
        """
        return bool(self.roles & roles)


@dataclass
class PermissionContext:
    """Request-scoped wrapper grouping session with extra context.

    This is the primary object passed through the permission checking pipeline.
    It wraps an immutable UserSession with mutable request-specific metadata.

    Attributes:
        session: The underlying UserSession with identity and roles.
        request_id: Optional request/correlation ID for tracing.
        channel: Optional originating channel (e.g., ``"telegram"``,
            ``"agentalk"``, ``"teams"``, ``"api"``). Toolkits that perform
            per-user credential resolution (OAuth 2.0 3LO, etc.) use this to
            scope token storage and authorization callbacks. ``None`` by
            default for backward compatibility with callers that don't yet
            propagate the channel.
        trace_context: Optional W3C-compatible trace context for lifecycle event
            propagation across agent → tool and agent → sub-agent boundaries.
            ``None`` by default; populated by TASK-1193 (AbstractBot) and read
            by TASK-1195 (AbstractTool) to mint child spans.
        extra: Additional request-scoped metadata (e.g., source IP, API version).
        channel_user_id: Trusted raw identity on ``channel`` (e.g. the Teams AAD oid). Set only by channel
            code from a validated session; never from tool arguments or card data. ``None`` by default.

    Example:
        >>> session = UserSession(
        ...     user_id="user-123",
        ...     tenant_id="acme-corp",
        ...     roles=frozenset({'admin'})
        ... )
        >>> ctx = PermissionContext(
        ...     session=session,
        ...     request_id="req-456",
        ...     channel="telegram",
        ...     extra={"source": "api", "version": "v2"}
        ... )
        >>> ctx.user_id
        'user-123'
        >>> ctx.channel
        'telegram'
        >>> ctx.roles
        frozenset({'admin'})
    """

    session: UserSession
    request_id: Optional[str] = None
    channel: Optional[str] = None
    trace_context: "Optional[TraceContext]" = None
    extra: dict[str, Any] = field(default_factory=dict)
    channel_user_id: Optional[str] = None

    @property
    def user_id(self) -> str:
        """Get the user ID from the underlying session."""
        return self.session.user_id

    @property
    def tenant_id(self) -> str:
        """Get the tenant ID from the underlying session."""
        return self.session.tenant_id

    @property
    def roles(self) -> frozenset[str]:
        """Get the roles from the underlying session."""
        return self.session.roles

    def has_role(self, role: str) -> bool:
        """Check if session has a specific role.

        Args:
            role: Role name to check.

        Returns:
            True if the role is present.
        """
        return self.session.has_role(role)

    def has_any_role(self, roles: set[str] | frozenset[str]) -> bool:
        """Check if session has any of the specified roles.

        Args:
            roles: Set of role names to check.

        Returns:
            True if at least one role is present.
        """
        return self.session.has_any_role(roles)


def build_principal_context(
    principal: str,
    *,
    channel: str,
    tenant_id: Optional[str] = None,
    roles: Optional[frozenset[str]] = None,
) -> "PermissionContext":
    """Build a minimal ``PermissionContext`` for a bare principal identifier.

    Used wherever a caller has an authenticated identity (a REST session's
    user id, a recipe's ``schedule.principal``, ...) but no pre-built
    ``PermissionContext`` — e.g. FEAT-324's recipe replay triggers (chat
    tool, REST, scheduler), all of which must propagate a REAL
    ``PermissionContext`` to ``DatasetManager`` so its PBAC/data-plane guards
    apply to replay exactly as they do to live use (a falsy ``pctx`` makes
    those guards fail OPEN — see ``DatasetManager._filter_dataset_info_columns``
    and friends, all guarded by ``if not self._policy_guard or not pctx``).

    Args:
        principal: Bare identity string (user id / service-account id).
        channel: Originating channel (e.g. ``"scheduler"``, ``"rest"``,
            ``"chat"``) — propagated to ``PermissionContext.channel``.
        tenant_id: Tenant/org identifier. Defaults to ``principal`` when not
            given — a documented simplification (no generic session ->
            tenant_id resolution exists yet in this codebase); pass a real
            tenant id when the caller has one.
        roles: Role claims for policy evaluation. Defaults to an empty
            ``frozenset`` when not given — role-gated PBAC policies will
            deny by default until real roles are threaded in by the caller.

    Returns:
        A ``PermissionContext`` wrapping a minimal ``UserSession``.
    """
    return PermissionContext(
        session=UserSession(
            user_id=principal,
            tenant_id=tenant_id or principal,
            roles=roles or frozenset(),
        ),
        channel=channel,
    )


def permission_userinfo(context: "PermissionContext") -> dict[str, Any]:
    """The userinfo mapping the PDP evaluates for ``context`` (the mapping ``to_eval_context`` builds).

    Args:
        context: The AI-Parrot permission context carrying user session data.

    Returns:
        ``username``, ``user_id``, ``tenant_id``, ``groups``, ``roles`` and ``programs``.
    """
    session = context.session
    metadata = session.metadata or {}
    return {
        "username": session.user_id,
        "user_id": session.user_id,
        "tenant_id": session.tenant_id,
        "groups": list(metadata.get("groups", [])),
        "roles": list(session.roles),
        "programs": list(metadata.get("programs", [])),
    }


def to_eval_context(context: "PermissionContext") -> "EvalContext":
    """Bridge a PermissionContext to a navigator-auth EvalContext.

    Creates a minimal ``EvalContext`` that the ``PolicyEvaluator`` can use
    to evaluate PBAC policies.  Extracts ``username``, ``groups``, ``roles``,
    and ``programs`` from the ``UserSession.metadata`` where available.

    Args:
        context: The AI-Parrot permission context carrying user session data.

    Returns:
        An ``EvalContext`` instance populated with the session's userinfo.

    Raises:
        ImportError: If navigator-auth is not installed.
    """
    from navigator_auth.abac.context import EvalContext as _EvalContext

    session = context.session
    userinfo = permission_userinfo(context)

    # Build EvalContext without a real request (Layer 2 context has no request).
    # HACK: EvalContext.__init__ requires an aiohttp.Request which is not
    # available in the Layer 2 safety net path.  Bypass via __new__ and
    # populate the internal store directly.
    # TODO: Add EvalContext.from_userinfo() factory in navigator-auth to
    # replace this fragile pattern.  Pinned to navigator-auth 0.19.x.
    ctx = _EvalContext.__new__(_EvalContext)
    ctx.store = {}
    ctx.store["request"] = None
    ctx.store["user"] = session.user_id
    ctx.store["userinfo"] = userinfo
    ctx.store["session"] = None
    ctx._columns = list(ctx.store.keys())
    return ctx


_COLLECTIONS = (list, tuple, set, frozenset)


def identity_eval_context(
    context: "PermissionContext", request: "Optional[web.Request]"
) -> "tuple[EvalContext, int, int]":
    """EvalContext and tenant pair for a host-authorized identity (FEAT-975).

    Args:
        context: The identity the host authorized.
        request: The live request, or ``None`` when the caller has none.

    Returns:
        ``(eval_context, org_id, client_id)``. The pair is the identity's own ``org_id`` /
        ``client_id`` when it carries one, else the one navigator-auth resolves for ``request``,
        else ``(1, 1)``. ``0`` is a valid tenant id and is kept.

    Raises:
        TypeError: ``metadata["groups"]`` / ``["programs"]`` (when present) is not a
            list/tuple/set/frozenset, they or ``session.roles`` hold a non-``str`` element, or
            exactly one of ``metadata["org_id"]`` / ``["client_id"]`` is given, or either is
            not an ``int`` (``bool`` is rejected).
    """
    session = context.session
    metadata = session.metadata or {}
    for key in ("groups", "programs"):
        if key in metadata:
            values = metadata[key]
            if not isinstance(values, _COLLECTIONS):
                raise TypeError(f"identity metadata {key!r} must be a list/tuple/set/frozenset of str")
            if any(not isinstance(item, str) for item in values):
                raise TypeError(f"identity metadata {key!r} must only hold str elements")
    if any(not isinstance(role, str) for role in session.roles):
        raise TypeError("identity roles must only hold str elements")
    org, client = metadata.get("org_id"), metadata.get("client_id")
    if (org is None) != (client is None):
        raise TypeError("identity metadata needs both org_id and client_id, or neither")
    if any(value is not None and type(value) is not int for value in (org, client)):
        raise TypeError("identity org_id / client_id must be int")
    if request is None:
        ctx = to_eval_context(context)
        return ctx, 1 if org is None else org, 1 if client is None else client
    from navigator_auth.abac.context import EvalContext as _EvalContext  # noqa: PLC0415

    ui = permission_userinfo(context)
    ctx = _EvalContext(request=request, user=ui, userinfo=ui, session=None, org_id=org, client_id=client)
    return ctx, ctx.org_id, ctx.client_id
