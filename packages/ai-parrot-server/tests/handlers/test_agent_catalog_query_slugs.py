"""Contract tests for agent-scoped QuerySource catalog associations."""

from __future__ import annotations

import contextlib
import asyncio
import json
import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pandas as pd
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from navigator_auth.abac.policies.evaluator import PolicyEffect, PolicyEvaluator, PolicyLoader, ResourcePolicy
from navigator_session.data import SessionData

from parrot.auth.permission import PermissionContext, UserSession
from parrot.bots.data import PandasAgent
from parrot.datacatalog.caller import CallerScope
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality
from parrot.datacatalog.store import CatalogVersionConflict, InMemoryCatalogStore
from parrot.handlers import agent_catalog as agent_catalog_module
from parrot.handlers import user_objects as user_objects_module
from parrot.handlers.agent_catalog import AgentCatalogHandler
from parrot.handlers.scope import RequestScope
from parrot.handlers.user_objects import UserObjectsHandler
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.dataset_manager.config import QuerySlugDatasource
from parrot.tools.dataset_manager.filtering.contracts import FilterDefinition
from parrot.tools.infographic_recipes.runner import RecipeRunException, RecipeRunner
from parrot.tools.pythonpandas import PythonPandasTool
from parrot_tools.querysource.catalog import SlugRecord

_POLICY_FILE = Path(__file__).parents[4] / "policies" / "agent_catalog.yaml"


def _record(slug: str, program_slug: str = "verizon") -> SlugRecord:
    """Build the redacted QuerySource record returned by the real catalog boundary."""
    return SlugRecord(
        slug=slug,
        program_slug=program_slug,
        description=f"{slug} description",
        provider="db",
        is_cached=True,
        cache_timeout=60,
    )


def _entry(
    name: str,
    *,
    slug: str | None = None,
    tenant: str | None = None,
    source_tenant: str | None = None,
    entry_id: str | None = None,
    confidentiality: Confidentiality = Confidentiality.INTERNAL,
) -> CatalogEntry:
    """Build a validated query-slug catalog entry for the in-memory reader tests."""
    return CatalogEntry(
        entry_id=entry_id,
        name=name,
        tenant=tenant,
        category="analytics",
        confidentiality=confidentiality,
        payload=QuerySlugDatasource(kind="query_slug", name=name, slug=slug or name),
        source_tenant=source_tenant,
    )


class _AssociationStore(InMemoryCatalogStore):
    """In-memory store with the same association boundary used by the HTTP handler."""

    def __init__(self) -> None:
        super().__init__()
        self.associations: dict[tuple[str, str, str, str, str], CatalogEntry] = {}
        self.attach_calls: list[tuple[str, str, str, list[str]]] = []

    async def attach_query_slugs(
        self, tenant: str, agent_id: str, actor: str, entries: list[CatalogEntry]
    ) -> tuple[list[str], list[str]]:
        """Persist a validated batch idempotently while retaining input order."""
        added: list[str] = []
        existing: list[str] = []
        self.attach_calls.append((tenant, agent_id, actor, [entry.name for entry in entries]))
        for entry in entries:
            identity = (
                tenant,
                agent_id,
                "public" if entry.source_tenant is None else "tenant",
                "public" if entry.source_tenant is None else entry.source_tenant,
                entry.payload.slug,
            )
            if identity in self.associations:
                existing.append(entry.payload.slug)
            else:
                metadata = dict(entry.metadata or {})
                metadata["catalog_association"] = {
                    "association_id": str(uuid4()),
                    "reference": "shared" if entry.entry_id is not None else "private",
                }
                self.associations[identity] = entry.model_copy(update={"metadata": metadata}, deep=True)
                added.append(entry.payload.slug)
        return added, existing

    async def list_query_slugs(self, tenant: str, agent_id: str) -> list[CatalogEntry]:
        """Return only associations for the requested destination."""
        return [
            entry.model_copy(deep=True)
            for (row_tenant, row_agent, *_), entry in self.associations.items()
            if row_tenant == tenant and row_agent == agent_id
        ]


def _evaluator() -> PolicyEvaluator:
    """Load the shipped editor/reader policy through the real policy loader."""
    evaluator = PolicyEvaluator()
    evaluator.load_policies(PolicyLoader.load_from_file(_POLICY_FILE))
    evaluator.load_policies(
        [
            ResourcePolicy(
                name="verizon_test_sources_read",
                effect=PolicyEffect.ALLOW,
                resources=[
                    "source:query_slug:verizon:visits",
                    "source:query_slug:verizon:ambiguous",
                    "source:query_slug:public:private_denied",
                    "source:query_slug:public:no_category",
                ],
                actions=["source:read"],
                subjects={"groups": ["verizon_catalog_editors"]},
            ),
            ResourcePolicy(
                name="verizon_test_sources_attach",
                effect=PolicyEffect.ALLOW,
                resources=[
                    "source:query_slug:verizon:visits:to:verizon:verizon_analyst",
                    "source:query_slug:verizon:ambiguous:to:verizon:verizon_analyst",
                    "source:query_slug:public:private_denied:to:verizon:verizon_analyst",
                    "source:query_slug:public:no_category:to:verizon:verizon_analyst",
                ],
                actions=["source:catalog:attach"],
                subjects={"groups": ["verizon_catalog_editors"]},
            ),
        ]
    )
    return evaluator


def _permission_context(user_id: str, groups: frozenset[str]) -> PermissionContext:
    """Create the server-owned identity used by the evaluator and handler."""
    return PermissionContext(
        session=UserSession(
            user_id=user_id,
            tenant_id="verizon",
            roles=frozenset(),
            metadata={"groups": sorted(groups), "programs": ["verizon"]},
        ),
        request_id="agent-catalog-test",
        channel="agenttalk",
    )


def _app(
    store: _AssociationStore,
    scope_box: dict[str, RequestScope],
    catalog: DataCatalog,
    *,
    evaluator: PolicyEvaluator | None,
) -> web.Application:
    """Mount the production route with only server-owned test seams for identity and bot lookup."""

    class _Resolver:
        async def resolve(self, request: web.Request) -> RequestScope:
            return scope_box["scope"]

    class _Manager:
        async def get_bot(self, agent_id: str) -> object:
            assert agent_id == "verizon_analyst"
            return SimpleNamespace(_agent_dataset_manager=SimpleNamespace(data_catalog=catalog))

    @web.middleware
    async def _auth(request: web.Request, handler: object) -> web.StreamResponse:
        scope = scope_box["scope"]
        request["authenticated"] = scope.user_id is not None
        request.user = SimpleNamespace(user_id=scope.user_id, id=scope.user_id, roles=[])
        request["NAV_SESSION"] = SessionData(
            data={
                "user_id": scope.user_id,
                "session": {
                    "user_id": scope.user_id,
                    "programs": sorted(scope.tenants),
                    "groups": sorted(scope.groups),
                },
            }
        )
        return await handler(request)

    app = web.Application(middlewares=[_auth])
    app["scope_resolver"] = _Resolver()
    app["bot_manager"] = _Manager()
    app["abac"] = SimpleNamespace(_evaluator=evaluator)
    app.router.add_view("/api/v1/agents/{agent_id}/data-catalog/query-slugs", AgentCatalogHandler)
    return app


@pytest.mark.asyncio
async def test_request_admission(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Exercise strict input, ordered outcomes, real policy decisions, and opaque failures."""
    store = _AssociationStore()
    shared_visits = await store.save(_entry("visits", tenant="verizon", source_tenant="verizon"))
    catalog = DataCatalog(store, grant=CatalogGrant(default_category="analytics"), ttl=0)
    scope_box = {
        "scope": RequestScope(
            user_id="editor-1",
            tenant="verizon",
            tenants=frozenset({"verizon"}),
            groups=frozenset({"verizon_catalog_editors"}),
        )
    }
    app = _app(store, scope_box, catalog, evaluator=_evaluator())
    records = {
        "verizon_visits_analysis_html": _record("verizon_visits_analysis_html"),
        "visits": _record("visits"),
        "ambiguous": _record("ambiguous"),
        "private_denied": _record("private_denied"),
        "no_category": _record("no_category"),
        "policy_denied": _record("policy_denied"),
    }
    lookups: list[tuple[str, str, str]] = []

    async def _load(slug: str, origin: str, tenant: str) -> tuple[SlugRecord | None, bool]:
        lookups.append((slug, origin, tenant))
        if origin == "tenant" and slug == "visits":
            return records.get(slug), False
        if origin == "tenant" and slug == "ambiguous":
            return records.get(slug), False
        if origin == "public":
            return records.get(slug), False
        return None, False

    monkeypatch.setattr(agent_catalog_module, "_load_source", _load)

    async def _permission_context_for_request(_request: web.Request, scope: RequestScope) -> PermissionContext:
        return _permission_context(scope.user_id or "", scope.groups)

    monkeypatch.setattr(agent_catalog_module, "permission_context_for", _permission_context_for_request)

    client = TestClient(TestServer(app))
    try:
        await client.start_server()
    except PermissionError:
        await client.close()
        pytest.skip("aiohttp listener creation is unavailable in this sandbox")

    async def request(payload: object, **kwargs: object) -> tuple[int, dict[str, object]]:
        response = await client.patch(
            "/api/v1/agents/verizon_analyst/data-catalog/query-slugs", data=json.dumps(payload), **kwargs
        )
        return response.status, await response.json()

    assert await request({"query_slugs": []}, headers={"Content-Type": "application/json"}) == (
        400,
        {"error": "invalid_request"},
    )
    assert await request(
        {"query_slugs": [{"slug": "visits", "namespace": "public", "extra": 1}]},
        headers={"Content-Type": "application/json"},
    ) == (400, {"error": "invalid_request"})
    assert await request({"query_slugs": ["visits"]}, headers={"Content-Type": "text/plain"}) == (
        415,
        {"error": "unsupported_media_type"},
    )
    verizon_sdk_body = {"query_slugs": ["verizon_visits_analysis_html"]}
    assert await request(verizon_sdk_body, headers={"Content-Type": "application/json"}) == (
        200,
        {"added": ["verizon_visits_analysis_html"], "already_present": []},
    )
    status, body = await request(
        {"query_slugs": [{"slug": "visits", "namespace": "tenant"}]},
        headers={"Content-Type": "application/json", "X-Request-ID": "req-1"},
    )
    assert (status, body) == (200, {"added": ["visits"], "already_present": []})
    visits_association = next(entry for entry in store.associations.values() if entry.payload.slug == "visits")
    assert visits_association.entry_id == shared_visits.entry_id
    status, body = await request(
        {"query_slugs": ["visits", "verizon_visits_analysis_html"]},
        headers={"Content-Type": "application/json"},
    )
    assert (status, body) == (200, {"added": [], "already_present": ["visits", "verizon_visits_analysis_html"]})
    assert store.attach_calls[-1][3] == ["visits", "verizon_visits_analysis_html"]

    scope_box["scope"] = replace(scope_box["scope"], groups=frozenset({"verizon_catalog_readers"}))
    status, body = await request({"query_slugs": ["visits"]}, headers={"Content-Type": "application/json"})
    assert (status, body) == (403, {"error": "forbidden"})

    scope_box["scope"] = RequestScope(
        user_id="editor-1",
        tenant="verizon",
        tenants=frozenset({"verizon", "other"}),
        groups=frozenset({"verizon_catalog_editors"}),
    )
    status, body = await request({"query_slugs": ["visits"]}, headers={"Content-Type": "application/json"})
    assert (status, body) == (200, {"added": [], "already_present": ["visits"]})

    scope_box["scope"] = replace(scope_box["scope"], tenant=None)
    assert await request({"query_slugs": ["visits"]}, headers={"Content-Type": "application/json"}) == (
        403,
        {"error": "forbidden"},
    )

    scope_box["scope"] = replace(scope_box["scope"], tenant="verizon")
    missing = await request({"query_slugs": ["missing"]}, headers={"Content-Type": "application/json"})
    denied = await request({"query_slugs": ["policy_denied"]}, headers={"Content-Type": "application/json"})
    assert missing == denied == (404, {"error": "source_unavailable"})

    first_ambiguous = await store.save(
        _entry("ambiguous_a", slug="ambiguous", tenant="verizon", source_tenant="verizon")
    )
    second_ambiguous = await store.save(
        _entry("ambiguous_b", slug="ambiguous", tenant="verizon", source_tenant="verizon")
    )
    assert first_ambiguous.entry_id != second_ambiguous.entry_id
    assert await request(
        {"query_slugs": [{"slug": "ambiguous", "namespace": "tenant"}]},
        headers={"Content-Type": "application/json"},
    ) == (409, {"error": "ambiguous_entry"})

    catalog.grant = CatalogGrant(categories=["approved"], default_category="analytics")
    assert await request(
        {"query_slugs": [{"slug": "private_denied", "namespace": "public"}]},
        headers={"Content-Type": "application/json"},
    ) == (404, {"error": "source_unavailable"})
    catalog.grant = CatalogGrant(default_category="analytics")
    catalog.authenticated_clearance = Confidentiality.PUBLIC
    assert await request(
        {"query_slugs": [{"slug": "private_denied", "namespace": "public"}]},
        headers={"Content-Type": "application/json"},
    ) == (404, {"error": "source_unavailable"})
    catalog.authenticated_clearance = Confidentiality.INTERNAL

    catalog.grant = CatalogGrant()
    assert await request(
        {"query_slugs": [{"slug": "no_category", "namespace": "public"}]},
        headers={"Content-Type": "application/json"},
    ) == (409, {"error": "category_required"})
    catalog.grant = CatalogGrant(default_category="analytics")

    app["abac"]._evaluator = None
    assert await request(verizon_sdk_body, headers={"Content-Type": "application/json"}) == (
        503,
        {"error": "catalog_unavailable"},
    )

    assert ("visits", "tenant", "verizon") in lookups
    assert ("verizon_visits_analysis_html", "public", "verizon") in lookups

    await client.close()

    assert "query text" not in caplog.text


@pytest.mark.asyncio
async def test_atomic_associations(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prove PostgreSQL migration, atomicity, collision, concurrency, and restart semantics."""
    dsn = os.environ.get("PARROT_TEST_PG_DSN")
    if not dsn:
        pytest.skip("PARROT_TEST_PG_DSN is unset; disposable PostgreSQL is required")

    from parrot.datacatalog.pg import PgCatalogStore
    from parrot.migrations.catalog import load_migrations
    from parrot.server.migrations.providers import data_catalog_set

    migrations = load_migrations(data_catalog_set())
    assert [migration.filename for migration in migrations] == ["001_baseline.sql", "002_agent_query_slugs.sql"]
    assert "CREATE TABLE IF NOT EXISTS navigator.agent_catalog_query_slugs" in migrations[1].sql
    assert "PRIMARY KEY (tenant, agent_id, origin_kind, origin_store, slug)" in migrations[1].sql
    assert "UNIQUE (tenant, agent_id, dataset_name)" in migrations[1].sql

    suffix = uuid4().hex[:12]
    tenant = f"tenant_{suffix}"
    agent_id = f"agent_{suffix}"
    stores = [PgCatalogStore(dsn), PgCatalogStore(dsn), PgCatalogStore(dsn)]
    store, competitor, restarted = stores

    async def association_rows(destination: str) -> list[Any]:
        async with store._connection() as conn:
            rows = await conn.fetch_all(
                "SELECT tenant, agent_id, origin_kind, origin_store, slug, dataset_name, actor, shared_entry_id "
                "FROM navigator.agent_catalog_query_slugs WHERE tenant = $1 AND agent_id = $2 ORDER BY dataset_name",
                tenant,
                destination,
            )
        return list(rows or [])

    try:
        await asyncio.wait_for(store.ensure_schema(), timeout=5)
    except Exception as exc:
        failures = " ".join(str(item).lower() for item in (exc, exc.__cause__, exc.__context__) if item is not None)
        unreachable = isinstance(exc, (OSError, asyncio.TimeoutError)) or any(
            marker in failures
            for marker in (
                "connect call failed",
                "connection refused",
                "could not connect",
                "name or service not known",
                "network is unreachable",
                "timed out",
                "timeout",
            )
        )
        if unreachable:
            pytest.skip(f"PARROT_TEST_PG_DSN is unreachable: {type(exc).__name__}")
        raise

    await store.ensure_schema()
    first = _entry(f"first_{suffix}", tenant=tenant, source_tenant=tenant)
    second = _entry(f"second_{suffix}", tenant=tenant, source_tenant=tenant)
    try:
        forward, reverse = await asyncio.gather(
            store.attach_query_slugs(tenant, agent_id, "editor-a", [first, second]),
            competitor.attach_query_slugs(tenant, agent_id, "editor-b", [second, first]),
        )
        assert (forward, reverse) in (
            (([first.name, second.name], []), ([], [second.name, first.name])),
            (([], [first.name, second.name]), ([second.name, first.name], [])),
        )
        rows = await association_rows(agent_id)
        assert [(row["slug"], row["dataset_name"]) for row in rows] == [
            (first.name, first.name),
            (second.name, second.name),
        ]
        assert {row["actor"] for row in rows} in ({"editor-a"}, {"editor-b"})

        reopened = await restarted.list_query_slugs(tenant, agent_id)
        assert [(entry.payload.slug, entry.name) for entry in reopened] == [
            (first.name, first.name),
            (second.name, second.name),
        ]
        assert all((entry.metadata or {}).get("catalog_association", {}).get("association_id") for entry in reopened)

        rollback_agent = f"rollback_{suffix}"
        rollback_store = PgCatalogStore(dsn)
        stores.append(rollback_store)
        original_write = rollback_store._write_associations

        async def fail_before_commit(*args: Any, **kwargs: Any) -> tuple[list[str], list[str]]:
            await original_write(*args, **kwargs)
            raise RuntimeError("injected pre-commit failure")

        monkeypatch.setattr(rollback_store, "_write_associations", fail_before_commit)
        with pytest.raises(RuntimeError, match="injected pre-commit failure"):
            await rollback_store.attach_query_slugs(
                tenant,
                rollback_agent,
                "editor-a",
                [_entry(f"rollback_{suffix}", tenant=tenant, source_tenant=tenant)],
            )
        assert await association_rows(rollback_agent) == []

        conflict_agent = f"conflict_{suffix}"
        with pytest.raises(CatalogVersionConflict, match="Dataset name"):
            await store.attach_query_slugs(
                tenant,
                conflict_agent,
                "editor-a",
                [
                    _entry(f"collision_{suffix}", slug=f"source_a_{suffix}", tenant=tenant, source_tenant=tenant),
                    _entry(f"collision_{suffix}", slug=f"source_b_{suffix}", tenant=tenant, source_tenant=tenant),
                ],
            )
        assert await association_rows(conflict_agent) == []

        shared_agent = f"shared_{suffix}"
        shared = await store.save(_entry(f"shared_entry_{suffix}", tenant=tenant, source_tenant=tenant))
        assert await store.attach_query_slugs(tenant, shared_agent, "editor-a", [shared]) == ([shared.name], [])
        assert (await association_rows(shared_agent))[0]["shared_entry_id"] is not None
        assert await store.delete(shared.entry_id or "") is True
        assert await association_rows(shared_agent) == []
        assert await restarted.list_query_slugs(tenant, shared_agent) == []
    finally:
        async with store._connection() as conn:
            await conn.execute("DELETE FROM navigator.agent_catalog_query_slugs WHERE tenant = $1", tenant)
            await conn.execute("DELETE FROM navigator.data_catalog WHERE tenant = $1", tenant)
        for candidate in stores:
            await candidate.aclose()


@pytest.mark.asyncio
async def test_reader_revocation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Exercise fresh and warm session managers after permission, ownership, grant, and clearance changes."""
    # All pools in this test, including their background workers, share one static root.
    monkeypatch.setattr("parrot.tools.abstract.STATIC_DIR", tmp_path)
    monkeypatch.setenv("STATIC_DIR", str(tmp_path))
    repl_dirs = {"static_dir": tmp_path, "report_dir": tmp_path / "reports"}
    store = _AssociationStore()
    base = await store.save(_entry("base_report", tenant="verizon", source_tenant="verizon"))
    associated = _entry(
        "restricted_report",
        tenant=None,
        source_tenant="verizon",
        confidentiality=Confidentiality.CONFIDENTIAL,
    )
    await store.attach_query_slugs("verizon", "verizon_analyst", "editor-1", [associated])
    catalog = DataCatalog(
        store,
        grant=CatalogGrant(names=["base_report"], tenant="verizon", default_category="analytics"),
        authenticated_clearance=Confidentiality.CONFIDENTIAL,
        ttl=0,
    )
    scope = RequestScope(
        user_id="reader-1",
        tenant="verizon",
        tenants=frozenset({"verizon"}),
        groups=frozenset({"verizon_catalog_readers"}),
    )
    permission_context = _permission_context("reader-1", scope.groups)
    state = {"permitted": True, "program": "verizon"}

    async def source_allowed(*_args: Any, **_kwargs: Any) -> bool:
        return state["permitted"] is True

    async def load_source(slug: str, origin: str, tenant: str) -> tuple[SlugRecord | None, bool]:
        assert (slug, origin, tenant) == ("restricted_report", "tenant", "verizon")
        return _record(slug, program_slug=str(state["program"])), False

    monkeypatch.setattr(user_objects_module, "source_allowed", source_allowed)
    monkeypatch.setattr(user_objects_module, "_load_source", load_source)

    agent_manager = DatasetManager(generate_guide=False, data_catalog=catalog)
    agent = SimpleNamespace(name="verizon_analyst", _dataset_manager=agent_manager)
    request = SimpleNamespace(
        app={"abac": SimpleNamespace(_evaluator=object())},
        match_info={"agent_id": "verizon_analyst"},
    )
    handler = UserObjectsHandler()

    async def configure(session: dict[str, Any]) -> DatasetManager:
        return await handler._configure_catalog_dataset_manager(
            session,
            agent,
            agent.name,
            None,
            catalog,
            request=request,
            scope=scope,
            permission_context=permission_context,
        )

    async def materialize(manager: DatasetManager) -> None:
        source = manager._datasets["restricted_report"].source

        async def fetch(_source: Any, **_params: Any) -> pd.DataFrame:
            return pd.DataFrame({"origin": ["verizon"], "value": [7]})

        monkeypatch.setattr(type(source), "fetch", fetch)
        frame = await manager.materialize("restricted_report")
        assert frame.to_dict("records") == [{"origin": "verizon", "value": 7}]
        assert manager._datasets["restricted_report"]._frame is frame

        # Never a bulk export, even inside an authorized operation.
        async with manager._associated_operation():
            assert "restricted_report" not in manager.get_active_dataframes()
            assert manager.get_dataset_entry("restricted_report") is not None

        tool = PythonPandasTool(dataset_manager=manager, **repl_dirs)
        manager.set_on_change(tool.sync_from_manager)
        manager.set_repl_locals_getter(tool.snapshot)
        run = (
            "try:\n    leftover = restricted_report.copy()\n    print('total', int(leftover['value'].sum()))\n"
            "except NameError:\n    print('gone')"
        )
        seeded = "restricted_report"
        assert "total 7" in str(await tool._execute(run))
        # Nothing of the run survives it, through any namespace reader or the dataset store.
        await manager.materialize(seeded)
        assert not {seeded, "leftover"} & set(await tool.list_vars())
        assert not {seeded, "leftover"} & set(await tool.snapshot())
        assert await tool.get_var("leftover") is None
        stored = await manager.store_dataframe("leftover")
        assert "leftover" not in manager._datasets, stored

        # A reader issued around a run sees none of it, whichever starts first.
        for calls in ((tool.snapshot(), tool._execute(run)), (tool._execute(run), tool.snapshot())):
            results = await asyncio.gather(*calls)
            namespace = next(item for item in results if isinstance(item, dict) and "status" not in item)
            assert not {seeded, "leftover"} & set(namespace)

        # A dataset change during a run keeps the run's frames.
        original = tool._execute_frames

        async def changing(code: str, debug: bool = False):
            manager._notify_change()
            return await original(code, debug=debug)

        monkeypatch.setattr(tool, "_execute_frames", changing)
        assert "total 7" in str(await tool._execute(run))
        monkeypatch.setattr(tool, "_execute_frames", original)

        # A cancelled run leaves no worker alive.
        task = asyncio.create_task(tool._execute("while True:\n    pass"))
        await asyncio.sleep(5)
        pool = tool._worker_pool
        assert pool is not None and not task.done()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        assert not pool._sessions
        assert "total 7" in str(await tool._execute(run))

        # In-process namespaces cannot be revoked, so the frame is never bound there.
        inline = PythonPandasTool(dataset_manager=manager, execution_mode="inprocess", **repl_dirs)
        assert "gone" in str(await inline._execute(run))

        state["permitted"] = False
        denied = str(await tool._execute(run))
        assert "gone" in denied and "total 7" not in denied
        with pytest.raises(RuntimeError, match="not available"):
            await manager.materialize(seeded, force_refresh=True)
        state["permitted"] = True
        await manager.materialize(seeded)

    warm_session: dict[str, Any] = {}
    warm = await configure(warm_session)
    assert set(warm._datasets) == {"base_report", "restricted_report"}
    await materialize(warm)

    state["permitted"] = False
    reconciled = await configure(warm_session)
    assert reconciled is warm
    assert set(reconciled._datasets) == {"base_report"}
    assert "restricted_report" not in reconciled.get_active_dataframes()
    fresh_denied = await configure({})
    assert set(fresh_denied._datasets) == {"base_report"}

    state.update(permitted=True, program="verizon")
    ownership_session: dict[str, Any] = {}
    owned = await configure(ownership_session)
    await materialize(owned)
    state["program"] = "other"
    ownership_revoked = await configure(ownership_session)
    assert "restricted_report" not in ownership_revoked._datasets
    assert "restricted_report" not in ownership_revoked.get_active_dataframes()

    state["program"] = "verizon"
    grant_session: dict[str, Any] = {}
    granted = await configure(grant_session)
    await materialize(granted)
    catalog.grant = CatalogGrant(categories=["other"], tenant="verizon", default_category="analytics")
    grant_revoked = await configure(grant_session)
    assert "restricted_report" not in grant_revoked._datasets
    assert "restricted_report" not in grant_revoked.get_active_dataframes()

    catalog.grant = CatalogGrant(names=["base_report"], tenant="verizon", default_category="analytics")
    clearance_session: dict[str, Any] = {}
    cleared = await configure(clearance_session)
    await materialize(cleared)
    catalog.authenticated_clearance = Confidentiality.PUBLIC
    clearance_revoked = await configure(clearance_session)
    assert "restricted_report" not in clearance_revoked._datasets
    assert "restricted_report" not in clearance_revoked.get_active_dataframes()

    assert await store.get(base.entry_id or "") == base


async def _associated_session(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[DatasetManager, _AssociationStore, dict[str, Any]]:
    """Build a session manager holding one base and one loaded associated dataset.

    Returns:
        The session manager, its store and the mutable reader state (``permitted``).
    """
    store = _AssociationStore()
    await store.save(_entry("base_report", tenant="verizon", source_tenant="verizon"))
    associated = _entry("restricted_report", tenant=None, source_tenant="verizon")
    await store.attach_query_slugs("verizon", "verizon_analyst", "editor-1", [associated])
    catalog = DataCatalog(
        store,
        grant=CatalogGrant(names=["base_report"], tenant="verizon", default_category="analytics"),
        authenticated_clearance=Confidentiality.CONFIDENTIAL,
        ttl=0,
    )
    scope = RequestScope(
        user_id="reader-1",
        tenant="verizon",
        tenants=frozenset({"verizon"}),
        groups=frozenset({"verizon_catalog_readers"}),
    )
    state: dict[str, Any] = {"permitted": True}

    async def source_allowed(*_args: Any, **_kwargs: Any) -> bool:
        return state["permitted"] is True

    async def load_source(slug: str, _origin: str, _tenant: str) -> tuple[SlugRecord | None, bool]:
        return _record(slug), False

    monkeypatch.setattr(user_objects_module, "source_allowed", source_allowed)
    monkeypatch.setattr(user_objects_module, "_load_source", load_source)
    agent = SimpleNamespace(
        name="verizon_analyst", _dataset_manager=DatasetManager(generate_guide=False, data_catalog=catalog)
    )
    manager = await UserObjectsHandler()._configure_catalog_dataset_manager(
        {},
        agent,
        agent.name,
        None,
        catalog,
        request=SimpleNamespace(
            app={"abac": SimpleNamespace(_evaluator=object())}, match_info={"agent_id": "verizon_analyst"}
        ),
        scope=scope,
        permission_context=_permission_context("reader-1", scope.groups),
    )

    async def fetch(_source: Any, **_params: Any) -> pd.DataFrame:
        return pd.DataFrame({"origin": ["verizon", "other"], "value": [7, 9]})

    monkeypatch.setattr(type(manager._datasets["restricted_report"].source), "fetch", fetch)
    await manager.materialize("restricted_report")
    return manager, store, state


@pytest.mark.asyncio
async def test_associated_recipe_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """An infographic recipe reads an associated dataset while authorized, and not after revocation."""
    manager, _store, state = await _associated_session(monkeypatch)
    runner = RecipeRunner(SimpleNamespace(), manager)
    recipe = SimpleNamespace(
        name="report",
        data_sources=[
            SimpleNamespace(dataset="restricted_report", alias="rows", sql=None, conditions=None, force_refresh=False)
        ],
    )

    frames = await runner._fetch_frames(recipe, {}, None)
    assert frames["rows"]["value"].tolist() == [7, 9]

    state["permitted"] = False
    with pytest.raises(RecipeRunException):
        await runner._fetch_frames(recipe, {}, None)


@pytest.mark.asyncio
async def test_associated_guard_gaps(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prompt guides, filter paths and a changed definition honour the association guard."""
    manager, store, state = await _associated_session(monkeypatch)
    seeded = "restricted_report"

    def prompt_info() -> str:
        agent = SimpleNamespace(
            _dataset_manager=manager, dataframes=manager.get_active_dataframes(), _get_dataframe_alias_map=dict
        )
        return PandasAgent._build_dataframe_info(agent)

    # Cached or prompt-time text is built without a fresh authorization: it never names the dataset.
    assert "base_report" in manager._generate_dataframe_guide()
    assert seeded not in manager._generate_dataframe_guide()
    assert "base_report" in prompt_info() and seeded not in prompt_info()

    # Filter paths read an authorized associated frame, but keep no copy that outlives the check.
    manager.define_filters([FilterDefinition(name="origin", columns=["origin"], kind="categorical", ops=["eq"])])
    assert await manager.get_filter_values("origin") == ["other", "verizon"]
    applied = await manager.apply_filters({"origin": "verizon"}, persist=True)
    assert seeded in applied.applied
    assert [name for name in manager._datasets if name.startswith(seeded)] == [seeded]
    async with manager._associated_operation():
        assert seeded in str(manager.get_filter_schema())
        assert "value" in {item.name for item in manager.suggest_filters()}

    state["permitted"] = False
    assert await manager.get_filter_values("origin") == []
    denied = await manager.apply_filters({"origin": "verizon"}, persist=True)
    assert seeded not in denied.model_dump_json()
    assert seeded not in str(manager.get_filter_schema())
    assert "value" not in {item.name for item in manager.suggest_filters()}
    assert seeded not in manager._generate_dataframe_guide() and seeded not in prompt_info()

    # A definition tightened mid-turn hides the frame loaded under the old one until the next reconcile.
    state["permitted"] = True
    await manager.materialize(seeded)
    identity, entry = next(iter(store.associations.items()))
    tightened = entry.payload.model_copy(update={"permanent_filter": {"origin": "verizon"}})
    store.associations[identity] = entry.model_copy(update={"payload": tightened})
    with pytest.raises(RuntimeError, match="not available"):
        await manager.materialize(seeded)
    async with manager._associated_operation():
        assert manager.get_dataset_entry(seeded) is None
