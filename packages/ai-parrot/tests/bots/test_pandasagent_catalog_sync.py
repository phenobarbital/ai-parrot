"""Catalog replay must populate the agent REPL before the first analysis call."""

from pathlib import Path
from unittest.mock import AsyncMock

import pandas as pd
import pytest

from parrot.bots.data import PandasAgent
from parrot.datacatalog.caller import CallerScope
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import CatalogEntry, Confidentiality
from parrot.datacatalog.store import InMemoryCatalogStore
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource


@pytest.mark.asyncio
@pytest.mark.parametrize("via_catalog", [False, True], ids=["replay", "public-catalog"])
async def test_loaded_slugs_are_available_in_agent_repl(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, via_catalog: bool
) -> None:
    """Real registration and change callbacks expose names and aliases immediately."""
    sales = pd.DataFrame({"amount": [10, 20]})
    fetch = AsyncMock(return_value=sales)
    monkeypatch.setattr(QuerySlugSource, "fetch", fetch)
    monkeypatch.setattr("parrot.bots.data.STATIC_DIR", tmp_path)
    monkeypatch.setattr("parrot.tools.abstract.STATIC_DIR", tmp_path)
    agent = PandasAgent(
        name="CatalogSyncRegression",
        generate_eda=False,
        injection_detection=False,
        python_repl_execution_mode="inprocess",
    )
    manager = agent._dataset_manager
    tool = agent._get_python_pandas_tool()
    assert tool is not None
    assert "sales" not in tool.df_locals
    descriptor = {"kind": "query_slug", "name": "sales", "slug": "public_sales"}

    if via_catalog:
        store = InMemoryCatalogStore()
        await store.save(
            CatalogEntry(
                name="sales",
                category="reference",
                confidentiality=Confidentiality.PUBLIC,
                payload=descriptor,
            )
        )
        manager.data_catalog = DataCatalog(store)
        names = await manager.load_catalog(CallerScope.anonymous_caller())
    else:
        names = await manager.replay_datasources([descriptor])

    assert names == ["sales"]
    fetch.assert_awaited_once()
    assert manager.get_active_dataframes()["sales"] is sales
    assert manager._last_change_notification_error is None
    assert agent.dataframes["sales"] is sales
    assert tool.df_locals["sales"] is sales
    assert tool.df_locals["df1"] is sales
    result = await tool._execute("int(sales['amount'].sum() + df1['amount'].sum())")
    assert "60" in str(result)
    assert "NameError" not in str(result)
