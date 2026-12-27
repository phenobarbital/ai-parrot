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

from .models import CatalogEntry, CatalogGrant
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
