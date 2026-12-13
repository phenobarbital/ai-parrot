"""FEAT-1007 M3: policy catalog."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from typing import Any
from unittest.mock import AsyncMock

from parrot.knowledge.ontology.merger import OntologyMerger
from parrot.knowledge.ontology.pages import HydrationResult, PlanePageResolver
from parrot.knowledge.ontology.policy import GraphPolicy, PolicyCatalog, PolicyGraphError
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import (
    EntityDef,
    GovernanceDef,
    OntologyDefinition,
    OperationDef,
    PropertyDef,
    TenantContext,
)


class _FakeDocuments:
    """In-memory get_all_nodes(ctx, collection) that records the collections read."""

    def __init__(self, rows_by_collection: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.rows_by_collection = dict(rows_by_collection or {})
        self.collections_read: list[str] = []

    async def get_all_nodes(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        self.collections_read.append(collection)
        return [dict(row) for row in self.rows_by_collection.get(collection, [])]


def _tenant_ctx(**governance_overrides: Any) -> TenantContext:
    """Build a MergedOntology via OntologyMerger().merge_definitions(...)."""
    entities = {
        "Policy": EntityDef(
            collection="policies",
            key_field="policy_id",
            properties=[{"policy_id": PropertyDef(type="string", required=True)}],
        ),
        "Knowledge": EntityDef(
            collection="knowledge",
            key_field="knowledge_id",
            properties=[{"knowledge_id": PropertyDef(type="string", required=True)}],
        ),
        "Chapter": EntityDef(
            collection="chapters",
            key_field="chapter_id",
            properties=[
                {"chapter_id": PropertyDef(type="string", required=True)},
                {"title": PropertyDef(type="string")},
            ],
        ),
    }
    governance_base: dict[str, Any] = {
        "policy_entity": "Policy",
        "knowledge_entity": "Knowledge",
        "groups": {"hr": "Human resources", "legal": "Legal operations"},
    }
    governance_base.update(governance_overrides)
    layer = OntologyDefinition(
        name="test",
        entities=entities,
        operations={
            "op_hr": OperationDef(group="hr", description="HR operation"),
            "op_legal": OperationDef(group="legal", description="Legal operation"),
        },
        governance=GovernanceDef(**governance_base),
    )
    merged = OntologyMerger().merge_definitions([layer])
    return TenantContext(
        tenant_id="t1",
        arango_db="db_t1",
        pgvector_schema="t1",
        ontology=merged,
    )


def _principal(roles: list[str] | None = None, entity_key: str | None = None) -> Principal:
    return Principal(
        user_id="u-1",
        tenant_id="t1",
        roles=roles if roles is not None else ["employee"],
        entity_key=entity_key,
    )


def _policy_row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "_key": "pol-1",
        "_id": "policies/pol-1",
        "_rev": "_abc",
        "policy_id": "pol-1",
        "operation_id": "op_hr",
        "revision": 1,
        "enabled": True,
        "knowledge_ids": [],
        "authorization": {"rules": [{"rule": "always"}], "default_deny": True},
        "scope": {},
        "max_rows": 100,
    }
    row.update(overrides)
    return row


async def test_catalog_filters_disabled_and_unauthorized() -> None:
    """Disabled, non-default-deny, undeclared-operation and role-less policies are excluded (AC5)."""
    rows = [
        _policy_row(policy_id="pol-ok", operation_id="op_hr"),
        _policy_row(policy_id="pol-disabled", operation_id="op_hr", enabled=False),
        _policy_row(
            policy_id="pol-allow",
            operation_id="op_legal",
            authorization={"rules": [{"rule": "always"}], "default_deny": False},
        ),
        _policy_row(policy_id="pol-undeclared", operation_id="op_nope"),
        _policy_row(
            policy_id="pol-roleless",
            operation_id="op_legal",
            authorization={"rules": [{"rule": "has_role", "role": "admin"}], "default_deny": True},
        ),
    ]
    documents = _FakeDocuments({"policies": rows})
    catalog = PolicyCatalog(documents, _tenant_ctx())
    authorized = await catalog.authorized(_principal(roles=["employee"]))
    assert set(authorized) == {"op_hr"}
    assert authorized["op_hr"].policy_id == "pol-ok"
    assert documents.collections_read == ["policies"]


async def test_catalog_target_is_self_needs_entity() -> None:
    """A target_is_self rule authorizes only a principal bound to its graph entity (AC6)."""
    rows = [
        _policy_row(
            policy_id="pol-self",
            authorization={"rules": [{"rule": "target_is_self"}], "default_deny": True},
        )
    ]
    documents = _FakeDocuments({"policies": rows})
    catalog = PolicyCatalog(documents, _tenant_ctx())

    bound = await catalog.authorized(_principal(entity_key="E-100"))
    assert set(bound) == {"op_hr"}

    unbound = await catalog.authorized(_principal(entity_key=None))
    assert unbound == {}


async def test_catalog_duplicate_operation_raises() -> None:
    """A duplicate operation_id among the kept policies raises PolicyGraphError (AC5)."""
    rows = [
        _policy_row(policy_id="pol-1", operation_id="op_hr"),
        _policy_row(policy_id="pol-2", operation_id="op_hr"),
    ]
    catalog = PolicyCatalog(_FakeDocuments({"policies": rows}), _tenant_ctx())
    with pytest.raises(PolicyGraphError):
        await catalog.authorized(_principal())


def test_policy_rejects_unsupported_authorization_rules() -> None:
    """same_department / target_in_management_chain fail validation; supported rules keep OR semantics (AC42)."""
    for bad_rule in ("same_department", "target_in_management_chain"):
        with pytest.raises(ValidationError):
            GraphPolicy.model_validate(_policy_row(authorization={"rules": [{"rule": bad_rule}], "default_deny": True}))

    # OR semantics across supported rules: any one match authorizes.
    policy = GraphPolicy.model_validate(
        _policy_row(
            authorization={
                "rules": [
                    {"rule": "has_role", "role": "admin"},
                    {"rule": "target_is_self"},
                    {"rule": "always"},
                ],
                "default_deny": True,
            }
        )
    )
    catalog = PolicyCatalog(_FakeDocuments(), _tenant_ctx())
    assert catalog.role_authorized(policy, _principal(roles=[])) is True

    role_only = GraphPolicy.model_validate(
        _policy_row(authorization={"rules": [{"rule": "has_role", "role": "admin"}], "default_deny": True})
    )
    assert catalog.role_authorized(role_only, _principal(roles=["admin"])) is True
    assert catalog.role_authorized(role_only, _principal(roles=["employee"])) is False

    self_only = GraphPolicy.model_validate(
        _policy_row(authorization={"rules": [{"rule": "target_is_self"}], "default_deny": True})
    )
    # target_is_self never counts for role_authorized.
    assert catalog.role_authorized(self_only, _principal(entity_key="E-1")) is False


def test_policy_rejects_obsolete_skill_names() -> None:
    """_key/_rev are stripped; skill_names and other business extras are rejected (AC39)."""
    policy = GraphPolicy.model_validate(_policy_row(_key="k", _rev="r", _active=True))
    assert policy.policy_id == "pol-1"

    with pytest.raises(ValidationError):
        GraphPolicy.model_validate(_policy_row(skill_names=["a", "b"]))

    with pytest.raises(ValidationError):
        GraphPolicy.model_validate(_policy_row(chapter="labor"))


async def test_catalog_groups_use_declared_entity() -> None:
    """Titles come only from the declared group entity; absent rows fall back to the group id (AC41)."""
    # Renamed collection/key/title fields are honored.
    entities = {
        "Policy": EntityDef(collection="policies", key_field="policy_id"),
        "Knowledge": EntityDef(collection="knowledge", key_field="knowledge_id"),
        "Team": EntityDef(
            collection="teams",
            key_field="team_id",
            properties=[
                {"team_id": PropertyDef(type="string", required=True)},
                {"label": PropertyDef(type="string")},
            ],
        ),
    }
    layer = OntologyDefinition(
        name="renamed",
        entities=entities,
        operations={"op_hr": OperationDef(group="hr", description="HR operation")},
        governance=GovernanceDef(
            policy_entity="Policy",
            knowledge_entity="Knowledge",
            group_entity="Team",
            group_title_field="label",
            groups={"hr": "Human resources", "legal": "Legal operations"},
        ),
    )
    merged = OntologyMerger().merge_definitions([layer])
    tenant_ctx = TenantContext(tenant_id="t1", arango_db="db", pgvector_schema="t1", ontology=merged)
    documents = _FakeDocuments(
        {
            "teams": [
                {"team_id": "hr", "label": "People & Culture"},
                {"team_id": "legal", "label": "   "},
                {"team_id": "other", "label": "Not a declared group"},
            ]
        }
    )
    catalog = PolicyCatalog(documents, tenant_ctx)
    groups = await catalog.groups()
    assert documents.collections_read == ["teams"]
    # Blank title falls back to the group id; undeclared groups are excluded.
    assert groups == {"hr": {"title": "People & Culture"}, "legal": {"title": "legal"}}

    # No group_entity -> no read at all.
    documents = _FakeDocuments()
    catalog = PolicyCatalog(documents, _tenant_ctx())
    assert await catalog.groups() == {}
    assert documents.collections_read == []


async def test_catalog_knowledge_reduces_and_omits_missing() -> None:
    """Knowledge rows are reduced to id/title/body/source; missing ids are omitted; no read when unused."""
    documents = _FakeDocuments(
        {
            "knowledge": [
                {
                    "knowledge_id": "kn-1",
                    "id": "kn-1",
                    "title": "Handbook",
                    "body": "All the rules",
                    "source": "hr",
                    "extra": "dropped",
                },
                {"knowledge_id": "kn-2", "id": "kn-2", "title": "Other", "body": "B", "source": "legal"},
            ]
        }
    )
    catalog = PolicyCatalog(documents, _tenant_ctx())
    policy = GraphPolicy.model_validate(_policy_row(knowledge_ids=["kn-1", "kn-missing"]))

    knowledge = await catalog.knowledge([policy])
    assert documents.collections_read == ["knowledge"]
    assert knowledge == {"kn-1": {"id": "kn-1", "title": "Handbook", "body": "All the rules", "source": "hr"}}

    # No referenced knowledge -> no read.
    documents = _FakeDocuments()
    catalog = PolicyCatalog(documents, _tenant_ctx())
    empty = GraphPolicy.model_validate(_policy_row(knowledge_ids=[]))
    assert await catalog.knowledge([empty]) == {}
    assert documents.collections_read == []


async def test_catalog_knowledge_is_hydrated() -> None:
    """Knowledge documents are hydrated when a pages resolver is provided."""
    documents = _FakeDocuments(
        {
            "knowledge": [
                {
                    "knowledge_id": "kn-1",
                    "id": "kn-1",
                    "title": "Handbook",
                    "body": "",
                    "source": "hr",
                    "plane_ref": "wiki:handbook",
                },
            ]
        }
    )
    resolver = AsyncMock(spec=PlanePageResolver)
    resolver.hydrate.return_value = HydrationResult(
        rows=[
            {
                "knowledge_id": "kn-1",
                "id": "kn-1",
                "title": "Handbook",
                "body": "Hydrated content",
                "source": "wiki:handbook",
            }
        ],
        degraded=False,
    )
    catalog = PolicyCatalog(documents, _tenant_ctx(), pages=resolver)
    policy = GraphPolicy.model_validate(_policy_row(knowledge_ids=["kn-1"]))

    knowledge = await catalog.knowledge([policy])
    assert knowledge == {
        "kn-1": {"id": "kn-1", "title": "Handbook", "body": "Hydrated content", "source": "wiki:handbook"}
    }
    resolver.hydrate.assert_awaited_once()


async def test_catalog_knowledge_fails_closed_on_missing_page() -> None:
    """A missing page raises PolicyGraphError."""
    from parrot.knowledge.ontology.federated_store import PlaneUnavailableError

    documents = _FakeDocuments(
        {
            "knowledge": [
                {
                    "knowledge_id": "kn-1",
                    "id": "kn-1",
                    "title": "Handbook",
                    "body": "",
                    "source": "hr",
                    "plane_ref": "wiki:handbook",
                },
            ]
        }
    )
    resolver = AsyncMock(spec=PlanePageResolver)
    resolver.hydrate.side_effect = PlaneUnavailableError("page not found")
    catalog = PolicyCatalog(documents, _tenant_ctx(), pages=resolver)
    policy = GraphPolicy.model_validate(_policy_row(knowledge_ids=["kn-1"]))

    with pytest.raises(PolicyGraphError, match="knowledge page unavailable for a governed operation"):
        await catalog.knowledge([policy])


async def test_catalog_rejects_optional_hydration_degradation() -> None:
    """Degraded hydration or page_unavailable rows raise PolicyGraphError."""
    documents = _FakeDocuments(
        {
            "knowledge": [
                {
                    "knowledge_id": "kn-1",
                    "id": "kn-1",
                    "title": "Handbook",
                    "body": "",
                    "source": "hr",
                    "plane_ref": "wiki:handbook",
                },
            ]
        }
    )
    resolver = AsyncMock(spec=PlanePageResolver)
    resolver.hydrate.return_value = HydrationResult(
        rows=[
            {
                "knowledge_id": "kn-1",
                "id": "kn-1",
                "title": "Handbook",
                "body": "",
                "source": "hr",
                "page_unavailable": True,
            }
        ],
        degraded=True,
    )
    catalog = PolicyCatalog(documents, _tenant_ctx(), pages=resolver)
    policy = GraphPolicy.model_validate(_policy_row(knowledge_ids=["kn-1"]))

    with pytest.raises(PolicyGraphError, match="knowledge page unavailable for a governed operation"):
        await catalog.knowledge([policy])


async def test_catalog_without_pages_unchanged() -> None:
    """Without a pages resolver, behavior is unchanged from FEAT-1007."""
    documents = _FakeDocuments(
        {
            "knowledge": [
                {
                    "knowledge_id": "kn-1",
                    "id": "kn-1",
                    "title": "Handbook",
                    "body": "All the rules",
                    "source": "hr",
                },
            ]
        }
    )
    catalog = PolicyCatalog(documents, _tenant_ctx(), pages=None)
    policy = GraphPolicy.model_validate(_policy_row(knowledge_ids=["kn-1"]))

    knowledge = await catalog.knowledge([policy])
    assert knowledge == {"kn-1": {"id": "kn-1", "title": "Handbook", "body": "All the rules", "source": "hr"}}
    assert documents.collections_read == ["knowledge"]
