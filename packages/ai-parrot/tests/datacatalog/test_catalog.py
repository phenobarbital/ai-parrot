"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest
from pydantic import ValidationError

from parrot.datacatalog.catalog import CatalogView, DataCatalog, set_default_clearance_resolver
from parrot.datacatalog.caller import CallerScope
from parrot.datacatalog.models import CatalogAccessDenied, CatalogEntry, CatalogGrant, Confidentiality
from parrot.datacatalog.store import InMemoryCatalogStore
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy


def _table_entry(
    name: str,
    table: str,
    *,
    tenant: str | None = None,
    confidentiality: Confidentiality = Confidentiality.PUBLIC,
    category: str = "finance",
    driver: str = "pg",
    connection_env: str | None = "CATALOG_TEST_DSN",
    tenant_key: str | None = None,
    active: bool = True,
    metadata: dict[str, object] | None = None,
) -> CatalogEntry:
    """Build a validated table entry without credentials."""
    return CatalogEntry.model_validate(
        {
            "name": name,
            "tenant": tenant,
            "category": category,
            "confidentiality": confidentiality,
            "payload": {
                "kind": "table",
                "name": name,
                "table": table,
                "driver": driver,
                "permanent_filter": {"active": True},
                "metadata": metadata,
            },
            "connection_env": connection_env,
            "tenant_key": tenant_key,
            "is_active": active,
        }
    )


def _slug_entry(
    name: str,
    slug: str,
    *,
    tenant: str | None = None,
    source_tenant: str | None = None,
    confidentiality: Confidentiality = Confidentiality.PUBLIC,
    category: str = "sales",
    tenant_key: str | None = None,
    active: bool = True,
) -> CatalogEntry:
    """Build a validated query-slug entry."""
    return CatalogEntry.model_validate(
        {
            "name": name,
            "tenant": tenant,
            "category": category,
            "confidentiality": confidentiality,
            "payload": {"kind": "query_slug", "name": name, "slug": slug},
            "source_tenant": source_tenant,
            "tenant_key": tenant_key,
            "is_active": active,
        }
    )


async def _saved_store(*entries: CatalogEntry) -> InMemoryCatalogStore:
    """Persist independent copies of entries in the contract store."""
    store = InMemoryCatalogStore()
    for entry in entries:
        await store.save(entry)
    return store


@pytest.mark.asyncio
async def test_view_grant_tenant_clearance_intersection() -> None:
    """The view applies grant, membership, clearance, and active filters together."""
    visible = _slug_entry("epson_sales", "epson_sales", tenant="epson", category="finance")
    confidential = _slug_entry(
        "hisense_sales",
        "hisense_sales",
        tenant="hisense",
        category="finance",
        confidentiality=Confidentiality.CONFIDENTIAL,
    )
    other_tenant = _slug_entry("other_sales", "other_sales", tenant="other", category="finance")
    wrong_grant = _slug_entry("marketing", "marketing", tenant="epson", category="marketing")
    inactive = _slug_entry("inactive", "inactive", tenant="epson", category="finance", active=False)
    hidden_slug = _slug_entry("hidden", "catalogued_hidden", tenant="other", source_tenant="shared")
    store = await _saved_store(visible, confidential, other_tenant, wrong_grant, inactive, hidden_slug)
    resolver = MagicMock()
    resolver.clearance = AsyncMock(return_value=Confidentiality.INTERNAL)
    catalog = DataCatalog(store, grant=CatalogGrant(categories=["finance"]), clearance=resolver)

    view = await catalog.resolve(CallerScope("analyst", frozenset({"epson", "hisense"})))

    assert isinstance(view, CatalogView)
    assert [entry.exposed_name for entry in view.entries] == ["epson.epson_sales"]
    assert view.slug("epson_sales", source_tenant=None)[0].tenant == "epson"
    assert view.slug("catalogued_hidden", source_tenant="shared") == []
    assert view.is_catalogued_slug("catalogued_hidden", source_tenant="shared") is True


class _RecordingStore(InMemoryCatalogStore):
    """In-memory store that counts metadata reads separately from authorization decisions."""

    def __init__(self) -> None:
        super().__init__()
        self.reads = 0

    async def list(self, **kwargs):  # type: ignore[override]
        self.reads += 1
        return await super().list(**kwargs)


class _FakeClock:
    """Deterministic monotonic clock shared by caches under test."""

    def __init__(self, start: float = 1_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _public_slug_entry(
    name: str,
    slug: str,
    *,
    tenant: str | None = None,
    source_tenant: str | None = None,
    permanent_filter: dict[str, object] | None = None,
) -> CatalogEntry:
    """Build a public query_slug entry; the store assigns its entry ID on save."""
    payload: dict[str, object] = {"kind": "query_slug", "name": name, "slug": slug}
    if permanent_filter is not None:
        payload["permanent_filter"] = permanent_filter
    return CatalogEntry.model_validate(
        {
            "name": name,
            "tenant": tenant,
            "category": "sales",
            "confidentiality": Confidentiality.PUBLIC,
            "payload": payload,
            "source_tenant": source_tenant,
            "is_active": True,
        }
    )


def _snapshot_manager(catalog: DataCatalog) -> MagicMock:
    """Build a minimal owner manager exposing only the catalog binding."""
    manager = MagicMock()
    manager.data_catalog = catalog
    return manager


def _patch_snapshot_staging(monkeypatch: pytest.MonkeyPatch, frames: dict[str, pd.DataFrame]) -> dict[str, int]:
    """Route staged replay fetches to synthetic frames and count source fetches per slug."""
    from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource

    fetches = dict.fromkeys(frames, 0)

    async def _fake_fetch(self: QuerySlugSource, **params: object) -> pd.DataFrame:
        fetches[self.slug] += 1
        return frames[self.slug].copy(deep=True)

    monkeypatch.setattr(QuerySlugSource, "fetch", _fake_fetch)
    return fetches


@pytest.mark.asyncio
async def test_coalesced_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    """Race 20 loads. One query per eligible entry, even with one waiter cancelled. Fence a late obsolete completion."""
    frames = {
        "sales": pd.DataFrame({"region": ["east", "west"], "amount": [10, 20]}),
        "visits": pd.DataFrame({"region": ["east", "west"], "visits": [3, 7]}),
    }
    fetches = _patch_snapshot_staging(monkeypatch, frames)
    store = await _saved_store(
        _public_slug_entry("sales", "sales"),
        _public_slug_entry("visits", "visits"),
    )
    catalog = DataCatalog(store)
    cache = CatalogSnapshotCache(DatasetCachePolicy(enabled=True))
    manager = _snapshot_manager(catalog)

    await cache.refresh(manager)
    waiters = [asyncio.ensure_future(cache.run_due()) for _ in range(20)]
    waiters[0].cancel()  # a cancelled waiter leaves the other waiters running
    results = await asyncio.gather(*waiters, return_exceptions=True)

    assert sum(isinstance(result, asyncio.CancelledError) for result in results) == 1
    assert fetches == {"sales": 1, "visits": 1}
    assert len(cache.snapshot_keys()) == 2
    for key in cache.snapshot_keys():
        version = cache.snapshot(key)
        assert version is not None
        assert version.frame["region"].tolist() == ["east", "west"]
        assert version.column_metadata["region"]["dtype"] == str(version.frame["region"].dtype)

    # Fence a late obsolete completion: a load that finishes after invalidation never publishes.
    fenced = CatalogSnapshotCache(DatasetCachePolicy(enabled=True))
    fenced_manager = _snapshot_manager(DataCatalog(store))
    await fenced.refresh(fenced_manager)
    fenced._generation += 1  # an invalidation lands while the loads are in flight
    await fenced.run_due()
    assert fetches == {"sales": 2, "visits": 2}  # the in-flight loads ran but never published
    assert all(fenced.snapshot(key) is None for key in fenced.snapshot_keys())
    await fenced.close()
    await cache.close()


@pytest.mark.asyncio
async def test_metadata_partition() -> None:
    """Vary grant, store, caller clearance and tenant. Invalidate during a read. Confirm bounded TTL, eviction and independent decisions."""
    sales = _slug_entry("sales", "sales", tenant="epson", category="finance")
    visits = _slug_entry(
        "visits", "visits", tenant="hisense", category="finance", confidentiality=Confidentiality.INTERNAL
    )
    store = _RecordingStore()
    await store.save(sales)
    await store.save(visits)
    other_store = _RecordingStore()
    await other_store.save(_slug_entry("sales", "sales", tenant="epson", category="finance"))

    resolver = MagicMock()
    resolver.clearance = AsyncMock(return_value=Confidentiality.INTERNAL)
    owner = DataCatalog(store, grant=CatalogGrant(categories=["finance"]), clearance=resolver, ttl=30.0)
    borrower = DataCatalog(store, grant=CatalogGrant(categories=["finance"]), clearance=resolver, ttl=30.0)
    mismatched_grant = DataCatalog(store, grant=CatalogGrant(categories=["marketing"]), ttl=30.0)
    mismatched_ttl = DataCatalog(store, grant=CatalogGrant(categories=["finance"]), ttl=5.0)
    mismatched_store = DataCatalog(other_store, grant=CatalogGrant(categories=["finance"]), ttl=30.0)

    assert borrower.share_metadata_from(owner) is True
    assert mismatched_grant.share_metadata_from(owner) is False
    assert mismatched_ttl.share_metadata_from(owner) is False
    assert mismatched_store.share_metadata_from(owner) is False
    assert owner.share_metadata_from(owner) is False

    epson = CallerScope("analyst", frozenset({"epson"}))
    hisense = CallerScope("analyst", frozenset({"hisense"}))
    owner_view = await owner.resolve(epson)
    assert store.reads == 2  # one slug-guard read plus one row read
    assert [item.exposed_name for item in owner_view.entries] == ["sales"]
    borrower_view = await borrower.resolve(epson)
    assert store.reads == 2  # neutral metadata hit: no repeated store reads within TTL
    assert [item.exposed_name for item in borrower_view.entries] == [
        item.exposed_name for item in owner_view.entries
    ]

    # Clearance and tenant shadowing stay inside every resolve: decisions are independent per caller.
    resolver.clearance = AsyncMock(side_effect=[Confidentiality.PUBLIC, Confidentiality.INTERNAL])
    public_view = await borrower.resolve(hisense)
    internal_view = await borrower.resolve(hisense)
    assert [item.exposed_name for item in public_view.entries] == []
    assert [item.exposed_name for item in internal_view.entries] == ["visits"]
    assert store.reads == 3  # one new tenant partition; slug keys still cached

    # Invalidate during a read: the late completion is fenced and the next read reloads.
    resolver.clearance = AsyncMock(return_value=Confidentiality.INTERNAL)
    first = asyncio.ensure_future(owner.resolve(CallerScope("analyst", frozenset({"epson", "hisense"}))))
    await asyncio.sleep(0)
    owner.invalidate()
    await first  # the in-flight read completes for its waiter but its result is fenced out of the cache
    reads_after_invalidate = store.reads
    view = await borrower.resolve(CallerScope("analyst", frozenset({"epson", "hisense"})))
    assert store.reads > reads_after_invalidate
    assert [item.exposed_name for item in view.entries] == ["epson.sales", "hisense.visits"]

    # Bounded TTL and LRU eviction: entries expire and the cache never exceeds 128 keys.
    clock = _FakeClock()
    timed_store = _RecordingStore()
    await timed_store.save(_slug_entry("sales", "sales", tenant="epson", category="finance"))
    timed = DataCatalog(timed_store, grant=CatalogGrant(categories=["finance"]), ttl=30.0)
    timed._neutral.rows[("seed",)] = (clock.now + 30.0, timed._neutral.generation, ())
    for index in range(200):
        timed._neutral.rows[(f"key-{index}",)] = (clock.now + 30.0, timed._neutral.generation, ())
        timed._bound_lru(timed._neutral.rows)
    assert len(timed._neutral.rows) == 128
    assert ("seed",) not in timed._neutral.rows  # the oldest key was evicted first

    import parrot.datacatalog.catalog as catalog_module

    original_monotonic = catalog_module.time.monotonic
    catalog_module.time.monotonic = clock
    try:
        caller = CallerScope("analyst", frozenset({"epson"}))
        await timed.resolve(caller)
        warm_reads = timed_store.reads
        await timed.resolve(caller)
        assert timed_store.reads == warm_reads  # warm within TTL
        clock.advance(31.0)
        await timed.resolve(caller)
    finally:
        catalog_module.time.monotonic = original_monotonic
    assert timed_store.reads > warm_reads  # expired entries reload after the TTL


def test_policy_exclude_entries_validation() -> None:
    """Normalize exclusions, reject invalid names and include them in policy equality."""
    assert DatasetCachePolicy().exclude_entries == frozenset()
    policy = DatasetCachePolicy(exclude_entries=["visits"])
    assert isinstance(policy.exclude_entries, frozenset)
    assert policy.exclude_entries == frozenset({"visits"})
    assert policy != DatasetCachePolicy()
    for name in ("", "Visits", "tenant.visits"):
        with pytest.raises(ValidationError):
            DatasetCachePolicy(exclude_entries=[name])


@pytest.mark.asyncio
async def test_excluded_entries_are_never_published(monkeypatch: pytest.MonkeyPatch) -> None:
    """Excluded entries are never loaded during preload or subsequent refreshes."""
    frames = {"sales": pd.DataFrame({"amount": [10]}), "visits": pd.DataFrame({"count": [3]})}
    fetches = _patch_snapshot_staging(monkeypatch, frames)
    store = await _saved_store(_public_slug_entry("sales", "sales"), _public_slug_entry("visits", "visits"))
    manager = _snapshot_manager(DataCatalog(store))
    cache = CatalogSnapshotCache(DatasetCachePolicy(enabled=True, refresh_interval=10, exclude_entries={"visits"}))
    clock = _FakeClock()
    cache._clock = clock
    try:
        await cache.refresh(manager)
        await cache.run_due()
        assert fetches == {"sales": 1, "visits": 0}
        assert len(cache.snapshot_keys()) == 1
        clock.advance(11)
        await cache.run_due()
        assert fetches == {"sales": 2, "visits": 0}
        assert len(cache.snapshot_keys()) == 1
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_policy_and_stale_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject invalid policy, expire stale data, remove changed filters on fetch error and retry after partial success."""
    with pytest.raises(ValidationError):
        DatasetCachePolicy(enabled=True, unknown=True)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        DatasetCachePolicy(refresh_interval=-1)
    with pytest.raises(ValidationError):
        DatasetCachePolicy(max_stale_seconds=-1)
    with pytest.raises(ValidationError):
        DatasetCachePolicy(retry_interval=0)
    with pytest.raises(ValidationError):
        DatasetCachePolicy(source_revisions={"visits": "  "})

    revisions = {"visits": "v1"}
    policy = DatasetCachePolicy(enabled=True, source_revisions=revisions, max_stale_seconds=100, retry_interval=10)
    revisions["visits"] = "tampered"  # the trusted mapping was snapshotted at validation
    assert policy.source_revisions == {"visits": "v1"}
    policy = policy.model_copy(update={"source_revisions": {}})  # omitted entries pass through
    with pytest.raises(ValidationError):
        policy.source_revisions = {}  # frozen policy

    frames = {
        "sales": pd.DataFrame({"region": ["east"], "amount": [10]}),
        "visits": pd.DataFrame({"region": ["east"], "visits": [3]}),
    }
    fetches = _patch_snapshot_staging(monkeypatch, frames)
    store = InMemoryCatalogStore()
    await store.save(_public_slug_entry("sales", "sales"))
    visits_stored = await store.save(_public_slug_entry("visits", "visits"))
    visits_id = visits_stored.entry_id
    assert visits_id is not None
    catalog = DataCatalog(store)
    clock = _FakeClock()
    cache = CatalogSnapshotCache(policy)
    cache._clock = clock
    manager = _snapshot_manager(catalog)

    await cache.refresh(manager)
    await cache.run_due()
    assert fetches == {"sales": 1, "visits": 1}
    assert len(cache.snapshot_keys()) == 2

    # Transient fetch failure: the identical verified descriptor keeps its stale rows within the limit.
    from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource

    failing = {"sales": True}

    async def _flaky_fetch(self: QuerySlugSource, **params: object) -> pd.DataFrame:
        if failing.get(self.slug):
            fetches[self.slug] += 1
            raise RuntimeError("transient backend error")
        fetches[self.slug] += 1
        return frames[self.slug].copy(deep=True)

    monkeypatch.setattr(QuerySlugSource, "fetch", _flaky_fetch)
    for record in cache._records.values():
        if record.version is not None:
            record.version = record.version.__class__(
                frame=record.version.frame,
                column_metadata=record.version.column_metadata,
                generation=record.version.generation,
                loaded_at=record.version.loaded_at,
                due_at=clock.now,  # every entry is due
                frame_safe=record.version.frame_safe,
            )
    await cache.run_due()
    assert fetches == {"sales": 2, "visits": 2}
    stale_versions = [record.version for record in cache._records.values() if record.stale_since is not None]
    assert len(stale_versions) == 1  # only the failed entry went stale; the other republished
    assert len(cache.snapshot_keys()) == 2

    # Expire stale data: past max_stale_seconds from the due time the copy is never adopted, even before the
    # next poll, and the poll withdraws it while the record keeps retrying.
    sales_key = next(key for key, record in cache._records.items() if record.exposed_name == "sales")
    clock.advance(101)
    assert cache.snapshot(sales_key) is None
    await cache.run_due()
    assert cache._records[sales_key].version is None
    assert fetches["sales"] == 3  # the retry was due (retry_interval=10 elapsed) and failed again
    assert len(cache.snapshot_keys()) == 2

    # Remove changed filters on fetch error: a changed descriptor is never served stale.
    await store.save(
        _public_slug_entry("visits", "visits", permanent_filter={"region": "east"}).model_copy(
            update={"entry_id": visits_id}
        )
    )
    catalog.invalidate()
    await cache.refresh(manager)
    assert len(cache.snapshot_keys()) == 2  # the changed key was dropped and restaged empty
    changed = next(record for record in cache._records.values() if record.exposed_name == "visits")
    assert changed.version is None

    # Retry backoff: a failed entry is not fetched again before retry_interval, on a poll or a refresh.
    failing.clear()
    await cache.run_due()
    await cache.refresh(manager)
    assert fetches["sales"] == 3
    # Retry after partial success: the failed entry loads once the backoff elapses and the backend recovers.
    clock.advance(10)
    await cache.run_due()
    assert fetches["sales"] == 4
    assert len(cache.snapshot_keys()) == 2
    assert all(cache.snapshot(key) is not None for key in cache.snapshot_keys())
    await cache.close()


@pytest.mark.asyncio
async def test_periodic_resolution_and_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-resolve on the interval and after invalidation, back off a failed resolution, enforce due-based expiry."""
    import math

    frames = {
        "sales": pd.DataFrame({"region": ["east"], "amount": [10]}),
        "visits": pd.DataFrame({"region": ["east"], "visits": [3]}),
    }
    fetches = _patch_snapshot_staging(monkeypatch, frames)
    store = InMemoryCatalogStore()
    await store.save(_public_slug_entry("sales", "sales"))
    catalog = DataCatalog(store, ttl=0.0)  # no row cache: every resolution reads the store
    clock = _FakeClock()
    cache = CatalogSnapshotCache(
        DatasetCachePolicy(enabled=True, refresh_interval=60, retry_interval=10, max_stale_seconds=100)
    )
    cache._clock = clock
    manager = _snapshot_manager(catalog)
    await cache.refresh(manager)
    await cache.run_due()
    assert fetches == {"sales": 1, "visits": 0}

    # 1. A new public entry is picked up by polling alone once the refresh interval elapses.
    visits = await store.save(_public_slug_entry("visits", "visits"))
    await cache.run_due()
    assert len(cache.snapshot_keys()) == 1  # not due yet: no re-resolution
    clock.advance(61)
    await cache.run_due()
    assert len(cache.snapshot_keys()) == 2
    assert fetches == {"sales": 2, "visits": 1}  # the new entry loaded and the due sales version reloaded
    assert all(cache.snapshot(key) is not None for key in cache.snapshot_keys())

    # 2. An invalidation of the owner's catalog re-resolves on the next poll, before the interval.
    await store.delete(visits.entry_id)
    catalog.invalidate()
    await cache.run_due()
    assert [record.exposed_name for record in cache._records.values()] == ["sales"]

    # 3. A failed resolution keeps the current records and waits retry_interval before resolving again.
    resolves = {"count": 0}

    async def _failing_resolve(caller: CallerScope) -> CatalogView:
        resolves["count"] += 1
        raise RuntimeError("catalog database unavailable")

    catalog.resolve = _failing_resolve  # type: ignore[method-assign]
    catalog.invalidate()
    await cache.run_due()
    assert resolves["count"] == 1
    assert len(cache.snapshot_keys()) == 1  # the published sales version is retained
    await cache.run_due()
    assert resolves["count"] == 1  # backoff: no new resolution before retry_interval
    del catalog.resolve  # the class method resolves again
    clock.advance(10)
    await cache.run_due()
    assert cache._resolve_retry_at is None  # the retried resolution succeeded
    await cache.close()

    # 4. Without stale_if_error a version expires at its due time; a zero interval never expires or polls.
    strict = CatalogSnapshotCache(DatasetCachePolicy(enabled=True, refresh_interval=60, stale_if_error=False))
    strict._clock = clock
    await strict.refresh(_snapshot_manager(DataCatalog(store, ttl=0.0)))
    await strict.run_due()
    strict_key = next(iter(strict.snapshot_keys()))
    clock.advance(59)
    assert strict.snapshot(strict_key) is not None
    clock.advance(1)
    assert strict.snapshot(strict_key) is None
    await strict.close()

    unpolled = CatalogSnapshotCache(DatasetCachePolicy(enabled=True, refresh_interval=0))
    unpolled._clock = clock
    await unpolled.refresh(_snapshot_manager(DataCatalog(store, ttl=0.0)))
    await unpolled.run_due()
    unpolled_key = next(iter(unpolled.snapshot_keys()))
    assert unpolled.snapshot(unpolled_key).due_at == math.inf
    loads = dict(fetches)
    clock.advance(1_000_000)
    await unpolled.run_due()
    assert unpolled.snapshot(unpolled_key) is not None
    assert fetches == loads  # nothing is ever due
    await unpolled.close()
    """A fixed row shadows the global template for its tenant only."""
    global_sales = _slug_entry("sales", "global_sales", tenant_key="program_slug")
    epson_sales = _slug_entry("sales", "epson_sales", tenant="epson")
    store = await _saved_store(global_sales, epson_sales)
    catalog = DataCatalog(store)

    view = await catalog.resolve(CallerScope("analyst", frozenset({"epson", "hisense"})))

    assert [(item.exposed_name, item.entry.payload.slug) for item in view.entries] == [
        ("epson.sales", "epson_sales"),
        ("hisense.sales", "global_sales"),
    ]


@pytest.mark.asyncio
async def test_view_exposed_names() -> None:
    """Single, multi-tenant, and agnostic entries use the specified public names."""
    template = _table_entry("sales", "public.sales", tenant_key="program_slug", connection_env=None)
    agnostic = _table_entry("regions", "public.regions", connection_env=None)
    store = await _saved_store(template, agnostic)
    catalog = DataCatalog(store)

    single = await catalog.resolve(CallerScope("one", frozenset({"epson"})))
    multiple = await catalog.resolve(CallerScope("many", frozenset({"epson", "hisense"})))
    no_tenants = await catalog.resolve(CallerScope("none", frozenset()))

    assert [item.exposed_name for item in single.entries] == ["regions", "sales"]
    assert [item.exposed_name for item in multiple.entries] == ["epson.sales", "hisense.sales", "regions"]
    assert [item.exposed_name for item in no_tenants.entries] == ["regions"]


@pytest.mark.asyncio
async def test_view_active_tenant_from_grant() -> None:
    """A grant tenant narrows membership and an invalid tenant empties the view."""
    template = _slug_entry("sales", "sales", tenant_key="program_slug")
    shared = _slug_entry("regions", "regions")
    store = await _saved_store(template, shared)
    caller = CallerScope("analyst", frozenset({"epson", "hisense"}))

    narrowed = await DataCatalog(store, grant=CatalogGrant(tenant="epson")).resolve(caller)
    denied = await DataCatalog(store, grant=CatalogGrant(tenant="other")).resolve(caller)

    assert [(item.exposed_name, item.tenant) for item in narrowed.entries] == [
        ("regions", None),
        ("sales", "epson"),
    ]
    assert denied.entries == ()


@pytest.mark.asyncio
async def test_authorize_sql() -> None:
    """SQL authorization is connection-scoped and tenant templates fail closed."""
    orders = _table_entry("orders", "public.orders", driver="postgresql", connection_env="DB_A")
    template = _table_entry(
        "sales",
        "public.sales",
        tenant_key="program_slug",
        connection_env="DB_A",
    )
    other_connection = _table_entry("secret", "public.secret", connection_env="DB_B")
    store = await _saved_store(orders, template, other_connection)
    view = await DataCatalog(store).resolve(CallerScope("analyst", frozenset({"epson", "hisense"})))

    plain = "SELECT * FROM public.orders"
    assert view.authorize_sql(plain, driver="postgres", dialect="postgres", connection_env="DB_A") == plain
    cte = "WITH recent AS (SELECT * FROM public.orders) SELECT * FROM recent"
    assert view.authorize_sql(cte, driver="pg", dialect="postgres", connection_env="DB_A") == cte

    rewritten = view.authorize_sql(
        "SELECT * FROM public.sales",
        driver="pg",
        dialect="postgres",
        connection_env="DB_A",
    )
    assert "program_slug IN ('epson', 'hisense')" in rewritten

    denied_queries = (
        ("SELECT * FROM public.unknown", "DB_A"),
        ("SELECT * FROM public.secret", "DB_A"),
        ("SELECT * FROM database.public.orders", "DB_A"),
        ("SELECT * FROM public.orders; SELECT * FROM public.secret", "DB_A"),
        ("SELECT 1", "DB_A"),
        ("SELECT * FROM [", "DB_A"),
        ("SELECT program_slug FROM public.sales", "DB_A"),
        ("SELECT COUNT(*) FROM public.sales", "DB_A"),
        ("SELECT * FROM (SELECT * FROM public.sales) nested", "DB_A"),
        ("SELECT * FROM public.sales JOIN public.orders USING (program_slug)", "DB_A"),
    )
    for query, connection_env in denied_queries:
        with pytest.raises(PermissionError):
            view.authorize_sql(query, driver="pg", dialect="postgres", connection_env=connection_env)

    with pytest.raises(PermissionError):
        view.authorize_sql(plain, driver="pg", dialect="postgres", connection_env="DB_B")


@pytest.mark.asyncio
async def test_datasources_resolve_env_and_filter(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Datasource materialization reads current secrets and returns independent copies."""
    template = _table_entry(
        "sales",
        "public.sales",
        tenant_key="program_slug",
        connection_env="CATALOG_PRESENT_DSN",
        metadata={"origin": "fixture"},
    )
    missing = _table_entry("missing", "public.missing", connection_env="CATALOG_MISSING_DSN")
    store = await _saved_store(template, missing)
    view = await DataCatalog(store).resolve(CallerScope("analyst", frozenset({"epson"})))
    secret = "postgresql://secret-value"
    monkeypatch.setenv("CATALOG_PRESENT_DSN", secret)
    monkeypatch.delenv("CATALOG_MISSING_DSN", raising=False)

    datasources = view.datasources()

    assert len(datasources) == 1
    source = datasources[0]
    assert source.name == "sales"
    assert source.dsn == secret
    assert source.permanent_filter == {"active": True, "program_slug": "epson"}
    assert source.metadata["origin"] == "fixture"
    assert source.metadata["catalog_entry_id"] is not None
    assert source.metadata["catalog_tenant"] == "epson"
    assert "CATALOG_MISSING_DSN" in caplog.text
    assert secret not in caplog.text

    original = view.entries[0].entry.payload
    assert original.dsn is None
    assert original.permanent_filter == {"active": True}
    source.permanent_filter["program_slug"] = "tampered"
    assert view.datasources()[0].permanent_filter["program_slug"] == "epson"


@pytest.mark.asyncio
async def test_catalog_cache_is_not_per_caller() -> None:
    """Callers share source rows while clearance and immutable views remain per call."""
    internal = _table_entry(
        "internal",
        "public.internal",
        confidentiality=Confidentiality.INTERNAL,
        connection_env=None,
    )
    store = MagicMock()
    store.list = AsyncMock(return_value=[internal])
    resolver = MagicMock()
    resolver.clearance = AsyncMock(
        side_effect=[Confidentiality.PUBLIC, Confidentiality.INTERNAL, Confidentiality.INTERNAL]
    )
    catalog = DataCatalog(store, clearance=resolver)
    caller = CallerScope("analyst", frozenset())

    public_view = await catalog.resolve(caller)
    internal_view = await catalog.resolve(caller)

    assert public_view.entries == ()
    assert [item.exposed_name for item in internal_view.entries] == ["internal"]
    assert store.list.await_count == 2

    catalog.invalidate()
    await catalog.resolve(caller)
    assert store.list.await_count == 4


@pytest.mark.asyncio
async def test_clearance_without_resolver() -> None:
    """Fixed local clearance applies only to authenticated callers; failures are public."""
    public = _table_entry("public", "public.public", connection_env=None)
    internal = _table_entry(
        "internal",
        "public.internal",
        confidentiality=Confidentiality.INTERNAL,
        connection_env=None,
    )
    store = await _saved_store(public, internal)
    catalog = DataCatalog(store)

    authenticated = await catalog.resolve(CallerScope("analyst", frozenset()))
    anonymous = await catalog.resolve(CallerScope.anonymous_caller())

    assert [item.exposed_name for item in authenticated.entries] == ["internal", "public"]
    assert [item.exposed_name for item in anonymous.entries] == ["public"]

    failing = MagicMock()
    failing.clearance = AsyncMock(side_effect=RuntimeError("PBAC unavailable"))
    failed_view = await DataCatalog(store, clearance=failing).resolve(CallerScope("analyst", frozenset()))
    assert [item.exposed_name for item in failed_view.entries] == ["public"]


def test_from_config_normalizes_supported_values() -> None:
    """Declarative config validates grants while preserving instances and None."""
    catalog = DataCatalog(InMemoryCatalogStore())

    assert DataCatalog.from_config(None) is None
    assert DataCatalog.from_config(catalog) is catalog
    configured = DataCatalog.from_config({"categories": ["finance"]})
    assert configured is not None
    assert configured.grant == CatalogGrant(categories=["finance"])
    with pytest.raises(ValueError):
        DataCatalog.from_config({"unknown": True})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query",
    [
        "WITH users AS (SELECT * FROM public.orders) SELECT * FROM auth.users, users",
        "WITH secret AS (SELECT * FROM secret) SELECT * FROM secret, public.orders",
        "SELECT * FROM (WITH secret AS (SELECT 1) SELECT * FROM secret) a, secret, public.orders",
        "SELECT * FROM orders",
        'SELECT * FROM public."Orders"',
        "WITH x AS (DELETE FROM public.orders RETURNING *) SELECT * FROM x, public.orders",
        "SELECT * INTO public.orders FROM public.orders",
        "SELECT query_to_xml('select * from auth.users', true, true, '') FROM public.orders",
        "SELECT pg_catalog.pg_read_file('x') FROM public.orders",
        "SELECT * FROM public.orders, dblink('dsn', 'select 1') AS t(x int)",
        "SELECT * FROM public.orders UNION TABLE auth.users",
    ],
)
async def test_authorize_sql_denies_bypasses(query: str) -> None:
    """No CTE, quoting, write or function trick reaches data outside the view."""
    store = await _saved_store(_table_entry("orders", "public.orders", connection_env=None))
    view = await DataCatalog(store).resolve(CallerScope("analyst", frozenset({"epson"})))

    with pytest.raises(PermissionError):
        view.authorize_sql(query, driver="pg", dialect="postgres", connection_env=None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM PUBLIC.ORDERS;",
        "WITH a AS (SELECT * FROM public.orders), b AS (SELECT * FROM a) SELECT * FROM b",
        "WITH RECURSIVE r AS (SELECT * FROM public.orders UNION SELECT * FROM r) SELECT * FROM r",
        "SELECT * FROM public.orders WHERE id IN (WITH a AS (SELECT id FROM public.orders) SELECT id FROM a)",
        "SELECT count(*), date_part('year', created_at) FROM public.orders GROUP BY 2",
    ],
)
async def test_authorize_sql_allows_catalogued_reads(query: str) -> None:
    """Ordinary reads of a catalogued table are returned unchanged."""
    store = await _saved_store(_table_entry("orders", "public.orders", connection_env=None))
    view = await DataCatalog(store).resolve(CallerScope("analyst", frozenset({"epson"})))

    assert view.authorize_sql(query, driver="pg", dialect="postgres", connection_env=None) == query


@pytest.mark.asyncio
async def test_cross_path_matrix() -> None:
    """Keep anonymous, tenant-scoped, narrowed, and low-clearance views isolated."""
    regions = _table_entry("regions", "public.regions", connection_env=None)
    epson_orders = _table_entry(
        "orders",
        "public.orders",
        tenant="epson",
        confidentiality=Confidentiality.INTERNAL,
        connection_env=None,
    )
    hisense_ledger = _table_entry(
        "ledger",
        "finance.ledger",
        tenant="hisense",
        confidentiality=Confidentiality.CONFIDENTIAL,
        connection_env=None,
    )
    store = await _saved_store(regions, epson_orders, hisense_ledger)
    catalog = DataCatalog(store)

    anonymous = await catalog.resolve(CallerScope.anonymous_caller())
    epson = await catalog.resolve(CallerScope("epson-user", frozenset({"epson"})))
    multi_tenant = await catalog.resolve(CallerScope("analyst", frozenset({"epson", "hisense"})))
    narrowed = await DataCatalog(store, grant=CatalogGrant(tenant="epson")).resolve(
        CallerScope("analyst", frozenset({"epson", "hisense"}))
    )

    assert [item.exposed_name for item in anonymous.entries] == ["regions"]
    assert [item.exposed_name for item in epson.entries] == ["orders", "regions"]
    assert [item.exposed_name for item in multi_tenant.entries] == ["epson.orders", "regions"]
    assert [item.exposed_name for item in narrowed.entries] == ["orders", "regions"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("dialect", "query"),
    [
        ("mysql", "SELECT * FROM public.orders /*!UNION SELECT * FROM public.secret*/"),
        ("duckdb", "SELECT * FROM public.orders, read_csv('/etc/passwd')"),
        ("duckdb", "SELECT * FROM public.orders, read_parquet('/tmp/x')"),
        ("clickhouse", "SELECT * FROM public.orders WHERE 1 IN public.secret"),
        ("tsql", "SELECT * FROM public.orders SHUTDOWN"),
        ("postgres", "SELECT * FROM public.orders FOR UPDATE"),
        ("postgres", 'SELECT * FROM "public.orders"'),
    ],
)
async def test_authorize_sql_denies_review_bypasses(dialect: str, query: str) -> None:
    orders = _table_entry("orders", "public.orders", connection_env=None)
    view = await DataCatalog(await _saved_store(orders)).resolve(CallerScope.anonymous_caller())

    with pytest.raises(CatalogAccessDenied):
        view.authorize_sql(query, driver="pg", dialect=dialect, connection_env=None)


@pytest.mark.asyncio
async def test_tenant_entry_never_drops_a_shared_table_filter() -> None:
    """A tenant-owned entry without ``tenant_key`` only adds its owner to the filtered tenants."""
    template = _table_entry("orders", "public.orders", connection_env=None, tenant_key="program_slug")
    own = _table_entry(
        "epson_orders",
        "public.orders",
        tenant="epson",
        confidentiality=Confidentiality.INTERNAL,
        connection_env=None,
    )
    catalog = DataCatalog(await _saved_store(template, own))

    for tenants, absent in ((frozenset({"epson"}), "hisense"), (frozenset({"epson", "acme"}), "hisense")):
        view = await catalog.resolve(CallerScope("user", tenants))
        sql = view.authorize_sql("SELECT * FROM public.orders", driver="pg", dialect="postgres", connection_env=None)
        assert "program_slug IN" in sql
        assert absent not in sql


@pytest.mark.asyncio
async def test_default_clearance_resolver_applies_to_unconfigured_catalogs() -> None:
    secret = _table_entry(
        "pay", "public.pay", tenant="epson", confidentiality=Confidentiality.CONFIDENTIAL, connection_env=None
    )
    catalog = DataCatalog(await _saved_store(secret))
    caller = CallerScope("user", frozenset({"epson"}))
    resolver = AsyncMock()
    resolver.clearance.return_value = Confidentiality.CONFIDENTIAL

    assert not (await catalog.resolve(caller)).entries
    set_default_clearance_resolver(resolver)
    try:
        assert [item.exposed_name for item in (await catalog.resolve(caller)).entries] == ["pay"]
    finally:
        set_default_clearance_resolver(None)


@pytest.mark.asyncio
async def test_concurrent_row_reads_coalesce() -> None:
    """Concurrent resolves for the same neutral key share one in-flight store read."""
    store = _RecordingStore()
    await store.save(_slug_entry("sales", "sales", tenant="epson", category="finance"))
    catalog = DataCatalog(store, grant=CatalogGrant(categories=["finance"]), ttl=30.0)
    caller = CallerScope("analyst", frozenset({"epson"}))
    views = await asyncio.gather(*(catalog.resolve(caller) for _ in range(5)))
    assert store.reads == 2  # one slug-guard read plus one row read for all five callers
    assert all([item.exposed_name for item in view.entries] == ["sales"] for view in views)


@pytest.mark.asyncio
async def test_invalidate_does_not_cancel_concurrent_waiters() -> None:
    """invalidate() during an in-flight shared read must not raise CancelledError in waiters."""
    gate = asyncio.Event()

    class _SlowStore(_RecordingStore):
        async def list(self, **kwargs):  # type: ignore[override]
            await gate.wait()
            return await super().list(**kwargs)

    store = _SlowStore()
    await store.save(_slug_entry("sales", "sales", tenant="epson", category="finance"))
    catalog = DataCatalog(store, grant=CatalogGrant(categories=["finance"]), ttl=30.0)
    caller = CallerScope("analyst", frozenset({"epson"}))
    task = asyncio.ensure_future(catalog.resolve(caller))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    catalog.invalidate()
    gate.set()
    view = await task
    assert [item.exposed_name for item in view.entries] == ["sales"]
