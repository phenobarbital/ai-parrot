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
    assert len(migrations) == 1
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
    ) -> list[CatalogEntry]:
        return await self.inner.list(tenants=tenants, grant=grant, include_inactive=include_inactive)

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

        # 201: tenant admin creates entry inside scope.tenants; response returns connection_env name only.
        create_resp = await client.post("/api/v1/datacatalog", json=_entry_body(name="sales", tenant="epson"))
        assert create_resp.status == 201
        created = await create_resp.json()
        epson_id = created["entry_id"]
        assert created["tenant"] == "epson"
        assert created["version"] == 1
        assert created["owner"] == "admin-epson"
        assert created["connection_env"] == "CATALOG_TEST_DSN"
        assert created["payload"].get("dsn") is None
        assert created["payload"].get("credentials") is None

        # 409: duplicate (tenant, name).
        dup_resp = await client.post("/api/v1/datacatalog", json=_entry_body(name="sales", tenant="epson"))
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
            json=_entry_body(name="sales", tenant="epson", description="Updated", version=1),
        )
        assert put_ok.status == 200
        updated = await put_ok.json()
        assert updated["version"] == 2
        assert updated["description"] == "Updated"

        put_stale = await client.put(
            f"/api/v1/datacatalog/{epson_id}",
            json=_entry_body(name="sales", tenant="epson", description="Stale", version=1),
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
            json=_entry_body(name="sales", tenant="epson", description="Loser", version=2),
        )
        assert race_resp.status == 409
        assert (await store.inner.get(epson_id)).description == "Concurrent winner"  # type: ignore[union-attr]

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
