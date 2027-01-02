"""Postgres catalog store with bound values and per-operation async connections."""

from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import logging
import threading
import time
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from asyncdb import AsyncDB, AsyncPool
from navconfig import config
from parrot.conf import default_dsn
from parrot.interfaces.database import postgres_ddl

from .models import CatalogEntry, CatalogGrant, Confidentiality
from .store import CatalogVersionConflict

_DDL_STATEMENTS: tuple[str, ...] = (
    "CREATE SCHEMA IF NOT EXISTS navigator",
    """CREATE TABLE IF NOT EXISTS navigator.data_catalog (
    entry_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(63) NOT NULL,
    tenant VARCHAR(63) NULL,
    category VARCHAR(63) NOT NULL,
    data_type VARCHAR(63) NULL,
    product VARCHAR(63) NULL,
    confidentiality SMALLINT NOT NULL DEFAULT 1,
    kind VARCHAR(32) NOT NULL,
    description TEXT NULL,
    payload JSONB NOT NULL,
    connection_env VARCHAR(127) NULL,
    tenant_key VARCHAR(63) NULL,
    source_tenant VARCHAR(63) NULL,
    metadata JSONB NULL,
    refreshed_at TIMESTAMPTZ NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    version INTEGER NOT NULL DEFAULT 1,
    owner VARCHAR NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant, name),
    CHECK (confidentiality BETWEEN 0 AND 3)
)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS data_catalog_global_uq ON navigator.data_catalog (name) WHERE tenant IS NULL",
    "CREATE INDEX IF NOT EXISTS data_catalog_filter_idx ON navigator.data_catalog (tenant, category, data_type, product)",
)

_COLUMNS = (
    "entry_id, name, tenant, category, data_type, product, confidentiality, "
    "kind, description, payload, connection_env, tenant_key, source_tenant, "
    "metadata, refreshed_at, is_active, version, owner"
)

_INSERT_COLUMNS = (
    "name, tenant, category, data_type, product, confidentiality, kind, "
    "description, payload, connection_env, tenant_key, source_tenant, "
    "metadata, refreshed_at, is_active, version, owner"
)
_INSERT_VALUES = "$1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17"

_INSERT_TENANT_SQL = (
    f"INSERT INTO navigator.data_catalog ({_INSERT_COLUMNS}) VALUES ({_INSERT_VALUES}) "
    f"ON CONFLICT (tenant, name) DO NOTHING RETURNING {_COLUMNS}"
)
_INSERT_GLOBAL_SQL = (
    f"INSERT INTO navigator.data_catalog ({_INSERT_COLUMNS}) VALUES ({_INSERT_VALUES}) "
    f"ON CONFLICT (name) WHERE tenant IS NULL DO NOTHING RETURNING {_COLUMNS}"
)

_UPDATE_SET = (
    "name = $2, tenant = $3, category = $4, data_type = $5, product = $6, "
    "confidentiality = $7, kind = $8, description = $9, payload = $10, "
    "connection_env = $11, tenant_key = $12, source_tenant = $13, "
    "metadata = $14, refreshed_at = $15, is_active = $16, owner = $17, "
    "version = version + 1, updated_at = NOW()"
)
_UPDATE_SQL = f"UPDATE navigator.data_catalog SET {_UPDATE_SET} WHERE entry_id = $1 RETURNING {_COLUMNS}"
_UPDATE_VERSIONED_SQL = (
    f"UPDATE navigator.data_catalog SET {_UPDATE_SET} WHERE entry_id = $1 AND version = $18 RETURNING {_COLUMNS}"
)

_GET_SQL = f"SELECT {_COLUMNS} FROM navigator.data_catalog WHERE entry_id = $1"
_GET_VERSION_SQL = "SELECT version FROM navigator.data_catalog WHERE entry_id = $1"
_DELETE_SQL = "DELETE FROM navigator.data_catalog WHERE entry_id = $1 RETURNING entry_id"

_ASSOCIATION_ISOLATION_SQL = "SET TRANSACTION ISOLATION LEVEL SERIALIZABLE"
_ASSOCIATION_LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))"
_ASSOCIATION_LIST_SQL = (
    "SELECT origin_kind, origin_store, slug, dataset_name, association_id, shared_entry_id, private_descriptor "
    "FROM navigator.agent_catalog_query_slugs WHERE tenant = $1 AND agent_id = $2 ORDER BY dataset_name"
)
_ASSOCIATION_INSERT_SQL = (
    "INSERT INTO navigator.agent_catalog_query_slugs "
    "(tenant, agent_id, origin_kind, origin_store, slug, dataset_name, actor, shared_entry_id, private_descriptor) "
    "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) ON CONFLICT DO NOTHING RETURNING association_id"
)
# Every row of the destination that can be a shared reference, or can compete with an association.
_ASSOCIATION_CATALOG_SQL = (
    f"SELECT {_COLUMNS} FROM navigator.data_catalog "
    "WHERE (tenant IS NULL OR tenant = $1) AND (kind = 'query_slug' OR name = ANY($2::varchar[]))"
)
#: Metadata key carrying the provenance of an entry returned by ``list_query_slugs``.
_ASSOCIATION_METADATA_KEY = "catalog_association"
_ASSOCIATION_ATTEMPTS = 5

_GRANT_LIST_COLUMNS: tuple[tuple[str, str], ...] = (
    ("categories", "category"),
    ("data_types", "data_type"),
    ("products", "product"),
    ("names", "name"),
)


def _as_uuid(value: Any) -> UUID | None:
    """Coerce an entry identifier to ``UUID`` for asyncdb's binary codec, or ``None`` if invalid."""
    try:
        return UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


async def _exec(conn: Any, sql: str) -> None:
    """Run idempotent DDL and raise if the adapter returns an error in its result tuple."""
    result = await postgres_ddl(conn, sql)
    if isinstance(result, (list, tuple)) and len(result) == 2 and result[1]:
        error = result[1]
        raise error if isinstance(error, Exception) else RuntimeError(str(error))


async def _fetch_rows(conn: Any, sql: str, *args: Any) -> list[Any]:
    """Call ``conn.fetch_all`` and normalize ``None`` to an empty list."""
    rows = await conn.fetch_all(sql, *args)
    return list(rows) if rows else []


def _decode_jsonb(value: Any) -> Any:
    """Decode a JSONB column value while tolerating legacy JSON string scalars."""
    if isinstance(value, str):
        return json.loads(value)
    return copy.deepcopy(value)


def _row_to_entry(row: Any) -> CatalogEntry:
    """Rebuild a validated ``CatalogEntry`` from a Postgres row mapping."""
    payload = _decode_jsonb(row["payload"])
    raw_metadata = row["metadata"]
    metadata = _decode_jsonb(raw_metadata) if raw_metadata is not None else None
    return CatalogEntry.model_validate(
        {
            "entry_id": str(row["entry_id"]),
            "name": row["name"],
            "tenant": row["tenant"],
            "category": row["category"],
            "data_type": row["data_type"],
            "product": row["product"],
            "confidentiality": row["confidentiality"],
            "description": row["description"],
            "payload": payload,
            "connection_env": row["connection_env"],
            "tenant_key": row["tenant_key"],
            "source_tenant": row["source_tenant"],
            "metadata": metadata,
            "refreshed_at": row["refreshed_at"],
            "is_active": row["is_active"],
            "version": row["version"],
            "owner": row["owner"],
        }
    )


def _is_unique_violation(exc: Exception) -> bool:
    """Return True when a database exception represents a unique constraint violation."""
    for candidate in (exc, exc.__cause__, exc.__context__):
        if candidate is None:
            continue
        if getattr(candidate, "sqlstate", None) == "23505":
            return True
        if type(candidate).__name__ == "UniqueViolationError":
            return True
        text = str(candidate).lower()
        if (
            "duplicate key" in text
            or "unique constraint" in text
            or "data_catalog_global_uq" in text
            or "23505" in text
        ):
            return True
    return False


def _is_privilege_error(exc: Exception) -> bool:
    """Return True when a statement failed for lack of write or ownership rights."""
    if getattr(exc, "sqlstate", None) in {"42501", "25006"}:
        return True
    text = str(exc).lower()
    return any(phrase in text for phrase in ("permission denied", "read-only transaction", "must be owner"))


def _sqlstates(exc: BaseException) -> set[str]:
    """Collect the SQLSTATE codes of an exception and of the errors it wraps."""
    states = {getattr(item, "sqlstate", None) for item in (exc, exc.__cause__, exc.__context__) if item is not None}
    return {state for state in states if state}


def _is_retryable_conflict(exc: Exception) -> bool:
    """True for serialization failures, deadlocks and a reference deleted while being attached."""
    if _sqlstates(exc) & {"40001", "40P01", "23503"}:
        return True
    text = str(exc).lower()
    return "could not serialize" in text or "deadlock detected" in text


class _ConcurrentInsert(Exception):
    """An insert met a row absent from the transaction snapshot; the batch must be revalidated."""


def _slug_identity(source_tenant: str | None, slug: str) -> tuple[str, str, str]:
    """Return ``(origin_kind, origin_store, slug)``; the public origin has its own kind."""
    if source_tenant is None:
        return ("public", "public", slug)
    return ("tenant", source_tenant, slug)


def _row_source(row: Any) -> tuple[str, str, str] | None:
    """Return the source identity of a raw catalog row, or ``None`` if it names no query slug."""
    if row["kind"] != "query_slug":
        return None
    payload = _decode_jsonb(row["payload"])
    slug = payload.get("slug") if isinstance(payload, dict) else None
    return _slug_identity(row["source_tenant"], slug) if slug else None


def _is_attachable(entry: CatalogEntry, tenant: str) -> bool:
    """True for an active query-slug entry visible to the destination tenant."""
    return entry.payload.kind == "query_slug" and entry.is_active and entry.tenant in (None, tenant)


def _is_private_descriptor(entry: CatalogEntry, tenant: str) -> bool:
    """True when a server-created descriptor respects the private-source invariants."""
    return (
        _is_attachable(entry, tenant)
        and entry.connection_env is None
        and entry.confidentiality >= Confidentiality.INTERNAL
    )


def _is_shadowed(shared: CatalogEntry, dataset_name: str, catalog_rows: Iterable[Any]) -> bool:
    """True when another destination row takes the name of a global shared entry."""
    return shared.tenant is None and any(
        row["name"] == dataset_name and str(row["entry_id"]) != shared.entry_id for row in catalog_rows
    )


def _competes_with_private(identity: tuple[str, str, str], dataset_name: str, catalog_rows: Iterable[Any]) -> bool:
    """True when the shared catalog occupies the private name or defines the same source."""
    return any(row["name"] == dataset_name or _row_source(row) == identity for row in catalog_rows)


def _resolve_association(association: Any, tenant: str, catalog_rows: list[Any]) -> CatalogEntry | None:
    """Return the current entry behind one association, or ``None`` when it is stale or collides."""
    identity = (association["origin_kind"], association["origin_store"], association["slug"])
    dataset_name = association["dataset_name"]
    shared_id = association["shared_entry_id"]
    if shared_id is not None:
        row = next((row for row in catalog_rows if str(row["entry_id"]) == str(shared_id)), None)
        if row is None:
            return None
        entry = _row_to_entry(row)
        if not _is_attachable(entry, tenant) or _is_shadowed(entry, dataset_name, catalog_rows):
            return None
    else:
        if _competes_with_private(identity, dataset_name, catalog_rows):
            return None
        descriptor = _decode_jsonb(association["private_descriptor"])
        entry = CatalogEntry.model_validate({**descriptor, "entry_id": str(association["association_id"])})
        if not _is_private_descriptor(entry, tenant):
            return None
    if entry.name != dataset_name or _slug_identity(entry.source_tenant, entry.payload.slug) != identity:
        return None
    provenance = {
        "association_id": str(association["association_id"]),
        "reference": "private" if shared_id is None else "shared",
        "origin_kind": identity[0],
        "origin_store": identity[1],
        "slug": identity[2],
    }
    metadata = {**(entry.metadata or {}), _ASSOCIATION_METADATA_KEY: provenance}
    return entry.model_copy(update={"metadata": metadata})


def _guards_other_entries(row: Any) -> bool:
    """True when dropping this row could loosen access: it carries a tenant filter or names a slug."""
    try:
        return bool(row["tenant"] or row["tenant_key"]) or _decode_jsonb(row["payload"]).get("kind") == "query_slug"
    except Exception:  # noqa: BLE001 - an unreadable row is treated as guarding
        return True


#: Process-wide shared stores, keyed by ``(class, resolved DSN)`` so each class and DSN
#: gets exactly one instance. Guarded by a lock because ``from_config`` runs in sync code.
_SHARED_STORES: dict[tuple[type, str], "PgCatalogStore"] = {}
_SHARED_STORES_LOCK = threading.Lock()


def reset_shared_catalog_stores() -> None:
    """Empty the shared-store registry. For tests only; does no I/O."""
    with _SHARED_STORES_LOCK:
        _SHARED_STORES.clear()


async def close_shared_catalog_stores() -> None:
    """Close the pool of every registered shared store, keeping the registry entries.

    A later call on a store reopens its pool lazily. Never raises: one failing
    store is logged and does not stop the others.
    """
    with _SHARED_STORES_LOCK:
        stores = list(_SHARED_STORES.values())
    for store in stores:
        try:
            await store.aclose()
        except Exception as exc:  # noqa: BLE001 - shutdown must not fail on one store
            store.logger.warning("Shared catalog store close failed: %s", type(exc).__name__)


class PgCatalogStore:
    """Postgres ``CatalogStore`` over ``navigator.data_catalog``.

    Uses a fresh ``AsyncDB("pg", dsn=...)`` per operation, idempotent ``ensure_schema``,
    bound parameters for all values (with ``= ANY($n)`` grant predicates), and native
    Python mappings for JSONB columns.
    """

    def __init__(self, dsn: str | None = None, *, pool_size: int = 0, pool_idle_seconds: float = 300.0) -> None:
        """Create the store.

        Args:
            dsn: Postgres DSN; defaults to ``parrot.conf.default_dsn``.
            pool_size: Maximum pooled connections; ``0`` (default) keeps one
                connection per call.
            pool_idle_seconds: Idle lifetime passed to the pool as
                ``max_inactive_timeout``.
        """
        self.dsn = dsn or default_dsn
        self.logger = logging.getLogger(__name__)
        self._schema_ensured = False
        self.pool_size = max(0, int(pool_size))
        self.pool_idle_seconds = float(pool_idle_seconds)
        self._pool: Any = None
        self._pool_loop: asyncio.AbstractEventLoop | None = None
        self._pool_lock: asyncio.Lock | None = None
        self._pool_lock_loop: asyncio.AbstractEventLoop | None = None
        self._pool_retry_at: float = 0.0

    @property
    def identity(self) -> tuple[str, str]:
        """Value identity for compatibility checks: the driver tag and the resolved DSN.

        Compared, never logged, and kept out of ``repr``/``str`` because the DSN may
        carry credentials.
        """
        return ("pg", self.dsn)

    @classmethod
    def shared(cls, dsn: str | None = None) -> "PgCatalogStore":
        """Return the one process-wide store for ``(cls, resolved DSN)``, creating it on first use.

        Shared stores read their pool settings from ``DATA_CATALOG_POOL_SIZE``
        (unset or empty gives 4; ``0`` disables the pool) and
        ``DATA_CATALOG_POOL_IDLE_SECONDS`` (unset or empty gives 300).
        """
        resolved = dsn or default_dsn
        key = (cls, resolved)
        with _SHARED_STORES_LOCK:
            store = _SHARED_STORES.get(key)
            if store is None:
                raw_size = config.get("DATA_CATALOG_POOL_SIZE")
                pool_size = int(raw_size) if raw_size not in (None, "") else 4
                raw_idle = config.get("DATA_CATALOG_POOL_IDLE_SECONDS")
                pool_idle_seconds = float(raw_idle) if raw_idle not in (None, "") else 300.0
                store = cls(resolved, pool_size=pool_size, pool_idle_seconds=pool_idle_seconds)
                _SHARED_STORES[key] = store
        return store

    def _get_db(self) -> AsyncDB:
        """Construct a fresh ``AsyncDB("pg", dsn=self.dsn)`` for one operation."""
        return AsyncDB("pg", dsn=self.dsn)

    async def _pool_for_running_loop(self) -> Any:
        """Return this loop's pool, creating it once, or ``None`` to use a connection per call.

        Returns ``None`` when pooling is disabled, when a previous creation failed
        less than 60 s ago, or when the pool belongs to another event loop. A
        creation failure logs one warning (exception type only, never the DSN) and
        backs off for 60 s.
        """
        if self.pool_size == 0:
            return None
        loop = asyncio.get_running_loop()
        pool = self._pool
        if pool is not None:
            if self._pool_loop is loop:
                return pool
            owner = self._pool_loop
            if owner is None or not owner.is_closed():
                return None
            # The owning loop is gone: its pool can never be used or closed again.
            self._pool = None
            self._pool_loop = None
        if time.monotonic() < self._pool_retry_at:
            return None
        lock = self._pool_lock
        if lock is None or self._pool_lock_loop is not loop:
            lock = asyncio.Lock()
            self._pool_lock = lock
            self._pool_lock_loop = loop
        async with lock:
            if self._pool is not None:
                return self._pool if self._pool_loop is loop else None
            try:
                pool = AsyncPool(
                    "pg",
                    dsn=self.dsn,
                    min_size=1,
                    max_clients=self.pool_size,
                    max_inactive_timeout=self.pool_idle_seconds,
                )
                await pool.connect()
            except Exception as exc:  # noqa: BLE001 - a pool must never be a new way to fail
                self.logger.warning("Catalog connection pool unavailable: %s", type(exc).__name__)
                self._pool_retry_at = time.monotonic() + 60
                return None
            self._pool = pool
            self._pool_loop = loop
            return pool

    @contextlib.asynccontextmanager
    async def _connection(self):
        """Yield a pooled connection when a pool is available, else a fresh one per call."""
        pool = await self._pool_for_running_loop()
        if pool is not None:
            async with pool.acquire() as conn:
                yield conn
            return
        db = self._get_db()
        async with await db.connection() as conn:
            yield conn

    async def aclose(self) -> None:
        """Close the pool owned by the running loop; idempotent.

        Serialised with pool creation through the per-loop lock. A pool owned by
        another live loop is left untouched (only its owner can close it); one whose
        loop is already closed is dropped. The next operation recreates the pool.
        """
        running_loop = asyncio.get_running_loop()
        lock = self._pool_lock
        if lock is None or self._pool_lock_loop is not running_loop:
            lock = asyncio.Lock()
            self._pool_lock = lock
            self._pool_lock_loop = running_loop
        async with lock:
            pool = self._pool
            pool_loop = self._pool_loop
            if pool is None:
                return
            if pool_loop is not running_loop:
                if pool_loop is None or pool_loop.is_closed():
                    self._pool = None
                    self._pool_loop = None
                return
            self._pool = None
            self._pool_loop = None
            await pool.wait_close(gracefully=True, timeout=5)

    async def _ensure_ready(self) -> None:
        """Run ``ensure_schema`` once per store instance."""
        if not self._schema_ensured:
            await self.ensure_schema()

    async def _ensure_readable(self) -> None:
        """Like ``_ensure_ready``, but let a role without DDL rights read a migrated table."""
        try:
            await self._ensure_ready()
        except Exception as exc:  # noqa: BLE001 - driver error types vary
            if not _is_privilege_error(exc):
                raise
            self.logger.info("data_catalog DDL not permitted for this role; reading the existing table")
            self._schema_ensured = True

    async def ensure_schema(self) -> None:
        """Install the exact idempotent DDL in spec section 2.

        Tolerates ``already exists`` DDL races across concurrent workers while preserving
        all other database errors and marking the store ready only after success.
        """
        async with self._connection() as conn:
            for stmt in _DDL_STATEMENTS:
                try:
                    await _exec(conn, stmt)
                except Exception as exc:  # noqa: BLE001
                    if "already exists" in str(exc).lower():
                        self.logger.debug("data_catalog DDL race tolerated: %s", exc)
                        continue
                    raise
        self._schema_ensured = True

    async def attach_query_slugs(
        self, tenant: str, agent_id: str, actor: str, entries: list[CatalogEntry]
    ) -> tuple[list[str], list[str]]:
        """Commit validated entries atomically and return added and existing slugs in input order.

        An entry with ``entry_id`` references that shared catalog row at ``entry.version``;
        one without it is stored as a private descriptor.

        Args:
            tenant: Destination tenant.
            agent_id: Canonical destination agent.
            actor: Editor recorded on each new row.
            entries: Authorized query-slug entries; repeated sources count once.

        Returns:
            The ``(added, already_present)`` slugs, each in first-input order.

        Raises:
            ValueError: An argument or entry is not attachable; nothing is written.
            CatalogVersionConflict: A name or source collision, a stale shared reference,
                or contention that outlasted the retries; nothing is written.
        """
        if not (tenant and agent_id and actor):
            raise ValueError("tenant, agent_id and actor are required")
        batch: dict[tuple[str, str, str], CatalogEntry] = {}
        for entry in entries:
            if entry.payload.kind != "query_slug" or entry.source_tenant == "":
                raise ValueError("Only query_slug entries with a resolved origin can be attached")
            valid = _is_attachable if entry.entry_id is not None else _is_private_descriptor
            if not valid(entry, tenant):
                raise ValueError(f"Catalog entry {entry.name!r} cannot be attached to tenant {tenant!r}")
            first = batch.setdefault(_slug_identity(entry.source_tenant, entry.payload.slug), entry)
            if (first.name, first.entry_id) != (entry.name, entry.entry_id):
                raise CatalogVersionConflict("The batch describes one source in two different ways")
        if not batch:
            return [], []

        await self._ensure_readable()
        for attempt in range(1, _ASSOCIATION_ATTEMPTS + 1):
            try:
                return await self._attach_once(tenant, agent_id, actor, batch)
            except CatalogVersionConflict:
                raise
            except Exception as exc:  # noqa: BLE001 - driver error types vary
                if not isinstance(exc, _ConcurrentInsert) and not _is_retryable_conflict(exc):
                    raise
                if attempt == _ASSOCIATION_ATTEMPTS:
                    raise CatalogVersionConflict("Concurrent catalog updates; the batch was not applied") from exc
                await asyncio.sleep(0.02 * attempt)
        raise AssertionError("unreachable")

    async def _attach_once(
        self,
        tenant: str,
        agent_id: str,
        actor: str,
        batch: dict[tuple[str, str, str], CatalogEntry],
    ) -> tuple[list[str], list[str]]:
        """Run one serializable attempt of an association batch, rolling back on any failure."""
        async with self._connection() as conn:
            await conn.transaction()
            try:
                # fetchval raises driver errors (and cancellation) instead of returning them.
                await conn.fetchval(_ASSOCIATION_ISOLATION_SQL)
                await conn.fetchval(_ASSOCIATION_LOCK_SQL, json.dumps([tenant, agent_id]))
                result = await self._write_associations(conn, tenant, agent_id, actor, batch)
                await conn.commit()
            except BaseException:
                try:
                    await conn.rollback()
                except Exception as exc:  # noqa: BLE001 - the original failure must survive
                    self.logger.warning("Catalog association rollback failed: %s", type(exc).__name__)
                raise
        return result

    async def _write_associations(
        self,
        conn: Any,
        tenant: str,
        agent_id: str,
        actor: str,
        batch: dict[tuple[str, str, str], CatalogEntry],
    ) -> tuple[list[str], list[str]]:
        """Revalidate each source against the transaction snapshot and insert the new ones."""
        associations = await _fetch_rows(conn, _ASSOCIATION_LIST_SQL, tenant, agent_id)
        by_identity = {(row["origin_kind"], row["origin_store"], row["slug"]): row for row in associations}
        taken_names = {row["dataset_name"] for row in associations}
        catalog_rows = await _fetch_rows(conn, _ASSOCIATION_CATALOG_SQL, tenant, [e.name for e in batch.values()])
        rows_by_id = {str(row["entry_id"]): row for row in catalog_rows}

        added: list[str] = []
        existing: list[str] = []
        for identity, entry in batch.items():
            shared_uuid: UUID | None = None
            if entry.entry_id is not None:
                shared_uuid = _as_uuid(entry.entry_id)
                row = rows_by_id.get(str(shared_uuid))
                live = _row_to_entry(row) if row is not None else None
                if (
                    live is None
                    or live.version != entry.version
                    or live.name != entry.name
                    or not _is_attachable(live, tenant)
                    or _slug_identity(live.source_tenant, live.payload.slug) != identity
                    or _is_shadowed(live, entry.name, catalog_rows)
                ):
                    raise CatalogVersionConflict(f"Shared catalog entry for {entry.name!r} changed or is shadowed")
            elif _competes_with_private(identity, entry.name, catalog_rows):
                raise CatalogVersionConflict(f"Dataset name or source {entry.name!r} is in the shared catalog")

            current = by_identity.get(identity)
            if current is not None:
                current_id = current["shared_entry_id"]
                current_uuid = None if current_id is None else _as_uuid(current_id)
                if current["dataset_name"] != entry.name or current_uuid != shared_uuid:
                    raise CatalogVersionConflict(f"Source {identity[2]!r} is already attached differently")
                existing.append(identity[2])
                continue
            if entry.name in taken_names:
                raise CatalogVersionConflict(f"Dataset name {entry.name!r} is used by another source")

            descriptor: dict[str, Any] | None = None
            if shared_uuid is None:
                descriptor = entry.model_dump(mode="json", exclude={"entry_id"})
                if descriptor["metadata"] is not None:
                    descriptor["metadata"].pop(_ASSOCIATION_METADATA_KEY, None)
            inserted = await conn.fetchval(
                _ASSOCIATION_INSERT_SQL, tenant, agent_id, *identity, entry.name, actor, shared_uuid, descriptor
            )
            if inserted is None:
                raise _ConcurrentInsert("Catalog association appeared concurrently")
            taken_names.add(entry.name)
            added.append(identity[2])
        return added, existing

    async def list_query_slugs(self, tenant: str, agent_id: str) -> list[CatalogEntry]:
        """Resolve private descriptors and live shared references for one destination.

        Stale, renamed, colliding or invalid associations are omitted. No grant or
        clearance filtering happens here. A database without the association relation
        has no associations.
        """
        await self._ensure_readable()
        async with self._connection() as conn:
            try:
                associations = await _fetch_rows(conn, _ASSOCIATION_LIST_SQL, tenant, agent_id)
            except Exception as exc:  # noqa: BLE001 - driver error types vary
                if "42P01" not in _sqlstates(exc):
                    raise
                self.logger.info("Catalog association relation is not migrated; no associations")
                return []
            if not associations:
                return []
            names = [row["dataset_name"] for row in associations]
            catalog_rows = await _fetch_rows(conn, _ASSOCIATION_CATALOG_SQL, tenant, names)

        entries: list[CatalogEntry] = []
        for association in associations:
            try:
                entry = _resolve_association(association, tenant, catalog_rows)
            except Exception as exc:  # noqa: BLE001 - one bad row must not hide the others
                self.logger.error(
                    "Skipping invalid catalog association %s (%s)", association["association_id"], type(exc).__name__
                )
                continue
            if entry is not None:
                entries.append(entry)
        return entries

    async def get(self, entry_id: str) -> CatalogEntry | None:
        """Fetch one row using a bound UUID, returning a validated model or ``None``."""
        await self._ensure_readable()
        entry_uuid = _as_uuid(entry_id)
        if entry_uuid is None:
            return None
        async with self._connection() as conn:
            row = await conn.fetch_one(_GET_SQL, entry_uuid)
        return _row_to_entry(row) if row else None

    async def get_many(self, entry_ids: Iterable[str]) -> dict[str, CatalogEntry]:
        """Fetch many rows in one query, keyed by the caller's id strings.

        Ids that do not coerce to ``UUID`` are skipped; an empty input, or one
        with no valid id, returns ``{}`` without a query. Missing ids are absent
        from the result.
        """
        await self._ensure_readable()
        uuid_by_id: dict[str, UUID] = {}
        for entry_id in entry_ids:
            entry_uuid = _as_uuid(entry_id)
            if entry_uuid is not None:
                uuid_by_id[entry_id] = entry_uuid
        if not uuid_by_id:
            return {}
        sql = f"SELECT {_COLUMNS} FROM navigator.data_catalog WHERE entry_id = ANY($1::uuid[])"
        async with self._connection() as conn:
            rows = await _fetch_rows(conn, sql, list(uuid_by_id.values()))
        id_by_uuid = {entry_uuid: entry_id for entry_id, entry_uuid in uuid_by_id.items()}
        result: dict[str, CatalogEntry] = {}
        for row in rows:
            caller_id = id_by_uuid.get(row["entry_id"])
            if caller_id is not None:
                result[caller_id] = _row_to_entry(row)
        return result

    async def list(
        self,
        *,
        tenants: Iterable[str] | None,
        grant: CatalogGrant | None = None,
        include_inactive: bool = False,
        guards_only: bool = False,
    ) -> list[CatalogEntry]:
        """Select globals and allowed namespaces with bound ``ANY`` predicates.

        Global entries plus entries of ``tenants`` (``None`` = every tenant, superuser
        listing only), filtered by ``grant`` and ``include_inactive``. No clearance
        filtering is performed here.
        """
        await self._ensure_readable()
        clauses: list[str] = []
        params: list[Any] = []

        if not include_inactive:
            clauses.append("is_active IS TRUE")

        if guards_only:
            clauses.append("(kind = 'query_slug' OR (tenant IS NULL AND tenant_key IS NOT NULL))")

        if tenants is not None:
            params.append(list(tenants))
            clauses.append(f"(tenant IS NULL OR tenant = ANY(${len(params)}::varchar[]))")

        if grant is not None:
            for field_name, column_name in _GRANT_LIST_COLUMNS:
                values = getattr(grant, field_name)
                if values is not None:
                    params.append(list(values))
                    clauses.append(f"{column_name} = ANY(${len(params)}::varchar[])")
            if grant.tenant is not None:
                params.append(grant.tenant)
                clauses.append(f"(tenant IS NULL OR tenant = ${len(params)})")

        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT {_COLUMNS} FROM navigator.data_catalog{where_sql} ORDER BY name, tenant NULLS FIRST, entry_id"

        async with self._connection() as conn:
            rows = await _fetch_rows(conn, sql, *params)
        entries: list[CatalogEntry] = []
        for row in rows:
            try:
                entries.append(_row_to_entry(row))
            except Exception as exc:  # noqa: BLE001 - one bad row must not disable every gate
                if _guards_other_entries(row):
                    raise
                self.logger.error("Skipping invalid data_catalog row %s (%s)", row["entry_id"], type(exc).__name__)
        return entries

    async def save(
        self,
        entry: CatalogEntry,
        *,
        expected_version: int | None = None,
    ) -> CatalogEntry:
        """Insert or atomically update a row, incrementing its version.

        Passes native Python dicts for ``payload`` and ``metadata`` JSONB columns.
        Raises ``CatalogVersionConflict`` on a version mismatch and ``ValueError`` on
        a duplicate ``(tenant, name)``, duplicate global ``name``, invalid insert
        ``expected_version``, or missing update target.
        """
        await self._ensure_ready()
        payload = entry.payload.model_dump(mode="json")
        metadata = copy.deepcopy(entry.metadata) if entry.metadata is not None else None

        if entry.entry_id is None:
            if expected_version is not None:
                raise ValueError("expected_version cannot be used when inserting a new catalog entry")
            sql = _INSERT_GLOBAL_SQL if entry.tenant is None else _INSERT_TENANT_SQL
            async with self._connection() as conn:
                try:
                    row = await conn.fetch_one(
                        sql,
                        entry.name,
                        entry.tenant,
                        entry.category,
                        entry.data_type,
                        entry.product,
                        int(entry.confidentiality),
                        entry.payload.kind,
                        entry.description,
                        payload,
                        entry.connection_env,
                        entry.tenant_key,
                        entry.source_tenant,
                        metadata,
                        entry.refreshed_at,
                        entry.is_active,
                        1,
                        entry.owner,
                    )
                except Exception as exc:
                    if _is_unique_violation(exc):
                        raise ValueError(
                            f"Catalog entry {entry.name!r} already exists for tenant {entry.tenant!r}"
                        ) from exc
                    raise
            if row is None:
                raise ValueError(f"Catalog entry {entry.name!r} already exists for tenant {entry.tenant!r}")
            return _row_to_entry(row)

        entry_uuid = _as_uuid(entry.entry_id)
        if entry_uuid is None:
            raise ValueError(f"Catalog entry {entry.entry_id!r} does not exist")

        sql = _UPDATE_VERSIONED_SQL if expected_version is not None else _UPDATE_SQL
        extra_args: tuple[Any, ...] = (expected_version,) if expected_version is not None else ()

        async with self._connection() as conn:
            try:
                row = await conn.fetch_one(
                    sql,
                    entry_uuid,
                    entry.name,
                    entry.tenant,
                    entry.category,
                    entry.data_type,
                    entry.product,
                    int(entry.confidentiality),
                    entry.payload.kind,
                    entry.description,
                    payload,
                    entry.connection_env,
                    entry.tenant_key,
                    entry.source_tenant,
                    metadata,
                    entry.refreshed_at,
                    entry.is_active,
                    entry.owner,
                    *extra_args,
                )
            except Exception as exc:
                if _is_unique_violation(exc):
                    raise ValueError(
                        f"Catalog entry {entry.name!r} already exists for tenant {entry.tenant!r}"
                    ) from exc
                raise

            if row is None:
                if expected_version is not None:
                    existing_version = await conn.fetchval(_GET_VERSION_SQL, entry_uuid)
                    if existing_version is not None:
                        raise CatalogVersionConflict(
                            f"Catalog entry {entry.entry_id!r} version conflict "
                            f"(expected {expected_version}, found {existing_version})"
                        )
                raise ValueError(f"Catalog entry {entry.entry_id!r} does not exist")

        return _row_to_entry(row)

    async def delete(self, entry_id: str) -> bool:
        """Delete with ``RETURNING`` using a bound UUID and report row existence."""
        await self._ensure_ready()
        entry_uuid = _as_uuid(entry_id)
        if entry_uuid is None:
            return False
        async with self._connection() as conn:
            deleted = await conn.fetchval(_DELETE_SQL, entry_uuid)
        return deleted is not None
