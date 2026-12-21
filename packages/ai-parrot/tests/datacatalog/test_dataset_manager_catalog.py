"""Focused FEAT-988 acceptance tests for the DatasetManager catalog adapter."""

from __future__ import annotations

import os
import subprocess
import sys
import weakref
from pathlib import Path
from unittest.mock import AsyncMock

import pandas as pd
import pytest
from pydantic import ValidationError

from parrot.auth.context import _pctx_var
from parrot.auth.permission import PermissionContext, UserSession
from parrot.datacatalog.caller import CallerScope, _caller, bind_caller
from parrot.datacatalog.catalog import DataCatalog, CatalogView
from parrot.datacatalog.models import (
    CatalogAccessDenied,
    CatalogEntry,
    CatalogGrant,
    Confidentiality,
    ResolvedEntry,
    TRUSTED_INTERNAL,
)
from parrot.datacatalog.store import InMemoryCatalogStore
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy
from parrot.tools.dataset_manager.config import DatasetManagerConfig, SemanticRequirement
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource
from parrot.tools.dataset_manager.tool import DatasetEntry, DatasetManager


class _FixedClearance:
    """Deterministic clearance resolver for unit tests."""

    def __init__(self, level: Confidentiality) -> None:
        self._level = level

    async def clearance(self, caller: CallerScope) -> Confidentiality:
        return Confidentiality.PUBLIC if caller.anonymous else self._level


async def _build_store() -> InMemoryCatalogStore:
    """Populate a local in-memory store with public, shadowed, template, and confidential rows."""
    store = InMemoryCatalogStore()
    await store.save(
        CatalogEntry.model_validate(
            {
                "name": "regions",
                "tenant": None,
                "category": "reference",
                "confidentiality": Confidentiality.PUBLIC,
                "connection_env": "TEST_CATALOG_PG_DSN",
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
                "connection_env": "TEST_CATALOG_FIN_DSN",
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


def _recording_manager(
    monkeypatch: pytest.MonkeyPatch,
    *,
    data_catalog: object = None,
) -> tuple[DatasetManager, list[tuple[str, tuple[object, ...], dict[str, object]]]]:
    """Create a DatasetManager whose registration methods record calls without backend I/O."""
    manager = DatasetManager(data_catalog=data_catalog)
    calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

    def _make_recorder(method_name: str) -> AsyncMock:
        async def _record(*args: object, **kwargs: object) -> str:
            calls.append((method_name, args, dict(kwargs)))
            return "ok"

        return AsyncMock(side_effect=_record)

    for method in ("add_dataset", "add_table_source"):
        monkeypatch.setattr(manager, method, _make_recorder(method))
    return manager, calls


@pytest.mark.asyncio
async def test_load_catalog_registers_view(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise no-catalog, anonymous public-only, single-tenant, and multi-tenant replay."""
    monkeypatch.setenv("TEST_CATALOG_PG_DSN", "postgresql://readonly@db.local/ref")
    monkeypatch.setenv("TEST_CATALOG_FIN_DSN", "postgresql://readonly@db.local/fin")

    # 1. No catalog attached -> [] and zero registration calls.
    plain_dm, plain_calls = _recording_manager(monkeypatch, data_catalog=None)
    assert await plain_dm.load_catalog() == []
    assert plain_calls == []

    store = await _build_store()

    # 2. Anonymous caller (default current_caller with no bound context) -> public only.
    caller_token = _caller.set(None)
    pctx_token = _pctx_var.set(None)
    try:
        anon_catalog = DataCatalog(store)
        anon_dm, anon_calls = _recording_manager(monkeypatch, data_catalog=anon_catalog)
        registered_anon = await anon_dm.load_catalog()
    finally:
        _caller.reset(caller_token)
        _pctx_var.reset(pctx_token)

    assert registered_anon == ["regions"]
    assert len(anon_calls) == 1
    method_name, args, kwargs = anon_calls[0]
    assert method_name == "add_table_source"
    assert args == ("regions", "public.regions", "pg")
    assert kwargs["dsn"] == "postgresql://readonly@db.local/ref"
    assert kwargs["metadata"]["catalog_tenant"] is None
    assert kwargs["metadata"]["catalog_entry_id"] is not None

    # 3. Single-tenant caller (epson, INTERNAL) -> public regions + epson shadow sales.
    epson_dm, epson_calls = _recording_manager(
        monkeypatch,
        data_catalog=DataCatalog(store, clearance=_FixedClearance(Confidentiality.INTERNAL)),
    )
    epson_caller = CallerScope(user_id="u-epson", tenants=frozenset({"epson"}))
    registered_epson = await epson_dm.load_catalog(epson_caller)

    assert registered_epson == ["regions", "sales"]
    slug_calls = [call for call in epson_calls if call[0] == "add_dataset"]
    assert len(slug_calls) == 1
    assert slug_calls[0][1] == ("sales",)
    assert slug_calls[0][2]["query_slug"] == "epson_sales_override"
    assert slug_calls[0][2]["permanent_filter"] is None
    assert slug_calls[0][2]["metadata"]["catalog_tenant"] == "epson"

    # 4. Multi-tenant caller ({epson, hisense}, CONFIDENTIAL) -> prefixed tenant entries + agnostic once.
    analyst_dm, analyst_calls = _recording_manager(
        monkeypatch,
        data_catalog=DataCatalog(store, clearance=_FixedClearance(Confidentiality.CONFIDENTIAL)),
    )
    analyst_caller = CallerScope(user_id="u-analyst", tenants=frozenset({"epson", "hisense"}))
    registered_analyst = await analyst_dm.load_catalog(analyst_caller)

    assert registered_analyst == ["epson.sales", "hisense.ledger", "hisense.sales", "regions"]
    by_name = {call[1][0]: call for call in analyst_calls}
    assert by_name["hisense.sales"][2]["query_slug"] == "global_sales"
    assert by_name["hisense.sales"][2]["permanent_filter"] == {"program_slug": "hisense"}
    assert by_name["hisense.ledger"][2]["dsn"] == "postgresql://readonly@db.local/fin"
    assert by_name["hisense.ledger"][2]["metadata"]["catalog_tenant"] == "hisense"

    # 5. Unset connection_env is skipped without registering that datasource.
    monkeypatch.delenv("TEST_CATALOG_FIN_DSN")
    skipped_dm, skipped_calls = _recording_manager(
        monkeypatch,
        data_catalog=DataCatalog(store, clearance=_FixedClearance(Confidentiality.CONFIDENTIAL)),
    )
    registered_skipped = await skipped_dm.load_catalog(analyst_caller)
    assert registered_skipped == ["epson.sales", "hisense.sales", "regions"]
    assert all(call[1][0] != "hisense.ledger" for call in skipped_calls)


@pytest.mark.asyncio
async def test_load_catalog_returns_only_registered_names_on_replay_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing descriptor in replay_datasources is skipped and omitted from the return list."""
    monkeypatch.setenv("TEST_CATALOG_PG_DSN", "postgresql://readonly@db.local/ref")
    store = await _build_store()
    dm = DatasetManager(data_catalog=DataCatalog(store))

    monkeypatch.setattr(dm, "add_table_source", AsyncMock(side_effect=RuntimeError("table backend down")))
    add_dataset_mock = AsyncMock(return_value="ok")
    monkeypatch.setattr(dm, "add_dataset", add_dataset_mock)

    epson_caller = CallerScope(user_id="u-epson", tenants=frozenset({"epson"}))
    registered = await dm.load_catalog(epson_caller)

    assert registered == ["sales"]
    add_dataset_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_load_catalog_uses_current_caller_and_isolates_session_managers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Default caller resolution reads bound context and only mutates the session-owned manager."""
    monkeypatch.setenv("TEST_CATALOG_PG_DSN", "postgresql://readonly@db.local/ref")
    store = await _build_store()
    shared_catalog = DataCatalog(store)

    shared_dm = DatasetManager(data_catalog=shared_catalog)
    session_epson, epson_calls = _recording_manager(monkeypatch, data_catalog=shared_catalog)
    session_anon, anon_calls = _recording_manager(monkeypatch, data_catalog=shared_catalog)

    pctx = PermissionContext(
        session=UserSession(
            user_id="u-epson",
            tenant_id="epson",
            roles=frozenset(),
            metadata={"programs": ["epson"]},
        )
    )
    caller_token = _caller.set(None)
    pctx_token = _pctx_var.set(None)
    try:
        bind_caller(pctx)
        assert await session_epson.load_catalog() == ["regions", "sales"]

        bind_caller(None)
        assert await session_anon.load_catalog() == ["regions"]
    finally:
        _caller.reset(caller_token)
        _pctx_var.reset(pctx_token)

    assert [call[1][0] for call in epson_calls] == ["regions", "sales"]
    assert [call[1][0] for call in anon_calls] == ["regions"]
    assert shared_dm._datasets == {}


@pytest.mark.asyncio
async def test_cross_path_matrix(monkeypatch: pytest.MonkeyPatch) -> None:
    """Independent session managers replay only their caller's visible descriptors."""
    monkeypatch.setenv("TEST_CATALOG_PG_DSN", "postgresql://readonly@db.local/ref")
    monkeypatch.setenv("TEST_CATALOG_FIN_DSN", "postgresql://readonly@db.local/fin")
    catalog = DataCatalog(await _build_store(), clearance=_FixedClearance(Confidentiality.CONFIDENTIAL))
    epson_manager, epson_calls = _recording_manager(monkeypatch, data_catalog=catalog)
    hisense_manager, hisense_calls = _recording_manager(monkeypatch, data_catalog=catalog)

    assert await epson_manager.load_catalog(CallerScope("epson-user", frozenset({"epson"}))) == ["regions", "sales"]
    assert await hisense_manager.load_catalog(CallerScope("hisense-user", frozenset({"hisense"}))) == [
        "ledger",
        "regions",
        "sales",
    ]
    assert [call[1][0] for call in epson_calls] == ["regions", "sales"]
    assert [call[1][0] for call in hisense_calls] == ["ledger", "regions", "sales"]


def test_dataset_manager_catalog_normalization_and_admin_tool_guards() -> None:
    """Constructor normalizes grants, rejects expose_admin_tools with catalog, and hides load_catalog."""
    grant_dm = DatasetManager(data_catalog=CatalogGrant(categories=["finance"]))
    assert isinstance(grant_dm.data_catalog, DataCatalog)
    assert grant_dm.data_catalog.grant == CatalogGrant(categories=["finance"])

    dict_dm = DatasetManager(data_catalog={"categories": ["finance"], "tenant": "epson"})
    assert isinstance(dict_dm.data_catalog, DataCatalog)
    assert dict_dm.data_catalog.grant == CatalogGrant(categories=["finance"], tenant="epson")

    with pytest.raises(ValidationError):
        DatasetManager(data_catalog=TRUSTED_INTERNAL)

    for bad_catalog in (
        DataCatalog(InMemoryCatalogStore()),
        CatalogGrant(),
        {},
    ):
        with pytest.raises(ValueError, match="expose_admin_tools"):
            DatasetManager(expose_admin_tools=True, data_catalog=bad_catalog)

    catalog_tool_names = {tool.name for tool in grant_dm.get_tools()}
    assert "dataset_load_catalog" not in catalog_tool_names
    assert "load_catalog" not in catalog_tool_names
    assert "dataset_add_table_source" not in catalog_tool_names
    assert "dataset_add_airtable_source" not in catalog_tool_names

    admin_dm = DatasetManager(expose_admin_tools=True)
    admin_tool_names = {tool.name for tool in admin_dm.get_tools()}
    assert "dataset_load_catalog" not in admin_tool_names
    assert "load_catalog" not in admin_tool_names
    assert "dataset_add_table_source" in admin_tool_names


def test_dataset_manager_config_catalog_grant_and_validators() -> None:
    """DatasetManagerConfig accepts CatalogGrant, rejects TRUSTED_INTERNAL, and keeps validators."""
    default_cfg = DatasetManagerConfig()
    assert default_cfg.data_catalog is None

    grant_cfg = DatasetManagerConfig.model_validate(
        {
            "data_catalog": {
                "categories": ["finance"],
                "products": ["printers"],
                "tenant": "epson",
            }
        }
    )
    assert grant_cfg.data_catalog == CatalogGrant(
        categories=["finance"],
        products=["printers"],
        tenant="epson",
    )

    for invalid in (
        {"data_catalog": TRUSTED_INTERNAL},
        {"data_catalog": "TRUSTED_INTERNAL"},
        {"data_catalog": {"trusted": True}},
        {"unexpected_key": 123},
    ):
        with pytest.raises(ValidationError):
            DatasetManagerConfig.model_validate(invalid)

    # Preserve existing datasource and context validators.
    with pytest.raises(ValueError, match="Duplicate datasource name"):
        DatasetManagerConfig.model_validate(
            {
                "datasources": [
                    {"kind": "query_slug", "name": "dup", "slug": "s1"},
                    {"kind": "query_slug", "name": "dup", "slug": "s2"},
                ]
            }
        )

    with pytest.raises(ValueError, match="Invalid dataset context name"):
        DatasetManagerConfig.model_validate({"contexts": {"Bad.Context": []}})

    with pytest.raises(ValueError, match="Duplicate datasource name\\(s\\) in context"):
        DatasetManagerConfig.model_validate(
            {
                "contexts": {
                    "finance": [
                        {"kind": "query_slug", "name": "dup", "slug": "s1"},
                        {"kind": "query_slug", "name": "dup", "slug": "s2"},
                    ]
                }
            }
        )


@pytest.mark.parametrize(
    "import_script",
    [
        (
            "import parrot.tools.dataset_manager.config as cfg\n"
            "import parrot.datacatalog.models as models\n"
            "dm_schema = cfg.DatasetManagerConfig.model_json_schema()\n"
            "entry_schema = models.CatalogEntry.model_json_schema()\n"
            "assert 'data_catalog' in dm_schema['properties']\n"
            "assert 'CatalogGrant' in dm_schema.get('$defs', {})\n"
            "assert 'payload' in entry_schema['properties']\n"
            "assert cfg.DatasetManagerConfig(data_catalog={'categories': ['finance']}).data_catalog.categories == ['finance']\n"
        ),
        (
            "import parrot.datacatalog.models as models\n"
            "import parrot.tools.dataset_manager.config as cfg\n"
            "dm_schema = cfg.DatasetManagerConfig.model_json_schema()\n"
            "entry_schema = models.CatalogEntry.model_json_schema()\n"
            "assert 'data_catalog' in dm_schema['properties']\n"
            "assert 'CatalogGrant' in dm_schema.get('$defs', {})\n"
            "assert 'payload' in entry_schema['properties']\n"
            "assert cfg.DatasetManagerConfig(data_catalog={'categories': ['finance']}).data_catalog.categories == ['finance']\n"
        ),
        (
            "import parrot.datacatalog.catalog as cat\n"
            "import parrot.tools.dataset_manager.tool as tool\n"
            "assert tool.DatasetManager(data_catalog=cat.DataCatalog(cat.PgCatalogStore())).data_catalog is not None\n"
        ),
        (
            "import parrot.tools.dataset_manager.tool as tool\n"
            "import parrot.datacatalog.catalog as cat\n"
            "assert tool.DatasetManager(data_catalog=cat.DataCatalog(cat.PgCatalogStore())).data_catalog is not None\n"
        ),
    ],
    ids=[
        "config_before_models",
        "models_before_config",
        "catalog_before_tool",
        "tool_before_catalog",
    ],
)
def test_bidirectional_fresh_process_imports_and_schemas(import_script: str) -> None:
    """Importing config/models and catalog/tool in either order avoids cycles and builds full schemas."""
    src_root = str(Path(__file__).resolve().parents[2] / "src")
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_root}{os.pathsep}{existing_pythonpath}" if existing_pythonpath else src_root

    result = subprocess.run(
        [sys.executable, "-c", import_script],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0, f"Fresh subprocess failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"


@pytest.mark.asyncio
async def test_replay_reads_the_slug_of_the_source_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog entry's ``source_tenant`` selects the QuerySource schema that owns the slug."""
    import pandas as pd

    from parrot.datacatalog.catalog import CatalogView
    from parrot.datacatalog.models import CatalogEntry, ResolvedEntry
    from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource
    from parrot.tools.dataset_manager.tool import DatasetManager

    seen: list[str | None] = []

    async def _fetch(self: QuerySlugSource, **params: object) -> pd.DataFrame:
        seen.append(self.tenant)
        return pd.DataFrame({"amount": [1]})

    monkeypatch.setattr(QuerySlugSource, "fetch", _fetch)
    entry = CatalogEntry(
        name="sales",
        tenant="epson",
        category="finance",
        source_tenant="epson",
        payload={"kind": "query_slug", "name": "sales", "slug": "epson_sales"},
    )
    view = CatalogView((ResolvedEntry(entry=entry, tenant="epson", exposed_name="sales"),))
    assert await DatasetManager().replay_datasources(view.datasources()) == ["sales"]
    assert seen == ["epson"]


# ── FEAT-1034 (spec §4, M2): private snapshot adoption ──────────────────────

_SALES_FRAME = pd.DataFrame(
    {
        "region": ["east", "west", "east"],
        "amount": [10.0, 20.0, 30.0],
        "orders": [1, 2, 3],
    }
)
_VISITS_FRAME = pd.DataFrame(
    {
        "region": ["east", "west"],
        "visits": [100, 200],
    }
)


class _RecordingSnapshotStore(InMemoryCatalogStore):
    """In-memory store that counts reads (list) separately from writes (save)."""

    def __init__(self) -> None:
        super().__init__()
        self.list_calls = 0

    async def list(self, **kwargs: object) -> list[CatalogEntry]:
        self.list_calls += 1
        return await super().list(**kwargs)


async def _snapshot_store() -> _RecordingSnapshotStore:
    """Two tenants, synthetic public sales and visits query_slug entries."""
    store = _RecordingSnapshotStore()
    await store.save(
        CatalogEntry.model_validate(
            {
                "name": "sales",
                "tenant": None,
                "category": "finance",
                "confidentiality": Confidentiality.PUBLIC,
                "payload": {"kind": "query_slug", "name": "sales", "slug": "public_sales"},
            }
        )
    )
    await store.save(
        CatalogEntry.model_validate(
            {
                "name": "visits",
                "tenant": None,
                "category": "finance",
                "confidentiality": Confidentiality.PUBLIC,
                "payload": {"kind": "query_slug", "name": "visits", "slug": "public_visits"},
            }
        )
    )
    return store


def _snapshot_frames() -> dict[str, pd.DataFrame]:
    """Fresh synthetic frames per fetch so published versions never alias test locals."""
    return {"public_sales": _SALES_FRAME.copy(deep=True), "public_visits": _VISITS_FRAME.copy(deep=True)}


def _patch_snapshot_fetch(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Serve synthetic frames offline and count source fetches per slug."""
    fetches: list[str] = []

    async def _fetch(self: QuerySlugSource, **params: object) -> pd.DataFrame:
        fetches.append(self.slug)
        frames = _snapshot_frames()
        return frames[self.slug]

    monkeypatch.setattr(QuerySlugSource, "fetch", _fetch)
    return fetches


async def _published_cache(
    monkeypatch: pytest.MonkeyPatch,
    *,
    policy: DatasetCachePolicy | None = None,
    store: _RecordingSnapshotStore | None = None,
) -> tuple[CatalogSnapshotCache, _RecordingSnapshotStore, list[str]]:
    """Build an owner cache with one published version per public entry, fully offline."""
    fetches = _patch_snapshot_fetch(monkeypatch)
    if store is None:
        store = await _snapshot_store()
    owner = DatasetManager(generate_guide=False, data_catalog=DataCatalog(store))
    cache = CatalogSnapshotCache(policy or DatasetCachePolicy(enabled=True))
    await cache.refresh(owner)
    await cache.run_due()
    return cache, store, fetches


def _lazy_session_manager(store: InMemoryCatalogStore) -> DatasetManager:
    """A private session manager whose catalog entries are registered but never fetched."""
    manager = DatasetManager(generate_guide=False, data_catalog=DataCatalog(store))
    manager.dataset_cache_policy = DatasetCachePolicy(enabled=True)
    stored = next(entry for entry in store._entries.values() if entry.name == "sales")
    view = CatalogView((ResolvedEntry(entry=stored, tenant=None, exposed_name="sales"),))
    descriptor = view.datasources()[0].model_dump()
    source = QuerySlugSource(
        slug=descriptor["slug"],
        permanent_filter=descriptor.get("permanent_filter"),
        tenant=(descriptor.get("metadata") or {}).get("catalog_source_tenant"),
        require_filterable=bool((descriptor.get("metadata") or {}).get("catalog_filtered")),
    )
    manager._datasets["sales"] = DatasetEntry(
        name="sales",
        description=descriptor.get("description"),
        source=source,
        metadata=descriptor.get("metadata") or {},
        is_active=descriptor.get("is_active", True),
    )
    return manager


@pytest.mark.asyncio
async def test_excluded_entry_is_never_adopted(monkeypatch: pytest.MonkeyPatch) -> None:
    """A session exclusion overrides an otherwise matching published version."""
    cache, store, fetches = await _published_cache(monkeypatch)
    try:
        session = _lazy_session_manager(store)
        session.dataset_cache_policy = DatasetCachePolicy(enabled=True, exclude_entries={"sales"})
        accounting: list[tuple[int, int]] = []

        def record(*, hits: int, misses: int) -> None:
            accounting.append((hits, misses))

        monkeypatch.setattr(session, "_record_catalog_adoption", record)
        assert "public_sales" in fetches
        fetches.clear()
        assert await session.seed_public_snapshot(cache) == ()
        assert session._datasets["sales"]._df is None
        assert accounting == []
        assert fetches == []
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_session_provenance(monkeypatch: pytest.MonkeyPatch) -> None:
    """Adopt exact bindings only; reject spoofed identities and evict obsolete seeds."""
    cache, store, fetches = await _published_cache(monkeypatch)
    assert sorted(fetches) == ["public_sales", "public_visits"]  # one load per eligible entry
    sales_key = next(key for key in cache.snapshot_keys() if cache.snapshot(key).frame.shape == (3, 3))
    published = cache.snapshot(sales_key)
    assert published is not None

    # 1. Exact authorized binding adopts the published frame; the session stays lazy before adoption.
    session = _lazy_session_manager(store)
    entry = session._datasets["sales"]
    assert entry._df is None
    fetches.clear()
    adopted = await session.seed_public_snapshot(cache)
    assert adopted == ("sales",)
    assert entry._df is not None
    assert fetches == []  # a warm adoption performs zero redundant source fetches
    assert entry._df["amount"].sum() == _SALES_FRAME["amount"].sum()  # matches uncached aggregate

    # 2. Alias spoofing: a same-named user-added entry without a server binding never adopts.
    spoofed = DatasetManager(generate_guide=False)
    spoofed.dataset_cache_policy = DatasetCachePolicy(enabled=True)
    spoofed.add_dataframe("sales", pd.DataFrame({"amount": [999.0]}))
    assert await spoofed.seed_public_snapshot(cache) == ()
    assert spoofed._datasets["sales"]._df["amount"].tolist() == [999.0]

    # 3. Forged catalog metadata on a non-catalog source never adopts either.
    forged = DatasetManager(generate_guide=False)
    forged.dataset_cache_policy = DatasetCachePolicy(enabled=True)
    forged._datasets["sales"] = DatasetEntry(
        name="sales",
        source=QuerySlugSource(slug="public_sales"),
        metadata=dict(entry.metadata),
    )
    assert await forged.seed_public_snapshot(cache) == ()
    assert forged._datasets["sales"]._df is None

    # 4. New source revision: the owner republished under a trusted revision the session
    #    has not adopted yet, so the session's stale revision no longer matches.
    sales_entry_id = entry.metadata["catalog_entry_id"]
    revised_cache, _revised_store, _revised_fetches = await _published_cache(
        monkeypatch,
        policy=DatasetCachePolicy(enabled=True, source_revisions={sales_entry_id: "v2"}),
        store=store,
    )
    revised = _lazy_session_manager(store)
    revised.dataset_cache_policy = DatasetCachePolicy(enabled=True, source_revisions={sales_entry_id: "v1"})
    assert await revised.seed_public_snapshot(revised_cache) == ()
    assert revised._datasets["sales"]._df is None
    # A session that trusts the current revision adopts the republished version.
    current = _lazy_session_manager(store)
    current.dataset_cache_policy = DatasetCachePolicy(enabled=True, source_revisions={sales_entry_id: "v2"})
    assert await current.seed_public_snapshot(revised_cache) == ("sales",)
    assert current._datasets["sales"]._df is not None

    # 5. Different filter or tenant: a tenant-filtered binding has a different fingerprint.
    filtered = _lazy_session_manager(store)
    filtered_entry = filtered._datasets["sales"]
    filtered_entry.source._permanent_filter = {"program_slug": "epson"}
    filtered_entry.metadata["catalog_tenant"] = "epson"
    assert await filtered.seed_public_snapshot(cache) == ()
    assert filtered_entry._df is None

    # 5b. Exact and mismatched fingerprints: the shared builder reproduces the published key
    #     for a matching trusted binding and a different key for a mismatched revision.
    stored_row = next(row for row in store._entries.values() if row.name == "sales")
    exact = session._snapshot_binding_fingerprint("sales", entry, cache, {stored_row.entry_id: stored_row})
    assert exact == sales_key  # identical canonical fingerprints for a matching trusted binding
    mismatched = _lazy_session_manager(store)
    mismatched.dataset_cache_policy = DatasetCachePolicy(enabled=True, source_revisions={sales_entry_id: "v9"})
    mismatched_key = mismatched._snapshot_binding_fingerprint(
        "sales", mismatched._datasets["sales"], cache, {stored_row.entry_id: stored_row}
    )
    assert mismatched_key is not None and mismatched_key != sales_key

    # 6. Protected entries never adopt.
    protected = _lazy_session_manager(store)
    protected._datasets["sales"].protected = True
    assert await protected.seed_public_snapshot(cache) == ()
    assert protected._datasets["sales"]._df is None

    # 7. Local replacements are preserved: a session-owned frame is never overwritten.
    replaced = _lazy_session_manager(store)
    replaced_entry = replaced._datasets["sales"]
    replaced_entry._df = pd.DataFrame({"region": ["north"], "amount": [5.0], "orders": [1]})
    assert await replaced.seed_public_snapshot(cache) == ()
    assert replaced_entry._df["amount"].tolist() == [5.0]

    # 8. Revocation: withdrawing the entry evicts an unchanged seed and leaves replacements alone.
    await store.delete(next(iter(store._entries)))
    cache._owner.data_catalog.invalidate()  # fence the owner catalog's cached rows
    await cache.refresh(cache._owner)
    assert cache.snapshot(sales_key) is None
    assert await session.seed_public_snapshot(cache) == ()
    assert entry._df is None  # the obsolete seed was evicted
    assert "sales" not in session._snapshot_seeds
    assert replaced_entry._df["amount"].tolist() == [5.0]  # session replacement survives revocation

    # 9. Stale seed names are pruned: a seed recorded for a dataset the session dropped
    #    never lingers in the provenance mapping.
    stale = DatasetManager(generate_guide=False)
    stale.dataset_cache_policy = DatasetCachePolicy(enabled=True)
    ghost_entry = DatasetEntry(name="ghost", df=pd.DataFrame({"amount": [0.0]}))
    stale._snapshot_seeds["ghost"] = (
        "not-a-fingerprint",
        weakref.ref(ghost_entry),
        weakref.ref(_SALES_FRAME),
    )
    assert await stale.seed_public_snapshot(cache) == ()
    assert "ghost" not in stale._snapshot_seeds


@pytest.mark.asyncio
async def test_copy_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Edits stay private: siblings and the owner version are isolated from session writes."""
    cache, store, _fetches = await _published_cache(monkeypatch)
    sales_key = next(key for key in cache.snapshot_keys() if cache.snapshot(key).frame.shape == (3, 3))
    published = cache.snapshot(sales_key)
    assert published is not None

    first = _lazy_session_manager(store)
    second = _lazy_session_manager(store)
    assert await first.seed_public_snapshot(cache) == ("sales",)
    assert await second.seed_public_snapshot(cache) == ("sales",)
    first_entry = first._datasets["sales"]
    second_entry = second._datasets["sales"]
    assert first_entry._df is not published.frame
    assert second_entry._df is not published.frame
    assert first_entry._df is not second_entry._df  # distinct entries and frames, no aliasing

    # 1. Cell edits under copy-on-write never reach the sibling or the owner version.
    first_entry._df.loc[0, "amount"] = -1.0
    assert published.frame.loc[0, "amount"] == 10.0
    assert second_entry._df.loc[0, "amount"] == 10.0

    # 2. Column metadata is copied independently per session and per publication.
    first_entry.metadata["columns"]["amount"]["description"] = "edited in session one"
    assert published.column_metadata["amount"]["description"] != "edited in session one"
    assert second_entry.metadata["columns"]["amount"]["description"] != "edited in session one"

    # 3. Unsafe mutable cells are rejected: a session that would otherwise adopt stays lazy.
    unsafe = _lazy_session_manager(store)
    unsafe_entry = unsafe._datasets["sales"]
    unsafe_frame = _SALES_FRAME.copy(deep=True)
    unsafe_frame["payload"] = [{"nested": []}, {"nested": []}, {"nested": []}]
    unsafe_version = type(published)(
        frame=unsafe_frame,
        column_metadata={},
        generation=published.generation,
        loaded_at=published.loaded_at,
        due_at=published.due_at,
        frame_safe=DatasetManager._snapshot_frame_is_safe(unsafe_frame),
    )
    assert unsafe_version.frame_safe is False
    monkeypatch.setattr(cache, "snapshot", lambda key, v=unsafe_version: v)
    assert await unsafe.seed_public_snapshot(cache) == ()
    assert unsafe_entry._df is None
    monkeypatch.undo()

    # 4. Disabled copy-on-write yields a fully independent deep copy.
    deep_policy = DatasetCachePolicy(enabled=True, copy_on_write=False)
    deep = _lazy_session_manager(store)
    deep.dataset_cache_policy = deep_policy
    assert await deep.seed_public_snapshot(cache) == ("sales",)
    deep_entry = deep._datasets["sales"]
    deep_entry._df.loc[0, "amount"] = -7.0
    assert published.frame.loc[0, "amount"] == 10.0
    assert second_entry._df.loc[0, "amount"] == 10.0

    # 4b. Unverified pandas CoW (option disabled) deep-copies even when the policy allows shallow copies.
    monkeypatch.setattr(DatasetManager, "_pandas_copy_on_write_verified", staticmethod(lambda: False))
    cow_off = _lazy_session_manager(store)
    assert await cow_off.seed_public_snapshot(cache) == ("sales",)
    cow_off_entry = cow_off._datasets["sales"]
    cow_off_entry._df.loc[0, "amount"] = -3.0
    assert published.frame.loc[0, "amount"] == 10.0
    assert second_entry._df.loc[0, "amount"] == 10.0
    monkeypatch.undo()

    # 4c. One safety scan per publication: adoption reads the published verdict and never rescans.
    scans = 0
    original_scan = DatasetManager._snapshot_frame_is_safe

    def _counting_scan(frame: pd.DataFrame) -> bool:
        nonlocal scans
        scans += 1
        return original_scan(frame)

    monkeypatch.setattr(DatasetManager, "_snapshot_frame_is_safe", staticmethod(_counting_scan))
    scans = 0
    counted_cache, counted_store, _counted_fetches = await _published_cache(monkeypatch)
    publication_scans = scans  # exactly one scan per published version
    assert publication_scans == 2
    counted_key = next(
        key for key in counted_cache.snapshot_keys() if counted_cache.snapshot(key).frame.shape == (3, 3)
    )
    assert counted_cache.snapshot(counted_key).frame_safe is True
    counted_session = _lazy_session_manager(counted_store)
    assert await counted_session.seed_public_snapshot(counted_cache) == ("sales",)
    assert scans == publication_scans  # adoption performed no additional scan
    monkeypatch.undo()

    # 5. Disabled policy preserves existing behavior: no adoption, entries stay lazy.
    disabled = _lazy_session_manager(store)
    disabled.dataset_cache_policy = DatasetCachePolicy(enabled=False)
    assert await disabled.seed_public_snapshot(cache) == ()
    assert disabled._datasets["sales"]._df is None
    none_policy = _lazy_session_manager(store)
    none_policy.dataset_cache_policy = None
    assert await none_policy.seed_public_snapshot(cache) == ()
    assert none_policy._datasets["sales"]._df is None


class _KeyedOnlyCatalogStore:
    """A Postgres-shaped catalog store: async keyed reads and listings only, no in-memory row mapping."""

    def __init__(self, inner: InMemoryCatalogStore) -> None:
        self._inner = inner
        self.gets: list[str] = []
        self.fail_reads = False

    async def get(self, entry_id: str) -> CatalogEntry | None:
        self.gets.append(entry_id)
        if self.fail_reads:
            raise ConnectionError("catalog database unavailable")
        return await self._inner.get(entry_id)

    async def list(self, **kwargs: object) -> list[CatalogEntry]:
        return await self._inner.list(**kwargs)


@pytest.mark.asyncio
async def test_session_provenance_keyed_only_store(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify bindings through the async CatalogStore.get API, so a store without in-memory rows still adopts."""
    cache, store, fetches = await _published_cache(monkeypatch)
    keyed = _KeyedOnlyCatalogStore(store)
    assert not hasattr(keyed, "_entries")  # shaped like PgCatalogStore

    # 1. Exact binding verified against the stored row adopts with zero source fetches.
    session = _lazy_session_manager(store)
    session.data_catalog = DataCatalog(keyed)
    entry = session._datasets["sales"]
    entry_id = entry.metadata["catalog_entry_id"]
    fetches.clear()
    assert await session.seed_public_snapshot(cache) == ("sales",)
    assert entry._df is not None
    assert fetches == []
    assert keyed.gets == [entry_id]

    # 2. A failed verification read fails closed: nothing adopts and the entry stays lazy.
    unverified = _lazy_session_manager(store)
    unverified.data_catalog = DataCatalog(keyed)
    keyed.fail_reads = True
    assert await unverified.seed_public_snapshot(cache) == ()
    assert unverified._datasets["sales"]._df is None
    keyed.fail_reads = False

    # 3. A revocation seen through the keyed store evicts the unchanged seed, even before the owner refreshes.
    await store.delete(entry_id)
    assert await session.seed_public_snapshot(cache) == ()
    assert entry._df is None
    assert "sales" not in session._snapshot_seeds


def _semantic_caller(user_id: str = "analyst-1") -> CallerScope:
    """Build an authenticated caller whose permission context belongs to the same subject."""
    session = UserSession(user_id=user_id, tenant_id="acme", roles=frozenset({"analyst"}))
    return CallerScope(
        user_id=user_id, tenants=frozenset({"acme"}), permission_context=PermissionContext(session=session)
    )


async def _semantic_store() -> tuple[InMemoryCatalogStore, dict[str, str]]:
    """Store one physical table, one curated slug and two publications (one mapped to the slug)."""
    store = InMemoryCatalogStore()
    ids: dict[str, str] = {}

    async def _save(name: str, payload: dict[str, object], **extra: object) -> None:
        entry = {"name": name, "category": "finance", "confidentiality": Confidentiality.INTERNAL, "payload": payload}
        ids[name] = (await store.save(CatalogEntry.model_validate({**entry, **extra}))).entry_id

    table = {"kind": "table", "name": "orders", "table": "public.orders", "driver": "pg"}
    await _save("orders", table, connection_env="TEST_CATALOG_PG_DSN")
    await _save("curated", {"kind": "query_slug", "name": "curated", "slug": "curated_slug"})
    await _save("sales_model", {"kind": "semantic_model", "model": "orders", "tables": {"orders": ids["orders"]}})
    await _save("slug_model", {"kind": "semantic_model", "model": "orders", "tables": {"orders": ids["curated"]}})
    return store, ids


@pytest.mark.asyncio
async def test_semantic_catalog_access(monkeypatch: pytest.MonkeyPatch) -> None:
    """Declarations bind only a complete physical graph; publications and slugs never leak into it."""
    monkeypatch.setenv("TEST_CATALOG_PG_DSN", "postgresql://readonly@db.local/ref")
    store, ids = await _semantic_store()
    catalog = DataCatalog(store)
    caller = _semantic_caller()

    # Ordinary replay registers the table and the slug, never a publication.
    manager, calls = _recording_manager(monkeypatch, data_catalog=catalog)
    assert sorted(await manager.load_catalog(caller)) == ["curated", "orders"]
    assert len(calls) == 2

    publication, view = await catalog.resolve_semantic_binding(caller, "sales_model")
    assert publication.entry.entry_id == ids["sales_model"]
    assert [resolved.entry.entry_id for resolved in view.entries] == [ids["orders"]]

    # A curated slug cannot satisfy a physical dependency.
    with pytest.raises(CatalogAccessDenied):
        await catalog.resolve_semantic_binding(caller, "slug_model")
    # A grant that hides the table denies the publication, without naming the table.
    pinned = DataCatalog(store, grant=CatalogGrant(names=["sales_model"]))
    with pytest.raises(CatalogAccessDenied) as denied:
        await pinned.resolve_semantic_binding(caller, "sales_model")
    assert "orders" not in str(denied.value)
    with pytest.raises(CatalogAccessDenied):
        await catalog.resolve_semantic_binding(CallerScope(user_id=None, tenants=frozenset()), "sales_model")

    # Strict declarations, and a protected name is never taken over by an alias.
    with pytest.raises(ValidationError):
        SemanticRequirement(kind="semantic", name="alias", catalog_ref="sales_model", sql="select 1")
    declaration = {"kind": "semantic", "name": "orders", "catalog_ref": "sales_model"}
    occupied = DatasetManager(data_catalog=catalog)
    occupied._datasets["orders"] = DatasetEntry(name="orders", df=pd.DataFrame({"a": [1]}))
    with pytest.raises(ValueError, match="invalid_semantic_requirement"):
        occupied._reserve_semantic_datasets([declaration])
    assert not occupied._semantic_aliases


@pytest.mark.asyncio
async def test_semantic_catalog_revocation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Grants are read fresh, store failures grant nothing and a missing satellite isolates the alias."""
    monkeypatch.setenv("TEST_CATALOG_PG_DSN", "postgresql://readonly@db.local/ref")
    store, ids = await _semantic_store()
    catalog = DataCatalog(store, ttl=3600)
    caller = _semantic_caller()
    declaration = {"kind": "semantic", "name": "alias", "catalog_ref": "sales_model"}

    def _unavailable(*args: object, **kwargs: object) -> None:
        raise ImportError("ai-parrot-semantic")

    # Without the satellite the alias is reserved but never bound; physical data still loads.
    monkeypatch.setattr("parrot.tools.dataset_manager.tool.lazy_import", _unavailable)
    manager, _ = _recording_manager(monkeypatch, data_catalog=catalog)
    manager._reserve_semantic_datasets([declaration])
    manager.set_semantic_toolkit(object(), connections={"warehouse": "TEST_CATALOG_PG_DSN"})
    assert sorted(await manager.load_catalog(caller)) == ["curated", "orders"]
    assert manager._semantic_unavailable() == "semantic_unavailable"
    assert not manager._semantic_bindings and "alias" not in manager._datasets
    # A fresh manager carries no reservation over.
    assert not DatasetManager(data_catalog=catalog)._semantic_aliases

    # The cached ordinary view is warm, yet a deleted table is denied immediately.
    await catalog.resolve(caller)
    await catalog.resolve_semantic_binding(caller, "sales_model")
    await store.delete(ids["orders"])
    with pytest.raises(CatalogAccessDenied):
        await catalog.resolve_semantic_binding(caller, "sales_model")

    async def _broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("store down")

    monkeypatch.setattr(store, "list", _broken)
    with pytest.raises(RuntimeError, match="store down"):
        await catalog.resolve_semantic_binding(caller, "sales_model")
