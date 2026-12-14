"""Operation pin and PandasAgent adoption regressions for FEAT-1027."""

import asyncio
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import pytest

from parrot.tools.dataset_manager import DatasetEntry, DatasetManager
from parrot.tools.dataset_manager.refresh import DatasetRefreshConfig, DatasetRefreshService


class _Pool:
    """Minimal binary Redis connection-pool shape accepted by the service."""

    connection_kwargs: dict[str, Any] = {}


class _Redis:
    """Constructor-only Redis double; service I/O is replaced by deterministic methods."""

    connection_pool = _Pool()


class _Snapshot:
    """Private snapshot shape consumed by DatasetEntry getters."""

    def __init__(self, version: str, frame: pd.DataFrame) -> None:
        """Store one immutable version and its derived metadata."""
        self.identity = "orders"
        self.version = version
        self.frame = frame
        self.column_types = DatasetManager.categorize_columns(frame)
        self.last_success_at = datetime(2026, 12, 15, tzinfo=timezone.utc)


class _Binding:
    """Private binding shape attached to a refresh-managed entry."""

    def __init__(self, service: DatasetRefreshService) -> None:
        """Attach the service and a fixed trusted refresh recipe."""
        self.service = service
        self.identity = "orders"
        self.config = DatasetRefreshConfig.model_validate(
            {"recipe": {"scope_id": "test", "source_revision": "1"}}
        )


class _Harness:
    """Deterministic process-snapshot harness without Redis or CPU workers."""

    def __init__(self) -> None:
        """Build one bound manager and replace external service operations."""
        self.service = DatasetRefreshService(_Redis(), namespace="snapshot-tests")  # type: ignore[arg-type]
        self.manager = DatasetManager(generate_guide=False)
        self.manager.add_dataframe("orders", self.frame(1))
        self.entry: DatasetEntry = self.manager._datasets["orders"]
        self.binding = _Binding(self.service)
        self.entry._refresh_binding = self.binding
        self.adopt_calls = 0
        self.refresh_calls = 0
        self.next_snapshot: _Snapshot | None = None
        self.publish("generation:1", self.frame(1))

        async def adopt(manager: DatasetManager) -> list[str]:
            """Record one operation-boundary adoption."""
            self.adopt_calls += 1
            return []

        async def refresh(manager: DatasetManager, name: str) -> Any:
            """Install the queued complete snapshot as an explicit refresh."""
            self.refresh_calls += 1
            assert manager is self.manager
            assert name == "orders"
            assert self.next_snapshot is not None
            self.service._snapshots[self.binding.identity] = self.next_snapshot
            return await binding_status(self.binding)

        async def binding_status(binding: _Binding) -> Any:
            """Describe the newest process snapshot as the remote status."""
            return self.service._status(self.service._local_control(binding))  # type: ignore[arg-type]

        self.service.adopt = adopt  # type: ignore[method-assign]
        self.service.refresh = refresh  # type: ignore[method-assign]
        self.service._binding_status = binding_status  # type: ignore[method-assign]

    @staticmethod
    def frame(value: int) -> pd.DataFrame:
        """Build a one-row frame whose identity and value are both observable."""
        return pd.DataFrame({"order_id": [value], "region": ["EU"]})

    def publish(self, version: str, frame: pd.DataFrame) -> _Snapshot:
        """Replace the process snapshot as a background publication would."""
        snapshot = _Snapshot(version, frame)
        self.service._snapshots[self.binding.identity] = snapshot
        return snapshot

    def queue_refresh(self, version: str, value: int) -> _Snapshot:
        """Set the complete snapshot installed by the next explicit refresh."""
        self.next_snapshot = _Snapshot(version, self.frame(value))
        return self.next_snapshot


class TestRefreshSnapshotScopes:
    """Independent operations stay pinned while a child task refreshes one."""

    @pytest.mark.asyncio
    async def test_child_refresh_advances_only_its_holder(self) -> None:
        """Child publication changes the parent operation but not another active one."""
        harness = _Harness()
        harness.manager._refresh_seen_versions["orders"] = "generation:1"
        first_ready = asyncio.Event()
        second_ready = asyncio.Event()
        refreshed = asyncio.Event()
        release = asyncio.Event()
        harness.queue_refresh("generation:2", 2)

        async def refreshing_operation() -> tuple[pd.DataFrame, pd.DataFrame, str]:
            """Refresh from a child task and observe the shared mutable holder."""
            async with harness.manager.refresh_snapshot_scope():
                before = harness.entry._df
                first_ready.set()
                await second_ready.wait()
                result = await asyncio.create_task(harness.manager.fetch_dataset("orders", force_refresh=True))
                after = harness.entry._df
                refreshed.set()
                await release.wait()
                assert before is not None and after is not None
                return before, after, result["refresh"]["version"]

        async def stable_operation() -> tuple[pd.DataFrame, pd.DataFrame, str]:
            """Keep the independently captured holder on its original frame."""
            await first_ready.wait()
            async with harness.manager.refresh_snapshot_scope():
                before = harness.entry._df
                second_ready.set()
                await refreshed.wait()
                after = harness.entry._df
                metadata = await harness.manager.get_metadata("orders")
                release.set()
                assert before is not None and after is not None
                return before, after, metadata["refresh"]["latest_version"]

        refreshed_result, stable_result = await asyncio.gather(refreshing_operation(), stable_operation())

        first_before, first_after, served_version = refreshed_result
        second_before, second_after, latest_version = stable_result
        assert first_before is second_before
        assert first_after is harness.next_snapshot.frame
        assert first_after is not first_before
        assert second_after is second_before
        assert served_version == "generation:2"
        assert latest_version == "generation:2"
        assert harness.refresh_calls == 1

    @pytest.mark.asyncio
    async def test_nested_scope_reuses_pin_and_unscoped_reads_adopt(self) -> None:
        """Nested calls share one holder, while a later one-call read sees the newest snapshot."""
        harness = _Harness()
        first = harness.entry._df

        async with harness.manager.refresh_snapshot_scope():
            assert harness.entry._df is first
            harness.publish("generation:2", harness.frame(2))
            async with harness.manager.refresh_snapshot_scope():
                assert harness.entry._df is first
            assert harness.adopt_calls == 1

        metadata = await harness.manager.get_metadata("orders", include_samples=True)

        assert metadata["sample_rows"] == [{"order_id": 2, "region": "EU"}]
        assert metadata["refresh"]["version"] == "generation:2"
        assert harness.adopt_calls == 2

    @pytest.mark.asyncio
    async def test_error_and_cancellation_release_the_pin(self) -> None:
        """Every exceptional exit resets the ContextVar before the next operation."""
        harness = _Harness()
        first = harness.entry._df

        with pytest.raises(RuntimeError, match="scope failed"):
            async with harness.manager.refresh_snapshot_scope():
                assert harness.entry._df is first
                raise RuntimeError("scope failed")

        second = harness.publish("generation:2", harness.frame(2))
        entered = asyncio.Event()

        async def canceled_operation() -> None:
            """Hold a pin until cancellation exercises context-manager cleanup."""
            async with harness.manager.refresh_snapshot_scope():
                assert harness.entry._df is second.frame
                entered.set()
                await asyncio.Event().wait()

        task = asyncio.create_task(canceled_operation())
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        third = harness.publish("generation:3", harness.frame(3))
        async with harness.manager.refresh_snapshot_scope():
            assert harness.entry._df is third.frame

    @pytest.mark.asyncio
    async def test_new_version_invalidates_and_sync_failure_escapes(self) -> None:
        """Adoption clears dependent caches, preserves user frames and reports synchronization failure."""
        harness = _Harness()
        harness.manager._refresh_seen_versions["orders"] = "generation:1"
        harness.manager.add_dataframe("analysis", pd.DataFrame({"value": [99]}))
        analysis = harness.manager._datasets["analysis"]._df
        harness.manager._filter_values_cache["region"] = ["EU"]
        invalidated: list[str] = []
        original_evict = harness.manager._evict_composites_of

        def record_evict(name: str) -> None:
            """Record and perform the existing transitive composite invalidation."""
            invalidated.append(name)
            original_evict(name)

        harness.manager._evict_composites_of = record_evict  # type: ignore[method-assign]
        refreshed = harness.queue_refresh("generation:2", 2)
        async with harness.manager.refresh_snapshot_scope():
            result = await harness.manager.fetch_dataset("orders", force_refresh=True)
            assert harness.entry._df is refreshed.frame

        assert result["refresh"]["version"] == "generation:2"
        assert invalidated == ["orders"]
        assert harness.manager._filter_values_cache == {}
        assert harness.manager._datasets["analysis"]._df is analysis

        harness.queue_refresh("generation:3", 3)

        def fail_invalidation(name: str) -> None:
            """Inject a derived-state failure that must escape the fetch call."""
            raise ValueError(f"cannot invalidate {name}")

        harness.manager._evict_composites_of = fail_invalidation  # type: ignore[method-assign]
        async with harness.manager.refresh_snapshot_scope():
            pinned = harness.entry._df
            with pytest.raises(ValueError, match="cannot invalidate orders"):
                await harness.manager.fetch_dataset("orders", force_refresh=True)
            assert harness.entry._df is pinned

        harness.manager._evict_composites_of = original_evict  # type: ignore[method-assign]
        async with harness.manager.refresh_snapshot_scope():
            assert harness.entry._df is harness.next_snapshot.frame
            harness.queue_refresh("generation:4", 4)

            def fail_sync() -> None:
                """Inject a consumer synchronization failure after invalidation."""
                raise RuntimeError("repl unavailable")

            harness.manager.set_on_change(fail_sync)
            pinned = harness.entry._df
            with pytest.raises(RuntimeError, match="could not synchronize"):
                await harness.manager.fetch_dataset("orders", force_refresh=True)
            assert harness.entry._df is pinned

    def test_snapshot_scope_is_never_an_llm_tool(self) -> None:
        """Neither ordinary nor admin exposure restores the operation context manager."""
        for manager in (
            DatasetManager(generate_guide=False),
            DatasetManager(generate_guide=False, expose_admin_tools=True),
        ):
            assert "dataset_refresh_snapshot_scope" not in {tool.name for tool in manager.get_tools()}

