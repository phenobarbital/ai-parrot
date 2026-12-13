"""Authenticated caller for governed ontology agents (FEAT-1007 M2).

The identity, tenant and roles come only from the host-bound permission context; the graph only
binds the caller to its principal entity.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from parrot.knowledge.ontology.contracts import GraphDocumentStore
from parrot.knowledge.ontology.schema import TenantContext
from parrot.tools.ambient_context import ambient_permission_context

logger = logging.getLogger(__name__)


class Principal(BaseModel):
    """Authenticated caller. Built only from host-provided facts, never from the query."""

    user_id: str
    tenant_id: str
    roles: list[str]
    channel: str | None = None
    entity_key: str | None = None
    record: dict[str, Any] | None = None
    login: dict[str, str] = Field(default_factory=dict)

    model_config = ConfigDict(extra="forbid")


def principal_from_ambient() -> dict[str, Any]:
    """Project ``ambient_permission_context()`` into principal fields.

    Returns:
        ``user_id``, ``tenant_id``, sorted unique ``roles``, ``channel`` and ``login`` (user_id,
        username, email from ``session.metadata``; non-empty str values only). ``{}`` when no
        context is bound, ``user_id`` is blank, ``tenant_id`` is not a str, or ``roles`` is not a
        collection of str. Accepts a context with a ``.session`` attribute or a plain dict.
    """
    permission_context = ambient_permission_context()
    if permission_context is None:
        return {}
    session = getattr(permission_context, "session", None)
    if session is not None:
        user_id = getattr(session, "user_id", None)
        tenant_id = getattr(session, "tenant_id", None)
        roles = getattr(session, "roles", None)
        channel = getattr(permission_context, "channel", None)
    elif isinstance(permission_context, dict):
        session = None
        user_id = permission_context.get("user_id")
        tenant_id = permission_context.get("tenant_id")
        roles = permission_context.get("roles")
        channel = permission_context.get("channel")
    else:
        return {}
    if not isinstance(user_id, str) or not user_id.strip() or not isinstance(tenant_id, str):
        return {}
    if not isinstance(roles, (list, tuple, set, frozenset)) or not all(isinstance(role, str) for role in roles):
        return {}
    projection: dict[str, Any] = {
        "user_id": user_id,
        "tenant_id": tenant_id,
        "roles": sorted(set(roles)),
        "channel": channel,
    }
    if session is not None:
        metadata = getattr(session, "metadata", None) or {}
        if isinstance(metadata, Mapping):
            login = {
                "user_id": getattr(session, "user_id", None),
                "username": metadata.get("username"),
                "email": metadata.get("email"),
            }
            if login := {name: value for name, value in login.items() if isinstance(value, str) and value}:
                projection["login"] = login
    return projection


class PrincipalResolver:
    """Bind an authenticated projection to the ontology's principal entity."""

    def __init__(self, documents: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
        """No aliases or impersonation configuration; uses the authenticated projection.

        Args:
            documents: Graph document store of the tenant.
            tenant_ctx: Tenant context whose ontology declares ``governance.principal``.
        """
        self._documents = documents
        self._tenant_ctx = tenant_ctx

    async def resolve(self, projection: Mapping[str, Any]) -> Principal | None:
        """Return the principal, or ``None`` for an empty projection or a mismatched tenant.

        The projection tenant is validated against ``tenant_ctx`` before any graph read. User,
        tenant and roles are kept unchanged. With ``governance.principal`` set, the entity is read
        with ``query_documents(ctx, collection, filters={user_field: user_id}, limit=2)``; exactly
        one match fills ``entity_key`` (from the entity's ``key_field``) and ``record`` (only
        ``display_fields``), otherwise both stay ``None``. Graph roles never replace session roles.
        Read errors propagate.
        """
        if not projection:
            return None
        if projection.get("tenant_id") != self._tenant_ctx.tenant_id:
            return None
        principal = Principal(
            user_id=projection["user_id"],
            tenant_id=projection["tenant_id"],
            roles=list(projection["roles"]),
            channel=projection.get("channel"),
            login=dict(projection.get("login") or {}),
        )
        governance = self._tenant_ctx.ontology.governance
        if governance is None or governance.principal is None:
            return principal
        principal_def = governance.principal
        entity = self._tenant_ctx.ontology.entities.get(principal_def.entity)
        if entity is None or entity.collection is None or entity.key_field is None:
            logger.warning(
                "governance.principal names entity %r, which is not declared with a collection and key_field",
                principal_def.entity,
            )
            return principal
        rows = await self._documents.query_documents(
            self._tenant_ctx,
            entity.collection,
            filters={principal_def.user_field: principal.user_id},
            limit=2,
        )
        if len(rows) == 1:
            row = rows[0]
            principal.entity_key = str(row[entity.key_field])
            principal.record = {field: row[field] for field in principal_def.display_fields if field in row}
        return principal
