"""Behavioral acceptance tests for atomic graph publication."""

from __future__ import annotations

import asyncio
import base64
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

import pytest

from parrot.knowledge.wiki.schema.graph_models import GraphError, GraphSnapshot
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.store import WikiPageRecord


def _table_id(connection_id: str, table: str) -> str:
    """Return the canonical identity used by the graph model contract."""
    payload = json.dumps(
        [connection_id, "pg", "warehouse", "public", table],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    encoded = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    return f"table:v2:{encoded}"


def _snapshot(
    revision: int,
    *,
    table: str = "orders",
    description: str | None = None,
    failed_objects: dict[str, str] | None = None,
) -> GraphSnapshot:
    """Build a minimal valid snapshot for one PostgreSQL table."""
    connection_id = "warehouse"
    table_ref = {
        "connection_id": connection_id,
        "driver": "pg",
        "database": "warehouse",
        "schema_name": "public",
        "table": table,
    }
    column_ref = {"table": table_ref, "path": ["id"]}
    return GraphSnapshot.model_validate(
        {
            "connection_id": connection_id,
            "generation": 1,
            "revision": revision,
            "tables": [
                {
                    "ref": table_ref,
                    "node_id": _table_id(connection_id, table),
                    "object_kind": "table",
                    "columns": [
                        {
                            "ref": column_ref,
                            "data_type": "bigint",
                            "nullable": False,
                            "ordinal": 0,
                            "comment": "Primary identifier",
                        }
                    ],
                    "primary_keys": [column_ref],
                    "unique_keys": [[column_ref]],
                    "facets": {"columns": {"state": "verified"}},
                    "structural_hash": f"{table}-v{revision}",
                    "comment": None,
                    "description": description or f"{table.title()} facts revision {revision}",
                    "category_ids": [],
                    "enrichment_state": "pending",
                }
            ],
            "relations": [],
            "categories": [],
            "communities": [],
            "taxonomy_version": "taxonomy-v1",
            "enrichment_digest": f"digest-{revision}",
            "failed_objects": failed_objects or {},
        }
    )


@pytest.fixture
def store(tmp_path: Path) -> SchemaStore:
    """Return an isolated writable graph-capable schema store."""
    return SchemaStore(tmp_path / "schema.db")


async def test_graph_schema_version_is_independent_and_round_trips(store: SchemaStore) -> None:
    """The extension owns graph_meta, leaves user_version alone, and round-trips validated payloads."""
    async with store._read() as conn:
        cursor = await conn.execute("PRAGMA user_version")
        before = (await cursor.fetchone())[0]

    await store.initialize_graph()
    report = await store.publish_graph(
        _snapshot(1, failed_objects={"view:x": "permission denied"}), expected_revision=0
    )
    restored = await store.read_graph("warehouse")

    async with store._read() as conn:
        cursor = await conn.execute("PRAGMA user_version")
        after = (await cursor.fetchone())[0]
        cursor = await conn.execute("SELECT value FROM graph_meta WHERE key = 'schema_version'")
        graph_version = (await cursor.fetchone())[0]
    assert before == after
    assert graph_version == "1"
    assert restored == _snapshot(1, failed_objects={"view:x": "permission denied"})
    assert report.created == (_table_id("warehouse", "orders"),)
    assert report.failures == {"view:x": "permission denied"}


async def test_publication_is_atomic(store: SchemaStore, monkeypatch: pytest.MonkeyPatch) -> None:
    """Projection failure rolls back graph rows, revision, FTS page, columns, and annotation links."""
    await store.initialize_graph()
    first = _snapshot(1)
    await store.publish_graph(first, expected_revision=0)
    table_id = "table:warehouse/public.orders"
    await store.upsert_pages([WikiPageRecord(concept_id="memory:orders", category="note", title="Human note")])
    await store.add_edges([("memory:orders", table_id, "about", "asserted")])

    async def fail_projection(_conn: Any, _pages: list[WikiPageRecord]) -> None:
        raise RuntimeError("injected projection failure")

    monkeypatch.setattr(store, "_upsert_pages_conn", fail_projection)
    with pytest.raises(RuntimeError, match="injected projection failure"):
        await store.publish_graph(_snapshot(2, description="Updated description"), expected_revision=1)

    assert await store.read_graph("warehouse") == first
    page = await store.get_page(table_id)
    assert page is not None and page["summary"] == first.tables[0].description
    assert [row["concept_id"] for row in await store.neighbors(table_id) if row["rel"] == "about"] == ["memory:orders"]

    monkeypatch.undo()
    await store.publish_graph(_snapshot(2, description="Updated description"), expected_revision=1)
    assert [row["concept_id"] for row in await store.neighbors(table_id) if row["rel"] == "about"] == ["memory:orders"]


async def test_publication_keeps_annotations_alias_and_views(store: SchemaStore) -> None:
    """Authored edges, the legacy alias and source/schema views survive republication."""
    await store.initialize_graph()
    await store.publish_graph(_snapshot(1), expected_revision=0)
    async with store._write("test_alias") as conn:
        await conn.execute("UPDATE graph_connections SET legacy_origin = 'navold'")
    await store.publish_graph(_snapshot(2), expected_revision=1)
    table_id = "table:navold/public.orders"
    await store.upsert_pages([WikiPageRecord(concept_id="memory:n", category="note", title="Note")])
    await store.add_edges([(table_id, "memory:n", "see", "asserted"), ("memory:n", table_id, "about", "asserted")])

    await store.publish_graph(_snapshot(3), expected_revision=2)

    async with store._read() as conn:
        cursor = await conn.execute("SELECT provenance FROM edges WHERE src = 'memory:n' OR dst = 'memory:n'")
        assert [row["provenance"] for row in await cursor.fetchall()] == ["asserted", "asserted"]
        cursor = await conn.execute("SELECT legacy_origin FROM graph_connections")
        assert (await cursor.fetchone())["legacy_origin"] == "navold"
        cursor = await conn.execute(
            "SELECT 1 FROM edges WHERE src = 'source:navold' AND dst = 'schema:navold/public' AND rel = 'contains'"
        )
        assert await cursor.fetchone() is not None
    assert await store.get_page("source:navold") is not None
    assert await store.get_page("schema:navold/public") is not None
    with pytest.raises(GraphError, match="Legacy writes"):
        await store.assert_legacy_write_allowed("navold")

    await store.publish_graph(_snapshot(4, table="customers"), expected_revision=3)

    async with store._read() as conn:
        cursor = await conn.execute("SELECT 1 FROM page_attrs WHERE concept_id = ?", (table_id,))
        assert await cursor.fetchone() is None


async def test_unbuilt_graph_is_unavailable_and_authored_attrs_survive(store: SchemaStore) -> None:
    """A revision-0 placeholder is not a snapshot; human attributes survive republication."""
    await store.initialize_graph()
    async with store._write("test_placeholder") as conn:
        await conn.execute("INSERT INTO graph_connections VALUES ('warehouse', 1, 0, 'm', 'm', '{}', 'warehouse')")
    with pytest.raises(GraphError) as caught:
        await store.read_graph("warehouse")
    assert caught.value.code == "graph_not_built"

    await store.publish_graph(_snapshot(1), expected_revision=0)
    table_id = "table:warehouse/public.orders"
    await store.upsert_attrs(table_id, {"human_note": "retain"})
    await store.publish_graph(_snapshot(2), expected_revision=1)

    page = await store.get_page(table_id)
    assert page is not None and page["attrs"]["human_note"] == "retain"
    assert page["attrs"]["graph_connection_id"] == "warehouse"


async def test_ddl_fold_guard_uses_the_page_source(store: SchemaStore) -> None:
    """A managed origin containing a slash is still protected inside the write transaction."""
    await store.initialize_graph()
    await store.publish_graph(_snapshot(1), expected_revision=0)
    async with store._write("test_alias") as conn:
        await conn.execute("UPDATE graph_connections SET legacy_origin = 'a/b'")
    page = WikiPageRecord(concept_id="table:a/b/public.z", category="table", source_id="schema:a/b")
    with pytest.raises(GraphError, match="Legacy writes"):
        await store.fold_ddl_table(page, [], [])


async def test_cas_rejects_stale_writer(store: SchemaStore) -> None:
    """Two writers built from revision zero cannot both publish revision one."""
    await store.initialize_graph()
    results = await asyncio.gather(
        store.publish_graph(_snapshot(1, description="Writer A"), expected_revision=0),
        store.publish_graph(_snapshot(1, description="Writer B"), expected_revision=0),
        return_exceptions=True,
    )

    errors = [result for result in results if isinstance(result, GraphError)]
    reports = [result for result in results if not isinstance(result, BaseException)]
    assert len(reports) == 1
    assert len(errors) == 1
    assert errors[0].code == "revision_conflict"
    assert (await store.read_graph("warehouse")).revision == 1


async def test_reader_pins_revision(store: SchemaStore, monkeypatch: pytest.MonkeyPatch) -> None:
    """A writer committed between component queries cannot produce a mixed snapshot."""
    await store.initialize_graph()
    await store.publish_graph(_snapshot(1, table="orders"), expected_revision=0)
    paused = asyncio.Event()
    resume = asyncio.Event()
    original_read = store._read

    class PausingConnection:
        """Connection proxy that lets a publication land after the reader sees its header."""

        def __init__(self, connection: Any) -> None:
            self.connection = connection

        async def execute(self, sql: str, parameters: Any = None) -> Any:
            if sql.startswith("SELECT payload FROM graph_tables"):
                paused.set()
                await resume.wait()
            if parameters is None:
                return await self.connection.execute(sql)
            return await self.connection.execute(sql, parameters)

        def __getattr__(self, name: str) -> Any:
            return getattr(self.connection, name)

    @asynccontextmanager
    async def pausing_read() -> AsyncIterator[PausingConnection]:
        async with original_read() as connection:
            yield PausingConnection(connection)

    monkeypatch.setattr(store, "_read", pausing_read)
    reader = asyncio.create_task(store.read_graph("warehouse"))
    await paused.wait()
    await store.publish_graph(_snapshot(2, table="customers"), expected_revision=1)
    resume.set()
    observed = await reader

    assert observed.revision == 1
    assert [table.ref.table for table in observed.tables] == ["orders"]
    monkeypatch.undo()
    current = await store.read_graph("warehouse")
    assert current.revision == 2
    assert [table.ref.table for table in current.tables] == ["customers"]


async def test_legacy_write_race_denies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The transaction-local guard sees a graph migration committed after the early check."""
    db_path = tmp_path / "schema.db"
    legacy_store = SchemaStore(db_path)
    publisher_store = SchemaStore(db_path)
    await publisher_store.initialize_graph()
    original_write = legacy_store._write
    published = False

    @asynccontextmanager
    async def racing_write(operation: str) -> AsyncIterator[Any]:
        nonlocal published
        if operation == "replace_schema_slice" and not published:
            await publisher_store.publish_graph(_snapshot(1), expected_revision=0)
            published = True
        async with original_write(operation) as connection:
            yield connection

    monkeypatch.setattr(legacy_store, "_write", racing_write)
    legacy_page = WikiPageRecord(
        concept_id="table:warehouse/public.orders",
        category="table",
        source_id="schema:warehouse",
    )
    with pytest.raises(GraphError) as caught:
        await legacy_store.replace_schema_slice("warehouse", [legacy_page], [], [])
    assert caught.value.code == "graph_managed_origin"

    monkeypatch.undo()
    with pytest.raises(GraphError, match="Legacy writes"):
        await legacy_store._upsert_schema_slice("warehouse", [legacy_page], [], [])
    with pytest.raises(GraphError, match="Legacy writes"):
        await legacy_store.fold_ddl_table(legacy_page, [], [])


async def test_first_publication_never_replaces_unmigrated_legacy_metadata(store: SchemaStore) -> None:
    """Legacy rows of the same origin require the explicit migration."""
    await store.initialize_graph()
    legacy = WikiPageRecord(concept_id="table:warehouse/public.legacy", category="table", source_id="schema:warehouse")
    await store.upsert_pages([legacy])

    with pytest.raises(GraphError) as caught:
        await store.publish_graph(_snapshot(1), expected_revision=0)

    assert caught.value.code == "migration_required"
    assert await store.get_page("table:warehouse/public.legacy") is not None


async def test_declared_legacy_origin_guards_first_publication(store: SchemaStore) -> None:
    """A declared origin is checked on first publication; without a declaration the connection id is used."""
    await store.initialize_graph()
    alias = WikiPageRecord(
        concept_id="table:legacy_alias/public.orders",
        category="table",
        source_id="schema:legacy_alias",
    )
    await store.upsert_pages([alias])

    with pytest.raises(GraphError) as caught:
        await store.publish_graph(_snapshot(1), expected_revision=0, legacy_origin="legacy_alias")
    assert caught.value.code == "migration_required"

    await store.publish_graph(_snapshot(1), expected_revision=0)
    assert await store.get_page("table:legacy_alias/public.orders") is not None


async def test_legacy_origin_cannot_change_or_be_shared(store: SchemaStore) -> None:
    """A published origin is fixed, a None declaration keeps it, and two connections cannot share one."""
    await store.initialize_graph()
    await store.publish_graph(_snapshot(1), expected_revision=0, legacy_origin="shared")

    with pytest.raises(GraphError) as changed:
        await store.publish_graph(_snapshot(2), expected_revision=1, legacy_origin="other")
    assert changed.value.code == "invalid_config"
    assert (await store.read_graph("warehouse")).revision == 1

    await store.publish_graph(_snapshot(2), expected_revision=1)
    other = GraphSnapshot.model_validate(
        _snapshot(1).model_dump(mode="python")
        | {"connection_id": "other", "tables": (), "relations": (), "categories": (), "communities": ()}
    )
    with pytest.raises(GraphError) as shared:
        await store.publish_graph(other, expected_revision=0, legacy_origin="shared")
    assert shared.value.code == "invalid_config"
