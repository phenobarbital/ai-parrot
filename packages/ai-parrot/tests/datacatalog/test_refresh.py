"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.datacatalog.models import CatalogEntry
from parrot.datacatalog.refresh import refresh_metadata


def _entry(
    *,
    kind: str = "query_slug",
    connection_env: str | None = None,
    tenant_key: str | None = None,
) -> CatalogEntry:
    """Build a validated catalog entry without persisted credentials."""
    payload: dict[str, object] = {"kind": kind, "name": "sales"}
    if kind == "query_slug":
        payload["slug"] = "sales_by_tenant"
    else:
        payload.update({"table": "public.sales", "driver": "pg"})
    return CatalogEntry.model_validate(
        {
            "name": "sales",
            "category": "finance",
            "payload": payload,
            "connection_env": connection_env,
            "tenant_key": tenant_key,
        }
    )


def _manager(*, names: list[str], registered: object) -> MagicMock:
    """Build a private-manager fake that records every backend boundary."""
    manager = MagicMock()
    manager.replay_datasources = AsyncMock(return_value=names)
    manager.get_dataset_entry.return_value = registered
    manager.fetch_dataset = AsyncMock()
    manager.cleanup = AsyncMock()
    return manager


@pytest.mark.asyncio
async def test_refresh_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    """Return sanitized metadata and reject unresolved or unregistered sources."""
    secret = "postgresql://user:password@db.example/catalog"
    source = MagicMock()
    source.prefetch_schema = AsyncMock(return_value={"order_id": "integer", "amount": "decimal"})
    source.fetch = AsyncMock()
    source.describe.return_value = secret
    registered = MagicMock(source=source)
    manager = _manager(names=["sales"], registered=registered)
    manager_factory = MagicMock(return_value=manager)
    monkeypatch.setitem(refresh_metadata.__globals__, "DatasetManager", manager_factory)
    monkeypatch.setenv("PRESENT_REFRESH_DSN", secret)

    snapshot = await refresh_metadata(
        _entry(kind="table", connection_env="PRESENT_REFRESH_DSN", tenant_key="program_slug"),
        tenant="epson",
    )

    assert snapshot == {
        "columns": {"order_id": "integer", "amount": "decimal"},
        "kind": "table",
        "source": "sales",
    }
    assert secret not in str(snapshot)
    source.prefetch_schema.assert_awaited_once_with()
    source.fetch.assert_not_awaited()
    source.describe.assert_not_called()
    manager.fetch_dataset.assert_not_awaited()
    manager.cleanup.assert_awaited_once_with()
    replayed = manager.replay_datasources.await_args.args[0]
    assert replayed[0].dsn == secret
    assert replayed[0].permanent_filter == {"program_slug": "epson"}

    manager_factory.reset_mock()
    with pytest.raises(ValueError, match="tenant is required"):
        await refresh_metadata(_entry(tenant_key="program_slug"))
    manager_factory.assert_not_called()

    monkeypatch.delenv("MISSING_REFRESH_DSN", raising=False)
    with pytest.raises(ValueError, match="could not be resolved"):
        await refresh_metadata(_entry(kind="table", connection_env="MISSING_REFRESH_DSN"))
    manager_factory.assert_not_called()

    skipped_manager = _manager(names=[], registered=None)
    manager_factory.return_value = skipped_manager
    with pytest.raises(ValueError, match="did not register"):
        await refresh_metadata(_entry())
    skipped_manager.get_dataset_entry.assert_not_called()
    skipped_manager.cleanup.assert_awaited_once_with()

    missing_manager = _manager(names=["sales"], registered=None)
    manager_factory.return_value = missing_manager
    with pytest.raises(ValueError, match="source is unavailable"):
        await refresh_metadata(_entry())
    missing_manager.cleanup.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_unreadable_schema_is_a_value_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Driver errors and silently empty schemas both fail without leaking their message."""
    for outcome in ({"side_effect": ConnectionError("postgresql://user:password@db")}, {"return_value": {}}):
        source = MagicMock()
        source.prefetch_schema = AsyncMock(**outcome)
        manager = _manager(names=["sales"], registered=MagicMock(source=source))
        monkeypatch.setitem(refresh_metadata.__globals__, "DatasetManager", MagicMock(return_value=manager))

        with pytest.raises(ValueError, match="could not be read") as raised:
            await refresh_metadata(_entry())

        assert "password" not in str(raised.value)
        manager.cleanup.assert_awaited_once_with()
