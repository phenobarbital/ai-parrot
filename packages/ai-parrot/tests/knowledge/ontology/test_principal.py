"""FEAT-1007 M2: principal projection and resolution."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from parrot.knowledge.ontology.principal import PrincipalResolver, principal_from_ambient
from parrot.knowledge.ontology.schema import (
    EntityDef,
    GovernanceDef,
    MergedOntology,
    PrincipalDef,
    TenantContext,
)
from parrot.tools.ambient_context import _ambient, bind_ambient_permission_context


class _FakeSession:
    """Attribute-shaped session hanging off a permission context."""

    def __init__(
        self,
        user_id: Any = "u-1",
        tenant_id: Any = "t1",
        roles: Any = frozenset({"employee"}),
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.user_id = user_id
        self.tenant_id = tenant_id
        self.roles = roles
        self.metadata = metadata or {}


class _FakeContext:
    """Permission context carrying a ``.session`` and a ``.channel``."""

    def __init__(self, session: Any, channel: Any = None) -> None:
        self.session = session
        self.channel = channel


class _FakeDocuments:
    """Records query_documents calls; returns configured rows."""

    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = list(rows or [])
        self.calls: list[dict[str, Any]] = []

    async def query_documents(self, ctx, collection, filters=None, sort_desc=None, limit=None):
        self.calls.append(
            {
                "ctx": ctx,
                "collection": collection,
                "filters": filters,
                "sort_desc": sort_desc,
                "limit": limit,
            }
        )
        return list(self.rows)


@pytest.fixture(autouse=True)
def _reset_ambient():
    """Keep the ambient ContextVar clean around every test."""
    _ambient.set(None)
    yield
    _ambient.set(None)


def _tenant_ctx(*, with_principal: bool = True, tenant_id: str = "t1") -> TenantContext:
    """Minimal tenant context with an Employee principal entity."""
    entities = {
        "Employee": EntityDef(
            collection="employees",
            key_field="employee_id",
        )
    }
    governance = None
    if with_principal:
        governance = GovernanceDef(
            policy_entity="Policy",
            knowledge_entity="Knowledge",
            principal=PrincipalDef(
                entity="Employee",
                user_field="user_id",
                display_fields=["name", "department"],
            ),
        )
    ontology = MergedOntology(
        name="test",
        version="1.0",
        entities=entities,
        relations={},
        traversal_patterns={},
        governance=governance,
        layers=[],
        merge_timestamp=datetime.now(timezone.utc),
    )
    return TenantContext(
        tenant_id=tenant_id,
        arango_db="db_t1",
        pgvector_schema="t1",
        ontology=ontology,
    )


def test_principal_from_ambient_rejects_malformed() -> None:
    """Every malformed shape projects to {} (AC3)."""
    # Nothing bound.
    assert principal_from_ambient() == {}

    # Blank user_id.
    bind_ambient_permission_context(_FakeContext(_FakeSession(user_id="   ")))
    assert principal_from_ambient() == {}

    # Non-str tenant_id.
    bind_ambient_permission_context(_FakeContext(_FakeSession(tenant_id=42)))
    assert principal_from_ambient() == {}

    # roles not a collection of str.
    bind_ambient_permission_context(_FakeContext(_FakeSession(roles="admin")))
    assert principal_from_ambient() == {}
    bind_ambient_permission_context(_FakeContext(_FakeSession(roles=["admin", 7])))
    assert principal_from_ambient() == {}

    # Unknown object shape (no .session, not a dict).
    bind_ambient_permission_context(object())
    assert principal_from_ambient() == {}

    # Dict branch with a blank user.
    bind_ambient_permission_context({"user_id": "", "tenant_id": "t1", "roles": ["a"]})
    assert principal_from_ambient() == {}


def test_principal_from_ambient_projects_session_and_login() -> None:
    """Session-attribute branch: sorted unique roles, channel, login subset."""
    session = _FakeSession(
        user_id="u-1",
        tenant_id="t1",
        roles=["hr_reader", "employee", "employee"],
        metadata={"username": "  alice ", "email": "alice@example.com", "empty": ""},
    )
    bind_ambient_permission_context(_FakeContext(session, channel="http"))
    projection = principal_from_ambient()
    assert projection["user_id"] == "u-1"
    assert projection["tenant_id"] == "t1"
    assert projection["roles"] == ["employee", "hr_reader"]
    assert projection["channel"] == "http"
    # login keeps only non-empty str values from user_id/username/email.
    assert projection["login"] == {
        "user_id": "u-1",
        "username": "  alice ",
        "email": "alice@example.com",
    }

    # Dict branch: no login key at all.
    bind_ambient_permission_context(
        {"user_id": "u-2", "tenant_id": "t1", "roles": ("b", "a"), "channel": "api"}
    )
    projection = principal_from_ambient()
    assert projection == {
        "user_id": "u-2",
        "tenant_id": "t1",
        "roles": ["a", "b"],
        "channel": "api",
    }
    assert "login" not in projection


async def test_principal_resolver_binds_unique_entity() -> None:
    """Exactly one match fills entity_key/record; zero or two leave both None."""
    tenant_ctx = _tenant_ctx()
    row = {
        "employee_id": "E-100",
        "user_id": "u-1",
        "name": "Alice",
        "department": "Finance",
        "roles": ["graph_role_must_not_leak"],
        "salary": "not-a-display-field",
    }
    projection = {
        "user_id": "u-1",
        "tenant_id": "t1",
        "roles": ["employee"],
        "channel": "http",
        "login": {"user_id": "u-1"},
    }

    # One match -> bound.
    documents = _FakeDocuments(rows=[row])
    resolver = PrincipalResolver(documents, tenant_ctx)
    principal = await resolver.resolve(projection)
    assert principal is not None
    assert principal.entity_key == "E-100"
    assert principal.record == {"name": "Alice", "department": "Finance"}
    assert documents.calls[0]["collection"] == "employees"
    assert documents.calls[0]["filters"] == {"user_id": "u-1"}
    assert documents.calls[0]["limit"] == 2

    # Zero matches -> unbound.
    documents = _FakeDocuments(rows=[])
    resolver = PrincipalResolver(documents, tenant_ctx)
    principal = await resolver.resolve(projection)
    assert principal is not None
    assert principal.entity_key is None
    assert principal.record is None

    # Two matches -> ambiguous, unbound.
    documents = _FakeDocuments(rows=[row, dict(row)])
    resolver = PrincipalResolver(documents, tenant_ctx)
    principal = await resolver.resolve(projection)
    assert principal is not None
    assert principal.entity_key is None
    assert principal.record is None


async def test_principal_preserves_session_identity() -> None:
    """Graph row roles never replace session roles; user/tenant stay unchanged."""
    tenant_ctx = _tenant_ctx()
    row = {
        "employee_id": "E-100",
        "user_id": "u-1",
        "name": "Alice",
        "department": "Finance",
        "roles": ["graph_admin"],
    }
    documents = _FakeDocuments(rows=[row])
    resolver = PrincipalResolver(documents, tenant_ctx)
    projection = {
        "user_id": "u-1",
        "tenant_id": "t1",
        "roles": ["employee"],
        "channel": "telegram",
        "login": {"user_id": "u-1", "email": "a@b.c"},
    }
    principal = await resolver.resolve(projection)
    assert principal is not None
    assert principal.user_id == "u-1"
    assert principal.tenant_id == "t1"
    assert principal.roles == ["employee"]
    assert principal.channel == "telegram"
    assert principal.login == {"user_id": "u-1", "email": "a@b.c"}
    # The graph row's roles field is not a display field and never leaks in.
    assert principal.record == {"name": "Alice", "department": "Finance"}


async def test_principal_tenant_mismatch_before_graph_read() -> None:
    """A mismatched tenant returns None without any graph read (AC4)."""
    tenant_ctx = _tenant_ctx(tenant_id="t1")
    documents = _FakeDocuments(rows=[{"employee_id": "E-100", "user_id": "u-1"}])
    resolver = PrincipalResolver(documents, tenant_ctx)

    # Empty projection -> None, no read.
    assert await resolver.resolve({}) is None
    assert documents.calls == []

    # Mismatched tenant -> None, still no read.
    projection = {"user_id": "u-1", "tenant_id": "other", "roles": ["employee"]}
    assert await resolver.resolve(projection) is None
    assert documents.calls == []
