"""FEAT-1007 M10: graph seed loader."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from parrot.knowledge.ontology.merger import OntologyMerger
from parrot.knowledge.ontology.schema import (
    EntityDef,
    GovernanceDef,
    OntologyDefinition,
    OperationDef,
    PropertyDef,
    RelationDef,
    TenantContext,
    ToolGrant,
)
from parrot.knowledge.ontology.seed import GraphSeedLoader, StaleSeedError
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore


class _ContractFakeStore:
    """In-memory duck-typed store with knobs to drop or alter node, edge and marker writes silently."""

    def __init__(self) -> None:
        self.collections: dict[str, str] = {}
        self.nodes: dict[str, dict[str, dict[str, Any]]] = {}
        self.edges: dict[str, list[dict[str, Any]]] = {}
        self.calls: list[tuple[str, str]] = []
        self.drop_node_keys: set[str] = set()
        self.alter_node_fields: dict[str, dict[str, Any]] = {}
        self.drop_edge_pairs: set[tuple[str, str]] = set()
        self.alter_edge_fields: dict[tuple[str, str], dict[str, Any]] = {}
        self.drop_marker_writes: set[bool] = set()

    async def initialize_tenant(self, ctx: TenantContext) -> None:
        self.calls.append(("initialize_tenant", ctx.tenant_id))

    async def ensure_collection(self, ctx: TenantContext, name: str, edge: bool = False) -> None:
        self.calls.append(("ensure_collection", name))
        self.collections.setdefault(name, "edge" if edge else "document")

    async def upsert_nodes(self, ctx: TenantContext, collection: str, nodes: list[dict[str, Any]], key_field: str):
        self.calls.append(("upsert_nodes", collection))
        bucket = self.nodes.setdefault(collection, {})
        for node in nodes:
            key = str(node[key_field])
            if key in self.drop_node_keys:
                continue
            stored = dict(node)
            stored.update(self.alter_node_fields.get(key, {}))
            stored["_key"] = key
            bucket[key] = stored
        return None

    async def create_edges(self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]]) -> int:
        self.calls.append(("create_edges", edge_collection))
        bucket = self.edges.setdefault(edge_collection, [])
        created = 0
        for edge in edges:
            pair = (edge["_from"], edge["_to"])
            if any(existing["_from"] == pair[0] and existing["_to"] == pair[1] for existing in bucket):
                continue
            if pair in self.drop_edge_pairs:
                continue
            stored = dict(edge)
            stored.update(self.alter_edge_fields.get(pair, {}))
            bucket.append(stored)
            created += 1
        return created

    async def get_document(self, ctx: TenantContext, collection: str, key: str) -> dict[str, Any] | None:
        self.calls.append(("get_document", collection))
        document = self.nodes.get(collection, {}).get(str(key))
        return dict(document) if document is not None else None

    async def upsert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None:
        self.calls.append(("upsert_document", collection))
        if collection == "bootstrap_state" and doc.get("ready") in self.drop_marker_writes:
            return
        bucket = self.nodes.setdefault(collection, {})
        stored = dict(doc)
        stored["_key"] = str(doc["_key"])
        bucket[str(doc["_key"])] = stored

    async def get_all_edges(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        self.calls.append(("get_all_edges", collection))
        return [dict(edge) for edge in self.edges.get(collection, [])]


def _tenant_ctx() -> TenantContext:
    """Governed ontology: Employee/Policy/Knowledge plus one relation, via OntologyMerger."""
    layer = OntologyDefinition(
        name="test",
        entities={
            "Employee": EntityDef(
                collection="employees",
                key_field="employee_id",
                properties=[
                    {"employee_id": PropertyDef(type="string", required=True)},
                    {"name": PropertyDef(type="string", required=True)},
                ],
            ),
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
        },
        relations={
            "manages": RelationDef.model_validate({"from": "Employee", "to": "Employee", "edge_collection": "manages"}),
        },
        operations={
            "op_hr": OperationDef(
                group="hr",
                description="HR operation",
                tools=[
                    ToolGrant(
                        toolkit="HrToolkit",
                        method="list_employees",
                        allowed_from={"department": "departments"},
                    )
                ],
            ),
            "op_legal": OperationDef(group="legal", description="Legal operation"),
        },
        governance=GovernanceDef(
            policy_entity="Policy",
            knowledge_entity="Knowledge",
            groups={"hr": "Human resources", "legal": "Legal operations"},
        ),
    )
    merged = OntologyMerger().merge_definitions([layer])
    return TenantContext(tenant_id="t1", arango_db="db_t1", pgvector_schema="t1", ontology=merged)


def _policy_doc(**overrides: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "policy_id": "pol-hr",
        "operation_id": "op_hr",
        "revision": 1,
        "enabled": True,
        "knowledge_ids": ["kn-1"],
        "authorization": {"rules": [{"rule": "always"}], "default_deny": True},
        "scope": {"departments": ["engineering"]},
        "max_rows": 100,
    }
    document.update(overrides)
    return document


def _seed_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "revision": 1,
        "employees": [
            {"employee_id": "E-1", "name": "Ada"},
            {"employee_id": "E-2", "name": "Grace"},
        ],
        "policies": [_policy_doc()],
        "knowledge": [{"knowledge_id": "kn-1", "title": "Handbook"}],
        "relations": {
            "manages": [
                {"_from": "employees/E-1", "_to": "employees/E-2", "since": 2024},
            ]
        },
    }
    payload.update(overrides)
    return payload


def _write_seed(tmp_path: Path, payload: Any) -> Path:
    seed_path = tmp_path / "seed.json"
    seed_path.write_text(json.dumps(payload), encoding="utf-8")
    return seed_path


async def test_seed_rejects_unknown_collection_and_dangling_edge(tmp_path: Path) -> None:
    """One case per validation rule; the store receives no write (AC27)."""
    ctx = _tenant_ctx()
    cases = [
        "not an object",
        {"employees": []},
        {"revision": True, "employees": []},
        {"revision": 0, "employees": []},
        {"revision": 1, "unknown_collection": []},
        {"revision": 1, "bootstrap_state": []},
        {"revision": 1, "relations": {"bootstrap_state": []}},
        {"revision": 1, "relations": {"unknown_edges": []}},
        {"revision": 1, "employees": [{"name": "Ada"}]},
        {"revision": 1, "employees": [{"employee_id": "E-1"}]},
        {"revision": 1, "employees": [{"employee_id": "E-1", "name": "Ada"}, {"employee_id": "E-1", "name": "Ada"}]},
        {
            "revision": 1,
            "employees": [{"employee_id": "E-1", "name": "Ada"}],
            "relations": {"manages": [{"_from": 7, "_to": "employees/E-1"}]},
        },
        {
            "revision": 1,
            "employees": [{"employee_id": "E-1", "name": "Ada"}],
            "relations": {"manages": [{"_from": "policies/E-1", "_to": "employees/E-1"}]},
        },
        {
            "revision": 1,
            "employees": [{"employee_id": "E-1", "name": "Ada"}],
            "relations": {"manages": [{"_from": "employees/E-9", "_to": "employees/E-1"}]},
        },
        {"revision": 1, "policies": [_policy_doc(operation_id="op_nope")]},
        {"revision": 1, "policies": [_policy_doc(), _policy_doc(policy_id="pol-dup")]},
        {"revision": 1, "policies": [_policy_doc(max_rows=0)]},
    ]
    for payload in cases:
        store = _ContractFakeStore()
        loader = GraphSeedLoader(store, ctx)
        with pytest.raises(ValueError):
            await loader.load(_write_seed(tmp_path, payload))
        assert store.calls == [], f"store received calls for payload {payload!r}"


async def test_seed_rejects_policy_missing_scope_key(tmp_path: Path) -> None:
    """A policy without the scope key its operation's allowed_from names is rejected (AC27)."""
    ctx = _tenant_ctx()
    store = _ContractFakeStore()
    loader = GraphSeedLoader(store, ctx)
    payload = _seed_payload(policies=[_policy_doc(scope={"regions": ["emea"]})])
    with pytest.raises(ValueError, match="scope key"):
        await loader.load(_write_seed(tmp_path, payload))
    assert store.calls == []


async def test_seed_is_idempotent(tmp_path: Path) -> None:
    """Second load returns False and writes nothing (AC28)."""
    ctx = _tenant_ctx()
    store = SQLiteOntologyGraphStore(tmp_path / "graphs")
    loader = GraphSeedLoader(store, ctx)
    seed_path = _write_seed(tmp_path, _seed_payload())

    assert await loader.load(seed_path) is True
    marker = await store.get_document(ctx, "bootstrap_state", "seed")
    assert marker is not None and marker["ready"] is True
    employee = await store.get_document(ctx, "employees", "E-1")
    assert employee is not None and employee["name"] == "Ada"
    edges = await store.get_all_edges(ctx, "manages")
    assert len(edges) == 1 and edges[0]["_from"] == "employees/E-1" and edges[0]["since"] == 2024

    assert await loader.load(seed_path) is False
    assert await store.get_document(ctx, "employees", "E-1") == employee
    assert await store.get_all_edges(ctx, "manages") == edges
    assert await store.get_document(ctx, "bootstrap_state", "seed") == marker


async def test_seed_stale_revision_or_checksum_raises(tmp_path: Path) -> None:
    """Changed revision, seed, ontology or extra_checksum raises StaleSeedError without mutation (AC29)."""
    ctx = _tenant_ctx()
    store = SQLiteOntologyGraphStore(tmp_path / "graphs")
    seed_path = _write_seed(tmp_path, _seed_payload())
    assert await GraphSeedLoader(store, ctx).load(seed_path, extra_checksum="v1") is True
    marker = await store.get_document(ctx, "bootstrap_state", "seed")
    employees_before = await store.get_all_nodes(ctx, "employees")
    edges_before = await store.get_all_edges(ctx, "manages")

    stale_cases = [
        (_write_seed(tmp_path, _seed_payload(revision=2)), "v1", ctx),
        (_write_seed(tmp_path, _seed_payload(knowledge=[{"knowledge_id": "kn-2"}])), "v1", ctx),
        (seed_path, "v2", ctx),
        (seed_path, "v1", _tenant_ctx()),
    ]
    for path, extra, stale_ctx in stale_cases:
        with pytest.raises(StaleSeedError):
            await GraphSeedLoader(store, stale_ctx).load(path, extra_checksum=extra)
        assert await store.get_document(ctx, "bootstrap_state", "seed") == marker
        assert await store.get_all_nodes(ctx, "employees") == employees_before
        assert await store.get_all_edges(ctx, "manages") == edges_before


async def test_seed_interrupted_run_resumes(tmp_path: Path) -> None:
    """A ready=False marker with the same checksum seeds again."""
    ctx = _tenant_ctx()
    store = SQLiteOntologyGraphStore(tmp_path / "graphs")
    seed_path = _write_seed(tmp_path, _seed_payload())
    loader = GraphSeedLoader(store, ctx)
    checksum = loader._checksum(_seed_payload(), None)

    await store.initialize_tenant(ctx)
    await store.ensure_collection(ctx, "bootstrap_state")
    await store.upsert_document(
        ctx, "bootstrap_state", {"_key": "seed", "revision": 1, "checksum": checksum, "ready": False}
    )

    assert await loader.load(seed_path) is True
    marker = await store.get_document(ctx, "bootstrap_state", "seed")
    assert marker is not None and marker["ready"] is True
    assert await store.get_document(ctx, "employees", "E-2") is not None
    assert len(await store.get_all_edges(ctx, "manages")) == 1


async def test_seed_verifies_persisted_nodes_and_edges(tmp_path: Path) -> None:
    """Dropped/altered nodes and edges raise ValueError, ready stays False, retry succeeds (AC30)."""
    ctx = _tenant_ctx()
    seed_path = _write_seed(tmp_path, _seed_payload())

    for mutate in (
        lambda store: store.drop_node_keys.add("E-1"),
        lambda store: store.alter_node_fields.update({"E-1": {"name": "Mallory"}}),
        lambda store: store.drop_edge_pairs.add(("employees/E-1", "employees/E-2")),
        lambda store: store.alter_edge_fields.update({("employees/E-1", "employees/E-2"): {"since": 1999}}),
    ):
        store = _ContractFakeStore()
        mutate(store)
        loader = GraphSeedLoader(store, ctx)
        with pytest.raises(ValueError, match="seed"):
            await loader.load(seed_path)
        marker = await store.get_document(ctx, "bootstrap_state", "seed")
        assert marker is not None and marker["ready"] is False
        assert ("upsert_document", "bootstrap_state") in store.calls

        healed = _ContractFakeStore()
        assert await GraphSeedLoader(healed, ctx).load(seed_path) is True
        marker = await healed.get_document(ctx, "bootstrap_state", "seed")
        assert marker is not None and marker["ready"] is True


async def test_seed_confirms_markers_and_accepts_existing_edges(tmp_path: Path) -> None:
    """Lost marker writes are detected; zero new edges on replay is valid."""
    ctx = _tenant_ctx()
    seed_path = _write_seed(tmp_path, _seed_payload())

    for lost_ready in (False, True):
        store = _ContractFakeStore()
        store.drop_marker_writes.add(lost_ready)
        with pytest.raises(ValueError, match="marker"):
            await GraphSeedLoader(store, ctx).load(seed_path)
        marker = await store.get_document(ctx, "bootstrap_state", "seed")
        assert marker is None or marker["ready"] is not True

    store = _ContractFakeStore()
    loader = GraphSeedLoader(store, ctx)
    assert await loader.load(seed_path) is True
    # Simulate an interrupted replay: same checksum, ready=False, edges already persisted.
    await store.upsert_document(
        ctx,
        "bootstrap_state",
        {"_key": "seed", "revision": 1, "checksum": loader._checksum(_seed_payload(), None), "ready": False},
    )
    assert await loader.load(seed_path) is True
    assert len(store.edges["manages"]) == 1
    marker = await store.get_document(ctx, "bootstrap_state", "seed")
    assert marker is not None and marker["ready"] is True


async def test_seed_rejects_conflicting_endpoint_payloads(tmp_path: Path) -> None:
    """Same (collection, _from, _to) with different payloads fails before provisioning or writes."""
    ctx = _tenant_ctx()
    store = _ContractFakeStore()
    loader = GraphSeedLoader(store, ctx)
    payload = _seed_payload(
        relations={
            "manages": [
                {"_from": "employees/E-1", "_to": "employees/E-2", "since": 2024},
                {"_from": "employees/E-1", "_to": "employees/E-2", "since": 2025},
            ]
        }
    )
    with pytest.raises(ValueError, match="conflicting payloads"):
        await loader.load(_write_seed(tmp_path, payload))
    assert store.calls == []

    # Exact duplicates collapse to one and load cleanly.
    store = _ContractFakeStore()
    loader = GraphSeedLoader(store, ctx)
    payload = _seed_payload(
        relations={
            "manages": [
                {"_from": "employees/E-1", "_to": "employees/E-2", "since": 2024},
                {"_from": "employees/E-1", "_to": "employees/E-2", "since": 2024},
            ]
        }
    )
    assert await loader.load(_write_seed(tmp_path, payload)) is True
    assert len(store.edges["manages"]) == 1
