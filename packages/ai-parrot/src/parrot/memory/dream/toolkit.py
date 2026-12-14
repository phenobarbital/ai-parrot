"""BrainAdminToolkit — administrator-only inspection of an agent's brain (FEAT-889 M6).

Never registered on the agent's own ToolManager. The agent HTTP handler mounts it on the
session-scoped ToolManager only when PBAC allows the user (``tool:brain_admin_*`` is denied to
everyone outside ``superuser`` by ``policies/tools.yaml``).
"""

from __future__ import annotations

from typing import Any, ClassVar

from parrot.observability.context import current_tenant
from parrot.tools.decorators import requires_permission
from parrot.tools.toolkit import AbstractToolkit

from .models import brain_admin_grant
from .service import BrainService


class BrainAdminToolkit(AbstractToolkit):
    """Administrator-only inspection of an agent's brain."""

    tool_prefix = "brain_admin"
    read_tools: ClassVar[frozenset[str]] = frozenset({"search", "list_pages", "read_page", "cycle_status"})

    def __init__(self, service: BrainService, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._service = service

    def _require_grant(self) -> None:
        """Fail closed unless the current request was authorised to use these tools."""
        if not brain_admin_grant.get():
            raise PermissionError("brain admin tools are not authorised for this request")

    def _tenant(self, tenant_id: str | None) -> str | None:
        """Explicit tenant, else the request tenant (may be None)."""
        return tenant_id or current_tenant.get()

    async def _pending_count(self, tenant_id: str) -> int | None:
        """Count a scope's forgotten pages still to delete; ``None`` when they cannot be listed."""
        try:
            return len(await self._service.pending_forgotten_pages(tenant_id))
        except Exception as exc:  # noqa: BLE001 - the rest of the status must stay readable
            self.logger.warning("Could not count forgotten pages for tenant %s: %s", tenant_id, exc)
            return None

    @requires_permission("brain.admin")
    async def search(self, query: str, tenant_id: str | None = None) -> str:
        """Search the brain of a tenant. Defaults to the tenant of the request."""
        self._require_grant()
        tenant = self._tenant(tenant_id)
        if tenant is None:
            raise ValueError("tenant_id is required when the request has no tenant")
        if self._service.registry.find(tenant) is None:
            return ""
        return await self._service.search(query, tenant)

    @requires_permission("brain.admin")
    async def list_pages(self, tenant_id: str | None = None, category: str | None = None) -> list[dict[str, Any]]:
        """List the pages of a tenant's brain."""
        self._require_grant()
        tenant = self._tenant(tenant_id)
        if tenant is None:
            raise ValueError("tenant_id is required when the request has no tenant")
        return await self._service.list_pages(tenant, category=category)

    @requires_permission("brain.admin")
    async def read_page(self, page_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
        """Read one brain page in full."""
        self._require_grant()
        tenant = self._tenant(tenant_id)
        if tenant is None:
            raise ValueError("tenant_id is required when the request has no tenant")
        return await self._service.read_page(tenant, page_id)

    @requires_permission("brain.admin")
    async def cycle_status(self) -> dict[str, Any]:
        """Lease holder flag, each tenant's cycle state and its count of forgotten pages still to delete.

        A forgotten page is never readable, but a count that stays above zero means its deletion keeps
        failing or no process runs the scheduler. ``None`` means the count could not be read.
        """
        self._require_grant()
        scheduler = self._service.scheduler
        tenants = self._service.registry.known_tenants()
        return {
            "agent_id": self._service.agent_id,
            "lease_held": scheduler.lease_held,
            "tenants": {tenant_id: scheduler.read_state(tenant_id).model_dump(mode="json") for tenant_id in tenants},
            "pending_forgotten_pages": {tenant_id: await self._pending_count(tenant_id) for tenant_id in tenants},
        }

    @requires_permission("brain.admin")
    async def run_cycle(self, tenant_id: str | None = None) -> list[dict[str, Any]]:
        """Trigger a dream cycle now and return its reports."""
        self._require_grant()
        reports = await self._service.run_now(self._tenant(tenant_id))
        return [report.model_dump(mode="json") for report in reports]
