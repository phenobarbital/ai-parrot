"""Concrete SQLite instance store contract tests."""

from __future__ import annotations

import asyncio
import hashlib
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from parrot.knowledge.ontology.contracts import (
    DynamicQuery,
    ExternalEndpointEdgeStore,
    create_ontology_graph_store,
    register_ontology_backend,
)
from parrot.knowledge.ontology.exceptions import (
    QueryDialectMismatch,
    QueryValidationError,
    TraversalPatternUnavailable,
)
from parrot.knowledge.ontology.schema import (
    EntityDef,
    MergedOntology,
    RelationDef,
    TenantContext,
    TraversalPattern,
)
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore


def _make_ctx(tenant_id: str) -> TenantContext:
    """Build a local TenantContext without any external service.

    Args:
        tenant_id: Tenant identifier for the context.

    Returns:
        A tenant context with a minimal people/works_with ontology.
    """
    ontology = MergedOntology(
        name="test",
        version="1.0",
        entities={"Person": EntityDef(collection="people", key_field="slug")},
        relations={"works_with": RelationDef(**{"from": "Person", "to": "Person"}, edge_collection="works_with")},
        traversal_patterns={},
        layers=[],
        merge_timestamp=datetime.now(timezone.utc),
    )
    return TenantContext(
        tenant_id=tenant_id,
        arango_db="unused_arango_db",
        pgvector_schema="unused_pg",
        ontology=ontology,
    )


async def _make_store(tmp_path: Path, tenant_id: str = "tenant-a") -> tuple[SQLiteOntologyGraphStore, TenantContext]:
    """Create an initialized store plus two vertex collections and one edge collection."""
    store = SQLiteOntologyGraphStore(tmp_path)
    ctx = _make_ctx(tenant_id)
    await store.initialize_tenant(ctx)
    await store.ensure_collection(ctx, "people")
    await store.ensure_collection(ctx, "works_with", edge=True)
    return store, ctx


def _tenant_file(root: Path, tenant_id: str) -> Path:
    """Return the on-disk database path for a tenant."""
    return root / f"{hashlib.sha256(tenant_id.encode('utf-8')).hexdigest()}.sqlite"


@pytest.mark.asyncio
async def test_crud_and_reopen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dos tenants, mismos IDs: upsert counters, merge/reactivación, duplicados, orden, filtros y persistencia."""
    store, ctx = await _make_store(tmp_path)
    other_ctx = _make_ctx("tenant-b")
    await store.initialize_tenant(other_ctx)
    await store.ensure_collection(other_ctx, "people")

    # First upsert inserts; identical re-upsert is unchanged; a changed field updates.
    result = await store.upsert_nodes(
        ctx,
        "people",
        [
            {"slug": "alice", "name": "Alice", "age": 30},
            {"slug": "bob", "name": "Bob", "age": 41},
        ],
        "slug",
    )
    assert (result.inserted, result.updated, result.unchanged) == (2, 0, 0)
    result = await store.upsert_nodes(ctx, "people", [{"slug": "alice", "name": "Alice", "age": 30}], "slug")
    assert (result.inserted, result.updated, result.unchanged) == (0, 0, 1)
    result = await store.upsert_nodes(ctx, "people", [{"slug": "alice", "name": "Alice", "age": 31}], "slug")
    assert (result.inserted, result.updated, result.unchanged) == (0, 1, 0)

    # Merge keeps fields that are not part of the new payload.
    merged = await store.get_document(ctx, "people", "alice")
    assert merged is not None
    assert merged["name"] == "Alice"
    assert merged["age"] == 31
    assert merged["_id"] == "people/alice"
    assert merged["_key"] == "alice"
    assert merged["_active"] is True

    # Soft delete hides the node; a later upsert reactivates it.
    await store.soft_delete_nodes(ctx, "people", ["alice"])
    assert await store.get_document(ctx, "people", "alice") is None
    result = await store.upsert_nodes(ctx, "people", [{"slug": "alice", "name": "Alice", "age": 32}], "slug")
    assert (result.inserted, result.updated, result.unchanged) == (0, 1, 0)
    reactivated = await store.get_document(ctx, "people", "alice")
    assert reactivated is not None and reactivated["age"] == 32

    # insert_document rejects duplicates; upsert_document merges by _key.
    with pytest.raises(ValueError):
        await store.insert_document(ctx, "people", {"_key": "alice", "name": "Duplicate"})
    await store.upsert_document(ctx, "people", {"_key": "carol", "name": "Carol", "age": 27})
    await store.upsert_document(ctx, "people", {"_key": "carol", "age": 28})
    carol = await store.get_document(ctx, "people", "carol")
    assert carol is not None and carol["name"] == "Carol" and carol["age"] == 28

    # Reads are stable by _id; filters/sort/limit are honored.
    nodes = await store.get_all_nodes(ctx, "people")
    assert [node["_id"] for node in nodes] == sorted(node["_id"] for node in nodes)
    filtered = await store.query_documents(ctx, "people", filters={"name": "Bob"})
    assert [doc["_key"] for doc in filtered] == ["bob"]
    sorted_docs = await store.query_documents(ctx, "people", sort_desc="age", limit=1)
    assert [doc["_key"] for doc in sorted_docs] == ["bob"]
    with pytest.raises(ValueError):
        await store.query_documents(ctx, "people", filters={"name; DROP TABLE _documents": "x"})

    # Same ids in another tenant stay isolated.
    await store.upsert_nodes(other_ctx, "people", [{"slug": "alice", "name": "Other Alice"}], "slug")
    other_alice = await store.get_document(other_ctx, "people", "alice")
    assert other_alice is not None and other_alice["name"] == "Other Alice"
    alice = await store.get_document(ctx, "people", "alice")
    assert alice is not None and alice["name"] == "Alice"

    # Persistence: a fresh store instance over the same root sees the data.
    reopened = SQLiteOntologyGraphStore(tmp_path)
    persisted = await reopened.get_document(ctx, "people", "bob")
    assert persisted is not None and persisted["age"] == 41


@pytest.mark.asyncio
async def test_external_edge_batch_reuses_atomic_writer(tmp_path: Path) -> None:
    """Default create_edges still rejects absent local endpoints; explicit ids forgive only themselves."""
    store, ctx = await _make_store(tmp_path)
    await store.upsert_nodes(
        ctx,
        "people",
        [{"slug": "a", "name": "A"}, {"slug": "b", "name": "B"}],
        "slug",
    )

    assert isinstance(store, ExternalEndpointEdgeStore)
    edge = {"_from": "people/a", "_to": "people/ghost", "kind": "works_with"}
    with pytest.raises(ValueError, match="endpoint 'people/ghost' does not exist"):
        await store.create_edges(ctx, "works_with", [edge])

    created = await store.create_edges_with_external_endpoints(
        ctx,
        "works_with",
        [edge],
        external_endpoint_ids=frozenset({"people/ghost"}),
    )
    assert created == 1

    with pytest.raises(ValueError, match="endpoint 'people/phantom' does not exist"):
        await store.create_edges_with_external_endpoints(
            ctx,
            "works_with",
            [
                {"_from": "people/a", "_to": "people/ghost2", "kind": "works_with"},
                {"_from": "people/a", "_to": "people/phantom", "kind": "works_with"},
            ],
            external_endpoint_ids=frozenset({"people/ghost2"}),
        )

    stored_edges = await store.get_all_edges(ctx, "works_with")
    assert [(stored["_from"], stored["_to"]) for stored in stored_edges] == [("people/a", "people/ghost")]
    assert (
        await store.create_edges_with_external_endpoints(
            ctx,
            "works_with",
            [edge, dict(edge)],
            external_endpoint_ids=frozenset({"people/ghost"}),
        )
        == 0
    )
    assert await store.get_document(ctx, "people", "ghost") is None


@pytest.mark.asyncio
async def test_edges_and_reachability(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Deduplicar triples; recorridos por dirección, ciclos y profundidad 1–10; cero salto no basta."""
    store, ctx = await _make_store(tmp_path)
    await store.upsert_nodes(
        ctx,
        "people",
        [{"slug": name, "name": name.capitalize()} for name in ("a", "b", "c", "d")],
        "slug",
    )

    edges = [
        {"_from": "people/a", "_to": "people/b", "kind": "works_with"},
        {"_from": "people/b", "_to": "people/c", "kind": "works_with"},
        {"_from": "people/c", "_to": "people/a", "kind": "works_with"},  # cycle
        {"_from": "people/a", "_to": "people/d", "kind": "works_with"},
    ]
    created = await store.create_edges(ctx, "works_with", edges)
    assert created == 4
    # Duplicate triples (existing and inside the batch) are skipped.
    created = await store.create_edges(ctx, "works_with", [edges[0], dict(edges[0])])
    assert created == 0
    # Endpoints must exist.
    with pytest.raises(ValueError):
        await store.create_edges(ctx, "works_with", [{"_from": "people/a", "_to": "people/ghost"}])

    all_edges = await store.get_all_edges(ctx, "works_with")
    assert len(all_edges) == 4
    incident = await store.edges_incident(ctx, "works_with", "people/a")
    assert {edge["_id"] for edge in incident} == {
        edge["_id"] for edge in all_edges if edge["_from"] == "people/a" or edge["_to"] == "people/a"
    }

    # Traversals: direction, cycles, and depth bounds.
    assert await store.is_reachable(ctx, "people/a", "people/c", edge_collection="works_with", max_depth=2)
    assert not await store.is_reachable(ctx, "people/a", "people/c", edge_collection="works_with", max_depth=1)
    assert await store.is_reachable(
        ctx, "people/c", "people/a", edge_collection="works_with", max_depth=3, direction="inbound"
    )
    assert await store.is_reachable(
        ctx, "people/b", "people/a", edge_collection="works_with", max_depth=2, direction="any"
    )
    # Zero hop never counts: a node is not "reachable" from itself.
    assert not await store.is_reachable(ctx, "people/a", "people/a", edge_collection="works_with", max_depth=1)
    with pytest.raises(ValueError):
        await store.is_reachable(ctx, "people/a", "people/b", edge_collection="works_with", max_depth=0)
    with pytest.raises(ValueError):
        await store.is_reachable(ctx, "people/a", "people/b", edge_collection="works_with", max_depth=11)
    with pytest.raises(ValueError):
        await store.is_reachable(
            ctx, "people/a", "people/b", edge_collection="works_with", max_depth=2, direction="sideways"
        )

    # remove_edge_by_triple removes exclusively the indicated edge.
    removed = await store.remove_edge_by_triple(ctx, "works_with", "people/a", "people/d", "works_with")
    assert removed is True
    assert not await store.is_reachable(ctx, "people/a", "people/d", edge_collection="works_with", max_depth=1)
    assert len(await store.get_all_edges(ctx, "works_with")) == 3
    removed = await store.remove_edge_by_triple(ctx, "works_with", "people/a", "people/d", "works_with")
    assert removed is False


@pytest.mark.asyncio
async def test_atomicity_and_active_views(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Batch inválido/cancelado revierte; soft deletion oculta nodo y aristas; remove borra incidentes."""
    store, ctx = await _make_store(tmp_path)
    await store.upsert_nodes(ctx, "people", [{"slug": "a", "name": "A"}, {"slug": "b", "name": "B"}], "slug")

    # An invalid node rolls the whole batch back.
    with pytest.raises(ValueError):
        await store.upsert_nodes(ctx, "people", [{"slug": "c", "name": "C"}, {"name": "missing-key"}], "slug")
    assert await store.get_document(ctx, "people", "c") is None

    # A cancelled batch rolls back too, and the next operation still works.
    real_execute = type(store).upsert_nodes

    async def cancelling_upsert(self, ctx, collection, nodes, key_field):  # noqa: ANN001, ANN202
        task = asyncio.current_task()
        if task is not None:
            task.cancel()
        return await real_execute(self, ctx, collection, nodes, key_field)

    monkeypatch.setattr(SQLiteOntologyGraphStore, "upsert_nodes", cancelling_upsert)
    with pytest.raises(asyncio.CancelledError):
        await store.upsert_nodes(ctx, "people", [{"slug": "d", "name": "D"}], "slug")
    monkeypatch.undo()
    assert await store.get_document(ctx, "people", "d") is None
    await store.upsert_nodes(ctx, "people", [{"slug": "d", "name": "D"}], "slug")
    assert await store.get_document(ctx, "people", "d") is not None

    # Soft deletion hides the node from reads and from traversal.
    await store.create_edges(ctx, "works_with", [{"_from": "people/a", "_to": "people/b", "kind": "works_with"}])
    await store.soft_delete_nodes(ctx, "people", ["b"])
    assert await store.get_all_nodes(ctx, "people") != []
    assert all(node["_key"] != "b" for node in await store.get_all_nodes(ctx, "people"))
    assert not await store.is_reachable(ctx, "people/a", "people/b", edge_collection="works_with", max_depth=1)

    # Physical removal deletes the document and its incident edges atomically.
    await store.upsert_nodes(ctx, "people", [{"slug": "b", "name": "B"}], "slug")
    removed = await store.remove_document(ctx, "people", "b")
    assert removed is True
    assert await store.get_document(ctx, "people", "b") is None
    assert await store.edges_incident(ctx, "works_with", "people/b") == []
    removed = await store.remove_document(ctx, "people", "b")
    assert removed is False


@pytest.mark.asyncio
async def test_path_and_query_boundaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rechazar tenant vacío, symlinks, schema desconocido, binds colisionados, dialecto/patrón no declarado."""
    store = SQLiteOntologyGraphStore(tmp_path)

    # Empty tenant id is rejected before touching the filesystem.
    with pytest.raises(ValueError):
        await store.initialize_tenant(_make_ctx(""))

    # A symlinked tenant file is rejected.
    ctx = _make_ctx("tenant-links")
    target = tmp_path / "elsewhere.sqlite"
    target.touch()
    link = _tenant_file(tmp_path, "tenant-links")
    link.symlink_to(target)
    with pytest.raises(ValueError):
        await store.initialize_tenant(ctx)
    link.unlink()
    target.unlink()

    # An unknown schema version is rejected.
    await store.initialize_tenant(ctx)
    db_path = _tenant_file(tmp_path, "tenant-links")
    connection = sqlite3.connect(db_path)
    try:
        connection.execute("UPDATE _metadata SET value = '999' WHERE key = 'schema_version'")
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(ValueError):
        await store.initialize_tenant(ctx)
    with pytest.raises(ValueError):
        await store.get_all_nodes(ctx, "people")

    # Colliding collection binds are rejected.
    store2, ctx2 = await _make_store(tmp_path / "second")
    with pytest.raises(ValueError):
        await store2.execute_query(
            ctx2,
            DynamicQuery(
                dialect="sqlite",
                text="SELECT document FROM documents WHERE collection = :collection_people",
                collection_binds={"@people": "people", "people": "other"},
            ),
        )

    # Dialect mismatch and undeclared patterns fail closed.
    with pytest.raises(QueryDialectMismatch):
        await store2.execute_query(ctx2, DynamicQuery(dialect="aql", text="FOR d IN people RETURN d"))
    aql_only = TraversalPattern(description="aql only", query_template="FOR d IN people RETURN d")
    with pytest.raises(TraversalPatternUnavailable):
        await store2.execute_pattern(ctx2, aql_only, {})
    with pytest.raises(QueryValidationError):
        await store2.execute_query(ctx2, DynamicQuery(dialect="sqlite", text="DELETE FROM documents"))

    # A declared sqlite pattern runs through the validated read path.
    pattern = TraversalPattern(
        description="list people",
        query_template="FOR d IN people RETURN d",
        query_templates={"sqlite": "SELECT document FROM documents WHERE collection = :collection_people"},
    )
    await store2.upsert_nodes(ctx2, "people", [{"slug": "a", "name": "A"}], "slug")
    rows = await store2.execute_pattern(ctx2, pattern, {}, collection_binds={"@people": "people"})
    assert [row["name"] for row in rows] == ["A"]

    # Registered factories win over the built-in sqlite path.
    sentinel = object()

    def make_sentinel(**options):  # noqa: ANN001, ANN202
        return sentinel

    from parrot.knowledge.ontology import contracts as _contracts

    register_ontology_backend("sqlite", make_sentinel)
    try:
        assert create_ontology_graph_store("sqlite", root=tmp_path) is sentinel
    finally:
        # Restore the built-in by removing the override from the registry.
        _contracts._ONTOLOGY_BACKENDS.pop("sqlite", None)
    # The sqlite path never imports the Arango graph store module: evict it
    # first (other suites may have imported it) and prove the factory does
    # not pull it back in.
    sys.modules.pop("parrot.knowledge.ontology.graph_store", None)
    builtin = create_ontology_graph_store("sqlite", root=tmp_path)
    assert isinstance(builtin, SQLiteOntologyGraphStore)
    assert "parrot.knowledge.ontology.graph_store" not in sys.modules


@pytest.mark.asyncio
async def test_query_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """1001 filas/deadline fallan sin truncar; siguiente consulta funciona; cancelación propagada."""
    store, ctx = await _make_store(tmp_path)
    await store.upsert_nodes(
        ctx,
        "people",
        [{"slug": f"person-{index}", "name": f"Person {index}"} for index in range(1001)],
        "slug",
    )

    # 1001 rows exceed the cap: the query fails instead of truncating.
    with pytest.raises(QueryValidationError):
        await store.execute_query(
            ctx,
            DynamicQuery(
                dialect="sqlite",
                text="SELECT document FROM documents WHERE collection = :collection_people",
                collection_binds={"people": "people"},
            ),
        )

    # The next query works: the failure left no partial state behind.
    rows = await store.execute_query(
        ctx,
        DynamicQuery(
            dialect="sqlite",
            text="SELECT document FROM documents WHERE collection = :collection_people LIMIT 5",
            collection_binds={"people": "people"},
        ),
    )
    assert len(rows) == 5
    assert all(isinstance(row, dict) and "name" in row for row in rows)

    # A non-``document`` projection is returned as plain mappings.
    rows = await store.execute_query(
        ctx,
        DynamicQuery(
            dialect="sqlite",
            text="SELECT _key, _id FROM documents WHERE collection = :collection_people LIMIT 2",
            collection_binds={"people": "people"},
        ),
    )
    assert len(rows) == 2
    assert set(rows[0]) == {"_key", "_id"}

    # The 2s progress-handler deadline aborts expensive queries.
    monkeypatch.setattr(
        "parrot.knowledge.ontology.sqlite_store._QUERY_TIMEOUT_SECONDS",
        0.001,
    )
    with pytest.raises(QueryValidationError):
        await store.execute_query(
            ctx,
            DynamicQuery(
                dialect="sqlite",
                text=(
                    "SELECT count(*) FROM documents AS a, documents AS b, documents AS c "
                    "WHERE a.collection = :collection_people"
                ),
                collection_binds={"people": "people"},
            ),
        )
    monkeypatch.undo()

    # The store is still usable after the deadline fired.
    rows = await store.execute_query(
        ctx,
        DynamicQuery(
            dialect="sqlite",
            text="SELECT document FROM documents WHERE collection = :collection_people LIMIT 1",
            collection_binds={"people": "people"},
        ),
    )
    assert len(rows) == 1

    # Cancellation propagates instead of being swallowed.
    async def run_query() -> None:
        await store.execute_query(
            ctx,
            DynamicQuery(
                dialect="sqlite",
                text="SELECT document FROM documents WHERE collection = :collection_people LIMIT 1",
                collection_binds={"people": "people"},
            ),
        )

    task = asyncio.create_task(run_query())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
