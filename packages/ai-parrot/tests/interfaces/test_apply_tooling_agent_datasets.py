"""Integration coverage for agent file discovery and registration."""

import asyncio
import logging
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

import parrot.interfaces.tools as tools_module
import parrot.tools.dataset_manager.sources.query_slug as query_slug_module
import parrot.tools.dataset_manager.sources.sql as sql_module
from parrot.interfaces.tools import ToolInterface
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource
from parrot.tools.dataset_manager.sources.sql import SQLQuerySource
from parrot.tools.dataset_manager.tool import DatasetManager
from parrot.tools.manager import ToolManager, get_toolkit_owner
from parrot.tools.spec import ToolkitSpec


class _Bot(ToolInterface):
    """Minimal ToolInterface host with a real tool manager and asset directory."""

    def __init__(self, assets_dir: Path) -> None:
        self.assets_dir = assets_dir
        self.logger = logging.getLogger("test_apply_tooling_agent_datasets")
        self.tool_manager = ToolManager()

    @staticmethod
    def _resolve_spec_class(slug: str) -> type | None:
        """Resolve only the toolkit exercised by these integration tests."""
        return DatasetManager if slug == "dataset_manager" else None


@pytest.mark.asyncio
async def test_shared_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cancel a waiter while the off-loop read is paused."""
    (tmp_path / "datasets.yaml").write_text("generate_guide: false\n", encoding="utf-8")
    bot = _Bot(tmp_path)
    started = asyncio.Event()
    release = asyncio.Event()
    reads = 0

    async def controlled_to_thread(function, *args):
        nonlocal reads
        reads += 1
        started.set()
        await release.wait()
        return function(*args)

    monkeypatch.setattr(tools_module.asyncio, "to_thread", controlled_to_thread)
    first = asyncio.create_task(bot.apply_tooling_specs())
    await started.wait()
    second = asyncio.create_task(bot.apply_tooling_specs())
    await asyncio.sleep(0)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    release.set()

    assert await second
    assert reads == 1
    assert bot._dataset_manager.generate_guide is False
    assert await bot.apply_tooling_specs() == []


@pytest.mark.asyncio
async def test_live_owner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prove the published tools retain their authorized manager."""
    (tmp_path / "datasets.yaml").write_text(
        "generate_guide: false\n"
        "datasources:\n"
        "  - kind: query_slug\n"
        "    name: from_file\n"
        "    slug: file_slug\n",
        encoding="utf-8",
    )
    bot = _Bot(tmp_path)
    manager = DatasetManager(generate_guide=True)
    manager.add_query("existing", "existing_slug")

    def callback() -> None:
        return None

    manager.set_on_change(callback)
    bot._dataset_manager = manager
    bot.tool_manager.register_toolkit(manager)
    owners_before = {get_toolkit_owner(tool) for tool in bot.tool_manager.get_tools()}

    async def register_without_external_io(name: str, *, query_slug: str, **kwargs) -> str:
        return manager.add_query(name, query_slug, metadata=kwargs.get("metadata"))

    monkeypatch.setattr(manager, "add_dataset", register_without_external_io)
    assert await bot.apply_tooling_specs() == []

    owners_after = {get_toolkit_owner(tool) for tool in bot.tool_manager.get_tools()}
    assert owners_before == owners_after == {manager}
    assert bot._dataset_manager is manager
    assert set(manager._datasets) == {"existing", "from_file"}
    assert manager.generate_guide is False
    assert manager._on_change_callback is callback


@pytest.mark.asyncio
async def test_inline_replay_reports_validated_names_and_legacy_indexes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report every omitted inline descriptor without rolling back its successful sibling."""
    bot = _Bot(tmp_path)
    manager = DatasetManager(generate_guide=False)
    bot._dataset_manager = manager
    replay = AsyncMock(return_value=["registered"])
    monkeypatch.setattr(manager, "replay_datasources", replay)
    descriptors = [
        {"kind": "query_slug", "name": "registered", "slug": "registered"},
        {"kind": "query_slug", "name": "missing", "slug": "missing"},
        {"name": "unvalidated"},
    ]
    bot._pending_toolkit_specs = [ToolkitSpec(slug="dataset_manager", params={"datasources": descriptors})]

    await bot.apply_tooling_specs()

    replay.assert_awaited_once_with(descriptors)
    assert {tuple(failure.values()) for failure in bot.tooling_failures} == {
        ("dataset_manager:missing", "datasource not registered"),
        ("dataset_manager:datasources.2", "datasource not registered"),
    }


@pytest.mark.asyncio
async def test_rejected_file_preserves_inline_registration(tmp_path: Path) -> None:
    """A sanitized file rejection does not suppress the original inline toolkit."""
    (tmp_path / "datasets.yaml").write_text("[unterminated", encoding="utf-8")
    bot = _Bot(tmp_path)
    bot._pending_toolkit_specs = [ToolkitSpec(slug="dataset_manager", params={"generate_guide": False})]

    names = await bot.apply_tooling_specs()

    assert names
    assert bot._dataset_manager.generate_guide is False
    assert bot.tooling_failures == [
        {"slug": "dataset_manager:datasets.yaml", "error": "datasets.yaml is not valid YAML"}
    ]


@pytest.mark.asyncio
async def test_eager_logs(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Exercise both fetch paths with only external I/O replaced."""
    sql_sentinel = "SQL_SENTINEL_NEVER_LOG"
    driver_sentinel = "DRIVER_SENTINEL_NEVER_LOG"
    slug_sentinel = "SLUG_SENTINEL_NEVER_LOG"
    connector_sentinel = "CONNECTOR_SENTINEL_NEVER_LOG"

    class _Connection:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        def output_format(self, value: str) -> None:
            return None

        async def query(self, value: str):
            raise RuntimeError(connector_sentinel)

    class _Database:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def connection(self):
            return _Connection()

    class _Query:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def query(self, **kwargs):
            return None, RuntimeError(connector_sentinel)

        async def close(self) -> None:
            raise RuntimeError(connector_sentinel)

    monkeypatch.setattr(sql_module, "AsyncDB", _Database)
    monkeypatch.setattr(query_slug_module, "_get_qs", lambda: _Query)
    sql_source = SQLQuerySource(sql=sql_sentinel, driver=driver_sentinel, dsn="redacted")
    query_source = QuerySlugSource(slug=slug_sentinel)

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(RuntimeError):
            await sql_source.fetch()
        with pytest.raises(RuntimeError):
            await query_source.fetch()

    captured = "\n".join(record.getMessage() for record in caplog.records)
    for sentinel in (sql_sentinel, driver_sentinel, slug_sentinel, connector_sentinel):
        assert sentinel not in captured
