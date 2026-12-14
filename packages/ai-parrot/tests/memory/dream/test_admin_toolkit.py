"""FEAT-889 M6 — BrainAdminToolkit."""

from pathlib import Path

import pytest

from parrot.memory.dream import BrainAdminToolkit, BrainService
from parrot.memory.dream.models import brain_admin_grant
from parrot.memory.episodic.backends.faiss import FAISSBackend
from parrot.memory.episodic.store import EpisodicMemoryStore
from parrot.observability.context import current_tenant

EXPECTED = {
    "brain_admin_search",
    "brain_admin_list_pages",
    "brain_admin_read_page",
    "brain_admin_cycle_status",
    "brain_admin_run_cycle",
}


@pytest.fixture
def service(tmp_path: Path) -> BrainService:
    """Return a real brain service backed by an in-memory episodic store."""
    return BrainService(
        "agent-a",
        EpisodicMemoryStore(backend=FAISSBackend(dimension=4)),
        brain_root=tmp_path / "brains",
    )


@pytest.fixture(autouse=True)
def granted():
    """Run each test as an authorised request."""
    token = brain_admin_grant.set(True)
    yield
    brain_admin_grant.reset(token)


async def test_tools_refuse_without_request_grant(service: BrainService) -> None:
    """A request that was not authorised cannot use the tools, even through a shared ToolManager."""
    toolkit = service.admin_toolkit()
    brain_admin_grant.set(False)

    for call in (
        toolkit.search("q", "acme"),
        toolkit.list_pages("acme"),
        toolkit.read_page("mem-x", "acme"),
        toolkit.cycle_status(),
        toolkit.run_cycle("acme"),
    ):
        with pytest.raises(PermissionError):
            await call


def test_admin_tools_require_permission(service: BrainService) -> None:
    """Every generated tool carries brain.admin and the brain_admin_ prefix."""
    tools = service.admin_toolkit().get_tools_sync()

    assert {tool.name for tool in tools} == EXPECTED
    assert all(tool._required_permissions == frozenset({"brain.admin"}) for tool in tools)


def test_admin_toolkit_cached(service: BrainService) -> None:
    """admin_toolkit() returns the same instance twice."""
    assert isinstance(service.admin_toolkit(), BrainAdminToolkit)
    assert service.admin_toolkit() is service.admin_toolkit()


async def test_search_and_pages_default_to_request_tenant(service: BrainService) -> None:
    """tenant_id=None uses current_tenant; explicit tenant_id overrides it."""
    remembered = await service.registry.get("acme").remember("Acme tungsten procedure", title="Acme procedure")
    toolkit = service.admin_toolkit()
    token = current_tenant.set("acme")
    try:
        assert "Acme tungsten procedure" in await toolkit.search("tungsten")
        assert [page["concept_id"] for page in await toolkit.list_pages()] == [remembered["page_id"]]
        page = await toolkit.read_page(remembered["page_id"])
        assert page is not None
        assert page["body"] == "Acme tungsten procedure"
        assert await toolkit.list_pages(tenant_id="globex") == []
    finally:
        current_tenant.reset(token)

    with pytest.raises(ValueError, match="tenant_id is required when the request has no tenant"):
        await toolkit.search("tungsten")
    with pytest.raises(ValueError, match="tenant_id is required when the request has no tenant"):
        await toolkit.list_pages()
    with pytest.raises(ValueError, match="tenant_id is required when the request has no tenant"):
        await toolkit.read_page(remembered["page_id"])


async def test_an_administrator_read_never_creates_a_scope(service: BrainService) -> None:
    """A tenant id typed by an administrator leaves no directory behind for the scheduler to visit."""
    toolkit = service.admin_toolkit()

    assert await toolkit.search("anything", "typo") == ""
    assert await toolkit.list_pages("typo") == []
    assert await toolkit.read_page("mem-x", "typo") is None
    assert service.registry.known_tenants() == []

    for call in (
        toolkit.search("anything", "../escape"),
        toolkit.list_pages("../escape"),
        toolkit.read_page("mem-x", "../escape"),
    ):
        with pytest.raises(ValueError):
            await call


async def test_the_agents_own_search_still_registers_its_tenant(service: BrainService) -> None:
    """The scheduler learns a tenant from the directory the agent's first search creates."""
    assert await service.search("anything", "acme") == ""
    assert service.registry.known_tenants() == ["acme"]


async def test_cycle_status_and_run_cycle(service: BrainService) -> None:
    """cycle_status lists known tenants and lease flag; run_cycle returns JSON reports."""
    await service.registry.get("acme").remember("Acme tungsten procedure", title="Acme procedure")
    toolkit = service.admin_toolkit()

    try:
        status = await toolkit.cycle_status()
        assert status["agent_id"] == "agent-a"
        assert status["lease_held"] is False
        assert set(status["tenants"]) == {"acme"}

        reports = await toolkit.run_cycle("acme")
        assert len(reports) == 1
        assert reports[0]["tenant_id"] == "acme"
        assert isinstance(reports[0]["started_at"], str)
    finally:
        await service.scheduler.stop()
