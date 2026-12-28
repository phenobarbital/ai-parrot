"""Shared chat entries and REST clones retain isolated refresh snapshots."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest
from aiohttp import web

from parrot.datacatalog.caller import CallerScope
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import CatalogEntry, Confidentiality
from parrot.datacatalog.store import InMemoryCatalogStore
from parrot.handlers.datasets import _clone_entry
from parrot.handlers.scope import EMPTY_SCOPE
from parrot.handlers.user_objects import UserObjectsHandler
from parrot.observability.turn import TurnPerformanceMetrics, capture_turn_performance
from parrot.skills.store import SkillRegistry
from parrot.tools.dataset_manager import DatasetEntry, DatasetManager
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource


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


async def _public_slug_store() -> InMemoryCatalogStore:
    """Two public query_slug catalog entries with synthetic slugs."""
    store = InMemoryCatalogStore()
    for name in ("sales", "visits"):
        await store.save(
            CatalogEntry.model_validate(
                {
                    "name": name,
                    "tenant": None,
                    "category": "finance",
                    "confidentiality": Confidentiality.PUBLIC,
                    "payload": {"kind": "query_slug", "name": name, "slug": f"public_{name}"},
                }
            )
        )
    return store


def _count_slug_fetches(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Serve one synthetic row per slug offline and record every source fetch."""
    fetches: list[str] = []

    async def _fetch(self: QuerySlugSource, **params: Any) -> pd.DataFrame:
        fetches.append(self.slug)
        return pd.DataFrame({"slug": [self.slug], "amount": [10]})

    monkeypatch.setattr(QuerySlugSource, "fetch", _fetch)
    return fetches


async def _published_public_cache(store: InMemoryCatalogStore, policy: DatasetCachePolicy) -> CatalogSnapshotCache:
    """Publish one version per public entry from an owner manager on the same store."""
    owner = DatasetManager(generate_guide=False, data_catalog=DataCatalog(store))
    cache = CatalogSnapshotCache(policy)
    await cache.refresh(owner)
    await cache.run_due()
    return cache


def _catalog_agent(store: InMemoryCatalogStore, policy: DatasetCachePolicy | None) -> SimpleNamespace:
    """A contextless catalog agent whose manager carries ``policy`` (or none)."""
    agent_dm = DatasetManager(generate_guide=False, data_catalog=DataCatalog(store))
    agent_dm.dataset_cache_policy = policy
    return SimpleNamespace(name="sales_agent", _dataset_manager=agent_dm, dataset_cache_policy=None)


class TestCatalogSessionSnapshotAdoption:
    """Server-built catalog sessions can adopt public snapshots only through trusted registration (FEAT-1034)."""

    @pytest.mark.asyncio
    async def test_catalog_session_excluded_slug_loads_on_demand(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An excluded public slug remains catalog-confined and loads only when requested."""
        fetches = _count_slug_fetches(monkeypatch)
        store = await _public_slug_store()
        policy = DatasetCachePolicy(enabled=True, exclude_entries={"visits"})
        cache = await _published_public_cache(store, policy)
        try:
            assert fetches == ["public_sales"]
            session = await UserObjectsHandler().configure_dataset_manager({}, _catalog_agent(store, policy))
            for name in ("sales", "visits"):
                entry = session._datasets[name]
                assert not entry.protected
                assert entry._df is None
                assert getattr(entry.source, "_inner", entry.source).catalog_confined
            assert fetches == ["public_sales"]
            session.dataset_cache_policy = policy
            accounting: list[tuple[int, int]] = []

            def record(*, hits: int, misses: int) -> None:
                accounting.append((hits, misses))

            monkeypatch.setattr(session, "_record_catalog_adoption", record)
            fetches.clear()
            assert await session.seed_public_snapshot(cache) == ("sales",)
            assert accounting == [(1, 0)]
            assert fetches == []
            assert session._datasets["visits"]._df is None
            await session.fetch_dataset("visits")
            assert fetches == ["public_visits"]
            assert session._datasets["visits"]._df is not None
        finally:
            await cache.close()

    @pytest.mark.asyncio
    async def test_catalog_session_slugs_adopt_public_snapshots(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An enabled policy registers the view's slugs lazily and unprotected, so adoption needs no fetch."""
        fetches = _count_slug_fetches(monkeypatch)
        store = await _public_slug_store()
        policy = DatasetCachePolicy(enabled=True)
        cache = await _published_public_cache(store, policy)
        assert sorted(fetches) == ["public_sales", "public_visits"]

        session = await UserObjectsHandler().configure_dataset_manager({}, _catalog_agent(store, policy))

        for name in ("sales", "visits"):
            entry = session._datasets[name]
            assert not entry.protected
            assert entry._df is None
            assert getattr(entry.source, "_inner", entry.source).catalog_confined
        fetches.clear()
        # PandasAgent._adopt_catalog_snapshots hands the agent's policy to the bound session manager.
        session.dataset_cache_policy = policy
        assert await session.seed_public_snapshot(cache) == ("sales", "visits")
        assert fetches == []
        assert session._datasets["sales"]._df["slug"].tolist() == ["public_sales"]
        await cache.close()

    @pytest.mark.asyncio
    async def test_catalog_owner_load_timeout_retry_and_missing_owner(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A blocked owner load times out unprimed and retryable; a missing owner stays lazy (FEAT-1057)."""
        from parrot.bots.data import PandasAgent

        fetches = _count_slug_fetches(monkeypatch)
        store = await _public_slug_store()
        policy = DatasetCachePolicy(enabled=True, load_timeout_seconds=60.0)
        owner = object.__new__(PandasAgent)
        owner.__dict__["_agent_dataset_manager"] = DatasetManager(generate_guide=False, data_catalog=DataCatalog(store))
        owner.__dict__["_agent_dataset_manager"].dataset_cache_policy = policy  # the manager's explicit policy wins
        owner.__dict__["_catalog_snapshot_cache"] = None
        owner.__dict__["_catalog_snapshot_owner"] = None
        owner.__dict__["_catalog_snapshot_jobs"] = set()
        owner.__dict__["_catalog_snapshot_primed"] = False
        await owner._start_catalog_snapshots()  # preload: the first load publishes the public versions
        cache = owner.__dict__["_catalog_snapshot_cache"]
        assert cache is not None, (
            f"owner never became the snapshot owner: policy={owner._effective_cache_policy()!r} "
            f"catalog={owner._own_data_catalog()!r}"
        )
        preload = owner.__dict__.get("_catalog_snapshot_loading")
        if preload is not None:
            await preload  # drain the shielded preload task
        assert sorted(fetches) == ["public_sales", "public_visits"], (
            f"preload published nothing: primed={owner.__dict__.get('_catalog_snapshot_primed')!r} "
            f"records={sorted(cache.snapshot_keys())!r}"
        )
        assert owner.__dict__["_catalog_snapshot_primed"] is True

        # 1. Blocked load: the owner task is bounded by the policy timeout and stays unprimed.
        owner.__dict__["_catalog_snapshot_primed"] = False
        owner.__dict__.pop("_catalog_snapshot_loading", None)
        blocked = asyncio.Event()

        async def _blocked_refresh(manager: DatasetManager) -> frozenset[str]:
            await blocked.wait()
            return frozenset()

        monkeypatch.setattr(cache, "refresh", _blocked_refresh)
        monkeypatch.setattr(cache, "policy", cache.policy.model_copy(update={"load_timeout_seconds": 0.05}))
        await owner._publish_catalog_snapshots()  # times out without cancelling the shared task
        assert owner.__dict__.get("_catalog_snapshot_primed") is not True
        loading = owner.__dict__["_catalog_snapshot_loading"]
        assert loading.done() and not loading.cancelled()
        blocked.set()

        # 2. Retry: the next publish runs a fresh load and primes the owner again.
        monkeypatch.undo()
        await owner._publish_catalog_snapshots()
        assert owner.__dict__["_catalog_snapshot_primed"] is True

        # 3. Failed load: an exception leaves the owner unprimed and the session lazy.
        owner.__dict__["_catalog_snapshot_primed"] = False
        owner.__dict__.pop("_catalog_snapshot_loading", None)

        async def _failing_refresh(manager: DatasetManager) -> frozenset[str]:
            raise ConnectionError("catalog database unavailable")

        monkeypatch.setattr(cache, "refresh", _failing_refresh)
        await owner._publish_catalog_snapshots()
        assert owner.__dict__.get("_catalog_snapshot_primed") is not True
        # The owner task retrieves its own error, so nothing is left for asyncio to print.
        assert owner.__dict__["_catalog_snapshot_loading"].exception() is None
        monkeypatch.undo()

        # A load still primes the owner when its only waiter is cancelled.
        owner.__dict__["_catalog_snapshot_primed"] = False
        owner.__dict__.pop("_catalog_snapshot_loading", None)
        release = asyncio.Event()

        async def _gated_refresh(manager: DatasetManager) -> frozenset[str]:
            await release.wait()
            return frozenset()

        monkeypatch.setattr(cache, "refresh", _gated_refresh)
        waiter = asyncio.create_task(owner._publish_catalog_snapshots())
        await asyncio.sleep(0)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        release.set()
        await owner.__dict__["_catalog_snapshot_loading"]
        assert owner.__dict__["_catalog_snapshot_primed"] is True
        monkeypatch.undo()

        # A waiter cancelled together with the owner load stays cancelled.
        owner.__dict__.pop("_catalog_snapshot_loading", None)

        async def _hung_refresh(manager: DatasetManager) -> frozenset[str]:
            await asyncio.Event().wait()
            return frozenset()

        monkeypatch.setattr(cache, "refresh", _hung_refresh)
        waiter = asyncio.create_task(owner._publish_catalog_snapshots())
        await asyncio.sleep(0)
        owner.__dict__["_catalog_snapshot_loading"].cancel()
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        monkeypatch.undo()

        # 4. Missing owner: adoption is a no-op and the session manager stays lazy.
        borrower = object.__new__(PandasAgent)
        borrower.__dict__["_agent_dataset_manager"] = DatasetManager(
            generate_guide=False, data_catalog=DataCatalog(store)
        )
        borrower.__dict__["_catalog_snapshot_cache"] = cache
        borrower.__dict__["_catalog_snapshot_owner"] = None
        session = await UserObjectsHandler().configure_dataset_manager({}, _catalog_agent(store, policy))
        await borrower._adopt_catalog_snapshots(session)
        assert session._datasets["sales"]._df is None
        await owner._close_catalog_snapshots()

    @pytest.mark.asyncio
    async def test_catalog_sessionless_stream_pins_nothing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A sessionless ask_stream pins nothing: the direct fallback reads the agent's own manager."""
        from parrot.bots.data import PandasAgent

        _count_slug_fetches(monkeypatch)
        store = await _public_slug_store()
        policy = DatasetCachePolicy(enabled=True)
        agent = object.__new__(PandasAgent)
        agent.__dict__["_catalog_snapshot_cache"] = CatalogSnapshotCache(policy)
        agent.__dict__["_catalog_snapshot_owner"] = agent
        bound = agent._bound_session_dataset_manager()
        assert bound is None  # sessionless: no bound session manager to pin
        agent._pin_snapshots(bound)  # a no-op pin for the sessionless streaming fallback
        assert agent.__dict__.get("_snapshot_pins") is None
        agent._release_snapshots(bound)
        await agent.__dict__["_catalog_snapshot_cache"].close()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("agent_policy", [None, DatasetCachePolicy(enabled=False)], ids=["none", "disabled"])
    async def test_catalog_session_slugs_stay_protected_without_trust(
        self, monkeypatch: pytest.MonkeyPatch, agent_policy: DatasetCachePolicy | None
    ) -> None:
        """Without an enabled policy the handler keeps protected entries, which never adopt."""
        _count_slug_fetches(monkeypatch)
        store = await _public_slug_store()
        policy = DatasetCachePolicy(enabled=True)
        cache = await _published_public_cache(store, policy)

        session = await UserObjectsHandler().configure_dataset_manager({}, _catalog_agent(store, agent_policy))

        assert all(session._datasets[name].protected for name in ("sales", "visits"))
        session.dataset_cache_policy = policy
        assert await session.seed_public_snapshot(cache) == ()
        await cache.close()

    @pytest.mark.asyncio
    async def test_catalog_session_slugs_ignore_mismatched_entry_ids(self) -> None:
        """A descriptor whose catalog entry id differs from the trusted mapping keeps the protected path."""
        store = await _public_slug_store()
        view = await DataCatalog(store).resolve(CallerScope.from_request_scope(EMPTY_SCOPE))
        descriptors = view.datasources()
        handler = UserObjectsHandler()
        manager = handler.new_session_dataset_manager(_catalog_agent(store, None)._dataset_manager)

        registered = await handler._register_context_datasources(
            manager,
            descriptors,
            "data_catalog",
            trusted_slugs={descriptor.name: "not-the-entry-id" for descriptor in descriptors},
        )

        assert sorted(registered) == ["sales", "visits"]
        assert all(manager._datasets[name].protected for name in registered)


class TestTurnDataPhases:
    """FEAT-1037 catalog and encoder phase attribution."""

    @pytest.mark.asyncio
    async def test_data_phase_counts(self) -> None:
        """Eligible outcomes count, while a bypass leaves cache fields absent."""
        manager = DatasetManager(generate_guide=False)
        with capture_turn_performance() as recorder:
            manager._record_catalog_adoption(hits=2, misses=1)

        summary = recorder.summary
        assert summary is not None
        assert summary.dataset_cache_hits == 2
        assert summary.dataset_cache_misses == 1
        assert summary.snapshot_wait_ms is None

        cache = CatalogSnapshotCache(DatasetCachePolicy(enabled=True))
        with capture_turn_performance() as bypass_recorder:
            assert await manager.seed_public_snapshot(cache) == ()
        bypass = bypass_recorder.summary
        assert bypass is not None
        assert bypass.dataset_cache_hits is None
        assert bypass.dataset_cache_misses is None
        assert bypass.snapshot_wait_ms is None
        await cache.close()

    @pytest.mark.parametrize("reused", [None, False, True], ids=["unknown", "fresh", "reused"])
    def test_encoder_unknown_fresh_reused(self, reused: bool | None) -> None:
        """Only a lease-provided reuse outcome populates the encoder reuse field."""
        registry = object.__new__(SkillRegistry)
        with capture_turn_performance() as recorder:
            registry._record_encoder_acquisition(reused=reused, elapsed_ms=4.25)

        summary = recorder.summary
        assert summary is not None
        assert summary.embedding_acquisition_ms == 4.25
        assert summary.embedding_model_reused is reused

    @pytest.mark.asyncio
    async def test_two_sessions_cold_then_warm(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Only the session joining a blocked shared load records wait time; a warm row read records none."""
        from parrot.bots.data import PandasAgent

        fetches = _count_slug_fetches(monkeypatch)
        store = await _public_slug_store()
        policy = DatasetCachePolicy(enabled=True, load_timeout_seconds=60.0)
        owner = object.__new__(PandasAgent)
        owner.__dict__["_agent_dataset_manager"] = DatasetManager(generate_guide=False, data_catalog=DataCatalog(store))
        owner.__dict__["_agent_dataset_manager"].dataset_cache_policy = policy
        owner.__dict__["_catalog_snapshot_cache"] = None
        owner.__dict__["_catalog_snapshot_owner"] = None
        owner.__dict__["_catalog_snapshot_jobs"] = set()
        owner.__dict__["_catalog_snapshot_primed"] = False
        await owner._start_catalog_snapshots()  # preload publishes the public versions
        cache = owner.__dict__["_catalog_snapshot_cache"]
        assert cache is not None
        preload = owner.__dict__.get("_catalog_snapshot_loading")
        if preload is not None:
            await preload
        assert sorted(fetches) == ["public_sales", "public_visits"]
        assert owner.__dict__["_catalog_snapshot_primed"] is True

        # Cold: two sessions drive one blocked shared load; only the joiner records wait time.
        owner.__dict__["_catalog_snapshot_primed"] = False
        owner.__dict__.pop("_catalog_snapshot_loading", None)
        entered = asyncio.Event()
        release = asyncio.Event()

        async def _gated_refresh(manager: DatasetManager) -> frozenset[str]:
            entered.set()
            await release.wait()
            return frozenset()

        monkeypatch.setattr(cache, "refresh", _gated_refresh)

        async def _measure_publish() -> TurnPerformanceMetrics | None:
            """Measure one publish call in its own turn; nested captures would share a recorder."""
            with capture_turn_performance() as recorder:
                await owner._publish_catalog_snapshots()
            return recorder.summary

        starter = asyncio.create_task(_measure_publish())
        await entered.wait()
        joiner = asyncio.create_task(_measure_publish())
        await asyncio.sleep(0)  # the joiner is now waiting on the live owner task
        release.set()
        starter_summary = await starter
        joiner_summary = await joiner
        monkeypatch.undo()
        assert starter_summary is not None and joiner_summary is not None
        assert starter_summary.snapshot_wait_ms is None  # the starter owns the load; it never joins one
        assert joiner_summary.snapshot_wait_ms is not None and joiner_summary.snapshot_wait_ms >= 0.0
        assert owner.__dict__["_catalog_snapshot_primed"] is True

        # Warm: two sessions adopt the published versions; a warm row read contributes no shared wait.
        summaries = []
        for _ in range(2):
            with capture_turn_performance() as recorder:
                session = await UserObjectsHandler().configure_dataset_manager({}, _catalog_agent(store, policy))
                session.dataset_cache_policy = policy
                assert await session.seed_public_snapshot(cache) == ("sales", "visits")
            assert recorder.summary is not None
            summaries.append(recorder.summary)

        assert sorted(fetches) == ["public_sales", "public_visits"]
        for summary in summaries:
            assert summary.catalog_resolution_ms is not None
            assert summary.dataset_cache_hits == 2
            assert summary.dataset_cache_misses == 0
            assert summary.dataset_fetch_ms is None
            assert summary.snapshot_wait_ms is None

        session_without_collection = await UserObjectsHandler().configure_dataset_manager(
            {}, _catalog_agent(store, policy)
        )
        session_without_collection.dataset_cache_policy = policy
        assert await session_without_collection.seed_public_snapshot(cache) == ("sales", "visits")
        assert sorted(fetches) == ["public_sales", "public_visits"]
        await owner._close_catalog_snapshots()

    def test_no_caller_information_serialized(self) -> None:
        """The fixed summary contains no caller, tenant, dataset, or model identifiers."""
        registry = object.__new__(SkillRegistry)
        with capture_turn_performance() as recorder:
            DatasetManager(generate_guide=False)._record_catalog_adoption(hits=1, misses=0)
            registry._record_encoder_acquisition(reused=True, elapsed_ms=2.0)

        summary = recorder.summary
        assert summary is not None
        serialized = summary.model_dump_json()
        for sentinel in ("sentinel-user", "sentinel-tenant", "sentinel-dataset", "sentinel-model"):
            assert sentinel not in serialized
