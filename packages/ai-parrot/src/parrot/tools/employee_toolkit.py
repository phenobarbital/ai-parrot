"""Employee directory tools with per-target authorization (FEAT-999)."""

from collections.abc import Mapping
from enum import Enum
from types import MappingProxyType
from typing import Any, ClassVar

from parrot.auth.hierarchy import EmployeeRecord
from parrot.auth.permission import PermissionContext
from parrot.auth.session_profile import (
    SessionProfile,
    SessionProfileResolver,
    bind_tool_caller,
    resolve_session_user_id,
    tool_caller,
)
from parrot.tools.ambient_context import ambient_permission_context
from parrot.tools.toolkit import AbstractToolkit


class AccessScope(str, Enum):
    """Visibility granted to an authenticated employee-directory caller."""

    ALL = "all"
    DEPARTMENT = "department"
    SUBORDINATES = "subordinates"
    SELF = "self"


_SCOPE_RANK: Mapping[AccessScope, int] = MappingProxyType(
    {
        AccessScope.SELF: 0,
        AccessScope.SUBORDINATES: 1,
        AccessScope.DEPARTMENT: 2,
        AccessScope.ALL: 3,
    }
)


class EmployeeToolkit(AbstractToolkit):
    """Organisation directory and hierarchy, limited to what the caller may see."""

    tool_prefix = "employee"
    MAX_RESULTS: ClassVar[int] = 200
    DEFAULT_SCOPE_GROUPS: ClassVar[Mapping[str, AccessScope]] = MappingProxyType(
        {"superuser": AccessScope.ALL, "admin": AccessScope.ALL}
    )
    _FORBIDDEN_MESSAGE: ClassVar[str] = "Employee not found or not accessible"

    def __init__(
        self,
        resolver: SessionProfileResolver | None = None,
        scope_groups: Mapping[str, AccessScope] | None = None,
        **kwargs: Any,
    ) -> None:
        """Configure backend handles and an optional replacement group-to-scope map.

        Args:
            resolver: Shared ``SessionProfileResolver`` owning the userinfo and
                hierarchy backends. Defaults to a new ``SessionProfileResolver()``.
            scope_groups: Optional replacement mapping from group/role name to
                :class:`AccessScope`. When omitted, :attr:`DEFAULT_SCOPE_GROUPS`
                is used. Pass an empty mapping to disable group-based elevation.
            **kwargs: Forwarded to :class:`AbstractToolkit`.
        """
        super().__init__(**kwargs)
        self._resolver = resolver if resolver is not None else SessionProfileResolver()
        self._scope_groups: Mapping[str, AccessScope] = MappingProxyType(
            dict(self.DEFAULT_SCOPE_GROUPS if scope_groups is None else scope_groups)
        )

    async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
        """Replace the task-local caller, including with None."""
        bind_tool_caller(kwargs.get("_permission_context"))

    @classmethod
    def _forbidden(cls) -> dict[str, str]:
        """Return the canonical non-disclosing denial payload."""
        return {"status": "forbidden", "message": cls._FORBIDDEN_MESSAGE}

    @staticmethod
    def _validate_positive_bound(value: int | None, name: str) -> dict[str, str] | None:
        """Validate an optional positive integer traversal bound.

        Args:
            value: Requested traversal depth/levels, or ``None`` for unbounded.
            name: Parameter name for error reporting.

        Returns:
            An ``invalid`` error payload when invalid, otherwise ``None``.
        """
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            return {
                "status": "invalid",
                "message": f"{name} must be a positive integer or None",
            }
        return None

    async def _resolve_caller(
        self,
    ) -> tuple[SessionProfile | None, PermissionContext | None, dict[str, str] | None]:
        """Resolve the trusted caller profile and effective permission context.

        Returns:
            A tuple of ``(caller, permission_context, error_payload)``. When
            ``error_payload`` is not ``None``, the tool must return it immediately.
        """
        pctx = tool_caller()
        try:
            user_id = resolve_session_user_id(pctx)
        except Exception as exc:
            self.logger.warning("EmployeeToolkit: caller identity resolution failed: %s", exc)
            return None, None, {"status": "unavailable", "message": "No session user identified"}

        if user_id is None:
            return None, None, {"status": "unavailable", "message": "No session user identified"}

        try:
            caller = await self._resolver.resolve(pctx)
        except Exception as exc:
            self.logger.warning("EmployeeToolkit: caller profile resolution failed for %s: %s", user_id, exc)
            return None, None, {"status": "unavailable", "message": "Profile not found"}

        if caller is None:
            return None, None, {"status": "unavailable", "message": "Profile not found"}

        effective_pctx: PermissionContext | None = None
        if pctx is not None and getattr(pctx, "user_id", None) not in (None, ""):
            effective_pctx = pctx
        else:
            ambient = ambient_permission_context()
            if ambient is not None and str(getattr(ambient, "user_id", "")) == caller.user_id:
                effective_pctx = ambient

        return caller, effective_pctx, None

    async def _caller_scope(
        self,
        caller: SessionProfile,
        permission_context: PermissionContext | None,
    ) -> AccessScope:
        """Resolve mapped group scope, else manager/subordinate scope, else self.

        Args:
            caller: Authenticated caller's request-scoped ``SessionProfile``.
            permission_context: Caller's ``PermissionContext``, if available.

        Returns:
            The widest configured :class:`AccessScope` matching the union of
            session roles and profile groups; otherwise
            :attr:`AccessScope.SUBORDINATES` when the caller is a manager, or
            :attr:`AccessScope.SELF` (including on backend errors).
        """
        groups: set[str] = set()
        if permission_context is not None:
            roles = getattr(permission_context, "roles", None)
            if roles:
                groups.update(roles)
        profile_groups = getattr(caller.profile, "groups", None)
        if profile_groups:
            groups.update(profile_groups)

        matched = [self._scope_groups[group] for group in groups if group in self._scope_groups]
        if matched:
            return max(matched, key=lambda scope: _SCOPE_RANK.get(scope, -1))

        caller_employee_id = caller.profile.employee_id
        if isinstance(caller_employee_id, str) and caller_employee_id.strip():
            try:
                if await self._resolver.hierarchy.is_manager(caller_employee_id):
                    return AccessScope.SUBORDINATES
            except Exception as exc:
                self.logger.warning(
                    "EmployeeToolkit: is_manager check failed for %s: %s",
                    caller_employee_id,
                    exc,
                )
                return AccessScope.SELF

        return AccessScope.SELF

    async def _authorize(
        self,
        caller: SessionProfile,
        scope: AccessScope,
        target_id: str,
    ) -> bool:
        """Authorize the target; any backend error denies.

        Args:
            caller: Authenticated caller's ``SessionProfile``.
            scope: Resolved :class:`AccessScope` for ``caller``.
            target_id: Target employee's ``associate_id``.

        Returns:
            ``True`` if ``caller`` may access ``target_id`` under ``scope``;
            ``False`` otherwise (fail closed on missing ids or backend errors).
        """
        if not isinstance(target_id, str) or not target_id.strip():
            return False

        if scope == AccessScope.ALL:
            return True

        caller_id = caller.profile.employee_id
        if not isinstance(caller_id, str) or not caller_id.strip():
            return False

        if target_id == caller_id:
            return True

        if scope == AccessScope.SELF:
            return False

        if scope == AccessScope.SUBORDINATES:
            try:
                return bool(await self._resolver.hierarchy.reports_to(target_id, caller_id))
            except Exception as exc:
                self.logger.warning(
                    "EmployeeToolkit: reports_to check failed for target=%s caller=%s: %s",
                    target_id,
                    caller_id,
                    exc,
                )
                return False

        if scope == AccessScope.DEPARTMENT:
            try:
                return bool(await self._resolver.hierarchy.same_department(caller_id, target_id))
            except Exception as exc:
                self.logger.warning(
                    "EmployeeToolkit: same_department check failed for caller=%s target=%s: %s",
                    caller_id,
                    target_id,
                    exc,
                )
                return False

        return False

    async def _resolve_target_id(self, employee: str) -> str | None:
        """Resolve an employee identifier or email address to an ``employee_id``.

        Args:
            employee: An ``employee_id`` or email address (detected by ``"@"``).

        Returns:
            The resolved ``employee_id``, or ``None`` when blank, missing,
            ambiguous, lacking ``employee_id``, or when lookup fails.
        """
        if not isinstance(employee, str):
            return None
        candidate = employee.strip()
        if not candidate:
            return None

        if "@" not in candidate:
            return candidate

        try:
            profile = await self._resolver._userinfo.get_profile_by_email(candidate)
        except Exception as exc:
            self.logger.warning("EmployeeToolkit: email lookup failed for %r: %s", candidate, exc)
            return None

        if profile is None or not isinstance(profile.employee_id, str) or not profile.employee_id.strip():
            return None
        return profile.employee_id

    async def _load_authorized_target(
        self,
        caller: SessionProfile,
        scope: AccessScope,
        employee: str,
    ) -> tuple[EmployeeRecord | None, dict[str, str] | None]:
        """Resolve, authorize, and verify existence of a target employee.

        Unknown targets and out-of-scope targets return the identical
        ``forbidden`` payload so existence is never disclosed.

        Args:
            caller: Authenticated caller's ``SessionProfile``.
            scope: Caller's resolved :class:`AccessScope`.
            employee: Target ``employee_id`` or email address.

        Returns:
            ``(record, None)`` when visible and found, or ``(None, error_dict)``.
        """
        target_id = await self._resolve_target_id(employee)
        if target_id is None:
            return None, self._forbidden()

        if not await self._authorize(caller, scope, target_id):
            return None, self._forbidden()

        try:
            record = await self._resolver.hierarchy.get_employee(target_id)
        except Exception as exc:
            self.logger.warning("EmployeeToolkit: get_employee failed for %s: %s", target_id, exc)
            return None, {"status": "unavailable", "message": "Hierarchy not available"}

        if record is None:
            return None, self._forbidden()

        return record, None

    async def _filter_and_cap(
        self,
        caller: SessionProfile,
        scope: AccessScope,
        records: list[EmployeeRecord],
    ) -> tuple[list[dict[str, Any]], bool]:
        """Filter traversal rows by caller scope and cap at :attr:`MAX_RESULTS`.

        Filtering precedes capping so out-of-scope employees are never exposed
        directly or indirectly via the ``truncated`` flag.

        Args:
            caller: Authenticated caller's ``SessionProfile``.
            scope: Caller's resolved :class:`AccessScope`.
            records: Raw records returned by the hierarchy backend.

        Returns:
            ``(serialized_visible_records, truncated)``.
        """
        visible: list[dict[str, Any]] = []
        truncated = False
        for record in records:
            if not await self._authorize(caller, scope, record.employee_id):
                continue
            if len(visible) >= self.MAX_RESULTS:
                truncated = True
                break
            visible.append(record.model_dump(mode="json"))
        return visible, truncated

    async def get_info(self, employee: str) -> dict:
        """Return basic information for a visible employee id or email.

        Args:
            employee: Target employee identifier or corporate email address.

        Returns:
            Structured dict with ``status`` (``"ok"``, ``"forbidden"``, or
            ``"unavailable"``) and the serialized ``employee`` record on success.
        """
        caller, pctx, error = await self._resolve_caller()
        if error is not None or caller is None:
            return error or {"status": "unavailable", "message": "Profile not found"}

        scope = await self._caller_scope(caller, pctx)
        record, target_error = await self._load_authorized_target(caller, scope, employee)
        if target_error is not None or record is None:
            return target_error or self._forbidden()

        return {
            "status": "ok",
            "employee": record.model_dump(mode="json"),
        }

    async def get_managers(self, employee: str, levels: int | None = 1) -> dict:
        """Return a visible employee's managers with positive bounded levels.

        Args:
            employee: Target employee identifier or corporate email address.
            levels: Number of management levels to traverse upwards (``1`` for
                direct manager, ``None`` for the full chain). Must be ``>= 1``
                when provided.

        Returns:
            Structured dict containing visible ``managers``, ``count``, and
            ``truncated`` on success, or an error envelope.
        """
        caller, pctx, error = await self._resolve_caller()
        if error is not None or caller is None:
            return error or {"status": "unavailable", "message": "Profile not found"}

        bound_error = self._validate_positive_bound(levels, "levels")
        if bound_error is not None:
            return bound_error

        scope = await self._caller_scope(caller, pctx)
        record, target_error = await self._load_authorized_target(caller, scope, employee)
        if target_error is not None or record is None:
            return target_error or self._forbidden()

        try:
            superiors = await self._resolver.hierarchy.get_superiors(record.employee_id, levels=levels)
        except Exception as exc:
            self.logger.warning(
                "EmployeeToolkit: get_superiors failed for %s: %s",
                record.employee_id,
                exc,
            )
            return {"status": "unavailable", "message": "Hierarchy not available"}

        visible, truncated = await self._filter_and_cap(caller, scope, superiors)
        return {
            "status": "ok",
            "employee_id": record.employee_id,
            "managers": visible,
            "count": len(visible),
            "truncated": truncated,
        }

    async def get_colleagues(self, employee: str) -> dict:
        """Return colleagues visible under the caller's scope.

        Args:
            employee: Target employee identifier or corporate email address.

        Returns:
            Structured dict containing visible ``colleagues``, ``count``, and
            ``truncated`` on success, or an error envelope.
        """
        caller, pctx, error = await self._resolve_caller()
        if error is not None or caller is None:
            return error or {"status": "unavailable", "message": "Profile not found"}

        scope = await self._caller_scope(caller, pctx)
        record, target_error = await self._load_authorized_target(caller, scope, employee)
        if target_error is not None or record is None:
            return target_error or self._forbidden()

        try:
            colleagues = await self._resolver.hierarchy.get_colleagues(record.employee_id)
        except Exception as exc:
            self.logger.warning(
                "EmployeeToolkit: get_colleagues failed for %s: %s",
                record.employee_id,
                exc,
            )
            return {"status": "unavailable", "message": "Hierarchy not available"}

        visible, truncated = await self._filter_and_cap(caller, scope, colleagues)
        return {
            "status": "ok",
            "employee_id": record.employee_id,
            "colleagues": visible,
            "count": len(visible),
            "truncated": truncated,
        }

    async def get_reports(self, employee: str, depth: int | None = 1) -> dict:
        """Return reports for a visible employee within the caller's scope.

        Args:
            employee: Target employee identifier or corporate email address.
            depth: Number of reporting levels downwards (``1`` for direct
                reports, ``n`` for ``n`` levels, ``None`` for the full subtree).
                Must be ``>= 1`` when provided.

        Returns:
            Structured dict containing visible ``reports``, ``count``, and
            ``truncated`` on success, or an error envelope.
        """
        caller, pctx, error = await self._resolve_caller()
        if error is not None or caller is None:
            return error or {"status": "unavailable", "message": "Profile not found"}

        bound_error = self._validate_positive_bound(depth, "depth")
        if bound_error is not None:
            return bound_error

        scope = await self._caller_scope(caller, pctx)
        record, target_error = await self._load_authorized_target(caller, scope, employee)
        if target_error is not None or record is None:
            return target_error or self._forbidden()

        try:
            if depth == 1:
                reports = await self._resolver.hierarchy.get_direct_reports(record.employee_id)
            else:
                reports = await self._resolver.hierarchy.get_subordinates(record.employee_id, depth=depth)
        except Exception as exc:
            self.logger.warning(
                "EmployeeToolkit: get_reports failed for %s: %s",
                record.employee_id,
                exc,
            )
            return {"status": "unavailable", "message": "Hierarchy not available"}

        visible, truncated = await self._filter_and_cap(caller, scope, reports)
        return {
            "status": "ok",
            "employee_id": record.employee_id,
            "reports": visible,
            "count": len(visible),
            "truncated": truncated,
        }

    async def get_relationship(self, employee: str, other_employee: str) -> dict:
        """Return a relationship only when both employees are visible.

        Args:
            employee: First employee identifier or corporate email address.
            other_employee: Second employee identifier or corporate email address.

        Returns:
            Structured dict with ``relationship`` and ``level`` on success, or
            an error envelope when either operand is inaccessible or unknown.
        """
        caller, pctx, error = await self._resolve_caller()
        if error is not None or caller is None:
            return error or {"status": "unavailable", "message": "Profile not found"}

        scope = await self._caller_scope(caller, pctx)
        first, first_error = await self._load_authorized_target(caller, scope, employee)
        if first_error is not None or first is None:
            return first_error or self._forbidden()

        second, second_error = await self._load_authorized_target(caller, scope, other_employee)
        if second_error is not None or second is None:
            return second_error or self._forbidden()

        try:
            relation = await self._resolver.hierarchy.get_relationship(
                first.employee_id,
                second.employee_id,
            )
        except Exception as exc:
            self.logger.warning(
                "EmployeeToolkit: get_relationship failed for %s and %s: %s",
                first.employee_id,
                second.employee_id,
                exc,
            )
            return {"status": "unavailable", "message": "Hierarchy not available"}

        return {
            "status": "ok",
            "employee_id": first.employee_id,
            "other_employee_id": second.employee_id,
            "relationship": relation.get("relationship", "none"),
            "level": relation.get("level"),
        }
