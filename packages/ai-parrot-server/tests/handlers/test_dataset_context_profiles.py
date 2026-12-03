"""FEAT-949 dataset-context session DatasetManager tests."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.handlers.user_objects import UnknownDatasetContextError, UserObjectsHandler
from parrot.models.datasets import ExtraQuerySlug
from parrot.tools.dataset_manager import DatasetManager

CONTEXTS = {
    "verizon": [{"kind": "query_slug", "name": "vz_sales", "slug": "vz_sales_daily"}],
    "pokemon": [{"kind": "query_slug", "name": "pk_sales", "slug": "pk_sales_daily"}],
}


def _agent(name: str = "sales_agent", contexts: dict | None = None) -> SimpleNamespace:
    """Build an agent stand-in with a base dataset and declarative context profiles."""
    dataset_manager = DatasetManager(generate_guide=False, contexts=contexts or CONTEXTS)
    dataset_manager.add_query("base_orders", "orders_daily")
    return SimpleNamespace(name=name, _dataset_manager=dataset_manager)


@pytest.mark.asyncio
async def test_context_dm_built_from_profile_only() -> None:
    """A context manager has only its profile entries, retained for lazy loading."""
    handler = UserObjectsHandler()

    dataset_manager = await handler.configure_dataset_manager({}, _agent(), context="verizon")

    assert set(dataset_manager._datasets) == {"vz_sales"}
    assert "base_orders" not in dataset_manager._datasets
    assert not dataset_manager.get_dataset_entry("vz_sales").loaded


@pytest.mark.asyncio
async def test_context_dm_reused_from_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stored context manager is returned without replaying its profile."""
    handler = UserObjectsHandler()
    agent = _agent()
    session = {}
    original_add_query = DatasetManager.add_query
    calls = 0

    def count_add_query(instance: DatasetManager, *args: object, **kwargs: object) -> str:
        nonlocal calls
        calls += 1
        return original_add_query(instance, *args, **kwargs)

    monkeypatch.setattr(DatasetManager, "add_query", count_add_query)

    first = await handler.configure_dataset_manager(session, agent, context="verizon")
    second = await handler.configure_dataset_manager(session, agent, context="verizon")

    assert second is first
    assert calls == 1


@pytest.mark.asyncio
async def test_contexts_isolated_per_key() -> None:
    """Context catalogs are independently stored without touching the default catalog."""
    handler = UserObjectsHandler()
    agent = _agent()
    session = {}

    verizon = await handler.configure_dataset_manager(session, agent, context="verizon")
    pokemon = await handler.configure_dataset_manager(session, agent, context="pokemon")

    assert verizon is not pokemon
    assert session["sales_agent_dataset_manager:verizon"] is verizon
    assert session["sales_agent_dataset_manager:pokemon"] is pokemon
    assert "sales_agent_dataset_manager" not in session


@pytest.mark.asyncio
async def test_unknown_context_raises() -> None:
    """An undeclared profile is rejected instead of constructing a mixed catalog."""
    handler = UserObjectsHandler()

    with pytest.raises(UnknownDatasetContextError):
        await handler.configure_dataset_manager({}, _agent(), context="nope")


@pytest.mark.asyncio
async def test_non_slug_descriptor_goes_through_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    """Non-query-slug descriptors retain DatasetManager's standard replay behavior."""
    replay_datasources = AsyncMock(return_value=["orders"])
    monkeypatch.setattr(DatasetManager, "replay_datasources", replay_datasources)
    handler = UserObjectsHandler()
    agent = _agent(
        contexts={
            "verizon": [
                {"kind": "table", "name": "orders", "table": "orders", "driver": "postgres"},
            ]
        }
    )

    await handler.configure_dataset_manager({}, agent, context="verizon")

    replay_datasources.assert_awaited_once()
    descriptor = replay_datasources.await_args.args[0][0]
    assert descriptor.kind == "table"
    assert descriptor.name == "orders"


@pytest.mark.asyncio
async def test_invalid_dict_descriptor_is_skipped_and_logged_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """A dict descriptor that fails validation is named in the warning and does not block the rest."""
    handler = UserObjectsHandler()
    warning = MagicMock()
    monkeypatch.setattr(handler.logger, "warning", warning)
    agent = _agent(contexts={"verizon": [{"kind": "query_slug", "name": "broken"}, CONTEXTS["verizon"][0]]})

    dataset_manager = await handler.configure_dataset_manager({}, agent, context="verizon")

    assert set(dataset_manager._datasets) == {"vz_sales"}
    warning.assert_called_once()
    assert warning.call_args.args[1:3] == ("verizon", "broken")


def test_add_query_slugs_skips_existing() -> None:
    """Replayed client slugs do not replace an already registered dataset name."""
    handler = UserObjectsHandler()
    dataset_manager = DatasetManager(generate_guide=False)
    dataset_manager.add_query("vz_sales", "vz_sales")

    added, skipped = handler.add_query_slugs(
        dataset_manager,
        [ExtraQuerySlug(slug="vz_sales"), ExtraQuerySlug(slug="vz.extra")],
    )

    assert added == ["vz_extra"]
    assert skipped == ["vz_sales"]


def test_active_context_pointer_roundtrip() -> None:
    """The active context pointer is safely stored, read, and cleared per agent."""
    handler = UserObjectsHandler()
    session = {}

    handler.set_active_dataset_context(session, "sales_agent", "verizon")
    assert handler.get_active_dataset_context(session, "sales_agent") == "verizon"

    handler.set_active_dataset_context(session, "sales_agent", None)
    assert "sales_agent_dataset_context" not in session
    assert handler.get_active_dataset_context(session, "sales_agent") is None
    assert handler.get_active_dataset_context(None, "sales_agent") is None
