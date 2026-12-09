"""Self-scoped employee profile and hierarchy tools (FEAT-999)."""

from typing import Any, ClassVar

from parrot.auth.session_profile import SessionProfileResolver, bind_tool_caller, tool_caller
from parrot.tools.toolkit import AbstractToolkit


class UserToolkit(AbstractToolkit):
    """Information about the authenticated user and their place in the organisation."""

    tool_prefix = "user"
    MAX_RESULTS: ClassVar[int] = 200

    def __init__(self, resolver: SessionProfileResolver | None = None, **kwargs: Any) -> None:
        """Use a supplied request resolver or lazy backend defaults."""
        super().__init__(**kwargs)
        self._resolver = resolver if resolver is not None else SessionProfileResolver()

    async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
        """Replace the current task's caller for every tool invocation."""
        bind_tool_caller(kwargs.get("_permission_context"))

    @staticmethod
    def _unavailable(message: str) -> dict[str, str]:
        """Build a stable unavailable result without exposing backend details."""
        return {"status": "unavailable", "message": message}

    @staticmethod
    def _invalid(parameter: str) -> dict[str, str]:
        """Build the result returned for an invalid traversal bound."""
        return {"status": "invalid", "message": f"{parameter} must be a positive integer or null"}

    @staticmethod
    def _is_valid_bound(value: int | None) -> bool:
        """Return whether a traversal bound is ``None`` or a positive integer."""
        return value is None or (isinstance(value, int) and not isinstance(value, bool) and value > 0)

    async def _resolve_snapshot(self, *, include_hierarchy: bool = False) -> tuple[Any | None, dict[str, str] | None]:
        """Resolve the trusted caller's snapshot and normalize lookup failures."""
        caller = tool_caller()
        try:
            snapshot = await self._resolver.resolve(caller, include_hierarchy=include_hierarchy)
        except Exception as exc:
            self.logger.warning("user toolkit: profile resolution failed: %s", exc)
            snapshot = None

        if snapshot is not None:
            return snapshot, None
        if caller is None or not getattr(caller, "user_id", None):
            return None, self._unavailable("No session user identified")
        return None, self._unavailable("Profile not found")

    async def _resolve_employee_id(self) -> tuple[str | None, dict[str, str] | None]:
        """Resolve the trusted profile and return its hierarchy key."""
        snapshot, error = await self._resolve_snapshot()
        if error is not None:
            return None, error
        employee_id = getattr(snapshot.profile, "employee_id", None)
        if not employee_id:
            return None, self._unavailable("Hierarchy not available")
        return employee_id, None

    def _list_result(self, key: str, records: list[Any]) -> dict[str, Any]:
        """Serialize and cap a hierarchy list using the common result envelope."""
        capped = records[: self.MAX_RESULTS]
        return {
            key: [record.model_dump(mode="json") for record in capped],
            "truncated": len(records) > self.MAX_RESULTS,
        }

    async def get_my_profile(self) -> dict:
        """Return the authenticated user's EmployeeProfile as JSON."""
        snapshot, error = await self._resolve_snapshot()
        if error is not None:
            return error
        return snapshot.profile.model_dump(mode="json")

    async def get_my_managers(self, levels: int | None = 1) -> dict:
        """Return managers upwards: one direct manager, None the bounded chain."""
        if not self._is_valid_bound(levels):
            return self._invalid("levels")
        employee_id, error = await self._resolve_employee_id()
        if error is not None:
            return error
        try:
            records = await self._resolver.hierarchy.get_superiors(employee_id, levels=levels)
            return self._list_result("managers", records)
        except Exception as exc:
            self.logger.warning("user toolkit: manager lookup failed for %s: %s", employee_id, exc)
            return self._unavailable("Hierarchy not available")

    async def get_my_colleagues(self) -> dict:
        """Return employees sharing the authenticated user's direct manager."""
        employee_id, error = await self._resolve_employee_id()
        if error is not None:
            return error
        try:
            records = await self._resolver.hierarchy.get_colleagues(employee_id)
            return self._list_result("colleagues", records)
        except Exception as exc:
            self.logger.warning("user toolkit: colleague lookup failed for %s: %s", employee_id, exc)
            return self._unavailable("Hierarchy not available")

    async def get_my_reports(self, depth: int | None = 1) -> dict:
        """Return reports to depth, or the bounded subtree when depth is None."""
        if not self._is_valid_bound(depth):
            return self._invalid("depth")
        employee_id, error = await self._resolve_employee_id()
        if error is not None:
            return error
        try:
            if depth == 1:
                records = await self._resolver.hierarchy.get_direct_reports(employee_id)
            else:
                records = await self._resolver.hierarchy.get_subordinates(employee_id, depth=depth)
            return self._list_result("reports", records)
        except Exception as exc:
            self.logger.warning("user toolkit: reports lookup failed for %s: %s", employee_id, exc)
            return self._unavailable("Hierarchy not available")

    async def get_my_hierarchy(self) -> dict:
        """Return the same manager/director/count summary used by userdata."""
        snapshot, error = await self._resolve_snapshot(include_hierarchy=True)
        if error is not None:
            return error
        if not getattr(snapshot.profile, "employee_id", None) or snapshot.hierarchy is None:
            return self._unavailable("Hierarchy not available")
        return snapshot.hierarchy.model_dump(mode="json")
