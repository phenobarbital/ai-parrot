"""SchemaStore — SQLiteWikiStore specialisation for schema.db with columns."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

import aiosqlite

from parrot.knowledge.wiki.schema.graph_models import GraphError, GraphSnapshot, RefreshReport
from parrot.knowledge.wiki.schema.ids import schema_concept_id, source_concept_id
from parrot.knowledge.wiki.schema.models import ColumnRecord
from parrot.knowledge.wiki.schema.render import render_schema_page
from parrot.knowledge.wiki.store import SQLitePragmaPolicy
from parrot.knowledge.wiki.store import SQLiteWikiStore, WikiPageRecord

COLUMNS_DDL = """
CREATE TABLE IF NOT EXISTS columns (
    table_id TEXT NOT NULL, ordinal INTEGER NOT NULL, name TEXT NOT NULL, data_type TEXT NOT NULL,
    nullable INTEGER NOT NULL DEFAULT 1, dflt TEXT, comment TEXT, is_primary_key INTEGER NOT NULL DEFAULT 0,
    fk_target TEXT, PRIMARY KEY (table_id, name));
CREATE INDEX IF NOT EXISTS idx_columns_name ON columns(name);
CREATE INDEX IF NOT EXISTS idx_columns_fk ON columns(fk_target);
"""

GRAPH_SCHEMA_VERSION = 1
GRAPH_DDL = """
CREATE TABLE IF NOT EXISTS graph_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS graph_connections (
    connection_id TEXT PRIMARY KEY,
    generation INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    taxonomy_version TEXT NOT NULL,
    enrichment_digest TEXT NOT NULL,
    failed_objects TEXT NOT NULL,
    legacy_origin TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS graph_tables (
    connection_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (connection_id, node_id)
);
CREATE TABLE IF NOT EXISTS graph_relations (
    connection_id TEXT NOT NULL,
    relation_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (connection_id, relation_id)
);
CREATE TABLE IF NOT EXISTS graph_categories (
    connection_id TEXT NOT NULL,
    category_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (connection_id, category_id)
);
CREATE TABLE IF NOT EXISTS graph_communities (
    connection_id TEXT NOT NULL,
    community_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (connection_id, community_id)
);
CREATE INDEX IF NOT EXISTS idx_graph_tables_position ON graph_tables(connection_id, position);
CREATE INDEX IF NOT EXISTS idx_graph_relations_position ON graph_relations(connection_id, position);
CREATE INDEX IF NOT EXISTS idx_graph_categories_position ON graph_categories(connection_id, position);
CREATE INDEX IF NOT EXISTS idx_graph_communities_position ON graph_communities(connection_id, position);
"""


def _page_content(body: str) -> tuple[dict[str, Any], str]:
    """Extract the JSON frontmatter and DDL section from a rendered page."""
    frontmatter_text, _, remainder = body.partition("\n\n## DDL\n\n")
    ddl, _, _ = remainder.partition("\n\n## Columns\n")
    return json.loads(frontmatter_text), ddl


def _page_source(page: dict[str, Any]) -> str:
    """Read the ``source`` frontmatter key from a stored table page.

    Args:
        page: Stored table-page mapping including its rendered body.

    Returns:
        The source marker, or ``"unknown"`` if it is absent or malformed.
    """
    try:
        frontmatter, _ = _page_content(str(page.get("body", "")))
    except (json.JSONDecodeError, TypeError):
        return "unknown"
    return str(frontmatter.get("source", "unknown"))


class SchemaStore(SQLiteWikiStore):
    """SQLiteWikiStore specialisation for schema.db with a columns side table."""

    COLUMNS_DDL = COLUMNS_DDL

    def __init__(
        self,
        db_path: str | Path,
        wiki_name: str = "schema",
        *,
        read_only: bool = False,
        sqlite_policy: Optional[SQLitePragmaPolicy] = None,
        persistent_writer: bool = False,
    ) -> None:
        """Initialize a schema store."""
        super().__init__(
            db_path=db_path,
            wiki_name=wiki_name,
            read_only=read_only,
            sqlite_policy=sqlite_policy,
            persistent_writer=persistent_writer,
        )

    async def _ensure_columns_table(self, conn: aiosqlite.Connection) -> None:
        """Create the columns side table lazily."""
        for statement in COLUMNS_DDL.split(";"):
            if statement.strip():
                await conn.execute(statement)

    async def initialize_graph(self) -> None:
        """Initialize the versioned graph extension without changing wiki user_version."""
        self._assert_writable()
        async with self._write("initialize_graph") as conn:
            for statement in GRAPH_DDL.split(";"):
                if statement.strip():
                    await conn.execute(statement)
            await conn.execute(
                "INSERT OR IGNORE INTO graph_meta (key, value) VALUES ('schema_version', ?)",
                (str(GRAPH_SCHEMA_VERSION),),
            )
            cursor = await conn.execute("SELECT value FROM graph_meta WHERE key = 'schema_version'")
            row = await cursor.fetchone()
            if row is None or row["value"] != str(GRAPH_SCHEMA_VERSION):
                raise GraphError(
                    "invalid_config",
                    "Unsupported graph storage schema version.",
                    details={"supported_version": str(GRAPH_SCHEMA_VERSION)},
                )

    async def read_graph(self, connection_id: str) -> GraphSnapshot:
        """Read every component of one graph revision in a pinned transaction."""
        async with self._read() as conn:
            if not await self._graph_schema_present_conn(conn):
                raise GraphError("graph_not_built", "Graph storage has not been initialized.")
            await conn.execute("BEGIN")
            try:
                cursor = await conn.execute(
                    "SELECT generation, revision, taxonomy_version, enrichment_digest, failed_objects "
                    "FROM graph_connections WHERE connection_id = ?",
                    (connection_id,),
                )
                header = await cursor.fetchone()
                if header is None or header["revision"] == 0:
                    # Revision 0 is a migrated placeholder: ownership without any live build.
                    raise GraphError("graph_not_built", "Graph snapshot is not available.")
                payloads: dict[str, list[dict[str, Any]]] = {}
                for table in ("tables", "relations", "categories", "communities"):
                    cursor = await conn.execute(
                        f"SELECT payload FROM graph_{table} WHERE connection_id = ? ORDER BY position",
                        (connection_id,),
                    )
                    payloads[table] = [json.loads(row["payload"]) for row in await cursor.fetchall()]
                snapshot = GraphSnapshot.model_validate(
                    {
                        "connection_id": connection_id,
                        "generation": header["generation"],
                        "revision": header["revision"],
                        "tables": payloads["tables"],
                        "relations": payloads["relations"],
                        "categories": payloads["categories"],
                        "communities": payloads["communities"],
                        "taxonomy_version": header["taxonomy_version"],
                        "enrichment_digest": header["enrichment_digest"],
                        "failed_objects": json.loads(header["failed_objects"]),
                    }
                )
            except BaseException:
                await conn.execute("ROLLBACK")
                raise
            await conn.execute("COMMIT")
            return snapshot

    async def publish_graph(
        self, snapshot: GraphSnapshot, *, expected_revision: int, legacy_origin: str | None = None
    ) -> RefreshReport:
        """Publish a graph snapshot, its legacy projections, and its revision atomically.

        Args:
            snapshot: Complete next graph revision to publish.
            expected_revision: Current revision expected by the caller.
            legacy_origin: Legacy origin the connection replaces. On the first publication it defaults to the
                connection id, is checked for unmigrated legacy pages and recorded; afterwards it must match the
                recorded origin, and None keeps it.

        Raises:
            GraphError: If the revision conflicts, graph storage is absent, migration is required, or the legacy
                origin configuration is invalid.
        """
        if snapshot.revision != expected_revision + 1:
            raise GraphError(
                "revision_conflict",
                "Graph snapshot does not contain the next expected revision.",
                details={"expected_revision": str(expected_revision)},
            )

        graph_rows = self._serialize_graph_rows(snapshot)
        new_table_payloads = {node_id: payload for node_id, _position, payload in graph_rows["tables"]}
        async with self._write("publish_graph") as conn:
            if not await self._graph_schema_present_conn(conn):
                raise GraphError("graph_not_built", "Graph storage has not been initialized.")
            cursor = await conn.execute(
                "SELECT revision, legacy_origin FROM graph_connections WHERE connection_id = ?",
                (snapshot.connection_id,),
            )
            current = await cursor.fetchone()
            current_revision = int(current["revision"]) if current is not None else 0
            if current_revision != expected_revision:
                raise GraphError(
                    "revision_conflict",
                    "Graph revision changed before publication.",
                    details={"expected_revision": str(expected_revision), "current_revision": str(current_revision)},
                )

            cursor = await conn.execute(
                "SELECT node_id, payload FROM graph_tables WHERE connection_id = ?",
                (snapshot.connection_id,),
            )
            old_table_payloads = {row["node_id"]: row["payload"] for row in await cursor.fetchall()}
            if current is None:
                origin = legacy_origin or snapshot.connection_id
                cursor = await conn.execute(
                    "SELECT 1 FROM graph_connections WHERE legacy_origin = ? LIMIT 1", (origin,)
                )
                if await cursor.fetchone() is not None:
                    raise GraphError("invalid_config", "Another graph connection already owns this legacy origin.")
                cursor = await conn.execute(
                    "SELECT 1 FROM pages WHERE source_id = ? LIMIT 1", (f"schema:{origin}",)
                )
                if await cursor.fetchone() is not None:
                    raise GraphError(
                        "migration_required",
                        "Legacy schema metadata exists for this origin; run migrate_schema_graph first.",
                    )
            elif legacy_origin is not None and legacy_origin != current["legacy_origin"]:
                raise GraphError("invalid_config", "The legacy origin of a published connection cannot change.")
            old_legacy_origin = current["legacy_origin"] if current is not None else origin
            await conn.execute(
                "INSERT INTO graph_connections "
                "(connection_id, generation, revision, taxonomy_version, enrichment_digest, "
                "failed_objects, legacy_origin) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(connection_id) DO UPDATE SET generation=excluded.generation, revision=excluded.revision, "
                "taxonomy_version=excluded.taxonomy_version, enrichment_digest=excluded.enrichment_digest, "
                "failed_objects=excluded.failed_objects",
                (
                    snapshot.connection_id,
                    snapshot.generation,
                    snapshot.revision,
                    snapshot.taxonomy_version,
                    snapshot.enrichment_digest,
                    json.dumps(snapshot.failed_objects, sort_keys=True),
                    old_legacy_origin,
                ),
            )
            await self._replace_graph_rows_conn(conn, snapshot.connection_id, graph_rows)

            source_id = f"schema:{old_legacy_origin}"
            cursor = await conn.execute(
                "SELECT concept_id FROM pages WHERE source_id = ? AND category = 'table'",
                (source_id,),
            )
            old_table_ids = {row["concept_id"] for row in await cursor.fetchall()}
            pages, columns, edges = self._graph_projection(snapshot, old_legacy_origin)
            keep: set[str] = set()
            async with conn.execute(
                "SELECT 1 FROM pages WHERE concept_id = ?", (source_concept_id(old_legacy_origin),)
            ) as cur:
                if await cur.fetchone() is not None:
                    keep.add(source_concept_id(old_legacy_origin))
            if not keep:
                pages.append(
                    WikiPageRecord(
                        concept_id=source_concept_id(old_legacy_origin),
                        title=old_legacy_origin,
                        category="source",
                        source_id=source_id,
                        origin="ingest",
                    )
                )
            await self._carry_authored_attrs_conn(conn, pages)
            projection = await self._replace_source_slice_conn(conn, source_id, pages, edges, keep=keep)
            projection["columns_written"] = await self._replace_columns_conn(
                conn,
                columns,
                old_table_ids | {page.concept_id for page in pages},
            )

        old_ids = set(old_table_payloads)
        new_ids = set(new_table_payloads)
        created = tuple(sorted(new_ids - old_ids))
        removed = tuple(sorted(old_ids - new_ids))
        updated = tuple(
            sorted(
                node_id for node_id in old_ids & new_ids if old_table_payloads[node_id] != new_table_payloads[node_id]
            )
        )
        unchanged = tuple(sorted((old_ids & new_ids) - set(updated)))
        return RefreshReport(
            connection_id=snapshot.connection_id,
            old_revision=current_revision,
            new_revision=snapshot.revision,
            created=created,
            updated=updated,
            removed=removed,
            unchanged=unchanged,
            failures=snapshot.failed_objects,
            enrichment_pending=tuple(
                sorted(table.node_id for table in snapshot.tables if table.enrichment_state == "enrichment_pending")
            ),
        )

    async def _carry_authored_attrs_conn(self, conn: aiosqlite.Connection, pages: list[WikiPageRecord]) -> None:
        """Keep attributes the graph projection does not own on pages that survive republication."""
        if not await self._attrs_table_present(conn):
            return
        for page in pages:
            async with conn.execute(
                "SELECT key, value FROM page_attrs WHERE concept_id = ?", (page.concept_id,)
            ) as cur:
                for row in await cur.fetchall():
                    if not row["key"].startswith("graph_"):
                        page.attrs.setdefault(row["key"], row["value"])

    async def assert_legacy_write_allowed(self, origin: str) -> None:
        """Reject legacy writes for an origin already managed by the graph plane."""
        async with self._read() as conn:
            await self._assert_legacy_write_allowed_conn(conn, origin)

    async def _graph_schema_present_conn(self, conn: aiosqlite.Connection) -> bool:
        """Return whether the graph extension tables exist on this connection."""
        cursor = await conn.execute(
            "SELECT COUNT(*) AS count FROM sqlite_master WHERE type = 'table' "
            "AND name IN ('graph_meta', 'graph_connections', 'graph_tables', 'graph_relations', "
            "'graph_categories', 'graph_communities')"
        )
        row = await cursor.fetchone()
        return row is not None and row["count"] == 6

    async def _assert_legacy_write_allowed_conn(self, conn: aiosqlite.Connection, origin: str) -> None:
        """Perform the definitive legacy-write guard inside the caller's transaction."""
        if not await self._graph_schema_present_conn(conn):
            return
        cursor = await conn.execute(
            "SELECT 1 FROM graph_connections WHERE legacy_origin = ? LIMIT 1",
            (origin,),
        )
        if await cursor.fetchone() is not None:
            raise GraphError("graph_managed_origin", "Legacy writes are disabled for this graph-managed origin.")

    @staticmethod
    def _serialize_graph_rows(snapshot: GraphSnapshot) -> dict[str, list[tuple[str, int, str]]]:
        """Validate and serialize every graph payload before opening a write transaction."""
        validated = GraphSnapshot.model_validate(snapshot.model_dump(mode="python"))
        return {
            "tables": [
                (item.node_id, position, item.model_dump_json()) for position, item in enumerate(validated.tables)
            ],
            "relations": [
                (item.relation_id, position, item.model_dump_json())
                for position, item in enumerate(validated.relations)
            ],
            "categories": [
                (item.category_id, position, item.model_dump_json())
                for position, item in enumerate(validated.categories)
            ],
            "communities": [
                (item.community_id, position, item.model_dump_json())
                for position, item in enumerate(validated.communities)
            ],
        }

    async def _replace_graph_rows_conn(
        self,
        conn: aiosqlite.Connection,
        connection_id: str,
        rows: dict[str, list[tuple[str, int, str]]],
    ) -> None:
        """Replace all authoritative graph rows for a connection in the current transaction."""
        identifiers = {
            "tables": "node_id",
            "relations": "relation_id",
            "categories": "category_id",
            "communities": "community_id",
        }
        for table, identifier in identifiers.items():
            await conn.execute(f"DELETE FROM graph_{table} WHERE connection_id = ?", (connection_id,))
            if rows[table]:
                await conn.executemany(
                    f"INSERT INTO graph_{table} (connection_id, {identifier}, position, payload) VALUES (?, ?, ?, ?)",
                    [(connection_id, item_id, position, payload) for item_id, position, payload in rows[table]],
                )

    @staticmethod
    def _legacy_table_id(origin: str, schema: str, table: str) -> str | None:
        """Return a legacy table ID only when the old grammar round-trips exactly."""
        if not origin or "/" in origin or not schema or "." in schema or not table:
            return None
        candidate = f"table:{origin}/{schema}.{table}"
        remainder = candidate.removeprefix("table:")
        parsed_origin, separator, qualified = remainder.partition("/")
        parsed_schema, dot, parsed_table = qualified.partition(".")
        if not separator or not dot or (parsed_origin, parsed_schema, parsed_table) != (origin, schema, table):
            return None
        return candidate

    def _graph_projection(
        self, snapshot: GraphSnapshot, origin: str
    ) -> tuple[list[WikiPageRecord], list[ColumnRecord], list[tuple[str, str, str]]]:
        """Build deterministic compatible wiki projections under the connection's legacy alias."""
        candidates = {
            table.node_id: self._legacy_table_id(origin, table.ref.schema_name, table.ref.table)
            for table in snapshot.tables
        }
        counts: dict[str, int] = {}
        for candidate in candidates.values():
            if candidate is not None:
                counts[candidate] = counts.get(candidate, 0) + 1
        legacy_ids = {
            node_id: candidate
            for node_id, candidate in candidates.items()
            if candidate is not None and counts[candidate] == 1
        }
        legacy_by_ref = {
            table.ref: legacy_ids[table.node_id] for table in snapshot.tables if table.node_id in legacy_ids
        }

        fk_targets: dict[tuple[Any, tuple[str, ...]], str] = {}
        edges: list[tuple[str, str, str]] = []
        for relation in snapshot.relations:
            source_id = legacy_by_ref.get(relation.source)
            target_id = legacy_by_ref.get(relation.target)
            if relation.state != "eligible" or source_id is None or target_id is None:
                continue
            edges.append((source_id, target_id, "references"))
            if "." in relation.target.table:
                continue
            for source_column, target_column in relation.column_pairs:
                if len(source_column.path) == 1 and len(target_column.path) == 1 and "." not in target_column.path[0]:
                    key = (source_column.table, source_column.path)
                    target = f"{target_id}.{target_column.path[0]}"
                    if key not in fk_targets:
                        fk_targets[key] = target
                    elif fk_targets[key] != target:
                        fk_targets.pop(key)

        category_labels = {category.category_id: category.label for category in snapshot.categories}
        communities_by_node: dict[str, list[str]] = {}
        for community in snapshot.communities:
            for member_id in community.member_ids:
                communities_by_node.setdefault(member_id, []).append(community.description)

        pages: list[WikiPageRecord] = []
        columns: list[ColumnRecord] = []
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for table in snapshot.tables:
            table_id = legacy_ids.get(table.node_id)
            if table_id is None:
                continue
            table_columns = [column for column in table.columns if len(column.ref.path) == 1]
            columns.extend(
                ColumnRecord(
                    table_id=table_id,
                    ordinal=column.ordinal,
                    name=column.ref.path[0],
                    data_type=column.data_type,
                    nullable=column.nullable,
                    default=column.default,
                    comment=column.comment,
                    is_primary_key=column.ref in table.primary_keys,
                    fk_target=fk_targets.get((column.ref.table, column.ref.path)),
                )
                for column in table_columns
            )
            labels = [
                category_labels[category_id] for category_id in table.category_ids if category_id in category_labels
            ]
            frontmatter = {
                "origin": origin,
                "dialect": "postgres" if table.ref.driver == "pg" else table.ref.driver,
                "schema": table.ref.schema_name,
                "table": table.ref.table,
                "table_type": table.object_kind,
                "completeness": 3,
                "source": "graph",
                "introspected_at": now,
                "content_hash": table.structural_hash,
                "row_count": None,
                "graph_node_id": table.node_id,
                "graph_revision": snapshot.revision,
            }
            column_rows = ["| Name | Type | Nullable | Comment |", "| --- | --- | --- | --- |"]
            column_rows.extend(
                f"| {column.ref.path[0]} | {column.data_type} | {column.nullable} | {column.comment or ''} |"
                for column in table_columns
            )
            column_text = "\n".join(column_rows)
            community_text = "\n".join(communities_by_node.get(table.node_id, []))
            body = "\n\n".join(
                [
                    json.dumps(frontmatter, sort_keys=True),
                    "## DDL\n\n",
                    f"## Columns\n\n{column_text}",
                    f"## Categories\n\n{', '.join(labels)}",
                    f"## Communities\n\n{community_text}",
                ]
            )
            pages.append(
                WikiPageRecord(
                    concept_id=table_id,
                    node_id=table.node_id,
                    title=f"{table.ref.schema_name}.{table.ref.table}",
                    category="table",
                    summary=table.description or table.comment or "",
                    body=body,
                    source_id=f"schema:{origin}",
                    origin="ingest",
                    content_hash=table.structural_hash,
                    attrs={"graph_node_id": table.node_id, "graph_connection_id": snapshot.connection_id},
                )
            )
            edges.append((schema_concept_id(origin, table.ref.schema_name), table_id, "contains"))
        schema_tables: dict[str, list[str]] = {}
        for table in snapshot.tables:
            if table.node_id in legacy_ids:
                schema_tables.setdefault(table.ref.schema_name, []).append(legacy_ids[table.node_id])
        for schema, table_ids in sorted(schema_tables.items()):
            pages.append(render_schema_page(origin, schema, table_ids))
            edges.append((source_concept_id(origin), schema_concept_id(origin, schema), "contains"))
        return pages, columns, edges

    @staticmethod
    def _column_from_row(row: aiosqlite.Row) -> ColumnRecord:
        """Build a column record from a side-table row."""
        return ColumnRecord(
            table_id=row["table_id"],
            ordinal=row["ordinal"],
            name=row["name"],
            data_type=row["data_type"],
            nullable=bool(row["nullable"]),
            default=row["dflt"],
            comment=row["comment"],
            is_primary_key=bool(row["is_primary_key"]),
            fk_target=row["fk_target"],
        )

    async def _replace_columns_conn(
        self,
        conn: aiosqlite.Connection,
        columns: list[ColumnRecord],
        table_ids: set[str],
    ) -> int:
        """Replace all column rows for the supplied table ids."""
        await self._ensure_columns_table(conn)
        for table_id in table_ids:
            await conn.execute("DELETE FROM columns WHERE table_id = ?", (table_id,))
        rows = [
            (
                column.table_id,
                column.ordinal,
                column.name,
                column.data_type,
                int(column.nullable),
                column.default,
                column.comment,
                int(column.is_primary_key),
                column.fk_target,
            )
            for column in columns
        ]
        if rows:
            await conn.executemany("INSERT INTO columns VALUES (?,?,?,?,?,?,?,?,?)", rows)
        return len(rows)

    async def upsert_columns(self, columns: list[ColumnRecord]) -> int:
        """Replace all rows of each table id present in ``columns``."""
        self._assert_writable()
        async with self._write("upsert_columns") as conn:
            return await self._replace_columns_conn(conn, columns, {column.table_id for column in columns})

    async def columns_for(self, table_id: str) -> list[ColumnRecord]:
        """Return columns for one table ordered by ordinal."""
        async with self._read() as conn:
            async with conn.execute(
                "SELECT * FROM columns WHERE table_id = ? ORDER BY ordinal",
                (table_id,),
            ) as cur:
                return [self._column_from_row(row) for row in await cur.fetchall()]

    async def find_columns(
        self,
        name: Optional[str] = None,
        fk_target_prefix: Optional[str] = None,
        limit: int = 50,
    ) -> list[ColumnRecord]:
        """Find columns by name substring and/or foreign-key target prefix."""
        clauses: list[str] = []
        params: list[Any] = []
        if name is not None:
            clauses.append("name LIKE ?")
            params.append(f"%{name}%")
        if fk_target_prefix is not None:
            clauses.append("fk_target LIKE ?")
            params.append(f"{fk_target_prefix}%")
        sql = "SELECT * FROM columns"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY table_id, ordinal LIMIT ?"
        params.append(limit)
        async with self._read() as conn:
            async with conn.execute(sql, params) as cur:
                return [self._column_from_row(row) for row in await cur.fetchall()]

    async def _replace_source_slice_conn(
        self,
        conn: aiosqlite.Connection,
        source_id: str,
        pages: list[WikiPageRecord],
        edges: list[tuple[str, str, str]],
        *,
        keep: set[str] | None = None,
    ) -> dict[str, int]:
        """Replace a page slice using an existing transaction, leaving ``keep`` pages untouched."""
        kept = keep or set()
        new_ids = {page.concept_id for page in pages} | kept
        async with conn.execute("SELECT concept_id FROM pages WHERE source_id = ?", (source_id,)) as cur:
            old_ids = [row["concept_id"] for row in await cur.fetchall() if row["concept_id"] not in kept]

        preserved: list[tuple[str, str, str, str]] = []
        if old_ids:
            old_set = set(old_ids)
            placeholders = ",".join("?" for _ in old_ids)
            async with conn.execute(
                "SELECT src, dst, rel, provenance FROM edges WHERE dst IN ("
                + placeholders
                + ") OR src IN ("
                + placeholders
                + ")",
                [*old_ids, *old_ids],
            ) as cur:
                preserved = [
                    (row["src"], row["dst"], row["rel"], row["provenance"])
                    for row in await cur.fetchall()
                    # Foreign pages keep pointing at survivors; authored edges survive in both directions.
                    if (row["src"] not in old_set and row["dst"] in new_ids)
                    or (
                        row["provenance"] == "asserted"
                        and row["src"] in new_ids
                        and (row["dst"] not in old_set or row["dst"] in new_ids)
                    )
                ]
            await conn.executemany("DELETE FROM embeddings WHERE concept_id = ?", [(cid,) for cid in old_ids])
            await conn.executemany("DELETE FROM edges WHERE src = ? OR dst = ?", [(cid, cid) for cid in old_ids])
            if await self._attrs_table_present(conn):
                await conn.executemany("DELETE FROM page_attrs WHERE concept_id = ?", [(cid,) for cid in old_ids])
            await conn.executemany("DELETE FROM pages WHERE concept_id = ?", [(cid,) for cid in old_ids])

        await conn.execute("DELETE FROM symbols WHERE source_id = ?", (source_id,))
        await self._upsert_pages_conn(conn, pages)
        await self._insert_edges_conn(conn, edges)
        if preserved:
            await self._insert_edges_conn(conn, preserved)
        return {"pages_deleted": len(old_ids), "pages_written": len(pages), "edges_written": len(edges)}

    async def replace_schema_slice(
        self,
        origin: str,
        pages: list[WikiPageRecord],
        columns: list[ColumnRecord],
        edges: list[tuple[str, str, str, str]],
    ) -> dict[str, Any]:
        """Replace schema pages, edges, and columns atomically."""
        self._assert_writable()
        new_table_ids = {page.concept_id for page in pages if page.category == "table"}
        normalized_edges = [(src, dst, rel) for src, dst, rel, _provenance in edges]
        async with self._write("replace_schema_slice") as conn:
            await self._assert_legacy_write_allowed_conn(conn, origin)
            await self._ensure_columns_table(conn)
            async with conn.execute(
                "SELECT concept_id FROM pages WHERE source_id = ? AND category = 'table'",
                (f"schema:{origin}",),
            ) as cur:
                old_table_ids = {row["concept_id"] for row in await cur.fetchall()}
            report = await self._replace_source_slice_conn(
                conn,
                f"schema:{origin}",
                pages,
                normalized_edges,
            )
            report["columns_written"] = await self._replace_columns_conn(
                conn,
                columns,
                old_table_ids | new_table_ids,
            )
        return report

    async def fold_ddl_table(
        self,
        page: WikiPageRecord,
        columns: list[ColumnRecord],
        edges: list[tuple[str, str, str, str]],
        *,
        changed_only: bool = False,
    ) -> Literal["created", "updated", "unchanged"]:
        """Fold one DDL-derived table page, never overwriting a live page.

        The existing-page check and the resulting write share one immediate
        transaction, so a concurrent live sync cannot commit in between and
        then be overwritten by DDL facts.

        Args:
            page: Rendered DDL table page.
            columns: Column rows for the table.
            edges: ``(src, dst, rel, provenance)`` edges rendered with the page.
            changed_only: Skip the write when the stored content hash matches.

        Returns:
            ``"unchanged"`` when a live page was kept (only ``defined_in`` edges
            are added) or the content hash matched under ``changed_only``;
            otherwise ``"created"`` or ``"updated"``.
        """
        self._assert_writable()
        normalized_edges = [(src, dst, rel) for src, dst, rel, _provenance in edges]
        async with self._write("fold_ddl_table") as conn:
            origin = self._legacy_origin_from_page(page)
            await self._assert_legacy_write_allowed_conn(conn, origin)
            async with conn.execute(
                "SELECT body, content_hash FROM pages WHERE concept_id = ? LIMIT 1",
                (page.concept_id,),
            ) as cur:
                row = await cur.fetchone()
            existing = dict(row) if row is not None else None
            if existing is not None and _page_source(existing) != "ddl":
                await self._insert_edges_conn(conn, [edge for edge in normalized_edges if edge[2] == "defined_in"])
                return "unchanged"
            if changed_only and existing is not None and existing.get("content_hash") == page.content_hash:
                return "unchanged"
            await self._ensure_columns_table(conn)
            await self._upsert_pages_conn(conn, [page])
            await self._replace_columns_conn(conn, columns, {page.concept_id})
            await self._insert_edges_conn(conn, normalized_edges)
        return "updated" if existing is not None else "created"

    async def _upsert_schema_slice(
        self,
        origin: str,
        pages: list[WikiPageRecord],
        columns: list[ColumnRecord],
        edges: list[tuple[str, str, str, str]],
    ) -> None:
        """Upsert a legacy schema slice atomically after a transaction-local graph guard."""
        self._assert_writable()
        normalized_edges = [(src, dst, rel) for src, dst, rel, _provenance in edges]
        table_ids = {page.concept_id for page in pages if page.category == "table"}
        async with self._write("upsert_schema_slice") as conn:
            await self._assert_legacy_write_allowed_conn(conn, origin)
            await self._ensure_columns_table(conn)
            await self._upsert_pages_conn(conn, pages)
            await self._replace_columns_conn(conn, columns, table_ids)
            await self._insert_edges_conn(conn, normalized_edges)

    @staticmethod
    def _legacy_origin_from_page(page: WikiPageRecord) -> str:
        """Extract the legacy origin, preferring the page's source slice over its concept id."""
        if page.source_id and page.source_id.startswith("schema:"):
            return page.source_id.removeprefix("schema:")
        remainder = page.concept_id.removeprefix("table:")
        origin, separator, _qualified = remainder.partition("/")
        if not page.concept_id.startswith("table:") or not separator or not origin:
            raise ValueError("DDL page does not use the legacy table identity grammar.")
        return origin
