"""FEAT-949 — dataset context registry (config, DatasetManager, registration, secret split)."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from parrot.interfaces.tools import ToolInterface
from parrot.models.datasets import DatasetContextRequest, ExtraQuerySlug
from parrot.tools.config_schema import secret_paths
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.dataset_manager.config import DatasetManagerConfig
from parrot.tools.manager import ToolManager
from parrot.tools.spec import ToolkitSpec

CONTEXTS = {
    "verizon": [{"kind": "query_slug", "name": "vz_sales", "slug": "vz_sales_daily"}],
    "pokemon": [{"kind": "query_slug", "name": "vz_sales", "slug": "pk_sales_daily"}],
}


class _Bot(ToolInterface):
    """ToolInterface host backed by a real ToolManager."""

    def __init__(self) -> None:
        self.logger = logging.getLogger("test_dataset_contexts")
        self.tool_manager = ToolManager()


def test_config_accepts_contexts() -> None:
    """Context mappings accept datasource descriptors and repeat names across contexts."""
    config = DatasetManagerConfig(
        contexts={
            **CONTEXTS,
            "tables": [{"kind": "table", "name": "sales", "table": "sales", "driver": "postgres"}],
        }
    )

    assert config.contexts["verizon"][0].name == "vz_sales"
    assert config.contexts["tables"][0].name == "sales"


@pytest.mark.parametrize("name", ["Verizon", "1abc", "a.b", "", "x" * 65])
def test_config_rejects_bad_context_name(name: str) -> None:
    """Context names must be lowercase identifiers suitable for dotted vault paths."""
    with pytest.raises(ValidationError):
        DatasetManagerConfig(contexts={name: CONTEXTS["verizon"]})


def test_config_rejects_duplicate_names_in_context() -> None:
    """Datasource names are unique only within the context that declares them."""
    with pytest.raises(ValidationError):
        DatasetManagerConfig(
            contexts={
                "verizon": [
                    {"kind": "query_slug", "name": "a", "slug": "first"},
                    {"kind": "query_slug", "name": "a", "slug": "second"},
                ]
            }
        )

    config = DatasetManagerConfig(
        datasources=[{"kind": "query_slug", "name": "a", "slug": "base"}],
        contexts={
            "verizon": [{"kind": "query_slug", "name": "a", "slug": "vz"}],
            "pokemon": [{"kind": "query_slug", "name": "a", "slug": "pk"}],
        },
    )

    assert config.contexts["verizon"][0].name == config.contexts["pokemon"][0].name == "a"


def test_secret_paths_finds_context_secrets() -> None:
    """Secret traversal follows a context map's additionalProperties schema."""
    schema = DatasetManager.config_schema("dataset_manager")["schema"]
    params = {
        "datasources": [{"kind": "sql", "name": "base", "sql": "SELECT 1", "driver": "postgres", "dsn": "base-dsn"}],
        "contexts": {
            "vz": [
                {
                    "kind": "table",
                    "name": "sales",
                    "table": "sales",
                    "driver": "postgres",
                    "dsn": "context-dsn",
                    "credentials": {"password": "secret"},
                }
            ]
        },
    }

    assert secret_paths(schema, params) == [
        "datasources.0.dsn",
        "contexts.vz.0.dsn",
        "contexts.vz.0.credentials",
    ]


@pytest.mark.asyncio
async def test_register_dataset_manager_assigns_contexts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both reused and new DatasetManagers retain contexts without replaying them."""
    bot = _Bot()
    dataset_manager = DatasetManager(generate_guide=False)
    reused_replay = AsyncMock(return_value=[])
    monkeypatch.setattr(dataset_manager, "replay_datasources", reused_replay)
    bot._dataset_manager = dataset_manager

    registered = await bot._register_dataset_manager(
        ToolkitSpec(slug="dataset_manager"), {"datasources": [], "contexts": CONTEXTS}
    )

    assert registered == []
    assert dataset_manager.contexts == CONTEXTS
    reused_replay.assert_awaited_once_with([])

    new_bot = _Bot()
    new_replay = AsyncMock(return_value=[])
    monkeypatch.setattr(DatasetManager, "replay_datasources", new_replay)

    await new_bot._register_dataset_manager(
        ToolkitSpec(slug="dataset_manager"), {"datasources": [], "contexts": CONTEXTS}
    )

    assert new_bot._dataset_manager.contexts == CONTEXTS
    new_replay.assert_awaited_once_with([])


@pytest.mark.asyncio
async def test_register_dataset_manager_without_contexts_keeps_them(monkeypatch: pytest.MonkeyPatch) -> None:
    """A spec that declares no contexts leaves the ones already on the manager."""
    bot = _Bot()
    bot._dataset_manager = DatasetManager(generate_guide=False, contexts=CONTEXTS)
    monkeypatch.setattr(bot._dataset_manager, "replay_datasources", AsyncMock(return_value=[]))

    await bot._register_dataset_manager(ToolkitSpec(slug="dataset_manager"), {"datasources": []})

    assert bot._dataset_manager.contexts == CONTEXTS


@pytest.mark.asyncio
async def test_tool_redirect_is_scoped_to_the_block() -> None:
    """A redirect serves the source manager's registered tools from the target only inside the block."""
    source, target = DatasetManager(generate_guide=False), DatasetManager(generate_guide=False)
    source.add_query("base_orders", "orders_daily")
    target.add_query("vz_sales", "vz_sales_daily")
    manager = ToolManager()
    manager.register_toolkit(source)
    tool = manager.get_tool("dataset_list_datasets")

    with source._redirect_tools(target):
        redirected = str((await tool.execute()).result)
    restored = str((await tool.execute()).result)

    assert "vz_sales" in redirected and "base_orders" not in redirected
    assert "base_orders" in restored and "vz_sales" not in restored


def test_context_request_coerces_bare_slug() -> None:
    """Bare query-slug strings are accepted as slug objects."""
    request = DatasetContextRequest(query_slugs=["vz_extra"])

    assert request.query_slugs[0].slug == "vz_extra"


@pytest.mark.parametrize(
    "payload",
    [
        {"dataset_context": "Verizon"},
        {"query_slugs": ["bad slug!"]},
        {"query_slugs": [f"s{i}" for i in range(21)]},
        {"dataset_context": "verizon", "tools": []},
    ],
)
def test_context_request_rejects_invalid(payload: dict) -> None:
    """Invalid context payloads fail validation at the request boundary."""
    with pytest.raises(ValidationError):
        DatasetContextRequest(**payload)


def test_context_request_clears_context() -> None:
    """Only an explicitly supplied null context requests clearing it."""
    assert DatasetContextRequest(dataset_context=None).clears_context is True
    assert DatasetContextRequest().clears_context is False
    assert DatasetContextRequest(query_slugs=[]).clears_context is False


def test_extra_slug_dataset_name() -> None:
    """Slug fallback names are valid identifiers and explicit names take precedence."""
    assert ExtraQuerySlug(slug="sales.daily-v2:eu").dataset_name == "sales_daily_v2_eu"
    assert ExtraQuerySlug(slug="2024_kpis").dataset_name == "_2024_kpis"
    assert ExtraQuerySlug(slug="sales.daily", name="daily_sales").dataset_name == "daily_sales"
