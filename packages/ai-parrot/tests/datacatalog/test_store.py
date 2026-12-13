"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""

from __future__ import annotations

import copy
import json
import re
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality
from parrot.datacatalog.pg import (
    PgCatalogStore,
    _DDL_STATEMENTS,
    _DELETE_SQL,
    _GET_SQL,
    _GET_VERSION_SQL,
    _INSERT_GLOBAL_SQL,
    _INSERT_TENANT_SQL,
    _UPDATE_SQL,
    _UPDATE_VERSIONED_SQL,
    _row_to_entry,
)
from parrot.datacatalog.store import CatalogStore, CatalogVersionConflict, InMemoryCatalogStore


class _FakeUniqueViolation(Exception):
    """Fake Postgres unique violation carrying SQLSTATE 23505."""

    sqlstate = "23505"


class _FakeConnCtx:
    """Async context manager yielding a recording fake Postgres connection."""

    def __init__(self, conn: _RecordingPgConn) -> None:
        self._conn = conn

    async def __aenter__(self) -> _RecordingPgConn:
        return self._conn

    async def __aexit__(self, *exc_info: Any) -> bool:
        return False


class _RecordingPgConn:
    """In-memory Postgres fake that enforces schema constraints and records bound calls."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, tuple[Any, ...]]] = []
        self.rows: dict[UUID, dict[str, Any]] = {}
        self.execute_side_effect: Any = None
        self.update_side_effect: Any = None

    def _has_unique_conflict(self, *, tenant: str | None, name: str, exclude_id: UUID | None = None) -> bool:
        for row_id, row in self.rows.items():
            if exclude_id is not None and row_id == exclude_id:
                continue
            if row["tenant"] == tenant and row["name"] == name:
                return True
        return False

    async def execute(self, sql: str, *args: Any) -> tuple[None, Any]:
        self.calls.append(("execute", sql, args))
        if self.execute_side_effect is not None:
            return await self.execute_side_effect(sql, *args)
        return (None, None)

    async def fetch_one(self, sql: str, *args: Any) -> dict[str, Any] | None:
        self.calls.append(("fetch_one", sql, args))
        if sql == _GET_SQL:
            assert isinstance(args[0], UUID), "entry_id must be bound as uuid.UUID"
            row = self.rows.get(args[0])
            return copy.deepcopy(row) if row is not None else None

        if sql in (_INSERT_TENANT_SQL, _INSERT_GLOBAL_SQL):
            (
                name,
                tenant,
                category,
                data_type,
                product,
                confidentiality,
                kind,
                description,
                payload,
                connection_env,
                tenant_key,
                source_tenant,
                metadata,
                refreshed_at,
                is_active,
                version,
                owner,
            ) = args
            assert isinstance(payload, dict), "JSONB payload must be passed as a native dict"
            assert metadata is None or isinstance(metadata, dict), "JSONB metadata must be a native dict or None"
            if sql == _INSERT_GLOBAL_SQL:
                assert tenant is None
            else:
                assert tenant is not None
            if self._has_unique_conflict(tenant=tenant, name=name):
                return None
            entry_id = uuid4()
            row = {
                "entry_id": entry_id,
                "name": name,
                "tenant": tenant,
                "category": category,
                "data_type": data_type,
                "product": product,
                "confidentiality": confidentiality,
                "kind": kind,
                "description": description,
                "payload": copy.deepcopy(payload),
                "connection_env": connection_env,
                "tenant_key": tenant_key,
                "source_tenant": source_tenant,
                "metadata": copy.deepcopy(metadata),
                "refreshed_at": refreshed_at,
                "is_active": is_active,
                "version": version,
                "owner": owner,
            }
            self.rows[entry_id] = row
            return copy.deepcopy(row)

        if sql in (_UPDATE_SQL, _UPDATE_VERSIONED_SQL):
            if self.update_side_effect is not None:
                await self.update_side_effect(sql, *args)
            if sql == _UPDATE_VERSIONED_SQL:
                expected_version = args[17]
                args = args[:17]
            else:
                expected_version = None
            (
                entry_id,
                name,
                tenant,
                category,
                data_type,
                product,
                confidentiality,
                kind,
                description,
                payload,
                connection_env,
                tenant_key,
                source_tenant,
                metadata,
                refreshed_at,
                is_active,
                owner,
            ) = args
            assert isinstance(entry_id, UUID), "entry_id must be bound as uuid.UUID"
            assert isinstance(payload, dict), "JSONB payload must be passed as a native dict"
            assert metadata is None or isinstance(metadata, dict), "JSONB metadata must be a native dict or None"
            existing = self.rows.get(entry_id)
            if existing is None:
                return None
            if expected_version is not None and existing["version"] != expected_version:
                return None
            if self._has_unique_conflict(tenant=tenant, name=name, exclude_id=entry_id):
                raise _FakeUniqueViolation("duplicate key value violates unique constraint")
            updated = {
                "entry_id": entry_id,
                "name": name,
                "tenant": tenant,
                "category": category,
                "data_type": data_type,
                "product": product,
                "confidentiality": confidentiality,
                "kind": kind,
                "description": description,
                "payload": copy.deepcopy(payload),
                "connection_env": connection_env,
                "tenant_key": tenant_key,
                "source_tenant": source_tenant,
                "metadata": copy.deepcopy(metadata),
                "refreshed_at": refreshed_at,
                "is_active": is_active,
                "version": existing["version"] + 1,
                "owner": owner,
            }
            self.rows[entry_id] = updated
            return copy.deepcopy(updated)

        raise AssertionError(f"Unexpected fetch_one SQL: {sql}")

    async def fetchval(self, sql: str, *args: Any) -> Any:
        self.calls.append(("fetchval", sql, args))
        if sql == _GET_VERSION_SQL:
            assert isinstance(args[0], UUID)
            row = self.rows.get(args[0])
            return row["version"] if row is not None else None
        if sql == _DELETE_SQL:
            assert isinstance(args[0], UUID)
            return args[0] if self.rows.pop(args[0], None) is not None else None
        raise AssertionError(f"Unexpected fetchval SQL: {sql}")

    async def fetch_all(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append(("fetch_all", sql, args))
        assert sql.startswith("SELECT ") and "FROM navigator.data_catalog" in sql
        rows = [copy.deepcopy(row) for row in self.rows.values()]

        where_match = re.search(r"\bWHERE\s+(.*?)\s+ORDER BY\b", sql)
        if where_match:
            predicates = [part.strip() for part in where_match.group(1).split(" AND ")]
            for predicate in predicates:
                if predicate == "is_active IS TRUE":
                    rows = [row for row in rows if row["is_active"] is True]
                    continue
                tenant_any = re.fullmatch(r"\(tenant IS NULL OR tenant = ANY\(\$(\d+)::varchar\[\]\)\)", predicate)
                if tenant_any:
                    allowed = set(args[int(tenant_any.group(1)) - 1])
                    rows = [row for row in rows if row["tenant"] is None or row["tenant"] in allowed]
                    continue
                tenant_eq = re.fullmatch(r"\(tenant IS NULL OR tenant = \$(\d+)\)", predicate)
                if tenant_eq:
                    target = args[int(tenant_eq.group(1)) - 1]
                    rows = [row for row in rows if row["tenant"] is None or row["tenant"] == target]
                    continue
                col_any = re.fullmatch(r"([a-z_]+) = ANY\(\$(\d+)::varchar\[\]\)", predicate)
                if col_any:
                    col = col_any.group(1)
                    allowed = set(args[int(col_any.group(2)) - 1])
                    rows = [row for row in rows if row[col] in allowed]
                    continue
                raise AssertionError(f"Unrecognized WHERE predicate: {predicate}")

        rows.sort(key=lambda row: (row["name"], row["tenant"] is not None, row["tenant"] or "", str(row["entry_id"])))
        return rows


def _make_pg_store(conn: _RecordingPgConn) -> tuple[PgCatalogStore, MagicMock]:
    """Attach a fresh-connection recording fake AsyncDB factory to PgCatalogStore."""
    store = PgCatalogStore(dsn="postgres://fake")

    def _new_db() -> Any:
        db = MagicMock()
        db.connection = AsyncMock(return_value=_FakeConnCtx(conn))
        return db

    factory = MagicMock(side_effect=_new_db)
    store._get_db = factory  # type: ignore[method-assign]
    return store, factory


def _entry(**overrides: Any) -> CatalogEntry:
    values: dict[str, Any] = {
        "name": "sales",
        "tenant": "epson",
        "category": "finance",
        "data_type": "fact",
        "product": "printers",
        "confidentiality": Confidentiality.INTERNAL,
        "description": "Sales table",
        "payload": {
            "kind": "table",
            "name": "sales",
            "table": "finance.sales",
            "driver": "postgres",
            "permanent_filter": {"region": "us"},
        },
        "connection_env": "FINANCE_DSN",
        "metadata": {"columns": {"amount": "numeric"}},
        "refreshed_at": datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
        "is_active": True,
        "owner": "admin-1",
    }
    values.update(overrides)
    return CatalogEntry.model_validate(values)


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["memory", "pg"])
async def test_store_contract(backend: str) -> None:
    """Exercise CRUD, uniqueness, versions, grant/tenant/active filters, and copy isolation."""
    if backend == "memory":
        store: CatalogStore = InMemoryCatalogStore()
    else:
        conn = _RecordingPgConn()
        store, _ = _make_pg_store(conn)

    assert isinstance(store, CatalogStore)

    # Insert and read back.
    draft = _entry()
    created = await store.save(draft)
    assert created.entry_id is not None
    assert UUID(created.entry_id)
    assert created.version == 1
    assert created.confidentiality is Confidentiality.INTERNAL
    assert created.metadata == {"columns": {"amount": "numeric"}}

    # Copy isolation: mutating draft or returned objects cannot mutate stored records.
    assert draft.metadata is not None
    draft.metadata["columns"]["amount"] = "corrupted"
    assert created.metadata is not None
    created.metadata["columns"]["amount"] = "corrupted"
    fetched = await store.get(created.entry_id)
    assert fetched is not None
    assert fetched.metadata == {"columns": {"amount": "numeric"}}
    assert fetched.payload.permanent_filter == {"region": "us"}

    # Missing and malformed ids return None / False.
    assert await store.get(str(uuid4())) is None
    assert await store.get("not-a-uuid") is None
    assert await store.delete(str(uuid4())) is False
    assert await store.delete("not-a-uuid") is False

    # Insert with expected_version is rejected.
    with pytest.raises(ValueError, match="expected_version"):
        await store.save(_entry(name="invalid_insert"), expected_version=1)

    # Uniqueness (AC 8): duplicate (tenant, name) fails; global + other tenant with same name succeed.
    with pytest.raises(ValueError, match="already exists"):
        await store.save(_entry(name="sales", tenant="epson"))

    global_sales = await store.save(
        _entry(
            name="sales",
            tenant=None,
            tenant_key="program_slug",
            confidentiality=Confidentiality.PUBLIC,
            category="finance",
            data_type="fact",
            product="shared",
        )
    )
    with pytest.raises(ValueError, match="already exists"):
        await store.save(_entry(name="sales", tenant=None, tenant_key="program_slug"))

    hisense_sales = await store.save(
        _entry(
            name="sales",
            tenant="hisense",
            category="finance",
            data_type="dimension",
            product="tvs",
            confidentiality=Confidentiality.RESTRICTED,
        )
    )
    inactive_epson = await store.save(
        _entry(
            name="legacy_orders",
            tenant="epson",
            category="operations",
            data_type=None,
            product=None,
            is_active=False,
        )
    )

    # Versions and compare-and-set.
    v2 = await store.save(fetched.model_copy(update={"description": "Updated v2"}))
    assert v2.version == 2
    assert v2.description == "Updated v2"

    v3 = await store.save(v2.model_copy(update={"description": "Updated v3"}), expected_version=2)
    assert v3.version == 3

    with pytest.raises(CatalogVersionConflict):
        await store.save(v2.model_copy(update={"description": "Stale write"}), expected_version=2)

    still_v3 = await store.get(created.entry_id)
    assert still_v3 is not None and still_v3.version == 3 and still_v3.description == "Updated v3"

    # Renaming an existing row into an existing (tenant, name) fails with ValueError (not CatalogVersionConflict).
    with pytest.raises(ValueError, match="already exists") as rename_err:
        await store.save(inactive_epson.model_copy(update={"name": "sales"}))
    assert not isinstance(rename_err.value, CatalogVersionConflict)

    # Updating a missing entry_id fails with ValueError (not CatalogVersionConflict).
    missing_update = v3.model_copy(update={"entry_id": str(uuid4())})
    with pytest.raises(ValueError, match="does not exist") as missing_err:
        await store.save(missing_update, expected_version=1)
    assert not isinstance(missing_err.value, CatalogVersionConflict)

    # Listing: tenant scoping, tenants=None, empty tenants, include_inactive, grant filters, no clearance drop.
    epson_only = await store.list(tenants=["epson"])
    assert [(e.tenant, e.name) for e in epson_only] == [(None, "sales"), ("epson", "sales")]

    globals_only = await store.list(tenants=())
    assert [(e.tenant, e.name) for e in globals_only] == [(None, "sales")]

    all_active = await store.list(tenants=None)
    assert [(e.tenant, e.name) for e in all_active] == [
        (None, "sales"),
        ("epson", "sales"),
        ("hisense", "sales"),
    ]
    assert {e.confidentiality for e in all_active} == {
        Confidentiality.PUBLIC,
        Confidentiality.INTERNAL,
        Confidentiality.RESTRICTED,
    }

    with_inactive = await store.list(tenants=["epson"], include_inactive=True)
    assert [(e.tenant, e.name) for e in with_inactive] == [
        ("epson", "legacy_orders"),
        (None, "sales"),
        ("epson", "sales"),
    ]

    all_entries = await store.list(tenants=None, grant=CatalogGrant(), include_inactive=True)
    assert [(e.tenant, e.name) for e in all_entries] == [
        ("epson", "legacy_orders"),
        (None, "sales"),
        ("epson", "sales"),
        ("hisense", "sales"),
    ]

    # Grant filtering across every field.
    assert [(e.tenant, e.name) for e in await store.list(tenants=None, grant=CatalogGrant(products=["tvs"]))] == [
        ("hisense", "sales")
    ]
    assert [(e.tenant, e.name) for e in await store.list(tenants=None, grant=CatalogGrant(data_types=["fact"]))] == [
        (None, "sales"),
        ("epson", "sales"),
    ]
    assert [(e.tenant, e.name) for e in await store.list(tenants=None, grant=CatalogGrant(tenant="epson"))] == [
        (None, "sales"),
        ("epson", "sales"),
    ]
    assert (
        await store.list(
            tenants=None,
            grant=CatalogGrant(categories=["finance"], names=["sales"], products=["printers"], tenant="epson"),
        )
    )[0].entry_id == created.entry_id
    assert await store.list(tenants=None, grant=CatalogGrant(categories=[])) == []

    # Mutating a listed entry does not affect stored rows.
    listed = await store.list(tenants=["epson"])
    listed[1].metadata["columns"]["amount"] = "mutated_from_list"  # type: ignore[index]
    recheck = await store.get(created.entry_id)
    assert recheck is not None and recheck.metadata == {"columns": {"amount": "numeric"}}

    # Delete removes only the targeted entry.
    assert await store.delete(hisense_sales.entry_id or "") is True
    assert await store.delete(hisense_sales.entry_id or "") is False
    assert await store.get(hisense_sales.entry_id or "") is None
    assert await store.get(global_sales.entry_id or "") is not None


@pytest.mark.asyncio
async def test_pg_store_fresh_connections_bound_params_and_native_jsonb() -> None:
    """PgCatalogStore uses fresh connections per call, exact DDL, native JSONB, and bound parameters."""
    conn = _RecordingPgConn()
    store, db_factory = _make_pg_store(conn)

    # First operation triggers ensure_schema (1st db) + insert (2nd db).
    saved = await store.save(_entry())
    assert db_factory.call_count == 2
    ddl_calls = [sql for method, sql, _ in conn.calls if method == "execute"]
    assert tuple(ddl_calls) == _DDL_STATEMENTS

    # Check INSERT used native dicts for JSONB payload and metadata (never JSON strings).
    _, insert_sql, insert_args = next(c for c in conn.calls if c[0] == "fetch_one")
    assert insert_sql == _INSERT_TENANT_SQL
    assert isinstance(insert_args[8], dict) and insert_args[8]["kind"] == "table"
    assert isinstance(insert_args[12], dict) and insert_args[12] == {"columns": {"amount": "numeric"}}

    # Subsequent operations do NOT re-run DDL, and each opens a fresh AsyncDB connection.
    assert saved.entry_id is not None
    await store.get(saved.entry_id)
    assert db_factory.call_count == 3
    assert [sql for method, sql, _ in conn.calls if method == "execute"] == list(_DDL_STATEMENTS)

    # list binds every value as a parameter; injection-shaped strings never appear in SQL text.
    malicious = "finance' OR '1'='1"
    grant = CatalogGrant(
        categories=[malicious],
        data_types=["fact"],
        products=["printers"],
        names=["sales"],
        tenant="epson'; DROP TABLE navigator.data_catalog; --",
    )
    await store.list(tenants=["epson"], grant=grant)
    assert db_factory.call_count == 4
    _, list_sql, list_args = next(c for c in conn.calls if c[0] == "fetch_all")
    assert malicious not in list_sql
    assert "DROP TABLE" not in list_sql
    assert "category = ANY($2::varchar[])" in list_sql
    assert "data_type = ANY($3::varchar[])" in list_sql
    assert "product = ANY($4::varchar[])" in list_sql
    assert "name = ANY($5::varchar[])" in list_sql
    assert "(tenant IS NULL OR tenant = $6)" in list_sql
    assert list_args == (
        ["epson"],
        [malicious],
        ["fact"],
        ["printers"],
        ["sales"],
        "epson'; DROP TABLE navigator.data_catalog; --",
    )

    # Conditional update binds expected_version as $18 and UUID as $1.
    updated = await store.save(saved.model_copy(update={"description": "v2"}), expected_version=1)
    assert updated.version == 2
    assert db_factory.call_count == 5
    _, update_sql, update_args = conn.calls[-1]
    assert update_sql == _UPDATE_VERSIONED_SQL
    assert isinstance(update_args[0], UUID)
    assert isinstance(update_args[9], dict)
    assert isinstance(update_args[13], dict)
    assert update_args[17] == 1

    # Delete binds UUID as $1 on a fresh connection.
    assert await store.delete(saved.entry_id) is True
    assert db_factory.call_count == 6
    _, del_sql, del_args = conn.calls[-1]
    assert del_sql == _DELETE_SQL
    assert del_args == (UUID(saved.entry_id),)


@pytest.mark.asyncio
async def test_pg_store_ensure_schema_race_and_error_preservation() -> None:
    """ensure_schema tolerates 'already exists' races and preserves real errors without marking ready."""
    conn = _RecordingPgConn()
    store, _ = _make_pg_store(conn)

    # Real error returned via asyncdb tuple format must propagate and leave _schema_ensured False.
    async def _fail_real(sql: str, *args: Any) -> tuple[None, Any]:
        return (None, RuntimeError("permission denied for schema navigator"))

    conn.execute_side_effect = _fail_real
    with pytest.raises(RuntimeError, match="permission denied"):
        await store.ensure_schema()
    assert store._schema_ensured is False

    # Concurrent DDL "already exists" race is tolerated and marks schema ensured.
    async def _race_exists(sql: str, *args: Any) -> tuple[None, Any]:
        if "CREATE UNIQUE INDEX" in sql:
            raise RuntimeError('relation "data_catalog_global_uq" already exists')
        return (None, None)

    conn.execute_side_effect = _race_exists
    await store.ensure_schema()
    assert store._schema_ensured is True


@pytest.mark.asyncio
async def test_pg_store_preserves_non_unique_update_errors_and_decodes_legacy_jsonb() -> None:
    """Non-unique DB errors propagate unmodified, and legacy stringified JSONB still validates."""
    conn = _RecordingPgConn()
    store, _ = _make_pg_store(conn)
    saved = await store.save(_entry())

    async def _db_down(sql: str, *args: Any) -> None:
        raise ConnectionError("database connection lost")

    conn.update_side_effect = _db_down
    with pytest.raises(ConnectionError, match="database connection lost"):
        await store.save(saved.model_copy(update={"description": "should fail"}), expected_version=1)

    legacy_row = {
        "entry_id": uuid4(),
        "name": "legacy",
        "tenant": None,
        "category": "finance",
        "data_type": "fact",
        "product": None,
        "confidentiality": 0,
        "kind": "query_slug",
        "description": None,
        "payload": json.dumps({"kind": "query_slug", "name": "legacy", "slug": "legacy_slug"}),
        "connection_env": None,
        "tenant_key": "program_slug",
        "source_tenant": "public",
        "metadata": json.dumps({"columns": {"id": "int"}}),
        "refreshed_at": None,
        "is_active": True,
        "version": 4,
        "owner": None,
    }
    parsed = _row_to_entry(legacy_row)
    assert parsed.confidentiality is Confidentiality.PUBLIC
    assert parsed.payload.kind == "query_slug"
    assert parsed.metadata == {"columns": {"id": "int"}}
    assert parsed.version == 4
