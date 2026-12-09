"""Trusted request-scoped profiles and escaped userdata rendering (FEAT-999).

One request-scoped ``SessionProfile`` is built from ``UserInfoService`` (plus
``EmployeeHierarchyService`` for the hierarchy summary) and bound to a module
``ContextVar`` for the running task. The identity comes only from
server-resolved sources — an explicit or ambient ``PermissionContext``, or the
authenticated request of the bound ``RequestContext`` — never from client
input (``ask(user_id=...)``, body, query or headers) and never from
``RequestContext.user_id``. Nothing is stored on a bot, service or toolkit
instance beyond backend handles.
"""

import asyncio
import html
import logging
from contextvars import ContextVar

from pydantic import BaseModel, ConfigDict, field_validator

from parrot.auth.hierarchy import EmployeeHierarchyService, EmployeeRecord
from parrot.auth.permission import PermissionContext
from parrot.auth.session_identity import resolve_user_id
from parrot.auth.userinfo import EmployeeProfile, UserInfoService
from parrot.tools.ambient_context import ambient_permission_context
from parrot.utils.helpers import current_context

DEFAULT_USERDATA_FIELDS: tuple[str, ...] = (
    "display_name",
    "email",
    "title",
    "job_code",
    "department_code",
    "worker_type",
)

#: Fields of ``EmployeeProfile`` that may be rendered into the ``<userdata>``
#: layer. Nested models (``manager``) and collections (``groups``,
#: ``programs``) are excluded: the layer renders flat ``key: value`` lines.
_ALLOWED_USERDATA_FIELDS: frozenset[str] = frozenset(
    {
        "user_id",
        "username",
        "display_name",
        "email",
        "job_code",
        "title",
        "department_code",
        "worker_type",
        "employee_id",
    }
)


class UserdataConfig(BaseModel):
    """Validated opt-in userdata configuration; disabled by default."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = False
    fields: tuple[str, ...] = DEFAULT_USERDATA_FIELDS
    hierarchy: bool = False

    @field_validator("fields", mode="before")
    @classmethod
    def _validate_fields(cls, value: object) -> tuple[str, ...]:
        """Normalize ``fields`` to a tuple of allowlisted profile field names.

        Args:
            value: The configured fields (any iterable of strings).

        Returns:
            The fields as a tuple, order preserved.

        Raises:
            ValueError: If a field is not a string or not an allowlisted
                ``EmployeeProfile`` field.
        """
        if isinstance(value, (str, bytes)) or not hasattr(value, "__iter__"):
            raise ValueError("userdata fields must be an iterable of field names")
        fields: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise ValueError(f"userdata field names must be strings (got {item!r})")
            if item not in _ALLOWED_USERDATA_FIELDS:
                raise ValueError(f"userdata field {item!r} is not an allowlisted EmployeeProfile field")
            fields.append(item)
        return tuple(fields)

    @classmethod
    def coerce(cls, value: "UserdataConfig | dict | bool | None") -> "UserdataConfig":
        """Normalize configuration, rejecting unknown keys and profile field names.

        Args:
            value: ``None``/``False`` (disabled defaults), ``True`` (enabled
                with defaults), a mapping (validated; unknown keys rejected by
                ``extra="forbid"``) or an existing ``UserdataConfig``.

        Returns:
            A validated, frozen ``UserdataConfig``.

        Raises:
            ValidationError: If a mapping contains unknown keys or invalid
                field names.
            TypeError: If ``value`` is of any other type.
        """
        if value is None:
            return cls()
        if isinstance(value, cls):
            return value
        if isinstance(value, bool):
            return cls(enabled=value)
        if isinstance(value, dict):
            return cls.model_validate(value)
        raise TypeError(f"userdata must be None, bool, dict or UserdataConfig (got {type(value).__name__})")


class HierarchySummary(BaseModel):
    """Manager, director and peer/report counts for the authenticated subject."""

    model_config = ConfigDict(frozen=True)

    manager: EmployeeRecord | None = None
    director: EmployeeRecord | None = None
    colleagues_count: int = 0
    direct_reports_count: int = 0


class SessionProfile(BaseModel):
    """Request snapshot shared by prompt rendering and tool calls."""

    model_config = ConfigDict(frozen=True)

    user_id: str
    profile: EmployeeProfile
    hierarchy: HierarchySummary | None = None


_snapshot: ContextVar[SessionProfile | None] = ContextVar("parrot_session_profile", default=None)
_caller: ContextVar[PermissionContext | None] = ContextVar("parrot_tool_caller", default=None)


def resolve_session_user_id(permission_context: PermissionContext | None = None) -> str | None:
    """Resolve explicit context, ambient context, then authenticated bound request.

    Only server-resolved identity sources are consulted, in order: the
    explicit ``PermissionContext`` argument, the ambient permission context
    bound for this task, then the authenticated request of the bound
    ``RequestContext`` via ``session_identity.resolve_user_id``.
    ``RequestContext.user_id`` and every form of request input (``ask``
    kwargs, body, query, headers) are never consulted.

    Args:
        permission_context: Explicit caller identity, when the caller has one.

    Returns:
        The trusted user id as a string, or ``None`` when no trusted identity
        can be resolved.
    """
    if permission_context is not None:
        user_id = getattr(permission_context, "user_id", None)
        if user_id not in (None, ""):
            return str(user_id)

    ambient = ambient_permission_context()
    if ambient is not None:
        user_id = getattr(ambient, "user_id", None)
        if user_id not in (None, ""):
            return str(user_id)

    ctx = current_context()
    request = getattr(ctx, "request", None) if ctx is not None else None
    if request is None:
        return None
    session = getattr(request, "session", None)
    return resolve_user_id(request, session=session)


def current_session_profile(user_id: str) -> SessionProfile | None:
    """Return this task's snapshot only when its subject equals user_id."""
    snapshot = _snapshot.get()
    return snapshot if snapshot is not None and snapshot.user_id == user_id else None


def bind_tool_caller(permission_context: PermissionContext | None) -> None:
    """Replace this task's tool caller, including with None."""
    _caller.set(permission_context)


def tool_caller() -> PermissionContext | None:
    """Return the tool caller bound in this task."""
    return _caller.get()


class SessionProfileResolver:
    """Own backend handles only; keep every user's snapshot in task context."""

    def __init__(
        self,
        userinfo: UserInfoService | None = None,
        hierarchy: EmployeeHierarchyService | None = None,
    ) -> None:
        """Use injected services or lazy defaults without loading user data."""
        self.logger = logging.getLogger(__name__)
        self._userinfo = userinfo if userinfo is not None else UserInfoService()
        self._hierarchy = hierarchy

    @property
    def hierarchy(self) -> EmployeeHierarchyService:
        """Construct the hierarchy service only on its first use."""
        if self._hierarchy is None:
            self._hierarchy = EmployeeHierarchyService()
        return self._hierarchy

    async def _gather_hierarchy(self, employee_id: str) -> HierarchySummary | None:
        """Gather the hierarchy summary concurrently; any failure degrades to ``None``.

        Args:
            employee_id: The subject's ``associate_id`` hierarchy key.

        Returns:
            A ``HierarchySummary``, or ``None`` when any backend call failed
            (a warning is logged and the snapshot degrades to profile-only).
        """
        superiors, colleagues, reports = await asyncio.gather(
            self.hierarchy.get_superiors(employee_id, levels=2),
            self.hierarchy.get_colleagues(employee_id),
            self.hierarchy.get_direct_reports(employee_id),
            return_exceptions=True,
        )
        failed = False
        for label, result in (("superiors", superiors), ("colleagues", colleagues), ("direct-reports", reports)):
            if isinstance(result, BaseException):
                self.logger.warning(
                    "session profile: %s lookup failed for %s: %s", label, employee_id, result
                )
                failed = True
        if failed:
            # Any hierarchy backend failure degrades to no hierarchy at all:
            # a partial summary would render misleading counts.
            return None
        return HierarchySummary(
            manager=superiors[0] if len(superiors) > 0 else None,
            director=superiors[1] if len(superiors) > 1 else None,
            colleagues_count=len(colleagues),
            direct_reports_count=len(reports),
        )

    async def resolve(
        self,
        permission_context: PermissionContext | None = None,
        *,
        include_hierarchy: bool = False,
    ) -> SessionProfile | None:
        """Reuse a matching sufficient snapshot; resolve or enrich it fail-soft otherwise.

        Args:
            permission_context: Explicit caller identity (wins over ambient and
                request identity).
            include_hierarchy: Whether the snapshot must carry a
                ``HierarchySummary``.

        Returns:
            The task-bound ``SessionProfile`` for the trusted user, or ``None``
            when no trusted identity exists or the profile cannot be loaded.
            Backend failures log a warning and degrade to a profile-only
            snapshot (or ``None``); they never propagate.
        """
        user_id = resolve_session_user_id(permission_context)
        if user_id is None:
            return None

        snapshot = current_session_profile(user_id)
        if snapshot is not None and (snapshot.hierarchy is not None or not include_hierarchy):
            return snapshot

        profile = snapshot.profile if snapshot is not None else None
        if profile is None:
            try:
                profile = await self._userinfo.get_profile(user_id)
            except Exception as exc:  # fail-soft: the request must never fail over userdata
                self.logger.warning("session profile: get_profile failed for user %s: %s", user_id, exc)
                return None
            if profile is None:
                return None

        summary: HierarchySummary | None = snapshot.hierarchy if snapshot is not None else None
        if include_hierarchy and summary is None:
            employee_id = getattr(profile, "employee_id", None)
            if employee_id:
                try:
                    summary = await self._gather_hierarchy(employee_id)
                except Exception as exc:  # fail-soft: degrade to profile-only
                    self.logger.warning(
                        "session profile: hierarchy failed for user %s (employee %s): %s",
                        user_id,
                        employee_id,
                        exc,
                    )
                    summary = None

        snapshot = SessionProfile(user_id=user_id, profile=profile, hierarchy=summary)
        _snapshot.set(snapshot)
        return snapshot


def render_userdata(snapshot: SessionProfile, config: UserdataConfig) -> str:
    """Render configured fields in order and hierarchy lines with html.escape values.

    Args:
        snapshot: The request's ``SessionProfile``.
        config: The validated ``UserdataConfig`` selecting fields and whether
            the hierarchy summary is rendered.

    Returns:
        One ``key: value`` line per configured field with a non-empty value
        (order preserved, every value ``html.escape``d), then the hierarchy
        lines (manager, director, colleague and direct-report counts — zero
        counts are rendered). An empty string when nothing remains.
    """
    lines: list[str] = []
    profile = snapshot.profile
    for field_name in config.fields:
        value = getattr(profile, field_name, None)
        if value is None:
            continue
        text = str(value)
        if not text.strip():
            continue
        lines.append(f"{field_name}: {html.escape(text)}")

    if config.hierarchy and snapshot.hierarchy is not None:
        summary = snapshot.hierarchy
        if summary.manager is not None and summary.manager.display_name:
            lines.append(f"manager: {html.escape(summary.manager.display_name)}")
        if summary.director is not None and summary.director.display_name:
            lines.append(f"director: {html.escape(summary.director.display_name)}")
        lines.append(f"colleagues_count: {summary.colleagues_count}")
        lines.append(f"direct_reports_count: {summary.direct_reports_count}")

    return "\n".join(lines)
