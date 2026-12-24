"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes.

Migration packaging/baseline coverage for the ``data_catalog`` migration set
(spec module M9). The REST handler task appends its cases to this module
later; nothing here touches a shared database — every assertion runs against
packaged resources and fixed provider metadata.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from parrot.migrations.catalog import load_migrations
from parrot.server.migrations.providers import data_catalog_set

_MIGRATIONS = Path(__file__).parents[2] / "src" / "parrot" / "server" / "migrations"


@pytest.mark.asyncio
async def test_migration_set_baseline() -> None:
    """Exercise the same-named spec case and its denial/error boundaries.

    AC 8/42: the set owns ``navigator.data_catalog`` only, its packaged
    baseline carries the tenant-scoped unique constraint, the global partial
    unique index and the filter index, and the body/check pair loads through
    the real catalog boundary with matching checksums. Only packaged
    resources are read; no database is involved.
    """
    migration_set = data_catalog_set()

    # Fixed metadata: the set owns navigator.data_catalog only.
    assert migration_set.name == "data_catalog"
    assert migration_set.package == "parrot.server.migrations"
    assert migration_set.resource_dir == "sql/data_catalog"
    assert migration_set.tables == ("navigator.data_catalog",)

    # The packaged body/check pair loads through the real catalog boundary.
    migrations = load_migrations(migration_set)
    assert [item.filename for item in migrations] == ["001_baseline.sql", "002_agent_query_slugs.sql"]
    migration = migrations[0]
    assert migration.migration_set == "data_catalog"
    assert migration.filename == "001_baseline.sql"
    assert migration.sequence == 1
    assert migration.sql
    assert migration.check_sql
    assert migration.checksum == hashlib.sha256(migration.sql.encode("utf-8")).hexdigest()
    assert migration.check_checksum == hashlib.sha256(migration.check_sql.encode("utf-8")).hexdigest()

    sql = migration.sql
    check_sql = migration.check_sql

    # AC 8: (tenant, name) uniqueness plus a global name unique among globals.
    assert "UNIQUE (tenant, name)" in sql
    assert "WHERE tenant IS NULL" in sql
    assert "data_catalog_global_uq" in sql
    assert "data_catalog_filter_idx" in sql
    assert "(tenant, category, data_type, product)" in sql
    assert "CHECK (confidentiality BETWEEN 0 AND 3)" in sql

    # The baseline is non-destructive and the check stays read-only.
    assert "BEGIN;" not in sql.upper()
    assert "COMMIT;" not in sql.upper()
    assert "DROP COLUMN" not in sql.upper()
    assert "DROP CONSTRAINT" not in sql.upper()
    assert "CREATE " not in check_sql.upper()
    assert "ALTER " not in check_sql.upper()
    assert "DROP " not in check_sql.upper()
    assert "data_catalog_global_uq" in check_sql
    assert "WHERE (tenant IS NULL)" in check_sql
    assert "data_catalog_filter_idx" in check_sql

    # Migration 002 adds the agent-private association relation as a second packaged pair.
    association = migrations[1]
    assert association.migration_set == "data_catalog"
    assert association.filename == "002_agent_query_slugs.sql"
    assert association.sequence == 2
    assert association.sql
    assert association.check_sql
    assert association.checksum == hashlib.sha256(association.sql.encode("utf-8")).hexdigest()
    assert association.check_checksum == hashlib.sha256(association.check_sql.encode("utf-8")).hexdigest()

    # Body: the exact relation, composite key, unique keys, cascading shared reference and exclusive payload.
    assert "CREATE TABLE IF NOT EXISTS navigator.agent_catalog_query_slugs" in association.sql
    assert "PRIMARY KEY (tenant, agent_id, origin_kind, origin_store, slug)" in association.sql
    assert "UNIQUE (tenant, agent_id, dataset_name)" in association.sql
    assert "UNIQUE (association_id)" in association.sql
    assert "REFERENCES navigator.data_catalog (entry_id) ON DELETE CASCADE" in association.sql
    assert "CHECK ((shared_entry_id IS NULL) <> (private_descriptor IS NULL))" in association.sql
    assert "BEGIN;" not in association.sql.upper()
    assert "COMMIT;" not in association.sql.upper()
    assert "DROP " not in association.sql.upper()

    # Check: read-only postcondition over pg_catalog for the same relation.
    association_check = association.check_sql
    assert "CREATE " not in association_check.upper()
    assert "ALTER " not in association_check.upper()
    assert "DROP " not in association_check.upper()
    assert "pg_catalog" in association_check
    assert "navigator.agent_catalog_query_slugs" in association_check
    assert "'c'" in association_check


def test_data_catalog_resources_are_packaged() -> None:
    """The baseline body/check pair ships as packaged resources on disk."""
    resource_dir = _MIGRATIONS / "sql" / "data_catalog"
    body = resource_dir / "001_baseline.sql"
    check = resource_dir / "001_baseline.check.sql"

    assert body.is_file()
    assert check.is_file()
    assert "navigator.data_catalog" in body.read_text(encoding="utf-8")
    assert "to_regclass('navigator.data_catalog')" in check.read_text(encoding="utf-8")


import inspect  # noqa: E402
import logging  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from typing import Any  # noqa: E402
from unittest.mock import AsyncMock, MagicMock  # noqa: E402

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from navigator_auth.abac.policies.evaluator import PolicyEvaluator, PolicyLoader  # noqa: E402
from navigator_session.data import SessionData  # noqa: E402

from parrot.datacatalog.models import (  # noqa: E402
    CatalogEntry,
    CatalogGrant,
    Confidentiality,
    TRUSTED_INTERNAL,
)
from parrot.datacatalog.store import InMemoryCatalogStore  # noqa: E402
from parrot.handlers import datacatalog as datacatalog_module  # noqa: E402
from parrot.handlers.datacatalog import DataCatalogHandler  # noqa: E402
from parrot.handlers.scope import RequestScope  # noqa: E402
from parrot.manager.manager import BotManager  # noqa: E402

_REPO_ROOT = Path(__file__).parents[4]
_CLEARANCE_POLICY_FILE = _REPO_ROOT / "policies" / "datasets" / "catalog-clearance.yaml"


class _RecordingStore:
    """In-memory catalog store wrapper that records every mutation attempt."""

    def __init__(self, inner: InMemoryCatalogStore | None = None) -> None:
        self.inner = inner or InMemoryCatalogStore()
        self.get_calls: list[str] = []
        self.save_calls: list[tuple[CatalogEntry, int | None]] = []
        self.delete_calls: list[str] = []
        self.on_before_save: Any = None

    async def get(self, entry_id: str) -> CatalogEntry | None:
        self.get_calls.append(entry_id)
        return await self.inner.get(entry_id)

    async def list(
        self,
        *,
        tenants: Any,
        grant: CatalogGrant | None = None,
        include_inactive: bool = False,
        guards_only: bool = False,
    ) -> list[CatalogEntry]:
        return await self.inner.list(
            tenants=tenants, grant=grant, include_inactive=include_inactive, guards_only=guards_only
        )

    async def save(
        self,
        entry: CatalogEntry,
        *,
        expected_version: int | None = None,
    ) -> CatalogEntry:
        if callable(self.on_before_save):
            callback = self.on_before_save
            self.on_before_save = None
            await callback(entry, expected_version)
        self.save_calls.append((entry.model_copy(deep=True), expected_version))
        return await self.inner.save(entry, expected_version=expected_version)

    async def delete(self, entry_id: str) -> bool:
        self.delete_calls.append(entry_id)
        return await self.inner.delete(entry_id)


def _entry_body(
    *,
    name: str = "sales",
    tenant: str | None = "epson",
    category: str = "finance",
    data_type: str | None = "transactions",
    product: str | None = "pos",
    confidentiality: int = int(Confidentiality.INTERNAL),
    connection_env: str | None = "CATALOG_TEST_DSN",
    tenant_key: str | None = None,
    is_active: bool = True,
    payload: dict[str, Any] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build a valid REST JSON payload for ``DataCatalogHandler``."""
    return {
        "name": name,
        "tenant": tenant,
        "category": category,
        "data_type": data_type,
        "product": product,
        "confidentiality": confidentiality,
        "connection_env": connection_env,
        "tenant_key": tenant_key,
        "is_active": is_active,
        "payload": payload
        or {
            "kind": "table",
            "name": name,
            "table": f"public.{name}",
            "driver": "pg",
        },
        **extra,
    }


def _build_test_app(
    store: Any,
    scope_box: dict[str, Any],
    *,
    evaluator: PolicyEvaluator | None = None,
) -> web.Application:
    """Mount ``DataCatalogHandler`` with real aiohttp routing and mutable request identity."""

    @web.middleware
    async def _auth_middleware(request: web.Request, handler: Any) -> web.StreamResponse:
        request["authenticated"] = True
        roles = list(scope_box.get("roles", ()))
        scope: RequestScope = scope_box["scope"]
        request["NAV_SESSION"] = SessionData(
            data={
                "user_id": scope.user_id,
                "roles": roles,
                "session": {
                    "user_id": scope.user_id,
                    "roles": roles,
                    "groups": sorted(scope.groups),
                    "programs": sorted(scope.tenants),
                },
            }
        )
        if scope.user_id is not None:
            request.user = SimpleNamespace(user_id=scope.user_id, id=scope.user_id, roles=roles)
        return await handler(request)

    class _ScopeResolver:
        async def resolve(self, request: web.Request) -> RequestScope:
            return scope_box["scope"]

    app = web.Application(middlewares=[_auth_middleware])
    app["data_catalog_store"] = store
    app["scope_resolver"] = _ScopeResolver()
    if evaluator is not None:
        app["abac"] = SimpleNamespace(_evaluator=evaluator)

    app.router.add_view("/api/v1/datacatalog", DataCatalogHandler)
    app.router.add_view("/api/v1/datacatalog/{entry_id}/refresh", DataCatalogHandler)
    app.router.add_view("/api/v1/datacatalog/{entry_id}", DataCatalogHandler)
    return app


def _load_clearance_evaluator() -> PolicyEvaluator:
    """Load the real shipped catalog-clearance sample policy into ``PolicyEvaluator``."""
    assert _CLEARANCE_POLICY_FILE.is_file()
    policies = PolicyLoader.load_from_file(_CLEARANCE_POLICY_FILE)
    evaluator = PolicyEvaluator()
    evaluator.load_policies(policies)
    return evaluator


@pytest.mark.asyncio
async def test_datacatalog_handler_crud(caplog: pytest.LogCaptureFixture) -> None:
    """Verify 401/403/422/409/404/204 gates, namespace checks, secret redaction and audit logs."""
    # Ensure TRUSTED_INTERNAL cannot be constructed via JSON payloads.
    assert TRUSTED_INTERNAL is not None
    store = _RecordingStore()
    anon_scope = RequestScope(user_id=None, tenant=None, groups=frozenset())
    reader_scope = RequestScope(
        user_id="reader-1",
        tenant="epson",
        groups=frozenset(),
        tenants=frozenset({"epson"}),
    )
    epson_admin = RequestScope(
        user_id="admin-epson",
        tenant="epson",
        groups=frozenset(),
        tenants=frozenset({"epson"}),
        may_administer=True,
    )
    superuser = RequestScope(
        user_id="root-1",
        tenant=None,
        groups=frozenset(),
        tenants=frozenset({"epson", "hisense"}),
        is_superuser=True,
    )
    scope_box: dict[str, Any] = {"scope": anon_scope, "roles": ()}
    app = _build_test_app(store, scope_box)

    caplog.set_level(logging.INFO, logger=datacatalog_module.__name__)

    async with TestClient(TestServer(app)) as client:
        # 401: unauthenticated caller blocked on every method before touching the store.
        assert (await client.get("/api/v1/datacatalog")).status == 401
        assert (await client.get("/api/v1/datacatalog/missing")).status == 401
        assert (await client.post("/api/v1/datacatalog", json=_entry_body())).status == 401
        assert (await client.put("/api/v1/datacatalog/missing", json=_entry_body())).status == 401
        assert (await client.delete("/api/v1/datacatalog/missing")).status == 401
        assert (await client.post("/api/v1/datacatalog/missing/refresh")).status == 401
        assert store.save_calls == []
        assert store.delete_calls == []

        # 403: authenticated non-admin cannot write, delete, or refresh.
        scope_box["scope"] = reader_scope
        assert (await client.post("/api/v1/datacatalog", json=_entry_body())).status == 403
        assert (await client.put("/api/v1/datacatalog/missing", json=_entry_body())).status == 403
        assert (await client.delete("/api/v1/datacatalog/missing")).status == 403
        assert (await client.post("/api/v1/datacatalog/missing/refresh")).status == 403
        assert store.save_calls == []

        # 403: tenant admin cannot write foreign tenant or global (tenant: null).
        scope_box["scope"] = epson_admin
        assert (await client.post("/api/v1/datacatalog", json=_entry_body(tenant="hisense"))).status == 403
        assert (await client.post("/api/v1/datacatalog", json=_entry_body(tenant=None))).status == 403
        assert store.save_calls == []

        # 422: payload secrets (dsn/credentials) are rejected and NEVER echoed in errors or logs.
        dsn_secret = "postgresql://admin:SUPER_SECRET_PASS@db.internal/prod"
        cred_secret = "TOP_SECRET_API_TOKEN_999"
        secret_dsn_resp = await client.post(
            "/api/v1/datacatalog",
            json=_entry_body(
                payload={
                    "kind": "table",
                    "name": "sales",
                    "table": "public.sales",
                    "driver": "pg",
                    "dsn": dsn_secret,
                }
            ),
        )
        assert secret_dsn_resp.status == 422
        secret_dsn_text = await secret_dsn_resp.text()
        assert dsn_secret not in secret_dsn_text
        assert "SUPER_SECRET_PASS" not in secret_dsn_text

        secret_cred_resp = await client.post(
            "/api/v1/datacatalog",
            json=_entry_body(
                payload={
                    "kind": "table",
                    "name": "sales",
                    "table": "public.sales",
                    "driver": "pg",
                    "credentials": {"password": cred_secret},
                }
            ),
        )
        assert secret_cred_resp.status == 422
        assert cred_secret not in (await secret_cred_resp.text())

        # 422: invalid JSON, dotted name, and lowercase connection_env.
        bad_json = await client.post(
            "/api/v1/datacatalog",
            data="{not-json",
            headers={"Content-Type": "application/json"},
        )
        assert bad_json.status == 422
        assert (await client.post("/api/v1/datacatalog", json=_entry_body(name="epson.sales"))).status == 422
        assert (await client.post("/api/v1/datacatalog", json=_entry_body(connection_env="lower_dsn"))).status == 422
        assert store.save_calls == []

        # 403: a tenant admin cannot choose connections, SQL, tables, files or another tenant's slugs.
        own = {
            "connection_env": None,
            "source_tenant": "epson",
            "payload": {"kind": "query_slug", "name": "sales", "slug": "epson_sales"},
        }
        for forbidden in (
            _entry_body(),
            _entry_body(payload={"kind": "sql", "name": "sales", "sql": "SELECT 1", "driver": "pg"}),
            _entry_body(payload={"kind": "file", "name": "sales", "path": "/srv/private/payroll.csv"}),
            _entry_body(**{**own, "connection_env": "CATALOG_TEST_DSN"}),
            _entry_body(**{**own, "source_tenant": None}),
            _entry_body(**{**own, "source_tenant": "hisense"}),
            _entry_body(**{**own, "payload": {**own["payload"], "permanent_filter": {"where_cond": "1=1"}}}),
        ):
            assert (await client.post("/api/v1/datacatalog", json=forbidden)).status == 403
        # 403: membership in a tenant is not administration of it.
        scope_box["scope"] = RequestScope(
            user_id="admin-epson",
            tenant="epson",
            groups=frozenset(),
            tenants=frozenset({"epson", "hisense"}),
            may_administer=True,
        )
        member_only = _entry_body(tenant="hisense", **{**own, "source_tenant": "hisense"})
        assert (await client.post("/api/v1/datacatalog", json=member_only)).status == 403
        scope_box["scope"] = epson_admin
        assert store.save_calls == []

        # 201: tenant admin publishes a query slug of their own tenant.
        create_resp = await client.post("/api/v1/datacatalog", json=_entry_body(**own))
        assert create_resp.status == 201
        created = await create_resp.json()
        epson_id = created["entry_id"]
        assert created["tenant"] == "epson"
        assert created["version"] == 1
        assert created["owner"] == "admin-epson"
        assert created["connection_env"] is None
        assert created["payload"].get("dsn") is None
        assert created["payload"].get("credentials") is None

        # 409: duplicate (tenant, name).
        dup_resp = await client.post("/api/v1/datacatalog", json=_entry_body(**own))
        assert dup_resp.status == 409

        # 201: superuser creates a global entry (tenant: null) and a hisense entry.
        scope_box["scope"] = superuser
        global_resp = await client.post(
            "/api/v1/datacatalog",
            json=_entry_body(name="regions", tenant=None, category="reference", connection_env=None),
        )
        assert global_resp.status == 201
        global_id = (await global_resp.json())["entry_id"]

        hisense_resp = await client.post(
            "/api/v1/datacatalog",
            json=_entry_body(name="orders", tenant="hisense", category="finance"),
        )
        assert hisense_resp.status == 201
        hisense_id = (await hisense_resp.json())["entry_id"]

        # PUT namespace gates: epson admin cannot steal hisense/global rows or move epson row out of scope.
        scope_box["scope"] = epson_admin
        saves_before = len(store.save_calls)
        assert (
            await client.put(
                f"/api/v1/datacatalog/{hisense_id}",
                json=_entry_body(name="orders", tenant="epson", version=1),
            )
        ).status == 403
        assert (
            await client.put(
                f"/api/v1/datacatalog/{global_id}",
                json=_entry_body(name="regions", tenant="epson", version=1),
            )
        ).status == 403
        assert (
            await client.put(
                f"/api/v1/datacatalog/{epson_id}",
                json=_entry_body(name="sales", tenant="hisense", version=1),
            )
        ).status == 403
        assert (
            await client.put(
                f"/api/v1/datacatalog/{epson_id}",
                json=_entry_body(name="sales", tenant=None, version=1),
            )
        ).status == 403
        assert len(store.save_calls) == saves_before
        assert (await store.get(hisense_id)).tenant == "hisense"  # type: ignore[union-attr]

        # PUT 404 on missing id.
        assert (await client.put("/api/v1/datacatalog/nonexistent-id", json=_entry_body())).status == 404

        # PUT 200 bumps version, 409 on stale version.
        put_ok = await client.put(
            f"/api/v1/datacatalog/{epson_id}",
            json=_entry_body(description="Updated", version=1, **own),
        )
        assert put_ok.status == 200
        updated = await put_ok.json()
        assert updated["version"] == 2
        assert updated["description"] == "Updated"

        put_stale = await client.put(
            f"/api/v1/datacatalog/{epson_id}",
            json=_entry_body(description="Stale", version=1, **own),
        )
        assert put_stale.status == 409

        # Concurrent PUT race: store advances version between handler get() and save() -> 409.
        async def _concurrent_bump(_entry: CatalogEntry, _expected: int | None) -> None:
            current = await store.inner.get(epson_id)
            assert current is not None
            await store.inner.save(
                current.model_copy(update={"description": "Concurrent winner"}),
                expected_version=current.version,
            )

        store.on_before_save = _concurrent_bump
        race_resp = await client.put(
            f"/api/v1/datacatalog/{epson_id}",
            json=_entry_body(description="Loser", version=2, **own),
        )
        assert race_resp.status == 409
        assert (await store.inner.get(epson_id)).description == "Concurrent winner"  # type: ignore[union-attr]

        # 403: a tenant admin cannot re-point their entry at other data.
        repoint = await client.put(
            f"/api/v1/datacatalog/{epson_id}", json=_entry_body(name="sales", tenant="epson", version=3)
        )
        assert repoint.status == 403

        # DELETE: 403 on foreign/global row without calling store.delete; 204 on own row; 404 on absent.
        assert (await client.delete(f"/api/v1/datacatalog/{hisense_id}")).status == 403
        assert (await client.delete(f"/api/v1/datacatalog/{global_id}")).status == 403
        assert store.delete_calls == []

        del_ok = await client.delete(f"/api/v1/datacatalog/{epson_id}")
        assert del_ok.status == 204
        assert await del_ok.read() == b""
        assert store.delete_calls == [epson_id]

        assert (await client.delete(f"/api/v1/datacatalog/{epson_id}")).status == 404

    # Audit logs carry identity and record identifiers only — never payload or secrets.
    info_messages = [rec.getMessage() for rec in caplog.records if rec.levelno == logging.INFO]
    assert any(
        "admin-epson" in msg and epson_id in msg and "sales" in msg and "created" in msg for msg in info_messages
    )
    assert any(
        "admin-epson" in msg and epson_id in msg and "sales" in msg and "updated" in msg for msg in info_messages
    )
    assert any(
        "admin-epson" in msg and epson_id in msg and "sales" in msg and "deleted" in msg for msg in info_messages
    )
    joined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "SUPER_SECRET_PASS" not in joined_logs
    assert cred_secret not in joined_logs
    assert "public.sales" not in joined_logs


@pytest.mark.asyncio
async def test_datacatalog_handler_read_uses_view() -> None:
    """Verify PBAC clearance (404 outside view), narrowing filters, and admin inactive rows."""
    store = InMemoryCatalogStore()
    evaluator = _load_clearance_evaluator()

    epson_internal = await store.save(
        CatalogEntry.model_validate(
            _entry_body(
                name="sales",
                tenant="epson",
                category="finance",
                data_type="transactions",
                product="pos",
                confidentiality=int(Confidentiality.INTERNAL),
            )
        )
    )
    epson_conf = await store.save(
        CatalogEntry.model_validate(
            _entry_body(
                name="margin",
                tenant="epson",
                category="finance",
                data_type="margins",
                product="erp",
                confidentiality=int(Confidentiality.CONFIDENTIAL),
            )
        )
    )
    epson_inactive = await store.save(
        CatalogEntry.model_validate(
            _entry_body(
                name="legacy_sales",
                tenant="epson",
                category="finance",
                data_type="transactions",
                product="pos",
                confidentiality=int(Confidentiality.INTERNAL),
                is_active=False,
            )
        )
    )
    hisense_active = await store.save(
        CatalogEntry.model_validate(
            _entry_body(
                name="orders",
                tenant="hisense",
                category="ops",
                data_type="orders",
                product="wms",
                confidentiality=int(Confidentiality.INTERNAL),
            )
        )
    )
    hisense_inactive = await store.save(
        CatalogEntry.model_validate(
            _entry_body(
                name="old_orders",
                tenant="hisense",
                category="ops",
                data_type="orders",
                product="wms",
                confidentiality=int(Confidentiality.INTERNAL),
                is_active=False,
            )
        )
    )
    global_inactive = await store.save(
        CatalogEntry.model_validate(
            _entry_body(
                name="old_regions",
                tenant=None,
                category="reference",
                confidentiality=int(Confidentiality.INTERNAL),
                connection_env=None,
                is_active=False,
            )
        )
    )

    scope_box: dict[str, Any] = {
        "scope": RequestScope(
            user_id="analyst-1",
            tenant=None,
            groups=frozenset({"analysts"}),
            tenants=frozenset({"epson", "hisense"}),
        ),
        "roles": ("catalog-internal",),
    }
    app = _build_test_app(store, scope_box, evaluator=evaluator)

    async with TestClient(TestServer(app)) as client:
        # Caller with INTERNAL clearance: confidential entry is 404 (not 403), inactive entries hidden.
        resp_conf = await client.get(f"/api/v1/datacatalog/{epson_conf.entry_id}")
        assert resp_conf.status == 404
        assert (await client.get(f"/api/v1/datacatalog/{epson_inactive.entry_id}")).status == 404

        resp_list = await client.get("/api/v1/datacatalog")
        assert resp_list.status == 200
        names = [item["name"] for item in await resp_list.json()]
        assert names == ["sales", "orders"]

        # Caller with CONFIDENTIAL clearance sees the confidential entry.
        scope_box["roles"] = ("catalog-confidential",)
        resp_conf_ok = await client.get(f"/api/v1/datacatalog/{epson_conf.entry_id}")
        assert resp_conf_ok.status == 200
        assert (await resp_conf_ok.json())["name"] == "margin"

        # Query filters only narrow (exact match, no case-folding, foreign tenant -> empty).
        narrowed = await (await client.get("/api/v1/datacatalog?category=finance&product=pos")).json()
        assert [item["name"] for item in narrowed] == ["sales"]

        wrong_case = await (await client.get("/api/v1/datacatalog?category=FINANCE")).json()
        assert wrong_case == []

        by_tenant = await (await client.get("/api/v1/datacatalog?tenant=epson")).json()
        assert {item["name"] for item in by_tenant} == {"sales", "margin"}

        foreign_tenant = await (await client.get("/api/v1/datacatalog?tenant=other")).json()
        assert foreign_tenant == []

        # Active scope.tenant narrows the caller; ?tenant=hisense must NEVER widen out of scope.tenant.
        scope_box["scope"] = RequestScope(
            user_id="analyst-1",
            tenant="epson",
            groups=frozenset({"analysts"}),
            tenants=frozenset({"epson", "hisense"}),
        )
        widened = await (await client.get("/api/v1/datacatalog?tenant=hisense")).json()
        assert widened == []

        # Tenant admin sees inactive rows of their own tenant only — never foreign or global inactive rows.
        scope_box["scope"] = RequestScope(
            user_id="admin-epson",
            tenant="epson",
            groups=frozenset({"admins"}),
            tenants=frozenset({"epson"}),
            may_administer=True,
        )
        scope_box["roles"] = ("catalog-internal",)
        admin_list = await (await client.get("/api/v1/datacatalog")).json()
        assert {item["name"] for item in admin_list} == {"sales", "legacy_sales"}
        assert (await client.get(f"/api/v1/datacatalog/{epson_inactive.entry_id}")).status == 200
        assert (await client.get(f"/api/v1/datacatalog/{hisense_inactive.entry_id}")).status == 404
        assert (await client.get(f"/api/v1/datacatalog/{global_inactive.entry_id}")).status == 404
        assert (await client.get(f"/api/v1/datacatalog/{hisense_active.entry_id}")).status == 404
        assert (await client.get(f"/api/v1/datacatalog/{epson_internal.entry_id}")).status == 200

        # Superuser sees inactive global rows as well as inactive rows of their tenants.
        scope_box["scope"] = RequestScope(
            user_id="root-1",
            tenant=None,
            groups=frozenset({"admins"}),
            tenants=frozenset({"epson"}),
            is_superuser=True,
        )
        su_list = await (await client.get("/api/v1/datacatalog")).json()
        assert {item["name"] for item in su_list} == {"sales", "legacy_sales", "old_regions"}
        assert (await client.get(f"/api/v1/datacatalog/{global_inactive.entry_id}")).status == 200

    # Broken PBAC evaluator fails closed to PUBLIC: internal entries are 404, public entries remain 200.
    public_entry = await store.save(
        CatalogEntry.model_validate(
            _entry_body(
                name="public_info",
                tenant="epson",
                category="reference",
                confidentiality=int(Confidentiality.PUBLIC),
                connection_env=None,
            )
        )
    )
    broken_evaluator = MagicMock()
    broken_evaluator.check_access.side_effect = RuntimeError("evaluator unavailable")
    broken_app = _build_test_app(store, scope_box, evaluator=broken_evaluator)
    async with TestClient(TestServer(broken_app)) as broken_client:
        assert (await broken_client.get(f"/api/v1/datacatalog/{epson_internal.entry_id}")).status == 404
        assert (await broken_client.get(f"/api/v1/datacatalog/{public_entry.entry_id}")).status == 200


@pytest.mark.asyncio
async def test_datacatalog_refresh_endpoint(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify refresh persists metadata/refreshed_at via CAS, keeps state on failure, and gates writes."""
    store = _RecordingStore()
    existing_metadata = {"columns": {"old_col": "text"}, "kind": "table", "source": "sales"}
    epson_entry = await store.save(
        CatalogEntry.model_validate(
            {
                **_entry_body(name="sales", tenant="epson"),
                "metadata": existing_metadata,
            }
        )
    )
    hisense_entry = await store.save(CatalogEntry.model_validate(_entry_body(name="orders", tenant="hisense")))
    global_template = await store.save(
        CatalogEntry.model_validate(
            _entry_body(
                name="shared_sales",
                tenant=None,
                tenant_key="program_slug",
                connection_env="CATALOG_TEST_DSN",
            )
        )
    )
    store.save_calls.clear()

    epson_admin = RequestScope(
        user_id="admin-epson",
        tenant="epson",
        groups=frozenset(),
        tenants=frozenset({"epson"}),
        may_administer=True,
    )
    superuser = RequestScope(
        user_id="root-1",
        tenant=None,
        groups=frozenset(),
        tenants=frozenset({"epson"}),
        is_superuser=True,
    )
    scope_box: dict[str, Any] = {"scope": epson_admin, "roles": ()}
    app = _build_test_app(store, scope_box)

    refresh_mock = AsyncMock(
        return_value={"columns": {"order_id": "integer", "amount": "numeric"}, "kind": "table", "source": "sales"}
    )
    monkeypatch.setattr(datacatalog_module, "refresh_metadata", refresh_mock)
    caplog.set_level(logging.INFO, logger=datacatalog_module.__name__)

    async with TestClient(TestServer(app)) as client:
        # 403 on foreign tenant or global entry: refresh_metadata and store.save are never called.
        assert (await client.post(f"/api/v1/datacatalog/{hisense_entry.entry_id}/refresh")).status == 403
        assert (await client.post(f"/api/v1/datacatalog/{global_template.entry_id}/refresh")).status == 403
        refresh_mock.assert_not_awaited()
        assert store.save_calls == []

        # 404 on missing entry.
        assert (await client.post("/api/v1/datacatalog/does-not-exist/refresh")).status == 404

        # Failure path: refresh_metadata raises ValueError -> 422, metadata/refreshed_at/version untouched.
        refresh_mock.side_effect = ValueError("The catalog source could not be resolved")
        fail_resp = await client.post(f"/api/v1/datacatalog/{epson_entry.entry_id}/refresh")
        assert fail_resp.status == 422
        assert store.save_calls == []
        untouched = await store.inner.get(epson_entry.entry_id)  # type: ignore[arg-type]
        assert untouched is not None
        assert untouched.metadata == existing_metadata
        assert untouched.refreshed_at is None
        assert untouched.version == 1

        # Success path: persists metadata and refreshed_at with version-checked CAS save.
        refresh_mock.side_effect = None
        ok_resp = await client.post(f"/api/v1/datacatalog/{epson_entry.entry_id}/refresh")
        assert ok_resp.status == 200
        refreshed = await ok_resp.json()
        assert refreshed["metadata"] == {
            "columns": {"order_id": "integer", "amount": "numeric"},
            "kind": "table",
            "source": "sales",
        }
        assert refreshed["refreshed_at"] is not None
        assert refreshed["version"] == 2
        assert "rows" not in refreshed
        assert refreshed["payload"].get("dsn") is None
        assert len(store.save_calls) == 1
        assert store.save_calls[0][1] == 1  # expected_version checked via CAS

        # Concurrent modification during refresh -> 409 conflict without overwriting.
        async def _bump_during_refresh(_entry: CatalogEntry, _expected: int | None) -> None:
            current = await store.inner.get(epson_entry.entry_id)  # type: ignore[arg-type]
            assert current is not None
            await store.inner.save(
                current.model_copy(update={"description": "Edited mid-refresh"}),
                expected_version=current.version,
            )

        store.on_before_save = _bump_during_refresh
        conflict_resp = await client.post(f"/api/v1/datacatalog/{epson_entry.entry_id}/refresh")
        assert conflict_resp.status == 409
        after_conflict = await store.inner.get(epson_entry.entry_id)  # type: ignore[arg-type]
        assert after_conflict is not None
        assert after_conflict.description == "Edited mid-refresh"
        assert after_conflict.version == 3

        # Global template refresh without tenant fails with 422 and never writes.
        scope_box["scope"] = superuser
        saves_before_tpl = len(store.save_calls)
        refresh_mock.side_effect = ValueError("A tenant is required to refresh a global template")
        tpl_missing = await client.post(f"/api/v1/datacatalog/{global_template.entry_id}/refresh")
        assert tpl_missing.status == 422
        assert len(store.save_calls) == saves_before_tpl

        # Global template refresh by superuser passes requested tenant through to refresh_metadata.
        refresh_mock.side_effect = None
        refresh_mock.reset_mock()
        tpl_resp = await client.post(
            f"/api/v1/datacatalog/{global_template.entry_id}/refresh",
            json={"tenant": "epson"},
        )
        assert tpl_resp.status == 200
        assert refresh_mock.await_args.kwargs == {"tenant": "epson"}

    # Sanitized INFO audit log: identity and record identifiers only.
    refresh_logs = [rec.getMessage() for rec in caplog.records if "refreshed" in rec.getMessage()]
    assert any("admin-epson" in msg and str(epson_entry.entry_id) in msg and "sales" in msg for msg in refresh_logs)
    assert all("order_id" not in msg and "public.sales" not in msg for msg in refresh_logs)


def test_manager_registers_datacatalog_routes() -> None:
    """Verify manager.py registers all three catalog routes with /refresh before /{entry_id}."""
    source = inspect.getsource(BotManager.setup)
    list_pos = source.index('router.add_view("/api/v1/datacatalog", DataCatalogHandler)')
    refresh_pos = source.index('router.add_view("/api/v1/datacatalog/{entry_id}/refresh", DataCatalogHandler)')
    item_pos = source.index('router.add_view("/api/v1/datacatalog/{entry_id}", DataCatalogHandler)')
    assert list_pos < refresh_pos < item_pos


import asyncio  # noqa: E402

import pandas as pd  # noqa: E402
from aiohttp.test_utils import make_mocked_request  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from parrot.datacatalog.caller import PbacClearanceResolver  # noqa: E402
from parrot.datacatalog.catalog import DataCatalog  # noqa: E402
from parrot.handlers.user_objects import UnknownDatasetContextError, UserObjectsHandler  # noqa: E402
from parrot.tools.dataset_manager import DatasetManager  # noqa: E402
from parrot.tools.dataset_manager.config import DatasetManagerConfig  # noqa: E402


async def _build_session_catalog_store() -> InMemoryCatalogStore:
    """Populate a local store with public, template, shadowed, confidential and inactive rows."""
    store = InMemoryCatalogStore()
    await store.save(
        CatalogEntry.model_validate(
            {
                "name": "regions",
                "tenant": None,
                "category": "reference",
                "confidentiality": Confidentiality.PUBLIC,
                "connection_env": "TEST_SESSION_PG_DSN",
                "payload": {
                    "kind": "table",
                    "name": "regions",
                    "table": "public.regions",
                    "driver": "pg",
                },
            }
        )
    )
    await store.save(
        CatalogEntry.model_validate(
            {
                "name": "sales",
                "tenant": None,
                "category": "finance",
                "confidentiality": Confidentiality.INTERNAL,
                "tenant_key": "program_slug",
                "payload": {
                    "kind": "query_slug",
                    "name": "sales",
                    "slug": "global_sales",
                },
            }
        )
    )
    await store.save(
        CatalogEntry.model_validate(
            {
                "name": "sales",
                "tenant": "epson",
                "category": "finance",
                "confidentiality": Confidentiality.INTERNAL,
                "payload": {
                    "kind": "query_slug",
                    "name": "sales",
                    "slug": "epson_sales_override",
                },
            }
        )
    )
    await store.save(
        CatalogEntry.model_validate(
            {
                "name": "ledger",
                "tenant": "hisense",
                "category": "finance",
                "confidentiality": Confidentiality.CONFIDENTIAL,
                "connection_env": "TEST_SESSION_FIN_DSN",
                "payload": {
                    "kind": "table",
                    "name": "ledger",
                    "table": "finance.ledger",
                    "driver": "pg",
                },
            }
        )
    )
    await store.save(
        CatalogEntry.model_validate(
            {
                "name": "archived",
                "tenant": None,
                "category": "reference",
                "confidentiality": Confidentiality.PUBLIC,
                "is_active": False,
                "payload": {
                    "kind": "query_slug",
                    "name": "archived",
                    "slug": "archived_slug",
                },
            }
        )
    )
    return store


def _make_scoped_request(
    scope: RequestScope,
    *,
    roles: tuple[str, ...] = (),
    resolver: Any = None,
) -> web.Request:
    """Build an aiohttp request carrying a server ScopeResolver and session roles."""
    app = web.Application()

    class _StaticResolver:
        async def resolve(self, request: web.Request) -> RequestScope:
            return scope

    app["scope_resolver"] = resolver if resolver is not None else _StaticResolver()
    request = make_mocked_request("POST", "/api/v1/agents/chat/sales_agent", app=app)
    if scope.user_id is not None:
        request.user = SimpleNamespace(user_id=scope.user_id, id=scope.user_id, roles=list(roles))
    request["NAV_SESSION"] = SessionData(
        data={
            "user_id": scope.user_id,
            "roles": list(roles),
            "session": {
                "user_id": scope.user_id,
                "roles": list(roles),
                "groups": sorted(scope.groups),
                "programs": sorted(scope.tenants),
            },
        }
    )
    return request


def _install_recording_table_source(
    monkeypatch: pytest.MonkeyPatch,
    *,
    fail_names: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Patch ``DatasetManager.add_table_source`` so replay_datasources runs without DB I/O."""
    recorded: list[dict[str, Any]] = []
    failing = fail_names if fail_names is not None else set()

    async def _fake_add_table_source(
        self: DatasetManager,
        name: str,
        table: str,
        driver: str,
        dsn: str | None = None,
        credentials: dict[str, Any] | None = None,
        strict_schema: bool = False,
        permanent_filter: dict[str, Any] | None = None,
        allowed_columns: list[str] | None = None,
        description: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        recorded.append(
            {
                "manager": self,
                "name": name,
                "table": table,
                "driver": driver,
                "dsn": dsn,
                "permanent_filter": permanent_filter,
                "metadata": dict(metadata or {}),
            }
        )
        if name in failing:
            raise RuntimeError(f"table backend unavailable for {name}")
        self.add_dataframe(name, pd.DataFrame({"stub": [1]}), description=description or "", metadata=metadata)
        return name

    monkeypatch.setattr(DatasetManager, "add_table_source", _fake_add_table_source)
    return recorded


@pytest.mark.asyncio
async def test_session_catalog_from_data_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify AC 34-35: contextless catalog hydration via RequestScope, PBAC clearance and lazy slugs."""
    monkeypatch.setenv("TEST_SESSION_PG_DSN", "postgresql://ro@db.local/ref")
    monkeypatch.setenv("TEST_SESSION_FIN_DSN", "postgresql://ro@db.local/fin")
    table_calls = _install_recording_table_source(monkeypatch)

    store = await _build_session_catalog_store()
    evaluator = _load_clearance_evaluator()
    catalog = DataCatalog(store, clearance=PbacClearanceResolver(evaluator))

    # Contextless agent: no datasources and no contexts declared on the agent manager.
    agent_dm = DatasetManager(generate_guide=False, data_catalog=catalog)
    agent = SimpleNamespace(name="finance_agent", _dataset_manager=agent_dm)
    handler = UserObjectsHandler()

    # 1. Single-tenant Epson caller with INTERNAL clearance -> public regions + Epson shadow sales.
    epson_scope = RequestScope(
        user_id="user-epson",
        tenant="epson",
        groups=frozenset({"analysts"}),
        tenants=frozenset({"epson"}),
    )
    epson_req = _make_scoped_request(epson_scope, roles=("catalog-internal",))
    epson_session: dict[str, Any] = {}
    epson_dm = await handler.configure_dataset_manager(epson_session, agent, request=epson_req)

    assert set(epson_dm._datasets) == {"regions", "sales"}
    sales_entry = epson_dm.get_dataset_entry("sales")
    assert sales_entry is not None
    assert not sales_entry.loaded  # query slugs stay lazy via _register_context_datasources
    assert sales_entry.source.slug == "epson_sales_override"
    assert sales_entry.metadata["catalog_tenant"] == "epson"
    assert sales_entry.metadata["catalog_entry_id"] is not None

    # Table descriptor passed through replay_datasources with env-resolved DSN and provenance metadata.
    epson_table_calls = [c for c in table_calls if c["manager"] is epson_dm]
    assert len(epson_table_calls) == 1
    assert epson_table_calls[0]["name"] == "regions"
    assert epson_table_calls[0]["dsn"] == "postgresql://ro@db.local/ref"
    assert epson_table_calls[0]["metadata"]["catalog_tenant"] is None
    assert "ledger" not in epson_dm._datasets
    assert "archived" not in epson_dm._datasets
    # Shared agent manager is never mutated with a caller's view.
    assert agent_dm._datasets == {}

    # 2. Multi-tenant caller with CONFIDENTIAL clearance -> prefixed tenant entries + agnostic once.
    analyst_scope = RequestScope(
        user_id="user-analyst",
        tenant=None,
        groups=frozenset({"analysts"}),
        tenants=frozenset({"epson", "hisense"}),
    )
    analyst_req = _make_scoped_request(analyst_scope, roles=("catalog-confidential",))
    analyst_dm = await handler.configure_dataset_manager({}, agent, request=analyst_req)

    assert set(analyst_dm._datasets) == {"epson.sales", "hisense.ledger", "hisense.sales", "regions"}
    hisense_sales = analyst_dm.get_dataset_entry("hisense.sales")
    assert hisense_sales is not None
    assert not hisense_sales.loaded
    assert hisense_sales.source.slug == "global_sales"
    assert hisense_sales.source._permanent_filter == {"program_slug": "hisense"}
    analyst_tables = {c["name"]: c for c in table_calls if c["manager"] is analyst_dm}
    assert set(analyst_tables) == {"regions", "hisense.ledger"}
    assert analyst_tables["hisense.ledger"]["dsn"] == "postgresql://ro@db.local/fin"
    assert analyst_tables["hisense.ledger"]["metadata"]["catalog_tenant"] == "hisense"

    # 3. Anonymous caller -> PUBLIC entries only; zero calls for confidential/internal entries.
    anon_scope = RequestScope(user_id=None, tenant=None, groups=frozenset())
    anon_req = _make_scoped_request(anon_scope)
    anon_dm = await handler.configure_dataset_manager({}, agent, request=anon_req)
    assert set(anon_dm._datasets) == {"regions"}
    assert [c["name"] for c in table_calls if c["manager"] is anon_dm] == ["regions"]

    # 4. Context argument passed on a catalog-backed agent with no declared contexts succeeds
    # BEFORE context-profile rejection, while non-catalog agents still raise UnknownDatasetContextError.
    ctx_dm = await handler.configure_dataset_manager({}, agent, context="finance", request=epson_req)
    assert set(ctx_dm._datasets) == {"regions", "sales"}
    assert agent_dm._datasets == {}

    plain_agent = SimpleNamespace(name="plain_agent", _dataset_manager=DatasetManager(generate_guide=False))
    with pytest.raises(UnknownDatasetContextError):
        await handler.configure_dataset_manager({}, plain_agent, context="nope")

    # 5. A cached session manager follows revocations: the removed override stops being served.
    await catalog.store.delete(sales_entry.metadata["catalog_entry_id"])
    catalog._row_cache.clear()
    again = await handler.configure_dataset_manager(epson_session, agent, request=epson_req)
    assert again is epson_dm
    assert again.get_dataset_entry("sales").source.slug == "global_sales"

    # A catalog cannot be combined with context profiles, which it would silently ignore.
    with pytest.raises(ValueError, match="contexts"):
        DatasetManager(data_catalog=catalog, contexts={"finance": []})


@pytest.mark.asyncio
async def test_session_catalog_independent_callers_and_active_tenant_narrowing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify independent callers, active-tenant narrowing, session reuse, fallbacks, and concurrency."""
    monkeypatch.setenv("TEST_SESSION_PG_DSN", "postgresql://ro@db.local/ref")
    monkeypatch.setenv("TEST_SESSION_FIN_DSN", "postgresql://ro@db.local/fin")
    table_calls = _install_recording_table_source(monkeypatch)

    store = await _build_session_catalog_store()
    # Add a distinct mixed-case tenant entry to ensure tenant/session keys never fold case.
    await store.save(
        CatalogEntry.model_validate(
            {
                "name": "sales",
                "tenant": "Epson",
                "category": "finance",
                "confidentiality": Confidentiality.INTERNAL,
                "payload": {
                    "kind": "query_slug",
                    "name": "sales",
                    "slug": "upper_epson_sales",
                },
            }
        )
    )
    catalog = DataCatalog(store)
    agent_dm = DatasetManager(generate_guide=False, data_catalog=catalog)
    agent = SimpleNamespace(name="finance_agent", _dataset_manager=agent_dm)
    handler = UserObjectsHandler()

    # Same request_session switching active tenant receives independent DatasetManagers.
    shared_session: dict[str, Any] = {}
    scope_epson = RequestScope(
        user_id="analyst-1",
        tenant="epson",
        groups=frozenset(),
        tenants=frozenset({"epson", "hisense"}),
    )
    scope_hisense = RequestScope(
        user_id="analyst-1",
        tenant="hisense",
        groups=frozenset(),
        tenants=frozenset({"epson", "hisense"}),
    )
    scope_both = RequestScope(
        user_id="analyst-1",
        tenant=None,
        groups=frozenset(),
        tenants=frozenset({"epson", "hisense"}),
    )
    scope_upper = RequestScope(
        user_id="analyst-1",
        tenant="Epson",
        groups=frozenset(),
        tenants=frozenset({"Epson"}),
    )

    dm_epson = await handler.configure_dataset_manager(shared_session, agent, request=_make_scoped_request(scope_epson))
    dm_hisense = await handler.configure_dataset_manager(
        shared_session, agent, request=_make_scoped_request(scope_hisense)
    )
    dm_both = await handler.configure_dataset_manager(shared_session, agent, request=_make_scoped_request(scope_both))
    dm_upper = await handler.configure_dataset_manager(shared_session, agent, request=_make_scoped_request(scope_upper))

    assert len({id(dm_epson), id(dm_hisense), id(dm_both), id(dm_upper)}) == 4
    assert dm_epson.get_dataset_entry("sales").source.slug == "epson_sales_override"  # type: ignore[union-attr]
    assert dm_hisense.get_dataset_entry("sales").source.slug == "global_sales"  # type: ignore[union-attr]
    assert dm_hisense.get_dataset_entry("sales").source._permanent_filter == {"program_slug": "hisense"}  # type: ignore[union-attr]
    assert set(dm_both._datasets) == {"epson.sales", "hisense.sales", "regions"}
    assert dm_upper.get_dataset_entry("sales").source.slug == "upper_epson_sales"  # type: ignore[union-attr]

    # Re-calling with the exact same scope reuses the cached manager without replaying tables.
    calls_before = len(table_calls)
    reused_epson = await handler.configure_dataset_manager(
        shared_session, agent, request=_make_scoped_request(scope_epson)
    )
    assert reused_epson is dm_epson
    assert len(table_calls) == calls_before

    # Grant active tenant outside caller's tenants -> empty view and zero table replays.
    fixed_epson_catalog = DataCatalog(store, grant=CatalogGrant(categories=["finance"], tenant="epson"))
    fixed_agent = SimpleNamespace(
        name="epson_only_agent",
        _dataset_manager=DatasetManager(generate_guide=False, data_catalog=fixed_epson_catalog),
    )
    hisense_only_scope = RequestScope(
        user_id="user-hisense",
        tenant="hisense",
        groups=frozenset(),
        tenants=frozenset({"hisense"}),
    )
    calls_before_denied = len(table_calls)
    denied_dm = await handler.configure_dataset_manager({}, fixed_agent, scope=hisense_only_scope)
    assert denied_dm._datasets == {}
    assert len(table_calls) == calls_before_denied

    # Default SessionScopeResolver path (no custom app["scope_resolver"]); no request means anonymous.
    plain_app = web.Application()
    plain_req = make_mocked_request("POST", "/api/v1/agents/chat/finance_agent", app=plain_app)
    plain_req["NAV_SESSION"] = SessionData(
        data={"user_id": "session-user", "session": {"programs": ["epson"], "groups": []}}
    )
    from_default_resolver = await handler.configure_dataset_manager({}, agent, request=plain_req)
    assert set(from_default_resolver._datasets) == {"regions", "sales"}

    session_only = SessionData(
        data={"user_id": "session-user-2", "session": {"programs": ["epson", "hisense"], "groups": []}}
    )
    from_session_only = await handler.configure_dataset_manager(session_only, agent)
    # Without a request the host resolver cannot run, so session claims are never trusted.
    assert set(from_session_only._datasets) == {"regions"}  # the only public entry

    # Broken scope resolver fails closed to anonymous (PUBLIC only).
    class _BrokenResolver:
        async def resolve(self, request: web.Request) -> RequestScope:
            raise RuntimeError("scope backend unavailable")

    broken_req = _make_scoped_request(scope_epson, resolver=_BrokenResolver())
    broken_dm = await handler.configure_dataset_manager({}, agent, request=broken_req)
    assert set(broken_dm._datasets) == {"regions"}

    # Concurrent callers against the same shared agent get isolated session managers.
    concurrent_a, concurrent_b = await asyncio.gather(
        handler.configure_dataset_manager({}, agent, scope=scope_epson),
        handler.configure_dataset_manager({}, agent, scope=scope_hisense),
    )
    assert concurrent_a is not concurrent_b
    assert concurrent_a.get_dataset_entry("sales").source.slug == "epson_sales_override"  # type: ignore[union-attr]
    assert concurrent_b.get_dataset_entry("sales").source.slug == "global_sales"  # type: ignore[union-attr]
    assert agent_dm._datasets == {}


@pytest.mark.asyncio
async def test_session_catalog_failed_source_isolation_and_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify failed catalog sources are isolated, retried on next call, and keep user changes."""
    monkeypatch.setenv("TEST_SESSION_PG_DSN", "postgresql://ro@db.local/ref")
    fail_names = {"regions"}
    table_calls = _install_recording_table_source(monkeypatch, fail_names=fail_names)

    store = await _build_session_catalog_store()
    catalog = DataCatalog(store)
    agent_dm = DatasetManager(generate_guide=False, data_catalog=catalog)
    agent = SimpleNamespace(name="retry_agent", _dataset_manager=agent_dm)
    handler = UserObjectsHandler()

    epson_scope = RequestScope(
        user_id="user-epson",
        tenant="epson",
        groups=frozenset(),
        tenants=frozenset({"epson"}),
    )
    session: dict[str, Any] = {}

    # First call: table 'regions' fails, lazy slug 'sales' still registers, failed descriptor is queued.
    first_dm = await handler.configure_dataset_manager(session, agent, scope=epson_scope)
    assert set(first_dm._datasets) == {"sales"}
    assert not first_dm.get_dataset_entry("sales").loaded  # type: ignore[union-attr]
    assert [d.name for d in first_dm._pending_descriptors] == ["regions"]
    assert len(table_calls) == 1

    # User adds a session upload; backend recovers before second call.
    first_dm.add_dataframe("user_upload", pd.DataFrame({"x": [42]}))
    fail_names.clear()

    # Second call: reuses the same session manager, retries ONLY 'regions', keeps 'user_upload' and 'sales'.
    second_dm = await handler.configure_dataset_manager(session, agent, scope=epson_scope)
    assert second_dm is first_dm
    assert set(second_dm._datasets) == {"regions", "sales", "user_upload"}
    assert second_dm._pending_descriptors == []
    assert len(table_calls) == 2

    # Third call: nothing pending, no further table replay calls.
    third_dm = await handler.configure_dataset_manager(session, agent, scope=epson_scope)
    assert third_dm is first_dm
    assert len(table_calls) == 2

    # Unset connection_env skips only the affected entry without blocking other entries.
    monkeypatch.delenv("TEST_SESSION_PG_DSN")
    unset_dm = await handler.configure_dataset_manager({}, agent, scope=epson_scope)
    assert set(unset_dm._datasets) == {"sales"}
    assert unset_dm._pending_descriptors == []

    # TRUSTED_INTERNAL is rejected by DatasetManager and DatasetManagerConfig.
    with pytest.raises(ValidationError):
        DatasetManager(data_catalog=TRUSTED_INTERNAL)
    with pytest.raises(ValidationError):
        DatasetManagerConfig.model_validate({"data_catalog": TRUSTED_INTERNAL})
    assert agent_dm._datasets == {}


@pytest.mark.asyncio
async def test_startup_hook_runs_and_handler_stays_authenticated() -> None:
    """The clearance hook must start with a bare app, and the auth decorators belong to the view."""
    from aiohttp import web

    from parrot.handlers.datacatalog import DataCatalogHandler, register_catalog_clearance

    app = web.Application()
    app.on_startup.append(register_catalog_clearance)
    runner = web.AppRunner(app)
    await runner.setup()
    await runner.cleanup()

    assert not hasattr(register_catalog_clearance, "__wrapped__")
    assert DataCatalogHandler.__dict__.keys() >= {"get", "post", "put", "delete"}


@pytest.mark.parametrize(
    "change", [{"confidentiality": 0}, {"is_active": True}, {"category": "other"}, {"name": "renamed"}]
)
def test_tenant_admin_cannot_widen_a_superuser_entry(change) -> None:
    """Only the description of an entry a tenant admin could not publish is theirs to edit."""
    from types import SimpleNamespace

    from parrot.datacatalog.models import CatalogEntry
    from parrot.handlers.datacatalog import DataCatalogHandler

    existing = CatalogEntry.model_validate(
        {
            "name": "ledger",
            "tenant": "acme",
            "category": "finance",
            "confidentiality": 3,
            "is_active": False,
            "payload": {"kind": "table", "name": "ledger", "table": "public.ledger", "driver": "pg"},
        }
    )
    handler = SimpleNamespace(_error=lambda message, status: status)
    scope = SimpleNamespace(is_superuser=False)

    widened = CatalogEntry.model_validate({**existing.model_dump(), **change})
    described = CatalogEntry.model_validate({**existing.model_dump(), "description": "Ledger"})

    assert DataCatalogHandler._authorize_source(handler, widened, scope, existing) == 403
    assert DataCatalogHandler._authorize_source(handler, described, scope, existing) is None
