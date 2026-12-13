"""Focused FEAT-988 acceptance tests for the DatasetManager catalog adapter."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from parrot.auth.context import _pctx_var
from parrot.auth.permission import PermissionContext, UserSession
from parrot.datacatalog.caller import CallerScope, _caller, bind_caller
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import (
    CatalogEntry,
    CatalogGrant,
    Confidentiality,
    TRUSTED_INTERNAL,
)
from parrot.datacatalog.store import InMemoryCatalogStore
from parrot.tools.dataset_manager.config import DatasetManagerConfig
from parrot.tools.dataset_manager.tool import DatasetManager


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
