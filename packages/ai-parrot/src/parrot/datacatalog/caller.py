"""Request-local catalog caller and fail-closed clearance."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from parrot.auth.context import _pctx_var
from parrot.auth.permission import PermissionContext, to_eval_context

from .models import Confidentiality

if TYPE_CHECKING:
    from parrot.handlers.scope import RequestScope


#: Session metadata flag for an identity no server verified (for example an A2A sender field).
UNVERIFIED_IDENTITY = "unverified_identity"


@dataclass(frozen=True)
class CallerScope:
    """Membership set and a narrowing active tenant."""

    user_id: str | None
    tenants: frozenset[str]
    active_tenant: str | None = None
    groups: frozenset[str] = frozenset()
    roles: frozenset[str] = frozenset()
    is_superuser: bool = False
    permission_context: PermissionContext | None = field(default=None, compare=False, hash=False)

    def __post_init__(self) -> None:
        """Normalize collections and reject malformed membership claims."""
        for attribute in ("tenants", "groups", "roles"):
            values = getattr(self, attribute)
            if isinstance(values, (str, bytes)):
                raise TypeError(f"{attribute} must be a non-string iterable of strings")

            try:
                iterator = iter(values)
            except TypeError as exc:
                raise TypeError(f"{attribute} must be an iterable of strings") from exc

            normalized: set[str] = set()
            for value in iterator:
                if not isinstance(value, str):
                    raise TypeError(f"{attribute} must contain only strings")
                if value:
                    normalized.add(value)

            object.__setattr__(self, attribute, frozenset(normalized))

    @property
    def anonymous(self) -> bool:
        """Whether the scope has no authenticated user."""
        return self.user_id is None

    def effective_tenants(self, grant_tenant: str | None = None) -> frozenset[str]:
        """Return membership narrowed by the grant or request active tenant."""
        active_tenant = grant_tenant if grant_tenant is not None else self.active_tenant
        if active_tenant is None:
            return self.tenants
        if active_tenant in self.tenants:
            return frozenset({active_tenant})
        return frozenset()

    @classmethod
    def from_permission_context(cls, pctx: PermissionContext | None) -> CallerScope:
        """Build from session programs, roles and groups; absent session is anonymous."""
        if pctx is None:
            return cls.anonymous_caller()

        session = pctx.session
        if session is None:
            return cls(None, frozenset(), permission_context=pctx)

        metadata = session.metadata or {}
        if metadata.get(UNVERIFIED_IDENTITY):
            return cls(None, frozenset(), permission_context=pctx)
        if "programs" in metadata:
            tenants = metadata["programs"]
        elif session.tenant_id != session.user_id:
            tenants = (session.tenant_id,)
        else:
            tenants = ()

        return cls(
            user_id=session.user_id,
            tenants=tenants,
            groups=metadata.get("groups", ()),
            roles=session.roles,
            permission_context=pctx,
        )

    @classmethod
    def from_request_scope(cls, scope: RequestScope, pctx: PermissionContext | None = None) -> CallerScope:
        """Adapt the FEAT-989 scope without importing the server at runtime."""
        return cls(
            scope.user_id,
            scope.tenants,
            scope.tenant,
            scope.groups,
            is_superuser=scope.is_superuser,
            permission_context=pctx,
        )

    @classmethod
    def anonymous_caller(cls, tenants: Iterable[str] = ()) -> CallerScope:
        """Use only configured tenant membership for an anonymous caller."""
        if isinstance(tenants, (str, bytes)):
            raise TypeError("tenants must be a non-string iterable of strings")
        return cls(None, frozenset(tenants))


_caller: ContextVar[CallerScope | None] = ContextVar("catalog_caller", default=None)
# The authenticated identity of the current request; only ``request_caller`` sets it.
_request_context: ContextVar[PermissionContext | None] = ContextVar("catalog_request_context", default=None)


def _preferred_context(pctx: PermissionContext | None) -> PermissionContext | None:
    """The request's server-resolved identity wins over whatever a tool call carries."""
    request_context = _request_context.get()
    return pctx if request_context is None else request_context


@contextmanager
def request_caller(pctx: PermissionContext | None) -> Iterator[None]:
    """Scope the catalog caller to one request; nothing bound inside survives it.

    ``None`` keeps an enclosing request identity and only discards a previously bound caller.
    """
    context_token = _request_context.set(pctx if pctx is not None else _request_context.get())
    caller_token = _caller.set(None)
    try:
        yield
    finally:
        _caller.reset(caller_token)
        _request_context.reset(context_token)


def with_call_caller(method: Any) -> Any:
    """Run an async method under ``request_caller``, using its ``permission_context`` argument."""

    @wraps(method)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        with request_caller(kwargs.get("permission_context")):
            return await method(*args, **kwargs)

    return wrapper


def bind_caller(pctx: PermissionContext | None) -> None:
    """Replace caller state on every tool call, including anonymous calls."""
    _caller.set(CallerScope.from_permission_context(_preferred_context(pctx)))


def current_caller(anonymous_tenants: Iterable[str] = ()) -> CallerScope:
    """Resolve bound caller, request or permission ContextVar, then configured anonymous scope.

    A caller bound or derived without any permission context is a missing caller: it takes the
    tenants the toolkit configuration declares.
    """
    caller = _caller.get()
    if caller is None:
        pctx = _request_context.get() or _pctx_var.get()
        if pctx is not None:
            caller = CallerScope.from_permission_context(pctx)

    if caller is None or (caller.anonymous and caller.permission_context is None):
        return CallerScope.anonymous_caller(anonymous_tenants)
    return caller


class ClearanceResolver(Protocol):
    """Resolve the maximum confidentiality visible to a caller."""

    async def clearance(self, caller: CallerScope) -> Confidentiality:
        """Return the caller's highest allowed confidentiality level."""
        ...


class PbacClearanceResolver:
    """Use the shared evaluator, returning PUBLIC on every failure."""

    def __init__(self, evaluator: Any) -> None:
        """Initialize the resolver with the process PBAC evaluator."""
        self._evaluator = evaluator
        self.logger = logging.getLogger(__name__)

    async def clearance(self, caller: CallerScope) -> Confidentiality:
        """Check datasource catalog resources from highest clearance down."""
        if caller.anonymous:
            return Confidentiality.PUBLIC
        if caller.permission_context is None:
            self.logger.warning("Catalog clearance defaulted to PUBLIC: authenticated caller has no permission context")
            return Confidentiality.PUBLIC

        try:
            from navigator_auth.abac.policies.environment import Environment
            from navigator_auth.abac.policies.resources import ResourceType

            eval_context = to_eval_context(caller.permission_context)
            environment = Environment()
            for level in reversed(Confidentiality):
                result = self._evaluator.check_access(
                    ctx=eval_context,
                    resource_type=ResourceType.DATASOURCE,
                    resource_name=f"catalog:{level.name.lower()}",
                    action="datasource:read",
                    env=environment,
                )
                if result.allowed:
                    return level
        except Exception as exc:  # noqa: BLE001 - a configured resolver must always fail closed
            self.logger.warning("Catalog clearance defaulted to PUBLIC: PBAC evaluation failed: %s", exc)

        return Confidentiality.PUBLIC
