"""Behavioral acceptance tests for the declared FEAT-938 migration slice."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import aiosqlite
import pytest

from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, GraphError
from parrot.knowledge.wiki.schema.graph_migration import _mapping_digest, migrate_schema_graph
from parrot.knowledge.wiki.schema.models import ColumnRecord
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.store import WikiPageRecord


def _connection() -> ConnectionSpec:
    """Return a host-only connection reference for a temporary catalog."""
    return ConnectionSpec(
        connection_id="navigator",
        driver="pg",
        database="navigator",
        schemas=("auth", "navigator"),
        credentials_env="NAVIGATOR_DSN",
        generation=7,
    )


def _table_body(*, completeness: int = 3, with_sample: bool = False) -> str:
    """Build the legacy rendered page shape without connecting to a database."""
    frontmatter: dict[str, object] = {
        "origin": "legacy",
        "schema": "navigator",
        "table": "modules",
        "completeness": completeness,
    }
    if with_sample:
        frontmatter["sample_data"] = [{"module_slug": "secret"}]
        frontmatter["sample_values"] = {"module_slug": ["secret"]}
    return json.dumps(frontmatter) + "\n\n## DDL\n\nCREATE TABLE navigator.modules"


async def _seed_table(store: SchemaStore, body: str, *, table_id: str = "table:legacy/navigator.modules") -> None:
    """Seed one isolated legacy table through the normal store boundary."""
    await store.upsert_pages(
        [
            WikiPageRecord(
                concept_id=table_id,
                title="navigator.modules",
                category="table",
                body=body,
                source_id="schema:legacy",
            )
        ]
    )
    await store.upsert_columns(
        [ColumnRecord(table_id=table_id, ordinal=0, name="module_id", data_type="integer", is_primary_key=True)]
    )


async def test_mapping_and_backup_preconditions(tmp_path: Path) -> None:
    """Missing mappings and unrelated destinations fail without changing the catalog."""
    store = SchemaStore(tmp_path / "schema.db")
    await _seed_table(store, _table_body())
    before = await store.get_page("table:legacy/navigator.modules")
    occupied = tmp_path / "occupied.sqlite"
    occupied.write_bytes(b"operator-owned")

    with pytest.raises(GraphError) as error:
        await migrate_schema_graph(store, {"legacy": _connection()}, backup_path=occupied)
    assert error.value.code == "backup_exists"
    assert occupied.read_bytes() == b"operator-owned"
    assert await store.get_page("table:legacy/navigator.modules") == before

    missing_mapping_backup = tmp_path / "missing.sqlite"
    with pytest.raises(GraphError) as error:
        await migrate_schema_graph(store, {}, backup_path=missing_mapping_backup)
    assert error.value.code == "migration_mapping_required"
    assert not missing_mapping_backup.exists()
    assert await store.get_page("table:legacy/navigator.modules") == before


async def test_consistent_backup_and_atomic_migration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An injected migration failure leaves the live database old and the backup consistent."""
    store = SchemaStore(tmp_path / "schema.db")
    await _seed_table(store, _table_body())
    before = await store.get_page("table:legacy/navigator.modules")
    backup = tmp_path / "failed.sqlite"

    async def fail(_connection: object) -> None:
        raise RuntimeError("injected migration failure")

    monkeypatch.setattr("parrot.knowledge.wiki.schema.graph_migration._ensure_graph_schema", fail)
    with pytest.raises(RuntimeError, match="injected migration failure"):
        await migrate_schema_graph(store, {"legacy": _connection()}, backup_path=backup)

    assert backup.exists()
    assert await store.get_page("table:legacy/navigator.modules") == before
    async with aiosqlite.connect(backup) as connection:
        async with connection.execute("SELECT body FROM pages WHERE concept_id = ?", (before["concept_id"],)) as cursor:
            assert (await cursor.fetchone())[0] == before["body"]
        async with connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'graph_connections'"
        ) as cursor:
            assert await cursor.fetchone() is None


async def test_restart_provenance_and_rebuild(tmp_path: Path) -> None:
    """Migration preserves human annotations, removes samples, and is restart-idempotent."""
    store = SchemaStore(tmp_path / "schema.db")
    complete_id = "table:legacy/navigator.modules"
    incomplete_id = "table:legacy/navigator.groups"
    await _seed_table(store, _table_body(with_sample=True), table_id=complete_id)
    await _seed_table(store, _table_body(completeness=1), table_id=incomplete_id)
    await store.upsert_attrs(complete_id, {"sample_data": "secret", "human_note": "retain"})
    await store.upsert_pages([WikiPageRecord(concept_id="memory:annotation", category="note", title="Human note")])
    await store.add_edges([("memory:annotation", complete_id, "about", "asserted")])

    backup = tmp_path / "schema-backup.sqlite"
    report = await migrate_schema_graph(store, {"legacy": _connection()}, backup_path=backup)

    assert report.migrated_origins == ("legacy",)
    assert report.rebuild_required == (incomplete_id,)
    assert report.failures == {incomplete_id: "metadata_incomplete"}
    migrated = await store.get_page(complete_id)
    assert migrated is not None
    assert "sample_data" not in migrated["body"]
    assert "sample_values" not in migrated["body"]
    assert migrated["attrs"]["human_note"] == "retain"
    assert "sample_data" not in migrated["attrs"]
    assert (await store.neighbors("memory:annotation"))[0]["concept_id"] == complete_id

    async with store._read() as connection:
        async with connection.execute(
            "SELECT connection_id, generation, revision, legacy_origin FROM graph_connections"
        ) as cursor:
            row = await cursor.fetchone()
            assert tuple(row) == ("navigator", 7, 0, "legacy")
        async with connection.execute("SELECT COUNT(*) FROM graph_tables") as cursor:
            assert (await cursor.fetchone())[0] == 0

    assert await migrate_schema_graph(store, {"legacy": _connection()}, backup_path=backup) == report
    unrelated = tmp_path / "unrelated.sqlite"
    unrelated.write_bytes(b"not-the-migration-backup")
    with pytest.raises(GraphError) as error:
        await migrate_schema_graph(store, {"legacy": _connection()}, backup_path=unrelated)
    assert error.value.code == "backup_exists"
    assert unrelated.read_bytes() == b"not-the-migration-backup"


async def test_exact_unowned_origins_and_incremental_migration(tmp_path: Path) -> None:
    """Typos and missing stores are rejected; later origins migrate beside owned ones."""
    missing = SchemaStore(tmp_path / "absent.db")
    with pytest.raises(GraphError) as error:
        await migrate_schema_graph(missing, {"legacy": _connection()}, backup_path=tmp_path / "a.sqlite")
    assert error.value.code == "invalid_config"
    assert not (tmp_path / "absent.db").exists()

    store = SchemaStore(tmp_path / "schema.db")
    await _seed_table(store, _table_body())
    other = _connection().model_copy(update={"connection_id": "other"})
    with pytest.raises(GraphError) as error:
        await migrate_schema_graph(store, {"legacy": _connection(), "legasy": other}, backup_path=tmp_path / "b.sqlite")
    assert error.value.code == "migration_mapping_required"

    first_backup = tmp_path / "first.sqlite"
    first = await migrate_schema_graph(store, {"legacy": _connection()}, backup_path=first_backup)
    await store.upsert_pages(
        [
            WikiPageRecord(
                concept_id="table:later/navigator.modules",
                category="table",
                body=_table_body(),
                source_id="schema:later",
            )
        ]
    )
    second = await migrate_schema_graph(store, {"later": other}, backup_path=tmp_path / "second.sqlite")

    assert second.migrated_origins == ("later",)
    assert await migrate_schema_graph(store, {"legacy": _connection()}, backup_path=first_backup) == first
    migrated = await store.get_page("table:legacy/navigator.modules")
    assert migrated is not None and migrated["attrs"]["graph_node_id"].startswith("table:v2:")

    first_backup.write_bytes(b"altered")
    with pytest.raises(GraphError) as error:
        await migrate_schema_graph(store, {"legacy": _connection()}, backup_path=first_backup)
    assert error.value.code == "backup_failed"


async def test_late_failure_and_cancellation_leave_the_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failure after every mutation rolls back; cancellation mid-backup leaves no destination."""
    store = SchemaStore(tmp_path / "schema.db")
    await _seed_table(store, _table_body(with_sample=True))
    before = await store.get_page("table:legacy/navigator.modules")

    def fail(*_args: object) -> None:
        raise RuntimeError("late failure")

    monkeypatch.setattr("parrot.knowledge.wiki.schema.graph_migration._report", fail)
    with pytest.raises(RuntimeError, match="late failure"):
        await migrate_schema_graph(store, {"legacy": _connection()}, backup_path=tmp_path / "late.sqlite")
    assert await store.get_page("table:legacy/navigator.modules") == before
    monkeypatch.undo()

    original = aiosqlite.Connection.backup

    async def cancelled(self: aiosqlite.Connection, target: object) -> None:
        await original(self, target)
        raise asyncio.CancelledError

    monkeypatch.setattr(aiosqlite.Connection, "backup", cancelled)
    destination = tmp_path / "cancelled.sqlite"
    with pytest.raises(asyncio.CancelledError):
        await migrate_schema_graph(store, {"legacy": _connection()}, backup_path=destination)
    assert not destination.exists()
    assert not list(tmp_path.glob(".*.partial"))
    assert await store.get_page("table:legacy/navigator.modules") == before


async def test_mapping_rejects_a_mismatched_declared_origin(tmp_path: Path) -> None:
    """A spec that declares another legacy origin cannot be mapped to this one."""
    store = SchemaStore(tmp_path / "schema.db")
    await _seed_table(store, _table_body())
    spec = _connection().model_copy(update={"legacy_origin": "other"})

    with pytest.raises(GraphError) as caught:
        await migrate_schema_graph(store, {"legacy": spec}, backup_path=tmp_path / "backup.sqlite")

    assert caught.value.code == "migration_mapping_required"
    assert not (tmp_path / "backup.sqlite").exists()


def test_mapping_digest_is_unchanged_without_a_declared_origin() -> None:
    """Mappings recorded before legacy_origin existed keep their digest."""
    spec = _connection()
    legacy_payload = {
        "legacy": {key: value for key, value in spec.model_dump(mode="json").items() if key != "legacy_origin"}
    }
    expected = hashlib.sha256(json.dumps(legacy_payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    assert _mapping_digest({"legacy": spec}) == expected
    assert _mapping_digest({"legacy": spec.model_copy(update={"legacy_origin": "legacy"})}) != expected
