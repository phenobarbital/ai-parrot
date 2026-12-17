"""HOTFIX-datacatalog-shared-store-1: one shared PgCatalogStore per DSN, value-identity compatibility.

Offline: ``PgCatalogStore()`` never connects on construction.
"""

import pytest

from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import CatalogGrant
from parrot.datacatalog.pg import PgCatalogStore, reset_shared_catalog_stores
from parrot.datacatalog.store import InMemoryCatalogStore

GRANT = {"products": ["verizon"]}


@pytest.fixture(autouse=True)
def _clean_registry():
    reset_shared_catalog_stores()
    yield
    reset_shared_catalog_stores()


def test_shared_store_is_one_per_class_and_dsn():
    """AC-1: the registry returns one store per class and DSN; a plain constructor stays independent."""
    assert PgCatalogStore.shared() is PgCatalogStore.shared()
    assert PgCatalogStore.shared("postgres://a") is PgCatalogStore.shared("postgres://a")
    assert PgCatalogStore.shared("postgres://a") is not PgCatalogStore.shared("postgres://b")
    assert PgCatalogStore() is not PgCatalogStore.shared()


def test_from_config_catalogs_are_compatible():
    """AC-2: two from_config catalogs for the same grant share one store and are compatible."""
    first = DataCatalog.from_config(GRANT)
    second = DataCatalog.from_config(GRANT)
    assert first is not None and second is not None
    assert first.store is second.store
    assert first.is_compatible_with(second) is True
    assert second.share_metadata_from(first) is True


def test_value_identity_on_the_same_dsn():
    """AC-3: distinct store objects on the same DSN are compatible; other DSN, grant or TTL are not."""
    owner = DataCatalog(PgCatalogStore("postgres://a"), grant=None)
    same = DataCatalog(PgCatalogStore("postgres://a"), grant=None)
    assert owner.store is not same.store
    assert owner.is_compatible_with(same) is True

    other_dsn = DataCatalog(PgCatalogStore("postgres://b"), grant=None)
    assert owner.is_compatible_with(other_dsn) is False

    other_ttl = DataCatalog(PgCatalogStore("postgres://a"), grant=None, ttl=5.0)
    assert owner.is_compatible_with(other_ttl) is False

    grant = CatalogGrant.model_validate(GRANT)
    granted = DataCatalog(PgCatalogStore("postgres://a"), grant=grant)
    granted_same = DataCatalog(PgCatalogStore("postgres://a"), grant=grant.model_copy(deep=True))
    assert granted.is_compatible_with(granted_same) is True
    mismatched_grant = DataCatalog(
        PgCatalogStore("postgres://a"), grant=CatalogGrant.model_validate({"products": ["att"]})
    )
    assert granted.is_compatible_with(mismatched_grant) is False


def test_subclass_is_not_compatible_with_plain_store():
    """AC-4: a subclass on the same DSN never borrows a plain store's snapshots, nor the reverse."""

    class FilteringStore(PgCatalogStore):
        pass

    plain = DataCatalog(PgCatalogStore("postgres://a"))
    sub = DataCatalog(FilteringStore("postgres://a"))
    assert plain.is_compatible_with(sub) is False
    assert sub.is_compatible_with(plain) is False
    # The registry keys on the class too: a subclass gets its own shared instance.
    assert FilteringStore.shared("postgres://a") is not PgCatalogStore.shared("postgres://a")
    assert FilteringStore.shared("postgres://a") is FilteringStore.shared("postgres://a")


def test_in_memory_stores_keep_object_identity():
    """AC-5: stores without an identity property keep object identity (unchanged)."""
    store = InMemoryCatalogStore()
    owner = DataCatalog(store)
    same = DataCatalog(store)
    other = DataCatalog(InMemoryCatalogStore())
    assert owner.is_compatible_with(same) is True
    assert owner.is_compatible_with(other) is False


def test_dsn_secret_not_in_repr():
    """AC-6: a DSN carrying a password never leaks through repr or str."""
    dsn = "postgres://user:s3cret-password@db.internal:5432/catalog"
    store = PgCatalogStore(dsn)
    assert "s3cret-password" not in repr(store)
    assert "s3cret-password" not in str(store)
    shared = PgCatalogStore.shared(dsn)
    assert "s3cret-password" not in repr(shared)
    assert "s3cret-password" not in str(shared)
