"""FEAT-1008 end-to-end: layered SQLite planes, page hydration and governed turns."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
import yaml

from parrot.auth.permission import PermissionContext, UserSession
from parrot.bots.ontology import OntologyAgent
from parrot.knowledge.ontology.cache import OntologyCache
from parrot.knowledge.ontology.federated_store import FederatedGraphStore
from parrot.knowledge.ontology.guarded_tools import ToolBuildRequest
from parrot.knowledge.ontology.mixin import OntologyRAGMixin
from parrot.knowledge.ontology.pages import PlanePageResolver
from parrot.knowledge.ontology.schema import PlaneDef, ResolvedIntent, TenantContext
from parrot.knowledge.ontology.seed import GraphSeedLoader
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore
from parrot.knowledge.ontology.tenant import TenantOntologyManager
from parrot.knowledge.wiki.store import SQLiteWikiStore, WikiPageRecord
from parrot.tools.ambient_context import _ambient, bind_ambient_permission_context
from parrot.tools.toolkit import AbstractToolkit


class _IntegrationToolkit(AbstractToolkit):
    """Minimal request-owned toolkit used to prove governed grant materialization."""

    async def lookup(self, value: str) -> str:
        """Return the governed lookup value."""
        return value


class _ToolkitHarness:
    """Record how many governed toolkits were materialized."""

    def __init__(self) -> None:
        self.constructions = 0

    async def factory(self, request: ToolBuildRequest) -> AbstractToolkit:
        """Build one request-local integration toolkit."""
        del request
        self.constructions += 1
        return _IntegrationToolkit()


class _IntegrationOntologyAgent(OntologyAgent):
    """Ontology agent configured entirely from each test's temporary assets."""

    agent_id = "planes-integration-test"
    enable_identity = False
    seed_file = None


@pytest.fixture
async def plane_topology(tmp_path: Path) -> dict[str, PlaneDef]:
    """Build shared, tenant and handbook SQLite planes under ``tmp_path``."""
    handbook = SQLiteWikiStore(tmp_path / "handbook" / "wiki.db", wiki_name="handbook")
    await handbook.upsert_pages(
        [
            WikiPageRecord(
                concept_id="page:governed-records",
                title="Governed records",
                summary="Read records through the governed operation.",
                body="Tenant readers may use the governed records lookup.",
            )
        ]
    )
    return {
        "shared": PlaneDef(
            kind="graph",
            owner="platform",
            options={"root": str((tmp_path / "shared").resolve())},
            tenant="shared",
            precedence=0,
        ),
        "tenant": PlaneDef(
            kind="graph",
            owner="tenant",
            options={"root": str((tmp_path / "tenant").resolve())},
            precedence=10,
            writable=True,
        ),
        "handbook": PlaneDef(
            kind="wiki",
            owner="people",
            wiki={"store": str((tmp_path / "handbook").resolve())},
        ),
    }


def _ontology_payload(planes: dict[str, PlaneDef]) -> dict[str, Any]:
    """Return the governed ontology shared by the integration tests."""
    return {
        "name": "planes-integration",
        "version": "1.0",
        "planes": {
            name: plane.model_dump(mode="json", exclude_defaults=True, exclude_none=True)
            for name, plane in planes.items()
        },
        "entities": {
            "Employee": {
                "collection": "employees",
                "key_field": "employee_id",
                "properties": [
                    {"employee_id": {"type": "string", "required": True}},
                    {"user_id": {"type": "string", "required": True}},
                    {"name": {"type": "string"}},
                ],
            },
            "Policy": {
                "collection": "policies",
                "key_field": "policy_id",
                "properties": [{"policy_id": {"type": "string", "required": True}}],
            },
            "Knowledge": {
                "collection": "knowledge",
                "key_field": "knowledge_id",
                "properties": [
                    {"knowledge_id": {"type": "string", "required": True}},
                    {"page": {"type": "plane_ref"}},
                ],
            },
            "Person": {
                "collection": "people",
                "key_field": "slug",
                "properties": [{"slug": {"type": "string", "required": True}}],
            },
        },
        "relations": {
            "works_with": {
                "from": "Person",
                "to": "Person",
                "edge_collection": "works_with",
            }
        },
        "governance": {
            "policy_entity": "Policy",
            "knowledge_entity": "Knowledge",
            "principal": {
                "entity": "Employee",
                "user_field": "user_id",
                "display_fields": ["name"],
            },
            "groups": {"records": "Governed record access."},
        },
        "operations": {
            "read_records": {
                "group": "records",
                "description": "Read governed records.",
                "tools": [{"toolkit": "IntegrationToolkit", "method": "lookup"}],
            }
        },
    }


def _write_assets(assets_dir: Path, planes: dict[str, PlaneDef]) -> TenantContext:
    """Write one ontology YAML and resolve its tenant context."""
    assets_dir.mkdir(parents=True, exist_ok=True)
    (assets_dir / "ontology.yaml").write_text(
        yaml.safe_dump(_ontology_payload(planes), sort_keys=False),
        encoding="utf-8",
    )
    manager = TenantOntologyManager(
        ontology_dir=assets_dir,
        base_file="ontology.yaml",
        domains_dir="__no_domains__",
        clients_dir="__no_clients__",
    )
    return manager.resolve("tenant-1")


def _agent(assets_dir: Path, harness: _ToolkitHarness) -> _IntegrationOntologyAgent:
    """Build an inert agent whose stores come from the declared planes."""
    return _IntegrationOntologyAgent(
        tenant_id="tenant-1",
        toolkit_factories={"IntegrationToolkit": harness.factory},
        assets_dir=assets_dir,
        injection_detection=False,
    )


def _graph_store(plane: PlaneDef) -> SQLiteOntologyGraphStore:
    """Open the real SQLite graph store declared by ``plane``."""
    return SQLiteOntologyGraphStore(str(plane.options["root"]))


def _plane_context(ctx: TenantContext, tenant_id: str) -> TenantContext:
    """Return a context addressed to one plane's tenant."""
    return ctx.model_copy(update={"tenant_id": tenant_id})


async def _seed_collection(
    store: SQLiteOntologyGraphStore,
    ctx: TenantContext,
    collection: str,
    documents: list[dict[str, Any]],
    key_field: str,
) -> None:
    """Initialize and populate one real SQLite collection."""
    await store.initialize_tenant(ctx)
    await store.ensure_collection(ctx, collection)
    if documents:
        await store.upsert_nodes(ctx, collection, documents, key_field)


async def _prepare_governed_plane(
    store: SQLiteOntologyGraphStore,
    ctx: TenantContext,
    *,
    employees: list[dict[str, Any]] | None = None,
    policies: list[dict[str, Any]] | None = None,
    knowledge: list[dict[str, Any]] | None = None,
) -> None:
    """Create the three collections read by a governed turn."""
    await _seed_collection(store, ctx, "employees", employees or [], "employee_id")
    await _seed_collection(store, ctx, "policies", policies or [], "policy_id")
    await _seed_collection(store, ctx, "knowledge", knowledge or [], "knowledge_id")


def _policy(*, role: str, revision: int = 1, knowledge_ids: list[str] | None = None) -> dict[str, Any]:
    """Build one valid policy document for ``read_records``."""
    return {
        "policy_id": "policy-main",
        "operation_id": "read_records",
        "revision": revision,
        "enabled": True,
        "knowledge_ids": knowledge_ids or [],
        "authorization": {
            "rules": [{"rule": "has_role", "role": role}],
            "default_deny": True,
        },
        "scope": {},
        "max_rows": 10,
    }


def _employee() -> dict[str, Any]:
    """Return the graph principal bound to the ambient test user."""
    return {"employee_id": "E-1", "user_id": "user-1", "name": "Ada"}


def _knowledge() -> dict[str, Any]:
    """Return a graph document hydrated from the handbook plane."""
    return {
        "knowledge_id": "guide",
        "page": "handbook::page:governed-records",
    }


@contextmanager
def _bound_principal(*roles: str) -> Iterator[PermissionContext]:
    """Bind one authenticated tenant principal and restore the prior binding."""
    previous = _ambient.get()
    context = PermissionContext(
        session=UserSession(
            user_id="user-1",
            tenant_id="tenant-1",
            roles=frozenset(roles),
            metadata={"username": "ada"},
        ),
        channel="test",
    )
    bind_ambient_permission_context(context)
    try:
        yield context
    finally:
        _ambient.set(previous)


def _broken_graph_plane(tmp_path: Path, *, collections: list[str], precedence: int = 10) -> PlaneDef:
    """Declare a graph plane whose root is a file and therefore cannot contain a database."""
    blocked_root = tmp_path / f"blocked-{precedence}"
    blocked_root.write_text("not a directory", encoding="utf-8")
    return PlaneDef(
        kind="graph",
        owner="offline-team",
        required=False,
        options={"root": str(blocked_root.resolve())},
        precedence=precedence,
        collections=collections,
    )


@pytest.mark.asyncio
async def test_two_sqlite_planes_layered(plane_topology: dict[str, PlaneDef], tmp_path: Path) -> None:
    """A tenant policy shadows shared while shared knowledge remains readable (AC13)."""
    assets_dir = tmp_path / "agent"
    ctx = _write_assets(assets_dir, plane_topology)
    shared_ctx = _plane_context(ctx, "shared")
    await _prepare_governed_plane(
        _graph_store(plane_topology["shared"]),
        shared_ctx,
        employees=[_employee()],
        policies=[_policy(role="shared-reader", knowledge_ids=["guide"])],
        knowledge=[_knowledge()],
    )
    await _prepare_governed_plane(
        _graph_store(plane_topology["tenant"]),
        ctx,
        policies=[_policy(role="tenant-reader", revision=2, knowledge_ids=["guide"])],
    )
    harness = _ToolkitHarness()
    agent = _agent(assets_dir, harness)
    await agent.configure()
    try:
        with _bound_principal("tenant-reader"):
            async with agent._ontology_turn_scope() as state:
                envelope = await agent.ontology_process("read records", user_context={}, tenant_id="tenant-1")
                assert state.bundle is not None
                assert [tool.name for tool in state.bundle.tools] == ["lookup"]

        assert envelope.state == "ok"
        assert envelope.context is not None
        assert envelope.context.metadata["revisions"] == {"policy-main": 2}
        assert envelope.context.metadata["authorized_tools"] == ["IntegrationToolkit.lookup"]
        assert envelope.context.graph_context is not None
        knowledge = envelope.context.graph_context[1]["knowledge"]
        assert knowledge == [
            {
                "id": "guide",
                "title": "Governed records",
                "body": "Tenant readers may use the governed records lookup.",
                "source": "handbook::page:governed-records",
            }
        ]
        assert harness.constructions == 1
    finally:
        await agent.shutdown()


@pytest.mark.asyncio
async def test_tenant_plane_down_denies_governed_turn(plane_topology: dict[str, PlaneDef], tmp_path: Path) -> None:
    """A strict tenant policy outage denies rather than restoring the shared policy (AC19)."""
    planes = dict(plane_topology)
    planes["tenant"] = _broken_graph_plane(tmp_path, collections=["policies"])
    assets_dir = tmp_path / "agent"
    ctx = _write_assets(assets_dir, planes)
    await _prepare_governed_plane(
        _graph_store(planes["shared"]),
        _plane_context(ctx, "shared"),
        employees=[_employee()],
        policies=[_policy(role="reader")],
    )
    harness = _ToolkitHarness()
    agent = _agent(assets_dir, harness)
    await agent.configure()
    try:
        with _bound_principal("reader"):
            async with agent._ontology_turn_scope() as state:
                envelope = await agent.ontology_process("read records", user_context={}, tenant_id="tenant-1")
                assert state.bundle is None

        assert envelope.state == "tool_failed"
        assert envelope.context is None
        assert harness.constructions == 0
    finally:
        await agent.shutdown()


@pytest.mark.asyncio
async def test_principal_plane_down_denies_governed_turn(plane_topology: dict[str, PlaneDef], tmp_path: Path) -> None:
    """An optional strict principal-plane outage prevents shared identity fallback (AC27)."""
    planes = dict(plane_topology)
    planes["principal"] = _broken_graph_plane(tmp_path, collections=["employees"], precedence=20)
    assets_dir = tmp_path / "agent"
    ctx = _write_assets(assets_dir, planes)
    await _prepare_governed_plane(
        _graph_store(planes["shared"]),
        _plane_context(ctx, "shared"),
        employees=[_employee()],
        policies=[_policy(role="reader")],
    )
    await _prepare_governed_plane(_graph_store(planes["tenant"]), ctx)
    harness = _ToolkitHarness()
    agent = _agent(assets_dir, harness)
    await agent.configure()
    try:
        with _bound_principal("reader") as permission_context:
            async with agent._ontology_turn_scope() as state:
                envelope = await agent.ontology_process("read records", user_context={}, tenant_id="tenant-1")
                assert state.bundle is None
            assert permission_context.session.roles == frozenset({"reader"})

        assert envelope.state == "tool_failed"
        assert envelope.context is None
        assert harness.constructions == 0
    finally:
        await agent.shutdown()


@pytest.mark.asyncio
async def test_knowledge_from_wiki_plane(plane_topology: dict[str, PlaneDef], tmp_path: Path) -> None:
    """Governed policy knowledge is hydrated from a real SQLite wiki plane (AC14/AC22)."""
    assets_dir = tmp_path / "agent"
    ctx = _write_assets(assets_dir, plane_topology)
    await _prepare_governed_plane(
        _graph_store(plane_topology["shared"]),
        _plane_context(ctx, "shared"),
        employees=[_employee()],
        policies=[_policy(role="reader", knowledge_ids=["guide"])],
        knowledge=[_knowledge()],
    )
    await _prepare_governed_plane(_graph_store(plane_topology["tenant"]), ctx)
    harness = _ToolkitHarness()
    agent = _agent(assets_dir, harness)
    await agent.configure()
    try:
        with _bound_principal("reader"):
            envelope = await agent.ontology_process("read records", user_context={}, tenant_id="tenant-1")

        assert envelope.state == "ok"
        assert envelope.context is not None and envelope.context.graph_context is not None
        hydrated = envelope.context.graph_context[1]["knowledge"][0]
        assert hydrated["title"] == "Governed records"
        assert hydrated["body"] == "Tenant readers may use the governed records lookup."
        assert hydrated["source"] == "handbook::page:governed-records"
    finally:
        await agent.shutdown()


@pytest.mark.asyncio
async def test_optional_page_plane_down_denies_governed_turn(
    plane_topology: dict[str, PlaneDef], tmp_path: Path
) -> None:
    """Optional page degradation fails closed before governed tools materialize (AC16)."""
    planes = dict(plane_topology)
    planes["handbook"] = PlaneDef(
        kind="wiki",
        owner="people",
        required=False,
        wiki={"store": str((tmp_path / "missing-handbook").resolve())},
    )
    assets_dir = tmp_path / "agent"
    ctx = _write_assets(assets_dir, planes)
    await _prepare_governed_plane(
        _graph_store(planes["shared"]),
        _plane_context(ctx, "shared"),
        employees=[_employee()],
        policies=[_policy(role="reader", knowledge_ids=["guide"])],
        knowledge=[_knowledge()],
    )
    await _prepare_governed_plane(_graph_store(planes["tenant"]), ctx)
    harness = _ToolkitHarness()
    agent = _agent(assets_dir, harness)
    await agent.configure()
    try:
        with _bound_principal("reader"):
            async with agent._ontology_turn_scope() as state:
                envelope = await agent.ontology_process("read records", user_context={}, tenant_id="tenant-1")
                assert state.bundle is None

        assert envelope.state == "tool_failed"
        assert envelope.context is None
        assert harness.constructions == 0
    finally:
        await agent.shutdown()


@pytest.mark.asyncio
async def test_required_page_recovers_without_incomplete_cache(
    plane_topology: dict[str, PlaneDef], tmp_path: Path
) -> None:
    """A required page outage is uncached and a later healthy hydration is cached (AC23)."""
    planes = dict(plane_topology)
    recovery_root = tmp_path / "recovery-handbook"
    planes["handbook"] = PlaneDef(
        kind="wiki",
        owner="people",
        wiki={"store": str(recovery_root.resolve())},
    )
    ctx = _write_assets(tmp_path / "agent", planes)
    shared = _graph_store(planes["shared"])
    tenant = _graph_store(planes["tenant"])
    await _prepare_governed_plane(
        shared,
        _plane_context(ctx, "shared"),
        knowledge=[_knowledge()],
    )
    await _prepare_governed_plane(tenant, ctx)
    federation = FederatedGraphStore(planes, stores={"shared": shared, "tenant": tenant})
    resolver = PlanePageResolver(ctx.ontology, base_dir=tmp_path)
    cache = AsyncMock(spec=OntologyCache)
    mixin = OntologyRAGMixin(graph_store=federation, cache=cache)
    mixin._ont_pages = resolver
    intent = ResolvedIntent(action="graph_query", pattern="knowledge", source="integration")

    try:
        first_rows = await federation.get_all_nodes(ctx, "knowledge")
        failed = await mixin._build_and_dispatch(
            query="knowledge",
            intent=intent,
            pattern=None,
            tenant_id="tenant-1",
            tenant_ctx=ctx,
            merged_ctx={},
            graph_result=first_rows,
            graph_source="ontology",
            cache_key="ontology:tenant-1:failed",
        )
        cache.set.assert_not_awaited()
        assert failed.context is not None and failed.context.graph_context is not None
        assert "body" not in failed.context.graph_context[0]

        handbook = SQLiteWikiStore(recovery_root / "wiki.db", wiki_name="handbook")
        await handbook.upsert_pages(
            [
                WikiPageRecord(
                    concept_id="page:governed-records",
                    title="Recovered records",
                    body="Recovered complete handbook content.",
                )
            ]
        )
        healthy_rows = await federation.get_all_nodes(ctx, "knowledge")
        healthy = await mixin._build_and_dispatch(
            query="knowledge",
            intent=intent,
            pattern=None,
            tenant_id="tenant-1",
            tenant_ctx=ctx,
            merged_ctx={},
            graph_result=healthy_rows,
            graph_source="ontology",
            cache_key="ontology:tenant-1:healthy",
        )

        cache.set.assert_awaited_once()
        assert cache.set.await_args.args[0] == "ontology:tenant-1:healthy"
        assert healthy.context is not None and healthy.context.graph_context is not None
        assert healthy.context.graph_context[0]["body"] == "Recovered complete handbook content."
    finally:
        await resolver.close()


@pytest.mark.asyncio
async def test_seed_into_writable_plane(plane_topology: dict[str, PlaneDef], tmp_path: Path) -> None:
    """GraphSeedLoader through the federation writes only to the writable plane."""
    ctx = _write_assets(tmp_path / "agent", plane_topology)
    shared = _graph_store(plane_topology["shared"])
    tenant = _graph_store(plane_topology["tenant"])
    shared_ctx = _plane_context(ctx, "shared")
    await _prepare_governed_plane(shared, shared_ctx)
    federation = FederatedGraphStore(plane_topology, stores={"shared": shared, "tenant": tenant})
    seed_path = tmp_path / "seed.json"
    seed_path.write_text(
        json.dumps(
            {
                "revision": 1,
                "employees": [_employee()],
                "policies": [],
                "knowledge": [{"knowledge_id": "seeded-guide"}],
                "people": [],
                "relations": {},
            }
        ),
        encoding="utf-8",
    )

    assert await GraphSeedLoader(federation, ctx).load(seed_path) is True
    assert await tenant.get_document(ctx, "knowledge", "seeded-guide") is not None
    assert await tenant.get_document(ctx, "employees", "E-1") is not None
    assert await shared.get_document(shared_ctx, "knowledge", "seeded-guide") is None
    assert await shared.get_document(shared_ctx, "employees", "E-1") is None
    assert await tenant.get_document(ctx, "bootstrap_state", "seed") is not None
    with pytest.raises(ValueError, match="Unknown collection 'bootstrap_state'"):
        await shared.get_document(shared_ctx, "bootstrap_state", "seed")


def _write_seed(path: Path) -> Path:
    """Write a minimal governed seed with one knowledge document."""
    seed = {"revision": 1, "employees": [_employee()], "knowledge": [{"knowledge_id": "seeded-guide"}]}
    path.write_text(json.dumps(seed), encoding="utf-8")
    return path


@pytest.mark.asyncio
async def test_seed_ignores_marker_of_another_plane(plane_topology: dict[str, PlaneDef], tmp_path: Path) -> None:
    """A shared plane seeded by its owner does not make the tenant seed look already published."""
    ctx = _write_assets(tmp_path / "agent", plane_topology)
    shared = _graph_store(plane_topology["shared"])
    tenant = _graph_store(plane_topology["tenant"])
    shared_ctx = _plane_context(ctx, "shared")
    seed_path = _write_seed(tmp_path / "seed.json")
    assert await GraphSeedLoader(shared, shared_ctx).load(seed_path) is True
    federation = FederatedGraphStore(plane_topology, stores={"shared": shared, "tenant": tenant})

    assert await GraphSeedLoader(federation.writable_scope(), ctx).load(seed_path) is True
    assert await tenant.get_document(ctx, "knowledge", "seeded-guide") is not None


@pytest.mark.asyncio
async def test_seed_writable_plane_with_declared_collections(
    plane_topology: dict[str, PlaneDef], tmp_path: Path
) -> None:
    """A partial writable plane can still keep its seed marker."""
    planes = dict(plane_topology)
    planes["tenant"] = planes["tenant"].model_copy(update={"collections": ["employees", "knowledge"]})
    ctx = _write_assets(tmp_path / "agent", planes)
    shared = _graph_store(planes["shared"])
    tenant = _graph_store(planes["tenant"])
    federation = FederatedGraphStore(planes, stores={"shared": shared, "tenant": tenant})
    seed_path = _write_seed(tmp_path / "seed.json")

    assert await GraphSeedLoader(federation.writable_scope(), ctx).load(seed_path) is True
    assert await GraphSeedLoader(federation.writable_scope(), ctx).load(seed_path) is False


@pytest.mark.asyncio
async def test_write_and_traverse_foreign_endpoint(plane_topology: dict[str, PlaneDef], tmp_path: Path) -> None:
    """A tenant edge reaches a shared-only vertex without copying it (AC25/AC26)."""
    ctx = _write_assets(tmp_path / "agent", plane_topology)
    shared_ctx = _plane_context(ctx, "shared")
    shared = _graph_store(plane_topology["shared"])
    tenant = _graph_store(plane_topology["tenant"])
    await _seed_collection(shared, shared_ctx, "people", [{"slug": "shared-person"}], "slug")
    await _seed_collection(tenant, ctx, "people", [{"slug": "tenant-person"}], "slug")
    await shared.ensure_collection(shared_ctx, "works_with", edge=True)
    await tenant.ensure_collection(ctx, "works_with", edge=True)
    federation = FederatedGraphStore(plane_topology, stores={"shared": shared, "tenant": tenant})

    created = await federation.create_edges(
        ctx,
        "works_with",
        [{"_from": "people/tenant-person", "_to": "people/shared-person", "kind": "peer"}],
    )

    assert created == 1
    edges = await tenant.get_all_edges(ctx, "works_with")
    assert len(edges) == 1
    assert edges[0]["_from"] == "people/tenant-person"
    assert edges[0]["_to"] == "people/shared-person"
    assert edges[0]["kind"] == "peer"
    assert edges[0]["_active"] is True
    assert await tenant.get_document(ctx, "people", "shared-person") is None
    assert await shared.get_document(shared_ctx, "people", "shared-person") is not None
    assert await federation.is_reachable(
        ctx,
        "people/tenant-person",
        "people/shared-person",
        edge_collection="works_with",
        max_depth=1,
    )
