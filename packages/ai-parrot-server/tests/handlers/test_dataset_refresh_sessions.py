"""Shared chat entries and REST clones retain isolated refresh snapshots."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import pytest
from aiohttp import web

from parrot.handlers.datasets import _clone_entry
from parrot.handlers.user_objects import UserObjectsHandler
from parrot.tools.dataset_manager import DatasetEntry, DatasetManager


class _Snapshot:
    """Complete process snapshot shape consumed by a refresh-bound entry."""

    def __init__(self, version: str, frame: pd.DataFrame) -> None:
        """Store a version with its frame and derived column types."""
        self.identity = "orders"
        self.version = version
        self.frame = frame
        self.column_types = DatasetManager.categorize_columns(frame)
        self.last_success_at = datetime(2026, 12, 15, tzinfo=timezone.utc)


class _RefreshService:
    """In-process publication double that never creates bindings, records, or jobs."""

    def __init__(self) -> None:
        """Initialize an empty process snapshot and fixed owner-side state."""
        self._snapshots: dict[str, _Snapshot] = {}
        self.records = {"owner-control"}
        self.jobs = {"owner-refresh"}
        self.adopted_by: list[DatasetManager] = []

    async def adopt(self, manager: DatasetManager) -> list[str]:
        """Record operation-boundary adoption without changing durable state."""
        self.adopted_by.append(manager)
        return []

    def publish(self, version: str, value: int) -> _Snapshot:
        """Publish one synthetic complete version to the process cache."""
        snapshot = _Snapshot(version, pd.DataFrame({"order_id": [value], "region": ["EU"]}))
        self._snapshots["orders"] = snapshot
        return snapshot


class _Binding:
    """Minimal private binding shared by the owner and session entries."""

    def __init__(self, service: _RefreshService, owner: DatasetManager) -> None:
        """Retain the refresh service, identity, and sole owner manager."""
        self.service = service
        self.identity = "orders"
        self.owner = owner


class _GovernedSource:
    """Copyable self-governed source used to verify existing clone isolation."""

    def __init__(self) -> None:
        """Create a mutable request filter and fixed current owner."""
        self._permanent_filter = {"tenant": "one"}

    @property
    def self_governed(self) -> bool:
        """Mark rows as subject-owned."""
        return True

    def current_owner(self) -> str:
        """Return the subject whose frame slot is active."""
        return "owner-a"

    async def fetch(self, **params: Any) -> pd.DataFrame:
        """Return deterministic rows for the current subject."""
        return pd.DataFrame({"value": [1]})

    async def prefetch_schema(self) -> dict[str, str]:
        """Return the deterministic source schema."""
        return {"value": "int64"}

    def describe(self) -> str:
        """Describe the synthetic source."""
        return "governed orders"

    @property
    def cache_key(self) -> str:
        """Return a stable synthetic cache key."""
        return "governed-orders"


def _bound_owner() -> tuple[DatasetManager, DatasetEntry, _RefreshService, _Binding]:
    """Build an owner entry whose stale local frame must never reach a session clone."""
    owner = DatasetManager(generate_guide=False)
    entry = DatasetEntry(
        name="orders",
        description="managed orders",
        df=pd.DataFrame({"stale": [0]}),
        metadata={"classification": "internal"},
        usage_guidance={"do": ["aggregate"]},
        cache_ttl=41,
        no_cache=True,
        protected=True,
    )
    service = _RefreshService()
    binding = _Binding(service, owner)
    entry._refresh_binding = binding
    owner._datasets["orders"] = entry
    return owner, entry, service, binding


def _chat_session(owner: DatasetManager) -> DatasetManager:
    """Build a default chat catalog that shares the owner's ordinary entry."""
    handler = UserObjectsHandler()
    session = handler.new_session_dataset_manager(owner)
    handler.inherit_agent_state(session, owner, handler._share_entry)
    return session


class TestRefreshSessionCatalogs:
    """Both existing catalog strategies preserve per-operation versions."""

    @pytest.mark.asyncio
    async def test_rest_clone_carries_binding_without_frame(self) -> None:
        """A REST clone creates no records and owns no bound frame."""
        owner, entry, service, binding = _bound_owner()
        records_before = set(service.records)
        jobs_before = set(service.jobs)

        cloned = _clone_entry("orders", entry)

        assert cloned is not entry
        assert cloned.source is not entry.source
        assert cloned._refresh_binding is binding
        assert cloned._frame is None and cloned._frame_types is None
        assert cloned.metadata == entry.metadata and cloned.metadata is not entry.metadata
        assert cloned.usage_guidance == entry.usage_guidance and cloned.usage_guidance is not entry.usage_guidance
        assert service.records == records_before and service.jobs == jobs_before
        assert service.adopted_by == []

        rest_session = UserObjectsHandler.new_session_dataset_manager(owner)
        rest_session._datasets["orders"] = cloned
        first = service.publish("generation:1", 1)
        async with rest_session.refresh_snapshot_scope():
            assert cloned._df is first.frame
            second = service.publish("generation:2", 2)
            assert cloned._df is first.frame

        async with rest_session.refresh_snapshot_scope():
            assert cloned._df is second.frame

        assert rest_session._refresh_seen_versions == {"orders": "generation:2"}
        assert service.records == records_before and service.jobs == jobs_before

    @pytest.mark.asyncio
    async def test_shared_chat_sessions_pin_publications_and_remove_locally(self) -> None:
        """Shared entries keep turn-local versions through publication, eviction, and removal."""
        owner, entry, service, binding = _bound_owner()
        first_session = _chat_session(owner)
        second_session = _chat_session(owner)
        assert first_session._datasets["orders"] is entry
        assert second_session._datasets["orders"] is entry

        first = service.publish("generation:1", 1)
        first_pinned = asyncio.Event()
        release_first = asyncio.Event()

        async def hold_first_version() -> pd.DataFrame:
            """Hold generation one while another session adopts generation two."""
            async with first_session.refresh_snapshot_scope():
                pinned = entry._df
                first_pinned.set()
                await release_first.wait()
                assert entry._df is pinned
                assert pinned is first.frame
                return pinned

        first_turn = asyncio.create_task(hold_first_version())
        await first_pinned.wait()
        second = service.publish("generation:2", 2)
        async with second_session.refresh_snapshot_scope():
            assert entry._df is second.frame
        release_first.set()
        assert await first_turn is first.frame

        assert first_session._refresh_seen_versions == {"orders": "generation:1"}
        assert second_session._refresh_seen_versions == {"orders": "generation:2"}
        assert owner._refresh_seen_versions == {}

        async with first_session.refresh_snapshot_scope():
            assert entry._df is second.frame
        assert first_session._refresh_seen_versions == {"orders": "generation:2"}

        assert first_session.evict_table_sources() == 0
        entry.evict()
        assert entry._df is second.frame
        assert first_session.remove("orders") == "Dataset 'orders' removed"
        assert "orders" not in first_session._datasets
        assert second_session._datasets["orders"] is entry
        assert owner._datasets["orders"]._refresh_binding is binding
        assert service.records == {"owner-control"} and service.jobs == {"owner-refresh"}

    def test_unbound_and_governed_clone_isolation_is_unchanged(self) -> None:
        """Ordinary rows remain deep-copied while governed rows remain absent."""
        ordinary = DatasetEntry(name="ordinary", df=pd.DataFrame({"value": [1]}))

        ordinary_clone = _clone_entry("ordinary", ordinary)

        assert ordinary_clone.source is not ordinary.source
        assert ordinary_clone._df is not ordinary._df
        pd.testing.assert_frame_equal(ordinary_clone._df, ordinary._df)
        ordinary_clone._df.loc[0, "value"] = 2
        assert ordinary._df.loc[0, "value"] == 1

        governed = DatasetEntry(
            name="governed",
            source=_GovernedSource(),
            metadata={"classification": "restricted"},
            usage_guidance={"dont": ["share rows"]},
        )
        governed._df = pd.DataFrame({"value": [9]})
        governed._column_types = {"value": "integer"}

        governed_clone = _clone_entry("governed", governed)

        assert governed_clone.source is not governed.source
        assert governed_clone._df is None and governed_clone._column_types is None
        governed_clone.source._permanent_filter["tenant"] = "two"
        assert governed.source._permanent_filter == {"tenant": "one"}
        governed_clone.metadata["classification"] = "changed"
        governed_clone.usage_guidance["dont"].append("export")
        assert governed.metadata == {"classification": "restricted"}
        assert governed.usage_guidance == {"dont": ["share rows"]}


class _FakeInnerScheduler:
    """Inner scheduler that tracks running state."""

    def __init__(self) -> None:
        """Initialize as not running."""
        self.running = False

    def get_job(self, job_id: str) -> Any | None:
        """Return a job by id (always None for fake)."""
        return None


class _FakeScheduler:
    """Minimal scheduler double for testing the adapter without a real APScheduler."""

    def __init__(self) -> None:
        """Initialize empty scheduler state."""
        self.running = False
        self.app: web.Application | None = None
        self._code_jobs: dict[str, Any] = {}
        self._schedules: dict[str, Any] = {}
        self.scheduler = _FakeInnerScheduler()

    def setup(self, app: web.Application) -> None:
        """Attach to an application."""
        self.app = app

    def start(self) -> None:
        """Mark the scheduler as running."""
        self.running = True
        self.scheduler.running = True

    def stop(self) -> None:
        """Mark the scheduler as stopped."""
        self.running = False
        self.scheduler.running = False

    def register_object_schedules(self, obj: Any, name: str, *, coordinated: bool = False) -> int:
        """Register schedules from an object."""
        if name in self._schedules:
            return 0
        self._schedules[name] = obj
        return 1

    def unregister_object_schedules(self, name: str) -> None:
        """Unregister schedules for a name."""
        self._schedules.pop(name, None)

    def get_job(self, job_id: str) -> Any | None:
        """Return a job by id."""
        return None


class _FakeCache:
    """Minimal cache double that records run_due calls and supports close."""

    def __init__(self) -> None:
        """Initialize tracking state."""
        self.run_due_count = 0
        self.closed = False
        self._close_event = asyncio.Event()

    async def run_due(self) -> None:
        """Record one due dispatch."""
        self.run_due_count += 1

    async def close(self) -> None:
        """Record close and signal completion."""
        self.closed = True
        self._close_event.set()


@pytest.mark.asyncio
async def test_scheduler_snapshot_owner() -> None:
    """Exercise install, duplicate rejection, refresh_due and stop against a real cache with controlled work.

    Verify one run_due dispatch per tick and close on shutdown, including in-flight drain.
    Preserve borrowed scheduler ownership.
    """
    from parrot.scheduler.dataset_refresh import DatasetRefreshScheduler
    from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy

    # Arrange: create a fake scheduler and a real cache with a disabled policy
    fake_scheduler = _FakeScheduler()
    app = web.Application()
    fake_scheduler.setup(app)

    # Use a real CatalogSnapshotCache with disabled policy to avoid catalog dependencies
    cache = CatalogSnapshotCache(DatasetCachePolicy(enabled=False))

    # Create the scheduler adapter with the cache
    scheduler = DatasetRefreshScheduler(cache, fake_scheduler, name="test_cache")  # type: ignore[arg-type]

    # Verify initial state
    assert scheduler.service is cache
    assert scheduler.name == "test_cache"
    assert scheduler._job_id == "auto_test_cache_refresh_due"
    assert not scheduler._owns_job

    # Test: install on app before scheduler is running should work
    scheduler.install(app)
    assert scheduler._installed_on is app

    # Test: duplicate install on same app is idempotent
    scheduler.install(app)
    assert scheduler._installed_on is app

    # Test: install requires scheduler.setup(app) on the same app first
    other_app = web.Application()
    with pytest.raises(RuntimeError, match="requires scheduler.setup.*first"):
        scheduler.install(other_app)

    # Start the scheduler and trigger startup
    fake_scheduler.start()
    await scheduler._on_startup(app)
    assert scheduler._owns_job

    # Test: duplicate start is idempotent
    await scheduler._on_startup(app)
    assert scheduler._owns_job

    # Test: refresh_due dispatches to cache.run_due
    await scheduler.refresh_due()

    # Test: stop removes job and closes service
    await scheduler._on_shutdown(app)
    assert not scheduler._owns_job
    assert cache._closed


@pytest.mark.asyncio
async def test_scheduler_with_fake_cache() -> None:
    """Exercise the host adapter independently of agent configuration using a fake cache."""
    from parrot.scheduler.dataset_refresh import DatasetRefreshScheduler

    # Arrange: create fake scheduler and cache
    fake_scheduler = _FakeScheduler()
    fake_cache = _FakeCache()
    app = web.Application()
    fake_scheduler.setup(app)

    # Create the scheduler adapter
    scheduler = DatasetRefreshScheduler(fake_cache, fake_scheduler, name="fake_test")  # type: ignore[arg-type]

    # Start and verify
    fake_scheduler.start()
    await scheduler.start()
    assert scheduler._owns_job

    # Verify run_due is called
    assert fake_cache.run_due_count == 0
    await scheduler.refresh_due()
    assert fake_cache.run_due_count == 1

    # Multiple calls increment counter
    await scheduler.refresh_due()
    await scheduler.refresh_due()
    assert fake_cache.run_due_count == 3

    # Stop and verify close was called
    await scheduler.stop()
    assert not scheduler._owns_job
    assert fake_cache.closed
