"""One-shot migration of the legacy schema catalog into graph ownership."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from parrot.knowledge.wiki.schema.graph_models import (
    ConnectionSpec,
    GraphError,
    MigrationReport,
    TableRef,
    encode_table_id,
)
from parrot.knowledge.wiki.schema.store import GRAPH_DDL, GRAPH_SCHEMA_VERSION, SchemaStore

_SAMPLE_KEYS = frozenset({"sample", "samples", "sample_data", "sample_values", "sample_rows"})
_MIGRATION_KEY_PREFIX = "migration:"

_SAMPLE_SECTION = re.compile(r"(?ims)^##+[ \t]*samples?\b.*?(?=^##[ \t]|\Z)")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


async def migrate_schema_graph(
    store: SchemaStore,
    mapping: dict[str, ConnectionSpec],
    *,
    backup_path: Path,
) -> MigrationReport:
    """Create a consistent backup and mark legacy schema origins as graph-managed.

    The migration deliberately records no graph tables, relations, or executable
    revision. A live graph build must publish those facts after the host has
    revalidated the remote catalog. A failure after the backup completed keeps
    the backup, so a retry needs a new destination.

    Args:
        store: Existing writable schema catalog to migrate.
        mapping: Explicit mapping for exactly the legacy origins not yet graph-owned,
            or the original mapping of an already completed migration.
        backup_path: New path receiving the SQLite online backup.

    Returns:
        A sanitized migration report.

    Raises:
        GraphError: If the mapping is incomplete/ambiguous, the destination
            already exists, a recorded backup is missing or altered, or the
            migration cannot be safely applied.
    """
    _validate_mapping(mapping)
    mapping_digest = _mapping_digest(mapping)
    normalized_backup = await asyncio.to_thread(_check_paths, Path(store.db_path), backup_path)

    async with store._write("migrate_schema_graph") as conn:
        await store._ensure_columns_table(conn)
        await _check_graph_version(conn)

        existing = await _existing_markers(conn)
        completed = _completed_markers(existing, mapping, mapping_digest, normalized_backup)
        if completed is not None:
            await _verify_backup(normalized_backup, completed)
            return _report(normalized_backup, mapping, completed)
        if await asyncio.to_thread(normalized_backup.exists):
            raise GraphError("backup_exists", "Backup destination already exists.")

        pending = await _legacy_origins(conn) - await _owned_origins(conn)
        if pending != set(mapping):
            raise GraphError(
                "migration_mapping_required",
                "Map exactly the legacy origins that are not yet graph-owned.",
            )
        for origin, spec in mapping.items():
            if await _connection_row(conn, spec.connection_id, origin) is not None:
                raise GraphError("migration_mapping_required", "A graph connection already owns one migration origin.")

        backup_digest = await _create_backup(store, normalized_backup)
        await _ensure_graph_schema(conn)

        rebuild: dict[str, list[str]] = {origin: [] for origin in mapping}
        for row in await _legacy_table_rows(conn, set(mapping)):
            table_id = str(row["concept_id"])
            origin = str(row["source_id"]).removeprefix("schema:")
            if not await _migrate_table(conn, table_id, str(row["body"]), mapping[origin]):
                rebuild[origin].append(table_id)

        markers: list[dict[str, Any]] = []
        for origin, spec in sorted(mapping.items()):
            failures = dict.fromkeys(rebuild[origin], "metadata_incomplete")
            await conn.execute(
                "INSERT INTO graph_connections "
                "(connection_id, generation, revision, taxonomy_version, enrichment_digest, failed_objects, legacy_origin) "
                "VALUES (?, ?, 0, ?, ?, ?, ?)",
                (
                    spec.connection_id,
                    spec.generation,
                    "migration",
                    f"migration:{mapping_digest}",
                    json.dumps({"__migration__": "build_required", **failures}, sort_keys=True),
                    origin,
                ),
            )
            marker = {
                "backup_path": str(normalized_backup),
                "backup_sha256": backup_digest,
                "mapping_digest": mapping_digest,
                "origin": origin,
                "connection_id": spec.connection_id,
                "rebuild_required": sorted(rebuild[origin]),
                "failures": failures,
                "status": "completed",
            }
            await conn.execute(
                "INSERT INTO graph_meta (key, value) VALUES (?, ?)",
                (_MIGRATION_KEY_PREFIX + origin, json.dumps(marker, sort_keys=True)),
            )
            markers.append(marker)

        return _report(normalized_backup, mapping, markers)


def _check_paths(source_path: Path, backup_path: Path) -> Path:
    """Resolve both paths and reject unusable ones before anything is opened for writing."""
    source = source_path.expanduser().resolve()
    backup = backup_path.expanduser().resolve()
    if not source.is_file():
        raise GraphError("invalid_config", "Schema catalog does not exist.")
    if backup == source:
        raise GraphError("backup_exists", "Backup destination must be different from the schema catalog.")
    if not backup.parent.is_dir():
        raise GraphError("backup_failed", "Backup destination directory does not exist.")
    return backup


def _validate_mapping(mapping: dict[str, ConnectionSpec]) -> None:
    """Reject malformed or ambiguous host mappings before opening the store."""
    if not mapping:
        raise GraphError("migration_mapping_required", "At least one explicit origin mapping is required.")
    connection_ids: set[str] = set()
    for origin, spec in mapping.items():
        if not isinstance(origin, str) or not origin.strip() or not isinstance(spec, ConnectionSpec):
            raise GraphError("migration_mapping_required", "Origin mappings must contain valid connection specs.")
        if not spec.connection_id.strip() or spec.connection_id in connection_ids:
            raise GraphError("migration_mapping_required", "Each origin needs its own nonempty connection.")
        if _ENV_NAME.fullmatch(spec.credentials_env) is None:
            raise GraphError("invalid_config", "Credentials must be given as an environment variable name.")
        if spec.legacy_origin is not None and spec.legacy_origin != origin:
            raise GraphError("migration_mapping_required", "A declared legacy origin must match its mapping origin.")
        connection_ids.add(spec.connection_id)


def _mapping_digest(mapping: dict[str, ConnectionSpec]) -> str:
    """Hash only non-secret mapping metadata for restart provenance."""
    # An undeclared legacy_origin is omitted so mappings recorded before the field existed keep their digest.
    payload = {
        origin: spec.model_dump(mode="json", exclude={"legacy_origin"} if spec.legacy_origin is None else None)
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


async def _owned_origins(conn: Any) -> set[str]:
    """Return legacy origins already owned by a graph connection."""
    if not await _table_present(conn, "graph_connections"):
        return set()
    async with conn.execute("SELECT legacy_origin FROM graph_connections") as cursor:
        return {str(row["legacy_origin"]) for row in await cursor.fetchall()}


async def _check_graph_version(conn: Any) -> None:
    """Refuse to touch graph storage written under another schema version."""
    if not await _table_present(conn, "graph_meta"):
        return
    async with conn.execute("SELECT value FROM graph_meta WHERE key = 'schema_version'") as cursor:
        row = await cursor.fetchone()
    if row is not None and row["value"] != str(GRAPH_SCHEMA_VERSION):
        raise GraphError("invalid_config", "Unsupported graph storage schema version.")


async def _connection_row(conn: Any, connection_id: str, origin: str) -> Any:
    """Find an existing graph ownership row without exposing stored payloads."""
    if not await _table_present(conn, "graph_connections"):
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


def _completed_markers(
    markers: dict[str, dict[str, Any]],
    mapping: dict[str, ConnectionSpec],
    mapping_digest: str,
    backup_path: Path,
) -> list[dict[str, Any]] | None:
    """Return the original markers when exactly this completed migration is retried."""
    selected = [markers.get(_MIGRATION_KEY_PREFIX + origin) for origin in sorted(mapping)]
    if any(
        marker is None
        or marker.get("status") != "completed"
        or marker.get("mapping_digest") != mapping_digest
        or marker.get("backup_path") != str(backup_path)
        for marker in selected
    ):
        return None
    return [marker for marker in selected if marker is not None]


def _report(backup_path: Path, mapping: dict[str, ConnectionSpec], markers: list[dict[str, Any]]) -> MigrationReport:
    """Build the sanitized report from the persisted markers."""
    return MigrationReport(
        backup_path=backup_path,
        schema_version=GRAPH_SCHEMA_VERSION,
        migrated_origins=tuple(sorted(mapping)),
        rebuild_required=tuple(sorted(item for marker in markers for item in marker.get("rebuild_required", []))),
        failures={key: value for marker in markers for key, value in dict(marker.get("failures", {})).items()},
    )


async def _verify_backup(backup_path: Path, markers: list[dict[str, Any]]) -> None:
    """Require the recorded rollback copy to still exist unchanged."""
    try:
        digest = await asyncio.to_thread(_file_digest, backup_path)
    except OSError as exc:
        raise GraphError("backup_failed", "The recorded migration backup is missing or unreadable.") from exc
    if any(marker.get("backup_sha256") != digest for marker in markers):
        raise GraphError("backup_failed", "The recorded migration backup has been altered.")


async def _create_backup(store: SchemaStore, backup_path: Path) -> str:
    """Fill a private partial file with SQLite's online backup, then publish it without overwriting."""
    partial = backup_path.with_name(f".{backup_path.name}.{uuid.uuid4().hex}.partial")
    destination: sqlite3.Connection | None = None
    try:
        await asyncio.to_thread(_reserve_path, partial)
        # The writer reservation is already held, so a second read connection
        # supplies a stable committed snapshot. The target is synchronous with
        # thread checks disabled because the backup runs on the source's thread.
        async with store._read() as snapshot:
            destination = sqlite3.connect(partial, check_same_thread=False)
            copy = asyncio.ensure_future(snapshot.backup(destination))
            try:
                await asyncio.shield(copy)
            except asyncio.CancelledError:
                # The worker thread keeps writing; let it finish before closing.
                await asyncio.wait({copy})
                raise
        await asyncio.to_thread(destination.commit)
        await asyncio.to_thread(destination.close)
        destination = None
        digest = await asyncio.to_thread(_file_digest, partial)
        await asyncio.to_thread(os.link, partial, backup_path)
        return digest
    except FileExistsError as exc:
        raise GraphError("backup_exists", "Backup destination already exists.") from exc
    except Exception as exc:
        raise GraphError("backup_failed", "Could not create the SQLite backup.") from exc
    finally:
        if destination is not None:
            destination.close()
        _remove_path(partial)


def _file_digest(path: Path) -> str:
    """Hash one file in bounded chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _reserve_path(path: Path) -> None:
    """Create an empty destination without replacing a concurrent file."""
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)


def _remove_path(path: Path) -> None:
    """Remove a partial backup file."""
    path.unlink(missing_ok=True)


async def _ensure_graph_schema(conn: Any) -> None:
    """Create graph extension tables inside the caller's open transaction."""
    for statement in GRAPH_DDL.split(";"):
        if statement.strip():
            await conn.execute(statement)
    await conn.execute(
        "INSERT OR IGNORE INTO graph_meta (key, value) VALUES ('schema_version', ?)",
        (str(GRAPH_SCHEMA_VERSION),),
    )


async def _table_present(conn: Any, table: str) -> bool:
    """Check one table name using a bound value, without interpolating input."""
    async with conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)) as cursor:
        return await cursor.fetchone() is not None


async def _migrate_table(conn: Any, table_id: str, body: str, spec: ConnectionSpec) -> bool:
    """Rewrite one legacy table page's identity references; return whether its metadata is complete."""
    migrated, complete, qualified = _migrate_page_body(body, table_id, spec.connection_id)
    node_id: str | None = None
    if qualified is not None:
        node_id = encode_table_id(
            TableRef(
                connection_id=spec.connection_id,
                driver=spec.driver,
                database=spec.database,
                schema_name=qualified[0],
                table=qualified[1],
            )
        )
        await conn.execute("UPDATE pages SET node_id = ? WHERE concept_id = ?", (node_id, table_id))
    if migrated != body:
        await conn.execute(
            "UPDATE pages SET body = ?, updated_at = datetime('now') WHERE concept_id = ?",
            (migrated, table_id),
        )
    # Cached vectors may encode removed samples or the old identity.
    await conn.execute("DELETE FROM embeddings WHERE concept_id = ?", (table_id,))
    marks = ",".join("?" for _ in _SAMPLE_KEYS)
    await conn.execute(
        f"DELETE FROM page_attrs WHERE concept_id = ? AND lower(key) IN ({marks})",  # noqa: S608
        (table_id, *sorted(_SAMPLE_KEYS)),
    )
    attrs = {"graph_migration": "metadata_only" if complete else "build_required"}
    if node_id is not None:
        attrs.update({"graph_node_id": node_id, "graph_connection_id": spec.connection_id})
    await conn.executemany(
        "INSERT OR REPLACE INTO page_attrs (concept_id, key, value) VALUES (?, ?, ?)",
        [(table_id, key, value) for key, value in attrs.items()],
    )
    return complete


def _without_samples(value: Any) -> Any:
    """Drop sample fields at any depth."""
    if isinstance(value, dict):
        return {key: _without_samples(item) for key, item in value.items() if key.casefold() not in _SAMPLE_KEYS}
    if isinstance(value, list):
        return [_without_samples(item) for item in value]
    return value


def _migrate_page_body(body: str, table_id: str, connection_id: str) -> tuple[str, bool, tuple[str, str] | None]:
    """Remove legacy samples and add provenance; also return the schema-qualified name when known."""
    prefix, separator, remainder = body.partition("\n\n")
    try:
        frontmatter = json.loads(prefix)
    except (TypeError, json.JSONDecodeError):
        return _SAMPLE_SECTION.sub("", body), False, None
    if not isinstance(frontmatter, dict):
        return _SAMPLE_SECTION.sub("", body), False, None
    schema, table = frontmatter.get("schema"), frontmatter.get("table")
    qualified = (schema, table) if isinstance(schema, str) and isinstance(table, str) and schema and table else None
    try:
        completeness = int(frontmatter.get("completeness", 0))
    except (TypeError, ValueError):
        completeness = 0
    frontmatter = _without_samples(frontmatter)
    frontmatter["graph_build_required"] = True
    frontmatter["graph_connection_id"] = connection_id
    frontmatter["graph_legacy_id"] = table_id
    rendered = json.dumps(frontmatter, sort_keys=True)
    if separator:
        rendered += separator + _SAMPLE_SECTION.sub("", remainder)
    return rendered, qualified is not None and completeness >= 3, qualified
