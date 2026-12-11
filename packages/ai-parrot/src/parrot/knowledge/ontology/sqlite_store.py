"""Tenant-isolated SQLite ontology instance graph.

Concrete ``GraphDocumentStore`` + ``OntologyTraversalStore`` backend that
keeps every tenant's instance graph in one SQLite file per tenant under a
configured root directory. Documents and edges are stored as JSON payloads
in ``_documents`` / ``_edges`` and exposed through the active-only views
``documents`` / ``edges`` that dynamic queries are validated against.

Design rules (FEAT-998 M1):
    - One file per tenant: ``<root>/<sha256(tenant_id UTF-8)>.sqlite``.
    - No connections at import or construction time; every operation opens
      its own ``aiosqlite`` connection (WAL, ``foreign_keys=ON``,
      ``busy_timeout=5000``) and always closes it.
    - Write batches run in a single transaction and roll back on any error
      or cancellation.
    - Dynamic queries are read-only: AST-validated, executed on a
      read-only, query-only connection with a 2s progress-handler deadline
      and a 1000-row cap.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, ClassVar

import aiosqlite

from parrot.knowledge.ontology.contracts import (
    DynamicQuery,
    ExternalEndpointEdgeStore,
    GraphDocumentStore,
    OntologyTraversalStore,
    UpsertResult,
)
from parrot.knowledge.ontology.exceptions import (
    QueryDialectMismatch,
    QueryValidationError,
    TraversalPatternUnavailable,
)
from parrot.knowledge.ontology.schema import TenantContext, TraversalPattern
from parrot.knowledge.ontology.sqlite_validation import validate_sqlite_query

#: Plain identifiers only — collection names, field names and bind names are
#: interpolated into SQL text, so they must never carry SQL syntax.
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

#: Schema version written into ``_metadata``; unknown versions are rejected.
SCHEMA_VERSION = "1"

#: Reserved metadata keys that must survive JSON merge/replace round-trips.
_RESERVED_KEYS = ("_id", "_key", "_active", "_from", "_to")

#: Read-only execution limits for dynamic queries and patterns.
_QUERY_ROW_LIMIT = 1000
_QUERY_TIMEOUT_SECONDS = 2.0

_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS _metadata (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS _collections (
        name TEXT PRIMARY KEY,
        type TEXT NOT NULL CHECK (type IN ('document', 'edge'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS _documents (
        _id TEXT PRIMARY KEY,
        collection TEXT NOT NULL,
        _key TEXT NOT NULL,
        _active INTEGER NOT NULL DEFAULT 1,
        document TEXT NOT NULL,
        UNIQUE (collection, _key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS _edges (
        _id TEXT PRIMARY KEY,
        collection TEXT NOT NULL,
        _key TEXT NOT NULL,
        _from TEXT NOT NULL,
        _to TEXT NOT NULL,
        kind TEXT NOT NULL,
        _active INTEGER NOT NULL DEFAULT 1,
        document TEXT NOT NULL,
        UNIQUE (collection, _from, _to, kind)
    )
    """,
    """
    CREATE VIEW IF NOT EXISTS documents AS
        SELECT _id, collection, _key, _active, document
        FROM _documents
        WHERE _active = 1
    """,
    """
    CREATE VIEW IF NOT EXISTS edges AS
        SELECT _id, collection, _key, _from, _to, kind, _active, document
        FROM _edges
        WHERE _active = 1
    """,
)


def _validate_identifier(name: str, context: str) -> str:
    """Return ``name`` when it is a plain SQL identifier, else raise.

    Args:
        name: Candidate identifier (collection, field, or bind name).
        context: Human-readable location used in the error message.

    Returns:
        The validated identifier.

    Raises:
        ValueError: If the name is not a plain ``[A-Za-z_][A-Za-z0-9_]*``.
    """
    if not isinstance(name, str) or not _IDENTIFIER.match(name):
        raise ValueError(f"{context} {name!r} is not a plain identifier")
    return name


def _validate_limit(limit: int, context: str) -> int:
    """Return ``limit`` as a positive integer, else raise.

    Args:
        limit: Candidate row limit.
        context: Human-readable location used in the error message.

    Returns:
        The validated limit.

    Raises:
        ValueError: If the limit is not a positive integer.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError(f"{context} must be a positive integer, got {limit!r}")
    return limit


def _json_ready(value: Any) -> Any:
    """Convert ``value`` into a JSON-compatible structure.

    Args:
        value: Arbitrary document value.

    Returns:
        The value itself when JSON-serializable, otherwise a JSON round-trip
        of its string representation.
    """
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return json.loads(json.dumps(str(value)))
    return value


class TenantNotInitializedError(FileNotFoundError, ValueError):
    """The tenant's SQLite file does not exist; a ValueError for older callers, a FileNotFoundError for planes."""


class _QueryDeadline:
    """Progress-handler deadline that aborts long-running read queries.

    SQLite invokes the progress handler every few virtual-machine
    instructions; returning a non-zero value interrupts the running query
    with an "interrupted" operational error, which this store surfaces as
    ``QueryValidationError`` so no partial rows are returned.
    """

    def __init__(self, timeout_seconds: float) -> None:
        self._deadline = time.monotonic() + timeout_seconds

    def __call__(self) -> int:
        """Return non-zero once the deadline has passed."""
        return 1 if time.monotonic() >= self._deadline else 0


class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore, ExternalEndpointEdgeStore):
    """Async, transactional, tenant-isolated SQLite ontology graph store.

    Implements the full ``GraphDocumentStore`` and ``OntologyTraversalStore``
    contracts against one SQLite file per tenant. The store never touches
    ``ctx.arango_db`` and opens no connection at import or construction
    time — every public method opens (and always closes) its own
    ``aiosqlite`` connection.

    Args:
        root: Directory that holds the per-tenant SQLite files.
    """

    dialect: ClassVar[str] = "sqlite"

    def __init__(self, root: Path | str) -> None:
        """Store the file root; no connections are opened here."""
        self.logger = logging.getLogger(__name__)
        self._root = Path(root)

    # ── Path, connection, and transaction helpers ─────────────────────

    def _tenant_path(self, ctx: TenantContext) -> Path:
        """Resolve the tenant's database file inside the configured root.

        Args:
            ctx: Tenant context; only ``tenant_id`` is used.

        Returns:
            The resolved database path, guaranteed to live under ``root``.

        Raises:
            ValueError: If the tenant id is empty, the root or the resolved
                file is a symlink, or the path escapes the root.
        """
        tenant_id = ctx.tenant_id
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("tenant_id must be a non-empty string")
        root = self._root
        if root.is_symlink():
            raise ValueError(f"SQLite store root {root} must not be a symlink")
        digest = hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()
        path = root / f"{digest}.sqlite"
        if path.is_symlink():
            raise ValueError(f"Tenant database path {path} must not be a symlink")
        root_resolved = root.resolve()
        parent_resolved = path.parent.resolve()
        if parent_resolved != root_resolved and root_resolved not in parent_resolved.parents:
            raise ValueError(f"Tenant database path {path} escapes the store root")
        return path

    async def _connect(self, path: Path, *, readonly: bool = False) -> aiosqlite.Connection:
        """Open a configured connection to a tenant database file.

        Args:
            path: Tenant database path.
            readonly: Open the file read-only (dynamic query execution).

        Returns:
            An open ``aiosqlite`` connection with WAL (read-write mode),
            foreign keys, and a 5s busy timeout configured.
        """
        if readonly:
            uri = f"file:{path}?mode=ro"
            db = await aiosqlite.connect(uri, uri=True)
        else:
            db = await aiosqlite.connect(path)
        try:
            await db.execute("PRAGMA foreign_keys = ON")
            await db.execute("PRAGMA busy_timeout = 5000")
            if not readonly:
                await db.execute("PRAGMA journal_mode = WAL")
            if readonly:
                await db.execute("PRAGMA query_only = ON")
        except BaseException:
            await db.close()
            raise
        return db

    async def _read_metadata(self, db: aiosqlite.Connection) -> dict[str, str]:
        """Read the tenant metadata table when it exists.

        Args:
            db: Open connection.

        Returns:
            Metadata key/value pairs (empty when the file is uninitialized).
        """
        cursor = await db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name = '_metadata'")
        try:
            if await cursor.fetchone() is None:
                return {}
        finally:
            await cursor.close()
        cursor = await db.execute("SELECT key, value FROM _metadata")
        try:
            rows = await cursor.fetchall()
        finally:
            await cursor.close()
        return {str(key): str(value) for key, value in rows}

    async def _check_schema_version(self, db: aiosqlite.Connection) -> None:
        """Reject tenant files written by an unknown schema version.

        Args:
            db: Open connection.

        Raises:
            ValueError: If ``schema_version`` is present but unsupported.
        """
        metadata = await self._read_metadata(db)
        version = metadata.get("schema_version")
        if version is not None and version != SCHEMA_VERSION:
            raise ValueError(f"Unsupported ontology SQLite schema_version {version!r}")

    async def _require_initialized(self, ctx: TenantContext) -> Path:
        """Return the tenant path after verifying it was initialized.

        Args:
            ctx: Tenant context.

        Returns:
            The validated tenant database path.

        Raises:
            ValueError: If the tenant file is missing or has an unknown
                schema version.
        """
        path = self._tenant_path(ctx)
        if not path.exists():
            raise TenantNotInitializedError(f"Tenant {ctx.tenant_id!r} is not initialized in this SQLite store")
        db = await self._connect(path)
        try:
            await self._check_schema_version(db)
        finally:
            await db.close()
        return path

    async def _collection_kind(self, db: aiosqlite.Connection, name: str) -> str | None:
        """Return the registered kind (``document``/``edge``) of a collection.

        Args:
            db: Open connection.
            name: Collection name.

        Returns:
            The registered kind, or ``None`` when the collection is unknown.
        """
        cursor = await db.execute("SELECT type FROM _collections WHERE name = ?", (name,))
        try:
            row = await cursor.fetchone()
        finally:
            await cursor.close()
        return str(row[0]) if row is not None else None

    async def _require_collection(
        self,
        db: aiosqlite.Connection,
        name: str,
        *,
        kind: str | None = None,
    ) -> None:
        """Validate that a collection exists (optionally of a given kind).

        Args:
            db: Open connection.
            name: Collection name (must be a plain identifier).
            kind: Required kind when given.

        Raises:
            ValueError: If the name is invalid, unknown, or of the wrong kind.
        """
        _validate_identifier(name, "collection")
        registered = await self._collection_kind(db, name)
        if registered is None:
            raise ValueError(f"Unknown collection {name!r} for this tenant")
        if kind is not None and registered != kind:
            raise ValueError(f"Collection {name!r} is a {registered} collection, not {kind}")

    # ── Document (de)serialization ────────────────────────────────────

    @staticmethod
    def _prepare_document(doc: Mapping[str, Any]) -> dict[str, Any]:
        """Return a JSON-ready copy of a document with reserved keys stripped.

        Args:
            doc: Caller-provided document body.

        Returns:
            A copy without ``_id``/``_key``/``_active``/``_from``/``_to`` —
            those are owned by the store and re-attached on read.
        """
        return {key: _json_ready(value) for key, value in doc.items() if key not in _RESERVED_KEYS}

    @staticmethod
    def _decode_document(
        row: tuple[Any, ...],
        *,
        active: bool | None = None,
        edge: bool = False,
    ) -> dict[str, Any]:
        """Rebuild a stored document from its table row.

        Args:
            row: ``(_id, _key, document)`` or ``(_id, _key, _from, _to, kind, document)``.
            active: Value for ``_active`` (reads from the physical tables pass
                the stored flag; view reads pass ``True``).
            edge: Whether the row comes from the edge table.

        Returns:
            The decoded document with reserved keys restored.
        """
        if edge:
            doc_id, key, from_id, to_id, kind, payload = row
        else:
            doc_id, key, payload = row
            from_id = to_id = kind = None
        try:
            body = json.loads(payload)
        except (TypeError, ValueError):
            body = {}
        if not isinstance(body, dict):
            body = {}
        doc = dict(body)
        doc["_id"] = doc_id
        doc["_key"] = key
        doc["_active"] = bool(active) if active is not None else None
        if edge:
            doc["_from"] = from_id
            doc["_to"] = to_id
            doc["kind"] = kind
        return doc

    # ── Tenant lifecycle ──────────────────────────────────────────────

    async def initialize_tenant(self, ctx: TenantContext) -> None:
        """Create the tenant database schema idempotently.

        Creates the metadata/collection/document/edge tables and the
        active-only ``documents``/``edges`` views, then records the original
        metadata (tenant id and schema version). Existing tenants keep their
        original metadata; files with an unknown ``schema_version`` are
        rejected.

        Args:
            ctx: Tenant context; only ``tenant_id`` is used (never
                ``ctx.arango_db``).

        Raises:
            ValueError: On empty tenant ids, symlink paths, path escapes, or
                an unknown existing schema version.
        """
        path = self._tenant_path(ctx)
        path.parent.mkdir(parents=True, exist_ok=True)
        db = await self._connect(path)
        try:
            await self._check_schema_version(db)
            await db.execute("BEGIN IMMEDIATE")
            try:
                for statement in _SCHEMA_STATEMENTS:
                    await db.execute(statement)
                metadata = await self._read_metadata(db)
                if "schema_version" not in metadata:
                    await db.execute(
                        "INSERT INTO _metadata (key, value) VALUES (?, ?)",
                        ("schema_version", SCHEMA_VERSION),
                    )
                if "tenant_id" not in metadata:
                    await db.execute(
                        "INSERT INTO _metadata (key, value) VALUES (?, ?)",
                        ("tenant_id", ctx.tenant_id),
                    )
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
        finally:
            await db.close()

    async def ensure_collection(self, ctx: TenantContext, name: str, edge: bool = False) -> None:
        """Register a vertex or edge collection for the tenant (idempotent).

        Args:
            ctx: Tenant context.
            name: Collection name (plain identifier).
            edge: Register as an edge collection when ``True``.

        Raises:
            ValueError: If the name is invalid or already registered with a
                different kind — an existing collection is never converted.
        """
        _validate_identifier(name, "collection")
        path = await self._require_initialized(ctx)
        kind = "edge" if edge else "document"
        db = await self._connect(path)
        try:
            existing = await self._collection_kind(db, name)
            if existing is not None and existing != kind:
                raise ValueError(f"Collection {name!r} already exists as a {existing} collection")
            if existing is None:
                await db.execute("BEGIN IMMEDIATE")
                try:
                    await db.execute(
                        "INSERT INTO _collections (name, type) VALUES (?, ?)",
                        (name, kind),
                    )
                    await db.commit()
                except BaseException:
                    await db.rollback()
                    raise
        finally:
            await db.close()

    # ── Node CRUD ─────────────────────────────────────────────────────

    async def upsert_nodes(
        self,
        ctx: TenantContext,
        collection: str,
        nodes: list[dict[str, Any]],
        key_field: str,
    ) -> UpsertResult:
        """Upsert nodes into a vertex collection as one atomic batch.

        Existing rows are merged (new fields win) and reactivated; new rows
        are inserted with ``_key`` taken from ``key_field``. Any failure or
        cancellation rolls the whole batch back.

        Args:
            ctx: Tenant context.
            collection: Vertex collection name.
            nodes: Node documents; each must carry ``key_field``.
            key_field: Unique key attribute (plain identifier).

        Returns:
            Inserted/updated/unchanged counts.

        Raises:
            ValueError: On invalid identifiers, unknown collections, or a
                node missing its key — after a full rollback.
        """
        _validate_identifier(collection, "collection")
        _validate_identifier(key_field, "key_field")
        result = UpsertResult()
        if not nodes:
            return result
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection, kind="document")
            await db.execute("BEGIN IMMEDIATE")
            try:
                for node in nodes:
                    if not isinstance(node, dict):
                        raise ValueError("upsert_nodes: every node must be a mapping")
                    key_value = node.get(key_field)
                    if key_value is None or not isinstance(key_value, (str, int, float)):
                        raise ValueError(f"upsert_nodes: node is missing key field {key_field!r}")
                    key = str(key_value)
                    doc_id = f"{collection}/{key}"
                    body = self._prepare_document(node)
                    body[key_field] = _json_ready(key_value)
                    payload = json.dumps(body, sort_keys=True)
                    cursor = await db.execute(
                        "SELECT _active, document FROM _documents WHERE collection = ? AND _key = ?",
                        (collection, key),
                    )
                    try:
                        row = await cursor.fetchone()
                    finally:
                        await cursor.close()
                    if row is None:
                        await db.execute(
                            "INSERT INTO _documents (_id, collection, _key, _active, document) "
                            "VALUES (?, ?, ?, 1, ?)",
                            (doc_id, collection, key, payload),
                        )
                        result.inserted += 1
                        continue
                    was_active = bool(row[0])
                    try:
                        existing = json.loads(row[1])
                    except (TypeError, ValueError):
                        existing = {}
                    if not isinstance(existing, dict):
                        existing = {}
                    merged = {**existing, **body}
                    merged_payload = json.dumps(merged, sort_keys=True)
                    if was_active and merged_payload == row[1]:
                        result.unchanged += 1
                        continue
                    await db.execute(
                        "UPDATE _documents SET _active = 1, document = ? WHERE _id = ?",
                        (merged_payload, doc_id),
                    )
                    result.updated += 1
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
        finally:
            await db.close()
        return result

    async def get_all_nodes(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Return every active node in a vertex collection, ordered by ``_id``.

        Args:
            ctx: Tenant context.
            collection: Vertex collection name.

        Returns:
            Active node documents with reserved keys restored.
        """
        _validate_identifier(collection, "collection")
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection, kind="document")
            cursor = await db.execute(
                "SELECT _id, _key, document FROM _documents WHERE collection = ? AND _active = 1 ORDER BY _id",
                (collection,),
            )
            try:
                rows = await cursor.fetchall()
            finally:
                await cursor.close()
            return [self._decode_document(row, active=True) for row in rows]
        finally:
            await db.close()

    async def soft_delete_nodes(self, ctx: TenantContext, collection: str, keys: list[str]) -> None:
        """Mark nodes inactive without destroying their data.

        Args:
            ctx: Tenant context.
            collection: Vertex collection name.
            keys: ``_key`` values to mark inactive.
        """
        if not keys:
            return
        _validate_identifier(collection, "collection")
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection, kind="document")
            await db.execute("BEGIN IMMEDIATE")
            try:
                await db.executemany(
                    "UPDATE _documents SET _active = 0 WHERE collection = ? AND _key = ?",
                    [(collection, str(key)) for key in keys],
                )
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
        finally:
            await db.close()

    async def get_document(self, ctx: TenantContext, collection: str, key: str) -> dict[str, Any] | None:
        """Return the active document addressed by ``collection``/``key``.

        Args:
            ctx: Tenant context.
            collection: Collection name.
            key: The ``_key`` value.

        Returns:
            The document, or ``None`` when absent or inactive.
        """
        _validate_identifier(collection, "collection")
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection)
            cursor = await db.execute(
                "SELECT _id, _key, document FROM _documents WHERE collection = ? AND _key = ? AND _active = 1",
                (collection, str(key)),
            )
            try:
                row = await cursor.fetchone()
            finally:
                await cursor.close()
            return self._decode_document(row, active=True) if row is not None else None
        finally:
            await db.close()

    async def upsert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None:
        """Upsert one document by its ``_key`` with the batch merge rules.

        Args:
            ctx: Tenant context.
            collection: Collection name.
            doc: Document body; must include ``_key``.

        Raises:
            ValueError: If the document has no usable ``_key``.
        """
        if not isinstance(doc, dict) or doc.get("_key") is None:
            raise ValueError("upsert_document: doc must include a '_key' value")
        key = str(doc["_key"])
        _validate_identifier(collection, "collection")
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection, kind="document")
            body = self._prepare_document(doc)
            payload = json.dumps(body, sort_keys=True)
            doc_id = f"{collection}/{key}"
            await db.execute("BEGIN IMMEDIATE")
            try:
                cursor = await db.execute(
                    "SELECT document FROM _documents WHERE collection = ? AND _key = ?",
                    (collection, key),
                )
                try:
                    row = await cursor.fetchone()
                finally:
                    await cursor.close()
                if row is None:
                    await db.execute(
                        "INSERT INTO _documents (_id, collection, _key, _active, document) VALUES (?, ?, ?, 1, ?)",
                        (doc_id, collection, key, payload),
                    )
                else:
                    try:
                        existing = json.loads(row[0])
                    except (TypeError, ValueError):
                        existing = {}
                    if not isinstance(existing, dict):
                        existing = {}
                    merged = json.dumps({**existing, **body}, sort_keys=True)
                    await db.execute(
                        "UPDATE _documents SET _active = 1, document = ? WHERE _id = ?",
                        (merged, doc_id),
                    )
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
        finally:
            await db.close()

    async def insert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None:
        """Insert one document, rejecting duplicates and invalid bodies.

        Args:
            ctx: Tenant context.
            collection: Collection name.
            doc: Document body; must include ``_key``.

        Raises:
            ValueError: If the document is invalid or the ``_key`` already
                exists in the collection.
        """
        if not isinstance(doc, dict) or doc.get("_key") is None:
            raise ValueError("insert_document: doc must include a '_key' value")
        key = str(doc["_key"])
        _validate_identifier(collection, "collection")
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection, kind="document")
            body = self._prepare_document(doc)
            payload = json.dumps(body, sort_keys=True)
            doc_id = f"{collection}/{key}"
            await db.execute("BEGIN IMMEDIATE")
            try:
                cursor = await db.execute(
                    "SELECT 1 FROM _documents WHERE collection = ? AND _key = ?",
                    (collection, key),
                )
                try:
                    duplicate = await cursor.fetchone()
                finally:
                    await cursor.close()
                if duplicate is not None:
                    raise ValueError(f"insert_document: duplicate _key {key!r} in collection {collection!r}")
                await db.execute(
                    "INSERT INTO _documents (_id, collection, _key, _active, document) VALUES (?, ?, ?, 1, ?)",
                    (doc_id, collection, key, payload),
                )
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
        finally:
            await db.close()

    async def remove_document(self, ctx: TenantContext, collection: str, key: str) -> bool:
        """Physically remove one document and its incident edges atomically.

        Args:
            ctx: Tenant context.
            collection: Collection name.
            key: The ``_key`` value.

        Returns:
            ``True`` when a document was removed.
        """
        _validate_identifier(collection, "collection")
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection, kind="document")
            doc_id = f"{collection}/{key}"
            await db.execute("BEGIN IMMEDIATE")
            try:
                cursor = await db.execute(
                    "DELETE FROM _documents WHERE collection = ? AND _key = ?",
                    (collection, str(key)),
                )
                removed = cursor.rowcount > 0
                await cursor.close()
                if removed:
                    await db.execute("DELETE FROM _edges WHERE _from = ? OR _to = ?", (doc_id, doc_id))
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
            return removed
        finally:
            await db.close()

    async def query_documents(
        self,
        ctx: TenantContext,
        collection: str,
        filters: dict[str, Any] | None = None,
        sort_desc: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Query active documents by ANDed equality filters.

        Field and sort names are validated as plain identifiers; values are
        always bound parameters.

        Args:
            ctx: Tenant context.
            collection: Collection name.
            filters: ``{field: value}`` equality filters (ANDed).
            sort_desc: Optional field to sort by, descending.
            limit: Optional maximum rows.

        Returns:
            Matching active documents ordered by ``_id`` (or by
            ``sort_desc`` descending when given).
        """
        _validate_identifier(collection, "collection")
        clauses = ["collection = :collection", "_active = 1"]
        params: dict[str, Any] = {"collection": collection}
        for index, (field, value) in enumerate((filters or {}).items()):
            _validate_identifier(field, "filter field")
            bind = f"f{index}"
            clauses.append(f"json_extract(document, '$.{field}') = :{bind}")
            params[bind] = _json_ready(value)
        order = "_id ASC"
        if sort_desc is not None:
            _validate_identifier(sort_desc, "sort field")
            order = f"json_extract(document, '$.{sort_desc}') DESC, _id ASC"
        sql = f"SELECT _id, _key, document FROM _documents WHERE {' AND '.join(clauses)} ORDER BY {order}"
        if limit is not None:
            _validate_limit(limit, "limit")
            sql += " LIMIT :__limit"
            params["__limit"] = limit
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection, kind="document")
            cursor = await db.execute(sql, params)
            try:
                rows = await cursor.fetchall()
            finally:
                await cursor.close()
            return [self._decode_document(row, active=True) for row in rows]
        finally:
            await db.close()

    # ── Edge administration ───────────────────────────────────────────

    async def create_edges(self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]]) -> int:
        """Create edges as one atomic batch.

        The ``(collection, _from, _to, kind)`` triple is unique — repeats
        (inside the batch or against existing rows) are skipped. Both
        endpoints must exist as documents of this tenant.

        Args:
            ctx: Tenant context.
            edge_collection: Edge collection name.
            edges: Edge documents with ``_from`` and ``_to`` full ids.

        Returns:
            Number of edges actually created.

        Raises:
            ValueError: On invalid collections, missing endpoints, or edges
                without ``_from``/``_to`` — after a full rollback.
        """
        return await self._create_edges_tx(ctx, edge_collection, edges, external_endpoint_ids=frozenset())

    async def create_edges_with_external_endpoints(
        self,
        ctx: TenantContext,
        edge_collection: str,
        edges: list[dict[str, Any]],
        *,
        external_endpoint_ids: frozenset[str],
    ) -> int:
        """Create edges as one atomic batch, forgiving a missing local row only for the listed ids."""
        return await self._create_edges_tx(ctx, edge_collection, edges, external_endpoint_ids=external_endpoint_ids)

    async def _create_edges_tx(
        self,
        ctx: TenantContext,
        edge_collection: str,
        edges: list[dict[str, Any]],
        *,
        external_endpoint_ids: frozenset[str],
    ) -> int:
        """Shared transactional edge writer behind both public entry points."""
        _validate_identifier(edge_collection, "edge collection")
        if not edges:
            return 0
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, edge_collection, kind="edge")
            created = 0
            await db.execute("BEGIN IMMEDIATE")
            try:
                seen: set[tuple[str, str, str]] = set()
                for edge in edges:
                    if not isinstance(edge, dict):
                        raise ValueError("create_edges: every edge must be a mapping")
                    from_id = edge.get("_from")
                    to_id = edge.get("_to")
                    if not from_id or not to_id:
                        raise ValueError("create_edges: every edge requires '_from' and '_to'")
                    from_id = str(from_id)
                    to_id = str(to_id)
                    kind = str(edge.get("kind") or edge_collection)
                    triple = (from_id, to_id, kind)
                    if triple in seen:
                        continue
                    seen.add(triple)
                    for endpoint in (from_id, to_id):
                        cursor = await db.execute("SELECT 1 FROM _documents WHERE _id = ?", (endpoint,))
                        try:
                            exists = await cursor.fetchone()
                        finally:
                            await cursor.close()
                        if exists is None and endpoint not in external_endpoint_ids:
                            raise ValueError(f"create_edges: endpoint {endpoint!r} does not exist")
                    cursor = await db.execute(
                        "SELECT 1 FROM _edges WHERE collection = ? AND _from = ? AND _to = ? AND kind = ?",
                        (edge_collection, from_id, to_id, kind),
                    )
                    try:
                        duplicate = await cursor.fetchone()
                    finally:
                        await cursor.close()
                    if duplicate is not None:
                        continue
                    key = str(edge.get("_key") or f"{from_id}|{to_id}|{kind}")
                    body = self._prepare_document(edge)
                    payload = json.dumps(body, sort_keys=True)
                    await db.execute(
                        "INSERT INTO _edges (_id, collection, _key, _from, _to, kind, _active, document) "
                        "VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                        (f"{edge_collection}/{key}", edge_collection, key, from_id, to_id, kind, payload),
                    )
                    created += 1
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
            return created
        finally:
            await db.close()

    async def get_all_edges(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Return every physical edge of a collection, including inactive ones.

        Args:
            ctx: Tenant context.
            collection: Edge collection name.

        Returns:
            Edge documents ordered by ``_id`` with their stored ``_active``.
        """
        _validate_identifier(collection, "collection")
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection, kind="edge")
            cursor = await db.execute(
                "SELECT _id, _key, _from, _to, kind, _active, document FROM _edges "
                "WHERE collection = ? ORDER BY _id",
                (collection,),
            )
            try:
                rows = await cursor.fetchall()
            finally:
                await cursor.close()
            return [
                self._decode_document((row[0], row[1], row[2], row[3], row[4], row[6]), active=bool(row[5]), edge=True)
                for row in rows
            ]
        finally:
            await db.close()

    async def edges_incident(self, ctx: TenantContext, collection: str, node_id: str) -> list[dict[str, Any]]:
        """Return edges entering or leaving ``node_id`` (either direction).

        Args:
            ctx: Tenant context.
            collection: Edge collection name.
            node_id: Full document id of the node.

        Returns:
            Incident edge documents ordered by ``_id``.
        """
        _validate_identifier(collection, "collection")
        if not isinstance(node_id, str) or not node_id:
            raise ValueError("edges_incident: node_id must be a non-empty string")
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection, kind="edge")
            cursor = await db.execute(
                "SELECT _id, _key, _from, _to, kind, _active, document FROM _edges "
                "WHERE collection = ? AND (_from = ? OR _to = ?) ORDER BY _id",
                (collection, node_id, node_id),
            )
            try:
                rows = await cursor.fetchall()
            finally:
                await cursor.close()
            return [
                self._decode_document((row[0], row[1], row[2], row[3], row[4], row[6]), active=bool(row[5]), edge=True)
                for row in rows
            ]
        finally:
            await db.close()

    async def remove_edge_by_triple(
        self,
        ctx: TenantContext,
        collection: str,
        source_id: str,
        target_id: str,
        kind: str,
    ) -> bool:
        """Remove exclusively the edge matching a ``(source, target, kind)`` triple.

        Args:
            ctx: Tenant context.
            collection: Edge collection name.
            source_id: Tail document id.
            target_id: Head document id.
            kind: Edge kind string.

        Returns:
            ``True`` when at least one edge was removed.
        """
        _validate_identifier(collection, "collection")
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection, kind="edge")
            await db.execute("BEGIN IMMEDIATE")
            try:
                cursor = await db.execute(
                    "DELETE FROM _edges WHERE collection = ? AND _from = ? AND _to = ? AND kind = ?",
                    (collection, source_id, target_id, kind),
                )
                removed = cursor.rowcount > 0
                await cursor.close()
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
            return removed
        finally:
            await db.close()

    # ── Traversal surface ─────────────────────────────────────────────

    async def is_reachable(
        self,
        ctx: TenantContext,
        start_id: str,
        target_id: str,
        *,
        edge_collection: str,
        max_depth: int,
        direction: str = "outbound",
    ) -> bool:
        """Return whether ``target_id`` is reachable from ``start_id``.

        Runs a parameterized recursive CTE over active edges and active
        nodes; cycles are cut by a visited-path guard and the depth is
        bounded to 1–10.

        Args:
            ctx: Tenant context.
            start_id: Full document id the traversal starts from.
            target_id: Full document id to reach.
            edge_collection: Edge collection to traverse.
            max_depth: Maximum traversal depth (1–10).
            direction: ``outbound``, ``inbound`` or ``any``.

        Returns:
            True when at least one path of 1..``max_depth`` hops reaches
            the target.

        Raises:
            ValueError: On unsupported direction or out-of-range depth.
        """
        keyword = direction.lower()
        if keyword not in ("outbound", "inbound", "any"):
            raise ValueError(f"Unsupported traversal direction {direction!r}")
        if isinstance(max_depth, bool) or not isinstance(max_depth, int) or not 1 <= max_depth <= 10:
            raise ValueError("max_depth must be an integer between 1 and 10")
        _validate_identifier(edge_collection, "edge collection")
        if keyword == "outbound":
            join_clause = "e._from = walk.node_id"
            next_column = "e._to"
        elif keyword == "inbound":
            join_clause = "e._to = walk.node_id"
            next_column = "e._from"
        else:
            join_clause = "(e._from = walk.node_id OR e._to = walk.node_id)"
            next_column = "CASE WHEN e._from = walk.node_id THEN e._to ELSE e._from END"
        sql = f"""
            WITH RECURSIVE walk(node_id, depth, path) AS (
                SELECT :start_id, 0, '|' || :start_id || '|'
                UNION ALL
                SELECT {next_column}, walk.depth + 1, walk.path || {next_column} || '|'
                FROM _edges AS e
                JOIN walk ON {join_clause}
                WHERE e.collection = :edge_collection
                  AND e._active = 1
                  AND walk.depth < :max_depth
                  AND walk.path NOT LIKE '%|' || {next_column} || '|%'
                  AND EXISTS (
                      SELECT 1 FROM _documents AS d
                      WHERE d._id = {next_column} AND d._active = 1
                  )
            )
            SELECT 1 FROM walk WHERE node_id = :target_id AND depth >= 1 LIMIT 1
        """
        params = {
            "start_id": start_id,
            "target_id": target_id,
            "edge_collection": edge_collection,
            "max_depth": max_depth,
        }
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, edge_collection, kind="edge")
            cursor = await db.execute(sql, params)
            try:
                row = await cursor.fetchone()
            finally:
                await cursor.close()
            return row is not None
        finally:
            await db.close()

    async def get_document_by_id(self, ctx: TenantContext, doc_id: str) -> dict[str, Any] | None:
        """Return the active document addressed by its full ``collection/key`` id.

        Args:
            ctx: Tenant context.
            doc_id: Full document identifier.

        Returns:
            The document, or ``None`` when absent or inactive.

        Raises:
            ValueError: If ``doc_id`` is not a valid ``collection/key`` pair.
        """
        if not isinstance(doc_id, str) or "/" not in doc_id:
            raise ValueError(f"get_document_by_id: invalid document id {doc_id!r}")
        collection, _, key = doc_id.partition("/")
        _validate_identifier(collection, "collection")
        if not key:
            raise ValueError(f"get_document_by_id: invalid document id {doc_id!r}")
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection)
            cursor = await db.execute(
                "SELECT _id, _key, document FROM _documents WHERE _id = ? AND _active = 1",
                (doc_id,),
            )
            try:
                row = await cursor.fetchone()
            finally:
                await cursor.close()
            return self._decode_document(row, active=True) if row is not None else None
        finally:
            await db.close()

    async def find_by_field(
        self,
        ctx: TenantContext,
        collection: str,
        field: str,
        value: Any,
        *,
        filters: Mapping[str, Any] | None = None,
        limit: int = 2,
    ) -> list[dict[str, Any]]:
        """Find active documents whose ``field`` equals ``value``.

        Args:
            ctx: Tenant context.
            collection: Collection to search.
            field: Attribute compared for equality (plain identifier).
            value: Value to match (bound parameter).
            filters: Extra equality filters.
            limit: Maximum number of rows.

        Returns:
            Matching documents ordered by ``_id``.
        """
        _validate_identifier(collection, "collection")
        _validate_identifier(field, "field")
        _validate_limit(limit, "limit")
        clauses = ["collection = :collection", "_active = 1", f"json_extract(document, '$.{field}') = :value"]
        params: dict[str, Any] = {"collection": collection, "value": _json_ready(value), "__limit": limit}
        for index, (extra_field, extra_value) in enumerate((filters or {}).items()):
            _validate_identifier(extra_field, "filter field")
            bind = f"f{index}"
            clauses.append(f"json_extract(document, '$.{extra_field}') = :{bind}")
            params[bind] = _json_ready(extra_value)
        sql = f"SELECT _id, _key, document FROM _documents WHERE {' AND '.join(clauses)} ORDER BY _id LIMIT :__limit"
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection, kind="document")
            cursor = await db.execute(sql, params)
            try:
                rows = await cursor.fetchall()
            finally:
                await cursor.close()
            return [self._decode_document(row, active=True) for row in rows]
        finally:
            await db.close()

    async def search_by_name(
        self,
        ctx: TenantContext,
        collection: str,
        needle: str,
        *,
        field: str = "name",
        filters: Mapping[str, Any] | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Find active documents whose ``field`` contains ``needle`` (case-insensitive).

        ``%`` and ``_`` inside ``needle`` are treated as literal characters
        (escaped with ``\\`` and matched with ``ESCAPE '\\'``).

        Args:
            ctx: Tenant context.
            collection: Collection to search.
            needle: Substring to look for.
            field: Attribute searched (plain identifier).
            filters: Extra equality filters.
            limit: Maximum number of rows.

        Returns:
            Matching documents, shortest ``field`` value first.
        """
        _validate_identifier(collection, "collection")
        _validate_identifier(field, "field")
        _validate_limit(limit, "limit")
        escaped = str(needle).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        clauses = [
            "collection = :collection",
            "_active = 1",
            f"lower(json_extract(document, '$.{field}')) LIKE :needle ESCAPE '\\'",
        ]
        params: dict[str, Any] = {
            "collection": collection,
            "needle": f"%{escaped.lower()}%",
            "__limit": limit,
        }
        for index, (extra_field, extra_value) in enumerate((filters or {}).items()):
            _validate_identifier(extra_field, "filter field")
            bind = f"f{index}"
            clauses.append(f"json_extract(document, '$.{extra_field}') = :{bind}")
            params[bind] = _json_ready(extra_value)
        sql = (
            f"SELECT _id, _key, document FROM _documents WHERE {' AND '.join(clauses)} "
            f"ORDER BY length(json_extract(document, '$.{field}')) ASC, _id ASC LIMIT :__limit"
        )
        path = await self._require_initialized(ctx)
        db = await self._connect(path)
        try:
            await self._require_collection(db, collection, kind="document")
            cursor = await db.execute(sql, params)
            try:
                rows = await cursor.fetchall()
            finally:
                await cursor.close()
            return [self._decode_document(row, active=True) for row in rows]
        finally:
            await db.close()

    # ── Dynamic query execution ───────────────────────────────────────

    def _normalize_collection_binds(self, collection_binds: Mapping[str, str] | None) -> dict[str, str]:
        """Normalize ``@name``/``name`` collection binds to ``:collection_name``.

        Args:
            collection_binds: Caller-provided collection bind mapping.

        Returns:
            Normalized bind mapping with ``collection_``-prefixed names.

        Raises:
            ValueError: On invalid bind names, invalid collection names, or
                collisions after normalization.
        """
        normalized: dict[str, str] = {}
        for raw_name, collection in (collection_binds or {}).items():
            name = str(raw_name)
            while name.startswith("@"):
                name = name[1:]
            _validate_identifier(name, "collection bind")
            bind_name = f"collection_{name}"
            _validate_identifier(collection, "collection bind target")
            previous = normalized.get(bind_name)
            if previous is not None and previous != collection:
                raise ValueError(f"collection_binds: {raw_name!r} collides after normalization")
            normalized[bind_name] = collection
        return normalized

    def _rewrite_collection_binds(self, text: str, binds: Mapping[str, str]) -> str:
        """Replace ``:collection_name`` placeholders with validated identifiers.

        Args:
            text: SQL text containing ``:collection_<name>`` placeholders.
            binds: Normalized collection binds.

        Returns:
            SQL text with collection identifiers inlined.

        Raises:
            QueryValidationError: If a required placeholder has no bind.
        """

        def replace(match: re.Match[str]) -> str:
            bind_name = match.group(1)
            collection = binds.get(bind_name)
            if collection is None:
                raise QueryValidationError(f"Missing collection bind :{bind_name}")
            return f'"{collection}"'

        return re.sub(r":(collection_[A-Za-z_][A-Za-z0-9_]*)", replace, text)

    async def _execute_readonly(
        self,
        ctx: TenantContext,
        sql: str,
        params: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        """Execute a validated read-only query with deadline and row limits.

        Args:
            ctx: Tenant context.
            sql: AST-validated SQL text.
            params: Bound parameters.

        Returns:
            Result rows: a single ``document`` column is JSON-decoded; any
            other projection is returned as a mapping of column names.

        Raises:
            QueryValidationError: If the query exceeds the 2s deadline or
                the 1000-row cap — no partial rows are returned.
        """
        path = self._tenant_path(ctx)
        if not path.exists():
            raise TenantNotInitializedError(f"Tenant {ctx.tenant_id!r} is not initialized in this SQLite store")
        db = await self._connect(path, readonly=True)
        try:
            await self._check_schema_version(db)
            await db.set_progress_handler(_QueryDeadline(_QUERY_TIMEOUT_SECONDS), 100)
            cursor = await db.execute(sql, dict(params))
            try:
                columns = [description[0] for description in cursor.description or ()]
                rows: list[dict[str, Any]] = []
                truncated = False
                while True:
                    row = await cursor.fetchone()
                    if row is None:
                        break
                    if len(rows) >= _QUERY_ROW_LIMIT:
                        truncated = True
                        break
                    if len(columns) == 1 and columns[0] == "document":
                        try:
                            decoded = json.loads(row[0])
                        except (TypeError, ValueError):
                            decoded = row[0]
                        rows.append(decoded if isinstance(decoded, dict) else {"document": decoded})
                    else:
                        rows.append({column: row[index] for index, column in enumerate(columns)})
                if truncated:
                    raise QueryValidationError(f"SQLite query exceeded the {_QUERY_ROW_LIMIT}-row limit")
            finally:
                await cursor.close()
            return rows
        except aiosqlite.OperationalError as exc:
            if "interrupted" in str(exc).lower():
                raise QueryValidationError("SQLite query exceeded the 2s execution deadline") from exc
            raise
        finally:
            await db.close()

    async def execute_pattern(
        self,
        ctx: TenantContext,
        pattern: TraversalPattern,
        params: Mapping[str, Any],
        collection_binds: Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Run a traversal pattern declared for the SQLite dialect.

        Only patterns with an explicit ``query_templates['sqlite']`` entry
        are executed — the implicit AQL ``query_template`` is never run
        against SQLite.

        Args:
            ctx: Tenant context.
            pattern: The traversal pattern.
            params: Bind variables.
            collection_binds: ``@collection`` resolutions.

        Returns:
            Result rows.

        Raises:
            TraversalPatternUnavailable: If the pattern declares no SQLite
                template.
        """
        templates = getattr(pattern, "query_templates", None) or {}
        sql = templates.get(self.dialect)
        if not sql:
            raise TraversalPatternUnavailable(f"Pattern has no {self.dialect!r} query template")
        binds = self._normalize_collection_binds(collection_binds)
        rewritten = self._rewrite_collection_binds(sql, binds)
        await validate_sqlite_query(rewritten)
        return await self._execute_readonly(ctx, rewritten, params)

    async def execute_query(self, ctx: TenantContext, query: DynamicQuery) -> list[dict[str, Any]]:
        """Execute a dynamic query bound to the SQLite dialect.

        Args:
            ctx: Tenant context.
            query: The dialect-bound query.

        Returns:
            Result rows.

        Raises:
            QueryDialectMismatch: If ``query.dialect`` is not ``sqlite``.
            QueryValidationError: If the query text fails AST validation or
                exceeds the execution limits.
        """
        if query.dialect != self.dialect:
            raise QueryDialectMismatch(f"Store dialect is {self.dialect!r}, query dialect is {query.dialect!r}")
        binds = self._normalize_collection_binds(query.collection_binds)
        rewritten = self._rewrite_collection_binds(query.text, binds)
        await validate_sqlite_query(rewritten)
        return await self._execute_readonly(ctx, rewritten, query.bind_vars)
