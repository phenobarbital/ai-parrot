"""FEAT-969 M3: ScopedBotCache."""
import pytest

from parrot.manager.scoped import BotScope, ScopedBotCache, ScopedBotLimitError


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def scoped_cache(clock):
    return ScopedBotCache(idle_ttl=60, max_per_user=2, clock=clock)


def _scope(agent="a", tenant=None, user="u1", session="s1"):
    return BotScope(agent, tenant, user, session)


async def _build(cache, scope):
    """Reserve + install; returns (entry, evicted)."""
    _, evicted = cache.reserve(scope)
    return cache.install(scope, object()), evicted


@pytest.mark.asyncio
async def test_lease_returns_same_entry_and_counts(scoped_cache):
    scope = _scope()
    entry, _ = await _build(scoped_cache, scope)
    assert entry.leases == 1
    again = scoped_cache.lease(scope)
    assert again is entry and entry.leases == 2
    assert scoped_cache.release(entry) is False and entry.leases == 1
    scoped_cache.release(entry)
    scoped_cache.release(entry)
    assert entry.leases == 0  # never below zero


@pytest.mark.asyncio
async def test_scopes_differ_by_tenant_user_session(scoped_cache):
    base = _scope()
    await _build(scoped_cache, base)
    assert scoped_cache.lease(_scope(tenant="t")) is None
    assert scoped_cache.lease(_scope(user="u2")) is None
    assert scoped_cache.lease(_scope(session="s2")) is None
    assert scoped_cache.lease(_scope(agent="b")) is None
    assert scoped_cache.lease(base) is not None


@pytest.mark.asyncio
async def test_reserve_evicts_user_lru_unleased(scoped_cache, clock):
    e1, _ = await _build(scoped_cache, _scope(session="s1"))
    clock.now = 1
    e2, _ = await _build(scoped_cache, _scope(session="s2"))
    scoped_cache.release(e1)
    clock.now = 2
    scoped_cache.release(e2)
    # e1 is older -> evicted
    _, evicted = scoped_cache.reserve(_scope(session="s3"))
    assert evicted == [e1] and e1.cleaned
    assert scoped_cache.lease(e1.scope) is None


@pytest.mark.asyncio
async def test_reserve_at_cap_all_leased_raises(scoped_cache):
    await _build(scoped_cache, _scope(session="s1"))
    await _build(scoped_cache, _scope(session="s2"))
    new = _scope(session="s3")
    with pytest.raises(ScopedBotLimitError) as ei:
        scoped_cache.reserve(new)
    assert ei.value.retry_after >= 1
    assert scoped_cache.pending(new) is None


@pytest.mark.asyncio
async def test_pending_build_counts_toward_cap(scoped_cache):
    scoped_cache.reserve(_scope(session="s1"))
    scoped_cache.reserve(_scope(session="s2"))
    with pytest.raises(ScopedBotLimitError):
        scoped_cache.reserve(_scope(session="s3"))


@pytest.mark.asyncio
async def test_cap_is_per_tenant_user(scoped_cache):
    await _build(scoped_cache, _scope(session="s1"))
    await _build(scoped_cache, _scope(session="s2"))
    # other user / other tenant are not affected
    scoped_cache.reserve(_scope(user="u2"))
    scoped_cache.reserve(_scope(tenant="t"))


@pytest.mark.asyncio
async def test_reclaimable_idle_only_without_lease(scoped_cache, clock):
    leased, _ = await _build(scoped_cache, _scope(session="s1"))
    idle, _ = await _build(scoped_cache, _scope(session="s2"))
    scoped_cache.release(idle)
    clock.now = 30
    assert scoped_cache.reclaimable() == []
    clock.now = 100
    assert scoped_cache.reclaimable() == [idle]
    assert idle.cleaned and not leased.cleaned
    assert scoped_cache.lease(idle.scope) is None
    assert scoped_cache.lease(leased.scope) is leased


@pytest.mark.asyncio
async def test_retire_agent_defers_leased_entries(scoped_cache):
    busy, _ = await _build(scoped_cache, _scope(session="s1"))
    idle, _ = await _build(scoped_cache, _scope(session="s2"))
    other, _ = await _build(scoped_cache, _scope(agent="b", user="u2"))
    scoped_cache.release(idle)
    ready = scoped_cache.retire_agent("a")
    assert ready == [idle] and idle.cleaned
    assert busy.retired and not busy.cleaned
    assert scoped_cache.lease(busy.scope) is None  # next request builds anew
    assert scoped_cache.lease(other.scope) is other
    assert scoped_cache.release(busy) is True and busy.cleaned
    assert scoped_cache.release(busy) is False  # no double clean
    assert scoped_cache.all_entries() == [other]


@pytest.mark.asyncio
async def test_all_entries_marks_cleaned_and_late_release_noop(scoped_cache):
    e, _ = await _build(scoped_cache, _scope())
    assert scoped_cache.all_entries() == [e] and e.cleaned
    assert scoped_cache.release(e) is False
    assert scoped_cache.all_entries() == []


@pytest.mark.asyncio
async def test_fail_propagates_to_waiters(scoped_cache):
    scope = _scope()
    future, _ = scoped_cache.reserve(scope)
    assert scoped_cache.pending(scope) is future
    scoped_cache.fail(scope, RuntimeError("boom"))
    with pytest.raises(RuntimeError):
        await future
    assert scoped_cache.pending(scope) is None
    # reservation freed: a new build can be reserved
    scoped_cache.reserve(scope)


@pytest.mark.asyncio
async def test_install_resolves_pending_waiters(scoped_cache):
    scope = _scope()
    future, _ = scoped_cache.reserve(scope)
    entry = scoped_cache.install(scope, object())
    assert (await future) is entry
    assert scoped_cache.pending(scope) is None


@pytest.mark.asyncio
async def test_install_after_retire_agent_is_not_cached(scoped_cache):
    scope = _scope()
    scoped_cache.reserve(scope)
    scoped_cache.retire_agent("a")  # reload while the build is in flight
    entry = scoped_cache.install(scope, object())
    assert entry.retired and scoped_cache.lease(scope) is None
    assert scoped_cache.release(entry) is True and entry.cleaned
