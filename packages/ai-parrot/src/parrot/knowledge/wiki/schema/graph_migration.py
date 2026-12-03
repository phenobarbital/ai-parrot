"""One-shot migration of the legacy schema catalog into graph ownership."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, GraphError, MigrationReport
from parrot.knowledge.wiki.schema.store import GRAPH_SCHEMA_VERSION, SchemaStore

_SAMPLE_KEYS = frozenset({"sample", "samples", "sample_data", "sample_values", "sample_rows"})
_MIGRATION_KEY_PREFIX = "migration:"

_GRAPH_DDL = (
    """
    CREATE TABLE IF NOT EXISTS graph_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS graph_connections (
        connection_id TEXT PRIMARY KEY,
        generation INTEGER NOT NULL,
        revision INTEGER NOT NULL,
        taxonomy_version TEXT NOT NULL,
        enrichment_digest TEXT NOT NULL,
        failed_objects TEXT NOT NULL,
        legacy_origin TEXT NOT NULL UNIQUE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS graph_tables (
        connection_id TEXT NOT NULL,
        node_id TEXT NOT NULL,
        position INTEGER NOT NULL,
        payload TEXT NOT NULL,
        PRIMARY KEY (connection_id, node_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS graph_relations (
        connection_id TEXT NOT NULL,
        relation_id TEXT NOT NULL,
        position INTEGER NOT NULL,
        payload TEXT NOT NULL,
        PRIMARY KEY (connection_id, relation_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS graph_categories (
        connection_id TEXT NOT NULL,
        category_id TEXT NOT NULL,
        position INTEGER NOT NULL,
        payload TEXT NOT NULL,
        PRIMARY KEY (connection_id, category_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS graph_communities (
        connection_id TEXT NOT NULL,
        community_id TEXT NOT NULL,
        position INTEGER NOT NULL,
        payload TEXT NOT NULL,
        PRIMARY KEY (connection_id, community_id)
    )
    """,
)


async def migrate_schema_graph(
    store: SchemaStore,
    mapping: dict[str, ConnectionSpec],
    *,
    backup_path: Path,
) -> MigrationReport:
    """Create a consistent backup and mark legacy schema origins as graph-managed.

    The migration deliberately records no graph tables, relations, or executable
    revision. A live graph build must publish those facts after the host has
    revalidated the remote catalog.

    Args:
        store: Writable schema catalog to migrate.
        mapping: Explicit legacy-origin to host connection mapping.
        backup_path: New path receiving the SQLite online backup.

    Returns:
        A sanitized migration report.

    Raises:
        GraphError: If the mapping is incomplete/ambiguous, the destination
            already exists, or the migration cannot be safely applied.
    """
    normalized_backup = backup_path.expanduser().resolve()
    _validate_mapping(mapping)
    mapping_digest = _mapping_digest(mapping)
    source_path = Path(store._db_path).expanduser().resolve()
    if normalized_backup == source_path:
        raise GraphError("backup_exists", "Backup destination must be different from the schema catalog.")
    if not normalized_backup.parent.is_dir():
        raise GraphError("backup_exists", "Backup destination directory does not exist.")

    async with store._write("migrate_schema_graph") as conn:
        await store._ensure_columns_table(conn)
        origins = await _legacy_origins(conn)
        missing = sorted(origin for origin in origins if origin not in mapping)
        if missing:
            raise GraphError("migration_mapping_required", "Every legacy origin needs one explicit connection mapping.")

        existing = await _existing_markers(conn)
        idempotent = _completed_report(existing, mapping, mapping_digest, normalized_backup)
        if idempotent is not None:
            return idempotent
        if normalized_backup.exists():
            raise GraphError("backup_exists", "Backup destination already exists.")

        for origin, spec in mapping.items():
            row = await _connection_row(conn, spec.connection_id, origin)
            if row is not None:
                raise GraphError("migration_mapping_required", "A graph connection already owns one migration origin.")

        await _create_backup(store, normalized_backup)
        await _ensure_graph_schema(conn)

        rebuild_required: list[str] = []
        failures: dict[str, str] = {}
        table_rows = await _legacy_table_rows(conn, set(mapping))
        for row in table_rows:
            table_id = str(row["concept_id"])
            origin = _page_origin(table_id, table_rows)
            connection_id = mapping[origin].connection_id if origin is not None else ""
            body, complete = _migrate_page_body(
                str(row["body"]), table_id, str(row["source_id"] or ""), connection_id
            )
            if not complete:
                rebuild_required.append(table_id)
                failures[table_id] = "metadata_incomplete"
            if body != row["body"]:
                await conn.execute(
                    "UPDATE pages SET body = ?, updated_at = datetime('now') WHERE concept_id = ?",
                    (body, table_id),
                )
            await conn.execute(
                "DELETE FROM page_attrs WHERE concept_id = ? AND lower(key) IN (?, ?, ?, ?, ?)",
                (table_id, *_SAMPLE_KEYS),
            )
            await conn.execute(
                "INSERT OR REPLACE INTO page_attrs (concept_id, key, value) VALUES (?, 'graph_migration', ?)",
                (table_id, "build_required" if not complete else "metadata_only"),
            )

        for origin, spec in sorted(mapping.items()):
            origin_failures = {
                key: value
                for key, value in failures.items()
                if _page_origin(key, table_rows) == origin
            }
            failed_objects = {"__migration__": "build_required", **origin_failures}
            await conn.execute(
                "INSERT INTO graph_connections "
                "(connection_id, generation, revision, taxonomy_version, enrichment_digest, failed_objects, legacy_origin) "
                "VALUES (?, ?, 0, ?, ?, ?, ?)",
                (
                    spec.connection_id,
                    spec.generation,
                    "migration",
                    f"migration:{mapping_digest}",
                    json.dumps(failed_objects, sort_keys=True),
                    origin,
                ),
            )
            marker = {
                "backup_path": str(normalized_backup),
                "mapping_digest": mapping_digest,
                "origin": origin,
                "connection_id": spec.connection_id,
                "rebuild_required": sorted(
                    item for item in rebuild_required if _page_origin(item, table_rows) == origin
                ),
                "failures": origin_failures,
                "status": "completed",
            }
            await conn.execute(
                "INSERT INTO graph_meta (key, value) VALUES (?, ?)",
                (_MIGRATION_KEY_PREFIX + origin, json.dumps(marker, sort_keys=True)),
            )

        return MigrationReport(
            backup_path=normalized_backup,
            schema_version=GRAPH_SCHEMA_VERSION,
            migrated_origins=tuple(sorted(mapping)),
            rebuild_required=tuple(sorted(rebuild_required)),
            failures=failures,
        )


def _validate_mapping(mapping: dict[str, ConnectionSpec]) -> None:
    """Reject malformed or ambiguous host mappings before opening the store."""
    if not mapping:
        raise GraphError("migration_mapping_required", "At least one explicit origin mapping is required.")
    connection_ids: set[str] = set()
    for origin, spec in mapping.items():
        if not isinstance(origin, str) or not origin.strip() or not isinstance(spec, ConnectionSpec):
            raise GraphError("migration_mapping_required", "Origin mappings must contain valid connection specs.")
        if spec.connection_id in connection_ids:
            raise GraphError("migration_mapping_required", "Each connection may be mapped from only one origin.")
        connection_ids.add(spec.connection_id)


def _mapping_digest(mapping: dict[str, ConnectionSpec]) -> str:
    """Hash only non-secret mapping metadata for restart provenance."""
    payload = {
        origin: spec.model_dump(mode="json")
        for origin, spec in sorted(mapping.items())
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def _legacy_origins(conn: Any) -> set[str]:
    """Return origins represented by legacy schema pages."""
    async with conn.execute(
        "SELECT DISTINCT substr(source_id, 8) AS origin FROM pages "
        "WHERE category = 'table' AND source_id LIKE 'schema:%'"
    ) as cursor:
        return {str(row["origin"]) for row in await cursor.fetchall() if row["origin"]}


async def _legacy_table_rows(conn: Any, origins: set[str]) -> list[Any]:
    """Read legacy table pages for the mapped origins in deterministic order."""
    if not origins:
        return []
    marks = ",".join("?" for _ in origins)
    params = [f"schema:{origin}" for origin in sorted(origins)]
    async with conn.execute(
        "SELECT concept_id, source_id, body FROM pages "
        f"WHERE category = 'table' AND source_id IN ({marks}) ORDER BY concept_id",
        params,
    ) as cursor:
        return list(await cursor.fetchall())


async def _connection_row(conn: Any, connection_id: str, origin: str) -> Any:
    """Find an existing graph ownership row without exposing stored payloads."""
    present = await _table_present(conn, "graph_connections")
    if not present:
        return None
    async with conn.execute(
        "SELECT connection_id, legacy_origin FROM graph_connections "
        "WHERE connection_id = ? OR legacy_origin = ? LIMIT 1",
        (connection_id, origin),
    ) as cursor:
        return await cursor.fetchone()


async def _existing_markers(conn: Any) -> dict[str, dict[str, Any]]:
    """Load completed migration markers, tolerating a pre-migration schema."""
    if not await _table_present(conn, "graph_meta"):
        return {}
    async with conn.execute(
        "SELECT key, value FROM graph_meta WHERE key LIKE ?",
        (_MIGRATION_KEY_PREFIX + "%",),
    ) as cursor:
        markers: dict[str, dict[str, Any]] = {}
        for row in await cursor.fetchall():
            try:
                marker = json.loads(row["value"])
            except (TypeError, json.JSONDecodeError):
                continue
            if isinstance(marker, dict):
                markers[str(row["key"])] = marker
        return markers


def _completed_report(
    markers: dict[str, dict[str, Any]],
    mapping: dict[str, ConnectionSpec],
    mapping_digest: str,
    backup_path: Path,
) -> MigrationReport | None:
    """Return the original report when the exact completed migration is retried."""
    if not markers or set(markers) != {_MIGRATION_KEY_PREFIX + origin for origin in mapping}:
        return None
    selected = [markers[_MIGRATION_KEY_PREFIX + origin] for origin in sorted(mapping)]
    if any(
        marker.get("status") != "completed"
        or marker.get("mapping_digest") != mapping_digest
        or marker.get("backup_path") != str(backup_path)
        for marker in selected
    ):
        return None
    failures = {
        key: value
        for marker in selected
        for key, value in dict(marker.get("failures", {})).items()
    }
    rebuild_required = tuple(
        sorted(
            item
            for marker in selected
            for item in marker.get("rebuild_required", [])
        )
    )
    return MigrationReport(
        backup_path=backup_path,
        schema_version=GRAPH_SCHEMA_VERSION,
        migrated_origins=tuple(sorted(mapping)),
        rebuild_required=rebuild_required,
        failures=failures,
    )


async def _create_backup(store: SchemaStore, backup_path: Path) -> None:
    """Reserve and fill a destination using SQLite's async online-backup API."""
    try:
        await asyncio.to_thread(_reserve_path, backup_path)
    except FileExistsError as exc:
        raise GraphError("backup_exists", "Backup destination already exists.") from exc
    destination: sqlite3.Connection | None = None
    try:
        # ``aiosqlite.Connection.backup`` runs on the source connection's
        # worker thread. A synchronous target with thread checks disabled is
        # therefore required; the source remains on the async boundary. The
        # write transaction is already holding SQLite's writer reservation,
        # so a second async read connection supplies its stable committed
        # snapshot without trying to back up an active write transaction.
        async with store._read() as snapshot:
            destination = sqlite3.connect(backup_path, check_same_thread=False)
            await snapshot.backup(destination)
            await asyncio.to_thread(destination.commit)
    except Exception as exc:
        await asyncio.to_thread(_remove_path, backup_path)
        raise GraphError("backup_failed", "Could not create the SQLite backup.") from exc
    finally:
        if destination is not None:
            await asyncio.to_thread(destination.close)


def _reserve_path(path: Path) -> None:
    """Create an empty destination without replacing a concurrent file."""
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)


def _remove_path(path: Path) -> None:
    """Remove a failed backup reservation."""
    try:
        path.unlink()
    except FileNotFoundError:
        pass


async def _ensure_graph_schema(conn: Any) -> None:
    """Create graph extension tables inside the caller's open transaction."""
    for statement in _GRAPH_DDL:
        await conn.execute(statement)
    await conn.execute(
        "INSERT OR IGNORE INTO graph_meta (key, value) VALUES ('schema_version', ?)",
        (str(GRAPH_SCHEMA_VERSION),),
    )


async def _table_present(conn: Any, table: str) -> bool:
    """Check one table name using a bound value, without interpolating input."""
    async with conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)) as cursor:
        return await cursor.fetchone() is not None


def _migrate_page_body(body: str, table_id: str, source_id: str, connection_id: str) -> tuple[str, bool]:
    """Remove legacy sample fields and add host-only migration provenance."""
    prefix, separator, remainder = body.partition("\n\n")
    try:
        frontmatter = json.loads(prefix)
    except (TypeError, json.JSONDecodeError):
        return body, False
    if not isinstance(frontmatter, dict):
        return body, False
    identity_complete = bool(frontmatter.get("schema") and frontmatter.get("table"))
    try:
        completeness = int(frontmatter.get("completeness", 0))
    except (TypeError, ValueError):
        completeness = 0
    complete = identity_complete and completeness >= 3
    for key in tuple(frontmatter):
        if key.casefold() in _SAMPLE_KEYS:
            del frontmatter[key]
    frontmatter["graph_build_required"] = True
    frontmatter["graph_connection_id"] = connection_id or source_id.removeprefix("schema:")
    frontmatter["graph_legacy_id"] = table_id
    rendered = json.dumps(frontmatter, sort_keys=True)
    return (rendered + ("\n\n" + remainder if separator else ""), complete)


def _page_origin(table_id: str, rows: list[Any]) -> str | None:
    """Resolve one table page to its legacy origin from the already-read rows."""
    for row in rows:
        if row["concept_id"] == table_id:
            source_id = str(row["source_id"] or "")
            return source_id.removeprefix("schema:") if source_id.startswith("schema:") else None
    return None
