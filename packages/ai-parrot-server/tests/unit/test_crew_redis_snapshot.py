"""FEAT-860 regression tests for strict conditional Redis source cleanup."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from redis.exceptions import ResponseError

from parrot.handlers.crew.redis_persistence import CrewRedis, CrewRedisCleanupResult


class FakeRedis:
    """Minimal in-memory Redis double for snapshot protocol tests."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.sets: dict[str, set[str]] = {}
        self.raise_on_smembers = False
        self.failing_smembers: set[str] = set()
        self.eval_calls = 0
        self.before_compare: Callable[[], None] | None = None

    async def get(self, key: str) -> str | None:
        if key in self.sets:
            raise ResponseError("WRONGTYPE Operation against a key holding the wrong kind of value")
        return self.values.get(key)

    async def exists(self, key: str) -> int:
        return int(key in self.values or key in self.sets)

    async def delete(self, key: str) -> int:
        removed = self.values.pop(key, None) is not None
        return int(self.sets.pop(key, None) is not None or removed)

    async def srem(self, key: str, member: str) -> None:
        self.sets.get(key, set()).discard(member)

    async def scard(self, key: str) -> int:
        return len(self.sets.get(key, set()))

    async def smembers(self, key: str) -> set[str]:
        if self.raise_on_smembers or key in self.failing_smembers:
            raise RuntimeError("Redis unavailable")
        return set(self.sets.get(key, set()))

    async def eval(self, _: str, numkeys: int, *arguments: str) -> int:
        """Execute the cleanup contract represented by the Lua arguments."""
        self.eval_calls += 1
        keys = arguments[:numkeys]
        args = arguments[numkeys:]
        if numkeys == 1:  # compare-and-delete of one string key
            if self.before_compare is not None:
                self.before_compare()
            if self.values.get(keys[0]) != args[0]:
                return 0
            del self.values[keys[0]]
            return 1
        namespaced_key, legacy_key, namespaced_list, legacy_list, tenants_key = keys[:5]
        namespaced_present, namespaced_raw, has_legacy, legacy_present, legacy_raw = args[:5]
        name, mapping_start, mapping_count, tenant = args[5:]
        if (namespaced_present == "1") != (self.values.get(namespaced_key) is not None):
            return 0
        if namespaced_present == "1" and self.values[namespaced_key] != namespaced_raw:
            return 0
        if has_legacy == "1":
            if (legacy_present == "1") != (self.values.get(legacy_key) is not None):
                return 0
            if legacy_present == "1" and self.values[legacy_key] != legacy_raw:
                return 0

        if namespaced_key not in self.values and (has_legacy == "0" or legacy_key not in self.values):
            return 2
        self.values.pop(namespaced_key, None)
        self.sets.get(namespaced_list, set()).discard(name)
        if has_legacy == "1":
            self.values.pop(legacy_key, None)
            self.sets.get(legacy_list, set()).discard(name)
        for mapping_key in keys[int(mapping_start) - 1 : int(mapping_start) - 1 + int(mapping_count)]:
            if self.values.get(mapping_key) == name:
                self.values.pop(mapping_key)
        if not self.sets.get(namespaced_list, set()):
            self.sets.get(tenants_key, set()).discard(tenant)
        return 1


@pytest.fixture
def store() -> CrewRedis:
    """Build a CrewRedis store with an isolated deterministic Redis fake."""
    redis_store = CrewRedis(redis_url="redis://localhost:6379/15")
    redis_store.redis = FakeRedis()
    return redis_store


def _payload(name: str, crew_id: str, tenant: str = "global") -> str:
    """Create a valid persisted crew document."""
    return json.dumps({"name": name, "crew_id": crew_id, "tenant": tenant, "agents": []})


def _seed(store: CrewRedis, name: str = "crew", crew_id: str = "id-1", tenant: str = "global") -> str:
    """Seed namespaced crew data and its inventory/mapping indexes."""
    payload = _payload(name, crew_id, tenant)
    fake: FakeRedis = store.redis
    fake.values[store._get_key(name, tenant)] = payload
    fake.values[store._get_id_mapping_key(crew_id, tenant)] = name
    fake.sets[store._get_list_key(tenant)] = {name}
    fake.sets[store._get_tenants_key()] = {tenant}
    return payload


@pytest.mark.asyncio
async def test_snapshot_retains_missing_and_legacy_states(store: CrewRedis) -> None:
    """Snapshots preserve absence and reject conflicting global source payloads."""
    assert await store.snapshot_crew("missing") is None
    payload = _seed(store)
    fake: FakeRedis = store.redis
    fake.values[store._get_legacy_key("crew")] = payload
    snapshot = await store.snapshot_crew("crew")
    assert snapshot is not None
    assert snapshot.namespaced_raw == snapshot.legacy_raw == payload
    assert snapshot.mapping_ids == ["id-1"]

    fake.values[store._get_legacy_key("crew")] = _payload("crew", "other")
    with pytest.raises(ValueError, match="Conflicting"):
        await store.snapshot_crew("crew")


@pytest.mark.asyncio
async def test_changed_source_mutates_nothing(store: CrewRedis) -> None:
    """A changed captured payload leaves all source and index state untouched."""
    _seed(store)
    snapshot = await store.snapshot_crew("crew")
    assert snapshot is not None
    fake: FakeRedis = store.redis
    fake.values[store._get_key("crew", "global")] = _payload("crew", "id-2")

    assert await store.delete_snapshot(snapshot) is CrewRedisCleanupResult.source_changed
    assert fake.values[store._get_key("crew", "global")] == _payload("crew", "id-2")
    assert fake.values[store._get_id_mapping_key("id-1", "global")] == "crew"
    assert fake.sets[store._get_list_key("global")] == {"crew"}
    assert fake.eval_calls == 1


@pytest.mark.asyncio
async def test_mapping_reassignment_is_preserved(store: CrewRedis) -> None:
    """Conditional cleanup removes a mapping only while it belongs to the snapshot name."""
    _seed(store)
    snapshot = await store.snapshot_crew("crew")
    assert snapshot is not None
    fake: FakeRedis = store.redis
    mapping_key = store._get_id_mapping_key("id-1", "global")
    legacy_mapping_key = store._get_legacy_id_mapping_key("id-1")
    fake.values[mapping_key] = "replacement"
    fake.values[legacy_mapping_key] = "crew"

    fake.is_cluster = True
    with pytest.raises(RuntimeError, match="Redis Cluster"):
        await store.delete_snapshot(snapshot)
    assert fake.eval_calls == 0
    fake.is_cluster = False

    assert await store.delete_snapshot(snapshot) is CrewRedisCleanupResult.deleted
    assert fake.values[mapping_key] == "replacement"
    assert legacy_mapping_key not in fake.values
    assert fake.sets[store._get_tenants_key()] == set()


@pytest.mark.asyncio
async def test_inventory_failure_raises(store: CrewRedis) -> None:
    """Strict inventory propagates backend errors instead of returning empty data."""
    fake: FakeRedis = store.redis
    fake.sets[store._get_tenants_key()] = {"tenant-a"}
    fake.failing_smembers.add(store._get_list_key("tenant-a"))

    with pytest.raises(RuntimeError, match="Redis unavailable"):
        await store.list_all_crews_strict()


def _state(store: CrewRedis) -> tuple[dict[str, str], dict[str, set[str]]]:
    """Copy the whole fake database, to prove that an operation changed nothing."""
    fake: FakeRedis = store.redis
    return dict(fake.values), {key: set(members) for key, members in fake.sets.items()}


@pytest.mark.asyncio
async def test_default_tenant_cannot_load_foreign_crew(store: CrewRedis) -> None:
    """A default-tenant name that spells another tenant's key finds nothing."""
    _seed(store, "sales", "id-1", "acme")
    fake: FakeRedis = store.redis
    fake.values[store._get_legacy_id_mapping_key("stale")] = "acme:sales"

    for tenant in (None, "global"):
        assert await store.load_crew("acme:sales", tenant) is None
        assert await store.load_crew_by_id("stale", tenant) is None
        assert await store.get_crew_metadata("acme:sales", tenant) is None
        assert await store.crew_exists("acme:sales", tenant) is False

    own = await store.load_crew("sales", "acme")
    assert own is not None and own.crew_id == "id-1"
    assert await store.crew_exists("sales", "acme") is True


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["acme:sales", "acme:list", "acme:id:id-1", "tenants"])
async def test_default_tenant_cannot_delete_foreign_keys(store: CrewRedis, name: str) -> None:
    """Neither another tenant's crew nor the keys that index it can be deleted by name."""
    _seed(store, "sales", "id-1", "acme")
    before = _state(store)

    assert await store.delete_crew(name) is False

    assert _state(store) == before


@pytest.mark.asyncio
async def test_delete_own_crew_keeps_foreign_legacy_key(store: CrewRedis) -> None:
    """Deleting the default tenant's own ``acme:sales`` does not take acme's ``sales`` with it."""
    foreign = _seed(store, "sales", "id-1", "acme")
    _seed(store, "acme:sales", "id-2", "global")
    fake: FakeRedis = store.redis

    assert await store.delete_crew("acme:sales") is True

    assert store._get_key("acme:sales", "global") not in fake.values
    assert fake.values[store._get_key("sales", "acme")] == foreign


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["crew", "team:crew"])
@pytest.mark.parametrize("stored_tenant", ["global", "", None])
async def test_own_legacy_crew_still_works(store: CrewRedis, name: str, stored_tenant: str | None) -> None:
    """Pre-tenant crews keep loading and deleting, with or without a recorded tenant."""
    document = json.loads(_payload(name, "id-1"))
    if stored_tenant is None:
        del document["tenant"]
    else:
        document["tenant"] = stored_tenant
    fake: FakeRedis = store.redis
    fake.values[store._get_legacy_key(name)] = json.dumps(document)
    fake.values[store._get_legacy_id_mapping_key("id-1")] = name
    fake.sets[store._get_legacy_list_key()] = {name, "other"}

    assert await store.crew_exists(name) is True
    loaded = await store.load_crew(name)
    assert loaded is not None and loaded.name == name
    assert await store.load_crew_by_id("id-1") is not None

    assert await store.delete_crew(name) is True
    assert fake.values == {}
    assert fake.sets[store._get_legacy_list_key()] == {"other"}


@pytest.mark.asyncio
async def test_unreadable_legacy_value_is_not_deleted(store: CrewRedis) -> None:
    """A legacy value whose owner cannot be read stays for the operator."""
    fake: FakeRedis = store.redis
    for raw in ("not json", "[]", '"sales"'):
        fake.values[store._get_legacy_key("crew")] = raw
        assert await store.delete_crew("crew") is False
        assert fake.values[store._get_legacy_key("crew")] == raw


@pytest.mark.asyncio
async def test_snapshot_rejects_foreign_only_source(store: CrewRedis) -> None:
    """The strict reader reports a source that belongs to another tenant instead of returning it."""
    _seed(store, "sales", "id-1", "acme")

    with pytest.raises(ValueError, match="another crew"):
        await store.snapshot_crew("acme:sales")


@pytest.mark.asyncio
async def test_snapshot_cleanup_keeps_foreign_legacy_key(store: CrewRedis) -> None:
    """Conditional cleanup removes the default tenant's crew and leaves acme's untouched."""
    foreign = _seed(store, "sales", "id-1", "acme")
    payload = _seed(store, "acme:sales", "id-2", "global")
    fake: FakeRedis = store.redis
    fake.sets[store._get_legacy_list_key()] = {"acme:sales"}

    snapshot = await store.snapshot_crew("acme:sales")
    assert snapshot is not None
    assert (snapshot.definition.crew_id, snapshot.legacy_raw, snapshot.legacy_foreign) == ("id-2", None, True)

    fake.values[store._get_key("acme:sales", "global")] = _payload("acme:sales", "changed")
    assert await store.delete_snapshot(snapshot) is CrewRedisCleanupResult.source_changed
    fake.values[store._get_key("acme:sales", "global")] = payload

    assert await store.delete_snapshot(snapshot) is CrewRedisCleanupResult.deleted
    assert store._get_key("acme:sales", "global") not in fake.values
    assert fake.values[store._get_key("sales", "acme")] == foreign
    assert fake.values[store._get_id_mapping_key("id-1", "acme")] == "sales"
    assert fake.sets[store._get_list_key("acme")] == {"sales"}
    assert fake.sets[store._get_legacy_list_key()] == set()


@pytest.mark.asyncio
async def test_delete_keeps_a_crew_saved_over_the_legacy_key(store: CrewRedis) -> None:
    """A tenant that saves its crew between the check and the delete does not lose it."""
    fake: FakeRedis = store.redis
    key = store._get_legacy_key("acme:sales")
    fake.values[key] = _payload("acme:sales", "id-1")
    replacement = _payload("sales", "id-2", "acme")
    fake.before_compare = lambda: fake.values.update({key: replacement})

    assert await store.delete_crew("acme:sales") is False

    assert fake.values[key] == replacement


@pytest.mark.asyncio
async def test_delete_keeps_a_foreign_key_spelled_by_the_crew_id(store: CrewRedis) -> None:
    """``crew_id`` is chosen by the caller, so the legacy mapping key can be tenant ``id``'s crew or index."""
    foreign = _seed(store, "sales", "id-1", "id")
    fake: FakeRedis = store.redis
    for crew_id in ("sales", "list"):
        _seed(store, "own", crew_id, "global")
        assert await store.delete_crew("own") is True
        assert store._get_id_mapping_key(crew_id, "global") not in fake.values

    assert fake.values[store._get_key("sales", "id")] == foreign
    assert fake.sets[store._get_list_key("id")] == {"sales"}


@pytest.mark.asyncio
async def test_snapshot_ignores_a_foreign_index_key(store: CrewRedis) -> None:
    """A default-tenant crew named like another tenant's index can still be listed."""
    _seed(store, "sales", "id-1", "acme")
    with pytest.raises(ValueError, match="another crew"):
        await store.snapshot_crew("acme:list")

    _seed(store, "acme:list", "id-2", "global")
    snapshot = await store.snapshot_crew("acme:list")

    assert snapshot is not None and snapshot.legacy_foreign is True
    assert await store.delete_snapshot(snapshot) is CrewRedisCleanupResult.deleted
    fake: FakeRedis = store.redis
    assert fake.sets[store._get_list_key("acme")] == {"sales"}
