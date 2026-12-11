"""FederatedGraphStore document-surface tests over real SQLite planes (FEAT-1008)."""

from __future__ import annotations

import abc
import ast
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, ClassVar

import pytest

from parrot.knowledge.ontology.contracts import (
    DynamicQuery,
    ExternalEndpointEdgeStore,
    GraphDocumentStore,
    OntologyTraversalStore,
)
from parrot.knowledge.ontology.exceptions import (
    QueryDialectMismatch,
    QueryValidationError,
    TraversalPatternUnavailable,
)
from parrot.knowledge.ontology.federated_store import (
    FederatedGraphStore,
    PlaneReadOnlyError,
    PlaneUnavailableError,
)
from parrot.knowledge.ontology.schema import (
    EntityDef,
    MergedOntology,
    PlaneDef,
    RelationDef,
    TenantContext,
    TraversalPattern,
)
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore


@pytest.fixture
def layered_planes(tmp_path: Path) -> dict[str, PlaneDef]:
    """Return shared and tenant SQLite plane declarations."""
    return {
        "shared": PlaneDef(
            kind="graph",
            owner="platform",
            options={"root": str(tmp_path / "shared")},
            tenant="shared",
        ),
        "tenant": PlaneDef(
            kind="graph",
            owner="acme",
            options={"root": str(tmp_path / "tenant")},
            precedence=10,
            writable=True,
        ),
    }


class FailingStore(SQLiteOntologyGraphStore):
    """Store double whose reads raise, injected through the federation."""

    async def get_all_nodes(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Fail a collection read."""
        raise RuntimeError("plane offline")

    async def get_document(self, ctx: TenantContext, collection: str, key: str) -> dict[str, Any] | None:
        """Fail a point read."""
        raise RuntimeError("plane offline")

    async def query_documents(
        self,
        ctx: TenantContext,
        collection: str,
        filters: dict[str, Any] | None = None,
        sort_desc: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Fail a predicate read."""
        raise RuntimeError("plane offline")

    async def get_all_edges(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Fail an edge collection read."""
        raise RuntimeError("plane offline")

    async def edges_incident(self, ctx: TenantContext, collection: str, node_id: str) -> list[dict[str, Any]]:
        """Fail an incident-edge read."""
        raise RuntimeError("plane offline")


class SecondPassFailingStore(SQLiteOntologyGraphStore):
    """Store that succeeds while selecting winners but fails its predicate pass."""

    async def query_documents(
        self,
        ctx: TenantContext,
        collection: str,
        filters: dict[str, Any] | None = None,
        sort_desc: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Fail after the complete collection has been read."""
        raise RuntimeError("predicate service offline")


class OtherDialectStore(SQLiteOntologyGraphStore):
    """SQLite-compatible test double reporting a different dialect."""

    dialect: ClassVar[str] = "other"


class RecordingStore(SQLiteOntologyGraphStore):
    """SQLite store that records mapped tenant contexts."""

    def __init__(self, root: Path) -> None:
        """Initialize the store and its context log."""
        super().__init__(root)
        self.contexts: list[tuple[str, str]] = []

    async def get_all_nodes(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Record the plane-local tenant and database before reading."""
        self.contexts.append((ctx.tenant_id, ctx.arango_db))
        return await super().get_all_nodes(ctx, collection)


@pytest.fixture
def failing_store(tmp_path: Path) -> FailingStore:
    """Return a store whose document reads fail."""
    return FailingStore(tmp_path / "broken")


def _make_ctx(tenant_id: str = "acme") -> TenantContext:
    """Build a local context with people, policies, and works_with collections."""
    ontology = MergedOntology(
        name="federated-test",
        version="1.0",
        entities={
            "Person": EntityDef(collection="people", key_field="slug"),
            "Policy": EntityDef(collection="policies", key_field="slug"),
        },
        relations={
            "works_with": RelationDef(
                **{"from": "Person", "to": "Person"},
                edge_collection="works_with",
            )
        },
        traversal_patterns={},
        layers=[],
        merge_timestamp=datetime.now(timezone.utc),
    )
    return TenantContext(
        tenant_id=tenant_id,
        arango_db=f"caller_{tenant_id}",
        pgvector_schema="unused_pg",
        ontology=ontology,
    )


async def _seed(
    store: SQLiteOntologyGraphStore,
    ctx: TenantContext,
    collection: str,
    docs: list[dict[str, Any]],
) -> None:
    """Initialize one plane collection and upsert its documents."""
    await store.initialize_tenant(ctx)
    await store.ensure_collection(ctx, collection)
    if docs:
        await store.upsert_nodes(ctx, collection, docs, "slug")


def _stores(tmp_path: Path) -> dict[str, SQLiteOntologyGraphStore]:
    """Return real stores matching the standard layered-plane roots."""
    return {
        "shared": SQLiteOntologyGraphStore(tmp_path / "shared"),
        "tenant": SQLiteOntologyGraphStore(tmp_path / "tenant"),
    }


@pytest.mark.asyncio
async def test_get_document_prefers_higher_precedence(
    tmp_path: Path,
    layered_planes: dict[str, PlaneDef],
) -> None:
    """A tenant point document shadows the shared document."""
    stores = _stores(tmp_path)
    await _seed(stores["shared"], _make_ctx("shared"), "people", [{"slug": "a", "name": "shared"}])
    await _seed(stores["tenant"], _make_ctx(), "people", [{"slug": "a", "name": "tenant"}])
    federation = FederatedGraphStore(layered_planes, stores=stores)

    assert (await federation.get_document(_make_ctx(), "people", "a"))["name"] == "tenant"


@pytest.mark.asyncio
async def test_get_all_nodes_shadows_by_id(tmp_path: Path, layered_planes: dict[str, PlaneDef]) -> None:
    """List reads contain each id once and retain the high-precedence body."""
    stores = _stores(tmp_path)
    await _seed(
        stores["shared"],
        _make_ctx("shared"),
        "people",
        [{"slug": "a", "name": "shared"}, {"slug": "b", "name": "base"}],
    )
    await _seed(stores["tenant"], _make_ctx(), "people", [{"slug": "a", "name": "tenant"}])
    rows = await FederatedGraphStore(layered_planes, stores=stores).get_all_nodes(_make_ctx(), "people")

    assert [(row["_key"], row["name"]) for row in rows] == [("a", "tenant"), ("b", "base")]


@pytest.mark.asyncio
async def test_filters_never_resurrect_shadowed_documents(
    tmp_path: Path,
    layered_planes: dict[str, PlaneDef],
) -> None:
    """A matching lower document stays hidden when its winner fails filters."""
    stores = _stores(tmp_path)
    await _seed(stores["shared"], _make_ctx("shared"), "people", [{"slug": "a", "team": "red", "rank": 1}])
    await _seed(stores["tenant"], _make_ctx(), "people", [{"slug": "a", "team": "blue", "rank": 2}])
    federation = FederatedGraphStore(layered_planes, stores=stores)

    assert await federation.query_documents(_make_ctx(), "people", {"team": "red"}) == []
    assert await federation.query_documents(_make_ctx(), "people", {"team": "red", "rank": 1}) == []


@pytest.mark.asyncio
async def test_limit_applies_after_merge(tmp_path: Path, layered_planes: dict[str, PlaneDef]) -> None:
    """Global ordering and limit run after winner selection."""
    stores = _stores(tmp_path)
    await _seed(
        stores["shared"],
        _make_ctx("shared"),
        "people",
        [
            {"slug": "a", "score": 100},
            {"slug": "b", "score": 90},
            {"slug": "c", "score": 80},
        ],
    )
    await _seed(
        stores["tenant"],
        _make_ctx(),
        "people",
        [{"slug": "a", "score": 0}, {"slug": "d", "score": -1}],
    )
    rows = await FederatedGraphStore(layered_planes, stores=stores).query_documents(
        _make_ctx(), "people", sort_desc="score", limit=2
    )

    assert [row["_key"] for row in rows] == ["b", "c"]


@pytest.mark.asyncio
async def test_sort_changing_shadow_preserves_global_top_n(
    tmp_path: Path,
    layered_planes: dict[str, PlaneDef],
) -> None:
    """A shadow that changes the sort value cannot leave its old rank behind."""
    stores = _stores(tmp_path)
    await _seed(
        stores["shared"],
        _make_ctx("shared"),
        "people",
        [{"slug": "a", "score": 50}, {"slug": "b", "score": 40}, {"slug": "c", "score": 30}],
    )
    await _seed(stores["tenant"], _make_ctx(), "people", [{"slug": "a", "score": 1}])
    rows = await FederatedGraphStore(layered_planes, stores=stores).query_documents(
        _make_ctx(), "people", sort_desc="score", limit=2
    )

    assert [row["_key"] for row in rows] == ["b", "c"]


@pytest.mark.asyncio
async def test_federated_predicates_match_single_store(tmp_path: Path) -> None:
    """A one-plane federation preserves SQLite predicate and argument behavior."""
    plane = PlaneDef(kind="graph", owner="one", options={"root": str(tmp_path / "one")}, writable=True)
    store = SQLiteOntologyGraphStore(tmp_path / "one")
    ctx = _make_ctx()
    await _seed(
        store,
        ctx,
        "people",
        [
            {"slug": "a", "group": "x", "enabled": True, "score": 4},
            {"slug": "b", "group": "x", "enabled": False, "score": 4},
            {"slug": "c", "group": None},
        ],
    )
    federation = FederatedGraphStore({"one": plane}, stores={"one": store})
    cases = [
        ({"group": "x"}, None, None),
        ({"group": None}, None, None),
        ({"enabled": True}, None, None),
        (None, "score", None),
        (None, "score", 2),
    ]
    for filters, sort_desc, limit in cases:
        expected = await store.query_documents(ctx, "people", filters, sort_desc, limit)
        actual = await federation.query_documents(ctx, "people", filters, sort_desc, limit)
        assert actual == expected
    with pytest.raises(ValueError):
        await federation.query_documents(ctx, "people", {"bad-field": 1})
    for invalid_limit in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            await federation.query_documents(ctx, "people", limit=invalid_limit)


@pytest.mark.asyncio
async def test_optional_failure_in_second_pass_recomputes_winners(tmp_path: Path) -> None:
    """Dropping an optional predicate failure restores lower-plane winners."""
    planes = {
        "shared": PlaneDef(kind="graph", owner="platform", tenant="shared"),
        "tenant": PlaneDef(kind="graph", owner="acme", precedence=10, required=False),
    }
    shared = SQLiteOntologyGraphStore(tmp_path / "shared")
    tenant = SecondPassFailingStore(tmp_path / "tenant")
    await _seed(shared, _make_ctx("shared"), "people", [{"slug": "a", "team": "red"}])
    await _seed(tenant, _make_ctx(), "people", [{"slug": "a", "team": "blue"}])
    federation = FederatedGraphStore(planes, stores={"shared": shared, "tenant": tenant})

    rows = await federation.query_documents(_make_ctx(), "people", {"team": "red"})

    assert [row["_key"] for row in rows] == ["a"]
    assert [skip.name for skip in federation.last_skipped] == ["tenant"]


@pytest.mark.asyncio
async def test_edges_union_dedup(tmp_path: Path, layered_planes: dict[str, PlaneDef]) -> None:
    """Edge reads merge planes and deduplicate by endpoint-kind triple."""
    stores = _stores(tmp_path)
    for name, tenant in (("shared", "shared"), ("tenant", "acme")):
        ctx = _make_ctx(tenant)
        await _seed(stores[name], ctx, "people", [{"slug": "a"}, {"slug": "b"}])
        await stores[name].ensure_collection(ctx, "works_with", edge=True)
    duplicate = {"_from": "people/a", "_to": "people/b", "kind": "peer"}
    await stores["shared"].create_edges(_make_ctx("shared"), "works_with", [duplicate])
    await stores["tenant"].create_edges(
        _make_ctx(),
        "works_with",
        [duplicate, {"_from": "people/b", "_to": "people/a", "kind": "manager"}],
    )
    federation = FederatedGraphStore(layered_planes, stores=stores)

    assert len(await federation.get_all_edges(_make_ctx(), "works_with")) == 2
    assert len(await federation.edges_incident(_make_ctx(), "works_with", "people/a")) == 2


@pytest.mark.asyncio
async def test_plane_tenant_mapping(tmp_path: Path) -> None:
    """Each plane receives its declared tenant and a freshly derived database name."""
    planes = {
        "shared": PlaneDef(kind="graph", owner="platform", tenant="shared"),
        "tenant": PlaneDef(kind="graph", owner="acme", tenant="customer-{tenant}", precedence=10),
    }
    stores = {
        "shared": RecordingStore(tmp_path / "shared"),
        "tenant": RecordingStore(tmp_path / "tenant"),
    }
    await _seed(stores["shared"], _make_ctx("shared"), "people", [])
    await _seed(stores["tenant"], _make_ctx("customer-acme"), "people", [])
    federation = FederatedGraphStore(planes, database_template="graph_{tenant}", stores=stores)

    await federation.get_all_nodes(_make_ctx(), "people")

    assert stores["shared"].contexts == [("shared", "graph_shared")]
    assert stores["tenant"].contexts == [("customer-acme", "graph_customer-acme")]


def test_options_env_resolved_and_missing_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Backend options resolve from environment and missing values name the variable."""
    variable = "PARROT_TEST_FEDERATED_ROOT_6337"
    monkeypatch.setenv(variable, str(tmp_path / "resolved"))
    plane = PlaneDef(kind="graph", owner="one", options_env={"root": variable})
    federation = FederatedGraphStore({"one": plane})
    assert federation.dialect == "sqlite"

    monkeypatch.delenv(variable)
    missing = PlaneDef(kind="graph", owner="one", options_env={"root": variable})
    with pytest.raises(ValueError, match=variable):
        FederatedGraphStore({"one": missing})


def test_mixed_dialects_rejected(tmp_path: Path) -> None:
    """A federation cannot combine stores reporting different dialects."""
    planes = {
        "one": PlaneDef(kind="graph", owner="one"),
        "two": PlaneDef(kind="graph", owner="two", precedence=1),
    }
    with pytest.raises(ValueError, match="share one dialect"):
        FederatedGraphStore(
            planes,
            stores={
                "one": SQLiteOntologyGraphStore(tmp_path / "one"),
                "two": OtherDialectStore(tmp_path / "two"),
            },
        )


@pytest.mark.asyncio
async def test_required_plane_failure_raises(tmp_path: Path, failing_store: FailingStore) -> None:
    """A required owner failure fails the federated read closed."""
    plane = PlaneDef(kind="graph", owner="required")
    federation = FederatedGraphStore({"broken": plane}, stores={"broken": failing_store})

    with pytest.raises(PlaneUnavailableError, match="broken.*required"):
        await federation.get_all_nodes(_make_ctx(), "people")


@pytest.mark.asyncio
async def test_optional_plane_failure_is_skipped(
    tmp_path: Path,
    failing_store: FailingStore,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An optional owner failure produces one warning and one task-local note."""
    planes = {
        "broken": PlaneDef(kind="graph", owner="optional-owner", required=False, precedence=10),
        "healthy": PlaneDef(kind="graph", owner="platform"),
    }
    healthy = SQLiteOntologyGraphStore(tmp_path / "healthy")
    await _seed(healthy, _make_ctx(), "people", [{"slug": "a"}])
    federation = FederatedGraphStore(planes, stores={"broken": failing_store, "healthy": healthy})

    rows = await federation.get_all_nodes(_make_ctx(), "people")

    assert [row["_key"] for row in rows] == ["a"]
    assert [(skip.name, skip.owner, skip.reason) for skip in federation.last_skipped] == [
        ("broken", "optional-owner", "unreachable")
    ]
    assert "optional-owner" in caplog.text


@pytest.mark.asyncio
async def test_strict_collection_failure_always_raises(failing_store: FailingStore) -> None:
    """Strict ownership turns an optional failure into a hard failure."""
    plane = PlaneDef(kind="graph", owner="optional-owner", required=False)
    federation = FederatedGraphStore(
        {"broken": plane},
        strict_collections={"policies"},
        stores={"broken": failing_store},
    )

    with pytest.raises(PlaneUnavailableError):
        await federation.get_all_nodes(_make_ctx(), "policies")


@pytest.mark.asyncio
async def test_strict_point_read_checks_every_owner(tmp_path: Path, failing_store: FailingStore) -> None:
    """An early point hit cannot hide another strict owner's failure."""
    planes = {
        "healthy": PlaneDef(kind="graph", owner="tenant", precedence=10),
        "broken": PlaneDef(kind="graph", owner="optional-owner", required=False),
    }
    healthy = SQLiteOntologyGraphStore(tmp_path / "healthy")
    await _seed(healthy, _make_ctx(), "policies", [{"slug": "p1"}])
    federation = FederatedGraphStore(
        planes,
        strict_collections={"policies"},
        stores={"healthy": healthy, "broken": failing_store},
    )

    with pytest.raises(PlaneUnavailableError):
        await federation.get_document(_make_ctx(), "policies", "p1")


@pytest.mark.asyncio
async def test_concurrent_reads_keep_task_local_skips(tmp_path: Path, failing_store: FailingStore) -> None:
    """Concurrent reads on one federation cannot overwrite each other's skip notes."""
    planes = {
        "broken": PlaneDef(
            kind="graph",
            owner="optional-owner",
            required=False,
            precedence=10,
            collections=["people"],
        ),
        "healthy": PlaneDef(kind="graph", owner="platform"),
    }
    healthy = SQLiteOntologyGraphStore(tmp_path / "healthy")
    await _seed(healthy, _make_ctx(), "people", [])
    await _seed(healthy, _make_ctx(), "policies", [])
    federation = FederatedGraphStore(planes, stores={"broken": failing_store, "healthy": healthy})

    async def read(collection: str) -> list[str]:
        """Run one top-level read and return its task's notes."""
        await federation.get_all_nodes(_make_ctx(), collection)
        return [skip.name for skip in federation.last_skipped]

    people_notes, policy_notes = await asyncio.gather(read("people"), read("policies"))

    assert people_notes == ["broken"]
    assert policy_notes == []


@pytest.mark.asyncio
async def test_writes_go_to_writable_plane_only(tmp_path: Path) -> None:
    """Writes use the sole writable owner and reject absent or foreign writers."""
    planes = {
        "shared": PlaneDef(kind="graph", owner="platform", tenant="shared"),
        "tenant": PlaneDef(
            kind="graph",
            owner="acme",
            precedence=10,
            writable=True,
            collections=["people", "works_with"],
        ),
    }
    stores = _stores(tmp_path)
    federation = FederatedGraphStore(planes, stores=stores)
    ctx = _make_ctx()
    await federation.initialize_tenant(ctx)
    await federation.ensure_collection(ctx, "people")
    await federation.upsert_nodes(ctx, "people", [{"slug": "a"}, {"slug": "b"}], "slug")
    await federation.upsert_document(ctx, "people", {"_key": "c", "name": "C"})
    await federation.insert_document(ctx, "people", {"_key": "d", "name": "D"})
    await federation.soft_delete_nodes(ctx, "people", ["d"])
    assert await federation.remove_document(ctx, "people", "c") is True
    await federation.ensure_collection(ctx, "works_with", edge=True)
    assert (
        await federation.create_edges(
            ctx,
            "works_with",
            [{"_from": "people/a", "_to": "people/b", "kind": "peer"}],
        )
        == 1
    )
    assert await federation.remove_edge_by_triple(ctx, "works_with", "people/a", "people/b", "peer") is True
    assert [row["_key"] for row in await stores["tenant"].get_all_nodes(ctx, "people")] == ["a", "b"]
    with pytest.raises(ValueError):
        await stores["shared"].get_all_nodes(_make_ctx("shared"), "people")
    with pytest.raises(PlaneReadOnlyError):
        await federation.ensure_collection(ctx, "policies")
    with pytest.raises(PlaneReadOnlyError):
        await FederatedGraphStore(
            {"shared": planes["shared"]},
            stores={"shared": stores["shared"]},
        ).initialize_tenant(ctx)


def test_scoped_unknown_plane_raises_keyerror(layered_planes: dict[str, PlaneDef], tmp_path: Path) -> None:
    """Plane-scoped views reject unknown names without fallback."""
    federation = FederatedGraphStore(layered_planes, stores=_stores(tmp_path))
    with pytest.raises(KeyError):
        federation.scoped("unknown")


def test_federated_store_imports_no_backend_at_import_time() -> None:
    """The federation module keeps concrete stores and wiki modules out of module imports."""
    source_path = Path(__file__).parents[3] / "src/parrot/knowledge/ontology/federated_store.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    forbidden = (
        "parrot.knowledge.wiki",
        "parrot.knowledge.ontology.sqlite_store",
        "parrot.knowledge.ontology.graph_store",
    )
    imports: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append(node.module)
    assert not any(module.startswith(prefix) for module in imports for prefix in forbidden)


class CapabilityLessEdgeStore(GraphDocumentStore, OntologyTraversalStore):
    """SQLite-backed store without the opt-in external-endpoint writer capability."""

    dialect: ClassVar[str] = "sqlite"

    def __init__(self, root: Path) -> None:
        """Wrap a real SQLite store without inheriting its writer capability."""
        object.__setattr__(self, "_inner", SQLiteOntologyGraphStore(root))

    def __getattribute__(self, name: str) -> Any:
        """Delegate every contract method to the wrapped SQLite store."""
        if name.startswith("_") or name in ("dialect",):
            return object.__getattribute__(self, name)
        inner = object.__getattribute__(self, "_inner")
        return getattr(inner, name)


# The wrapper implements every abstract method by delegation.
CapabilityLessEdgeStore.__abstractmethods__ = frozenset()


class RecordingEdgeStore(SQLiteOntologyGraphStore):
    """SQLite store recording how its edge writers are invoked."""

    def __init__(self, root: Path) -> None:
        """Initialize the store and its writer call log."""
        super().__init__(root)
        self.edge_calls: list[tuple[str, frozenset[str]]] = []

    async def create_edges(self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]]) -> int:
        """Record the ordinary write path."""
        self.edge_calls.append(("create_edges", frozenset()))
        return await super().create_edges(ctx, edge_collection, edges)

    async def create_edges_with_external_endpoints(
        self,
        ctx: TenantContext,
        edge_collection: str,
        edges: list[dict[str, Any]],
        *,
        external_endpoint_ids: frozenset[str],
    ) -> int:
        """Record the external-endpoint write path."""
        self.edge_calls.append(("create_edges_with_external_endpoints", frozenset(external_endpoint_ids)))
        return await super().create_edges_with_external_endpoints(
            ctx,
            edge_collection,
            edges,
            external_endpoint_ids=external_endpoint_ids,
        )


class PatternFailingStore(SQLiteOntologyGraphStore):
    """Store whose pattern and query execution fail with a connectivity error."""

    async def execute_pattern(
        self,
        ctx: TenantContext,
        pattern: TraversalPattern,
        params: Any,
        collection_binds: Any = None,
    ) -> list[dict[str, Any]]:
        """Fail a pattern read."""
        raise RuntimeError("plane offline")

    async def execute_query(self, ctx: TenantContext, query: DynamicQuery) -> list[dict[str, Any]]:
        """Fail a dynamic query read."""
        raise RuntimeError("plane offline")


def _pattern(sql: str, *, plane: str | None = None) -> TraversalPattern:
    """Build a traversal pattern with one SQLite query template."""
    return TraversalPattern(
        description="test pattern",
        query_template="FOR d IN people RETURN d",
        query_templates={"sqlite": sql},
        plane=plane,
    )


@pytest.mark.asyncio
async def test_find_and_search_never_resurrect_shadowed_documents(
    tmp_path: Path,
    layered_planes: dict[str, PlaneDef],
) -> None:
    """A matching lower document stays hidden when its winner does not match."""
    stores = _stores(tmp_path)
    await _seed(stores["shared"], _make_ctx("shared"), "people", [{"slug": "a", "team": "red", "name": "alpha"}])
    await _seed(stores["tenant"], _make_ctx(), "people", [{"slug": "a", "team": "blue", "name": "beta"}])
    federation = FederatedGraphStore(layered_planes, stores=stores)

    assert await federation.find_by_field(_make_ctx(), "people", "team", "red") == []
    assert await federation.search_by_name(_make_ctx(), "people", "alpha") == []
    assert [row["_key"] for row in await federation.find_by_field(_make_ctx(), "people", "team", "blue")] == ["a"]
    assert [row["_key"] for row in await federation.search_by_name(_make_ctx(), "people", "beta")] == ["a"]


@pytest.mark.asyncio
async def test_find_and_search_limit_after_merge(tmp_path: Path, layered_planes: dict[str, PlaneDef]) -> None:
    """Global order and the caller's limit apply after winner selection."""
    stores = _stores(tmp_path)
    await _seed(
        stores["shared"],
        _make_ctx("shared"),
        "people",
        [
            {"slug": "a", "team": "x", "name": "aaaa"},
            {"slug": "b", "team": "x", "name": "bb"},
            {"slug": "c", "team": "x", "name": "ccc"},
        ],
    )
    await _seed(
        stores["tenant"],
        _make_ctx(),
        "people",
        [{"slug": "a", "team": "y", "name": "z"}, {"slug": "d", "team": "x", "name": "ddddd"}],
    )
    federation = FederatedGraphStore(layered_planes, stores=stores)

    rows = await federation.find_by_field(_make_ctx(), "people", "team", "x", limit=2)
    assert [row["_key"] for row in rows] == ["b", "c"]
    rows = await federation.search_by_name(_make_ctx(), "people", "", limit=2)
    assert [(row["_key"], row["name"]) for row in rows] == [("a", "z"), ("b", "bb")]


@pytest.mark.asyncio
async def test_get_document_by_id_layered_and_strict(tmp_path: Path, failing_store: FailingStore) -> None:
    """Point reads by full id layer by precedence and check every strict owner."""
    planes = {
        "shared": PlaneDef(kind="graph", owner="platform", tenant="shared"),
        "tenant": PlaneDef(kind="graph", owner="acme", precedence=10, writable=True),
    }
    stores = _stores(tmp_path)
    await _seed(stores["shared"], _make_ctx("shared"), "people", [{"slug": "a", "name": "shared"}])
    await _seed(stores["shared"], _make_ctx("shared"), "policies", [{"slug": "p1", "name": "base"}])
    await _seed(stores["tenant"], _make_ctx(), "people", [{"slug": "a", "name": "tenant"}])
    await _seed(stores["tenant"], _make_ctx(), "policies", [])
    federation = FederatedGraphStore(planes, stores=stores)

    assert (await federation.get_document_by_id(_make_ctx(), "people/a"))["name"] == "tenant"
    assert (await federation.get_document_by_id(_make_ctx(), "policies/p1"))["name"] == "base"
    assert await federation.get_document_by_id(_make_ctx(), "people/missing") is None
    with pytest.raises(ValueError):
        await federation.get_document_by_id(_make_ctx(), "no-collection-separator")

    strict = FederatedGraphStore(
        {
            "healthy": PlaneDef(kind="graph", owner="acme", precedence=10),
            "broken": PlaneDef(kind="graph", owner="optional-owner", required=False),
        },
        strict_collections={"policies"},
        stores={"healthy": stores["tenant"], "broken": failing_store},
    )
    with pytest.raises(PlaneUnavailableError):
        await strict.get_document_by_id(_make_ctx(), "policies/p1")


@pytest.mark.asyncio
async def test_is_reachable_across_planes(tmp_path: Path, layered_planes: dict[str, PlaneDef]) -> None:
    """A path crosses planes through shared edges and layered nodes."""
    stores = _stores(tmp_path)
    await _seed(stores["shared"], _make_ctx("shared"), "people", [{"slug": "a"}, {"slug": "b"}])
    await _seed(stores["tenant"], _make_ctx(), "people", [{"slug": "c"}])
    for name, tenant in (("shared", "shared"), ("tenant", "acme")):
        await stores[name].ensure_collection(_make_ctx(tenant), "works_with", edge=True)
    await stores["shared"].create_edges(
        _make_ctx("shared"),
        "works_with",
        [{"_from": "people/a", "_to": "people/b", "kind": "peer"}],
    )
    await stores["tenant"].create_edges_with_external_endpoints(
        _make_ctx(),
        "works_with",
        [{"_from": "people/b", "_to": "people/c", "kind": "peer"}],
        external_endpoint_ids=frozenset({"people/b"}),
    )
    federation = FederatedGraphStore(layered_planes, stores=stores)
    ctx = _make_ctx()

    assert await federation.is_reachable(ctx, "people/a", "people/c", edge_collection="works_with", max_depth=2)
    assert not await federation.is_reachable(ctx, "people/a", "people/c", edge_collection="works_with", max_depth=1)
    assert await federation.is_reachable(
        ctx, "people/c", "people/a", edge_collection="works_with", max_depth=2, direction="inbound"
    )
    assert not await federation.is_reachable(ctx, "people/c", "people/a", edge_collection="works_with", max_depth=2)


@pytest.mark.asyncio
async def test_reachability_with_one_edge_owner_and_foreign_node(
    tmp_path: Path,
    layered_planes: dict[str, PlaneDef],
) -> None:
    """One edge owner suffices; direction, depth, cycles and inactive nodes hold."""
    stores = _stores(tmp_path)
    await _seed(stores["shared"], _make_ctx("shared"), "people", [{"slug": "c"}])
    await _seed(stores["tenant"], _make_ctx(), "people", [{"slug": name} for name in ("a", "b", "d")])
    ctx = _make_ctx()
    await stores["shared"].ensure_collection(_make_ctx("shared"), "works_with", edge=True)
    await stores["tenant"].ensure_collection(ctx, "works_with", edge=True)
    await stores["tenant"].create_edges_with_external_endpoints(
        ctx,
        "works_with",
        [
            {"_from": "people/a", "_to": "people/b", "kind": "peer"},
            {"_from": "people/b", "_to": "people/c", "kind": "peer"},
            {"_from": "people/c", "_to": "people/a", "kind": "peer"},
            {"_from": "people/a", "_to": "people/d", "kind": "peer"},
        ],
        external_endpoint_ids=frozenset({"people/c"}),
    )
    federation = FederatedGraphStore(layered_planes, stores=stores)

    assert await federation.is_reachable(ctx, "people/a", "people/c", edge_collection="works_with", max_depth=2)
    assert not await federation.is_reachable(ctx, "people/a", "people/c", edge_collection="works_with", max_depth=1)
    assert await federation.is_reachable(
        ctx, "people/c", "people/a", edge_collection="works_with", max_depth=3, direction="inbound"
    )
    assert await federation.is_reachable(
        ctx, "people/b", "people/a", edge_collection="works_with", max_depth=2, direction="any"
    )
    # Zero hop never counts: a node is not "reachable" from itself.
    assert not await federation.is_reachable(ctx, "people/a", "people/a", edge_collection="works_with", max_depth=1)
    with pytest.raises(ValueError):
        await federation.is_reachable(ctx, "people/a", "people/b", edge_collection="works_with", max_depth=0)
    with pytest.raises(ValueError):
        await federation.is_reachable(ctx, "people/a", "people/b", edge_collection="works_with", max_depth=11)
    with pytest.raises(ValueError):
        await federation.is_reachable(
            ctx, "people/a", "people/b", edge_collection="works_with", max_depth=2, direction="sideways"
        )
    # Absent endpoints never bridge a path.
    assert not await federation.is_reachable(ctx, "people/ghost", "people/b", edge_collection="works_with", max_depth=3)
    assert not await federation.is_reachable(ctx, "people/a", "people/ghost", edge_collection="works_with", max_depth=3)
    # An inactive node cannot bridge a path either.
    await stores["tenant"].soft_delete_nodes(ctx, "people", ["b"])
    assert not await federation.is_reachable(ctx, "people/a", "people/c", edge_collection="works_with", max_depth=3)
    assert not await federation.is_reachable(ctx, "people/a", "people/b", edge_collection="works_with", max_depth=1)
    assert await federation.is_reachable(ctx, "people/a", "people/d", edge_collection="works_with", max_depth=1)


@pytest.mark.asyncio
async def test_bfs_nested_reads_accumulate_skips(tmp_path: Path, failing_store: FailingStore) -> None:
    """Nested BFS reads accumulate one skip note per failed optional plane."""
    planes = {
        "broken": PlaneDef(kind="graph", owner="optional-owner", required=False, precedence=10),
        "healthy": PlaneDef(kind="graph", owner="platform", writable=True),
    }
    healthy = SQLiteOntologyGraphStore(tmp_path / "healthy")
    ctx = _make_ctx()
    await _seed(healthy, ctx, "people", [{"slug": "a"}, {"slug": "b"}])
    await healthy.ensure_collection(ctx, "works_with", edge=True)
    await healthy.create_edges(ctx, "works_with", [{"_from": "people/a", "_to": "people/b", "kind": "peer"}])
    federation = FederatedGraphStore(planes, stores={"broken": failing_store, "healthy": healthy})

    assert await federation.is_reachable(ctx, "people/a", "people/b", edge_collection="works_with", max_depth=1)
    assert [skip.name for skip in federation.last_skipped] == ["broken"]


@pytest.mark.asyncio
async def test_execute_pattern_first_non_empty_and_explicit_plane(
    tmp_path: Path,
    layered_planes: dict[str, PlaneDef],
) -> None:
    """The first non-empty plane wins and a pinned plane is honoured."""
    stores = _stores(tmp_path)
    await _seed(stores["shared"], _make_ctx("shared"), "people", [{"slug": "s", "name": "shared"}])
    await _seed(stores["tenant"], _make_ctx(), "people", [{"slug": "t", "name": "tenant"}])
    federation = FederatedGraphStore(layered_planes, stores=stores)
    ctx = _make_ctx()
    sql = "SELECT document FROM documents WHERE collection = 'people' ORDER BY _id"

    rows = await federation.execute_pattern(ctx, _pattern(sql), {})
    assert [row["slug"] for row in rows] == ["t"]
    rows = await federation.execute_pattern(ctx, _pattern(sql, plane="shared"), {})
    assert [row["slug"] for row in rows] == ["s"]
    with pytest.raises(KeyError):
        await federation.execute_pattern(ctx, _pattern(sql, plane="unknown"), {})
    empty = "SELECT document FROM documents WHERE collection = 'people' AND _key = 'nobody'"
    assert await federation.execute_pattern(ctx, _pattern(empty), {}) == []


@pytest.mark.asyncio
async def test_pinned_pattern_plane_follows_availability_rule(
    tmp_path: Path,
    layered_planes: dict[str, PlaneDef],
) -> None:
    """A failing pinned plane raises when required and is skipped when optional."""

    class OfflinePatternStore(SQLiteOntologyGraphStore):
        """Store whose pattern execution is unreachable."""

        async def execute_pattern(self, ctx, pattern, params, collection_binds=None):
            """Fail like an unreachable plane."""
            raise RuntimeError("plane offline")

    stores = _stores(tmp_path)
    stores["shared"] = OfflinePatternStore(tmp_path / "shared")
    pattern = _pattern("SELECT document FROM documents", plane="shared")

    required = FederatedGraphStore(layered_planes, stores=stores)
    with pytest.raises(PlaneUnavailableError):
        await required.execute_pattern(_make_ctx(), pattern, {})

    optional_planes = {**layered_planes, "shared": layered_planes["shared"].model_copy(update={"required": False})}
    optional = FederatedGraphStore(optional_planes, stores=stores)
    assert await optional.execute_pattern(_make_ctx(), pattern, {}) == []
    assert [skip.name for skip in optional.last_skipped] == ["shared"]


@pytest.mark.asyncio
async def test_execute_query_never_mixes_planes(tmp_path: Path, layered_planes: dict[str, PlaneDef]) -> None:
    """A dynamic query returns rows from exactly one plane."""
    stores = _stores(tmp_path)
    await _seed(stores["shared"], _make_ctx("shared"), "people", [{"slug": "s", "name": "shared"}])
    await _seed(stores["tenant"], _make_ctx(), "people", [{"slug": "t", "name": "tenant"}])
    federation = FederatedGraphStore(layered_planes, stores=stores)
    query = DynamicQuery(
        dialect="sqlite",
        text="SELECT document FROM documents WHERE collection = 'people' ORDER BY _id",
    )

    rows = await federation.execute_query(_make_ctx(), query)
    assert [row["slug"] for row in rows] == ["t"]
    empty = DynamicQuery(
        dialect="sqlite",
        text="SELECT document FROM documents WHERE collection = 'people' AND _key = 'nobody'",
    )
    assert await federation.execute_query(_make_ctx(), empty) == []


@pytest.mark.asyncio
async def test_query_errors_propagate_unchanged(tmp_path: Path, layered_planes: dict[str, PlaneDef]) -> None:
    """Deterministic query errors are not outages; connectivity failures skip."""
    stores = _stores(tmp_path)
    await _seed(stores["shared"], _make_ctx("shared"), "people", [{"slug": "s", "name": "shared"}])
    await _seed(stores["tenant"], _make_ctx(), "people", [{"slug": "t", "name": "tenant"}])
    federation = FederatedGraphStore(layered_planes, stores=stores)
    ctx = _make_ctx()

    with pytest.raises(TraversalPatternUnavailable):
        await federation.execute_pattern(
            ctx,
            TraversalPattern(description="aql only", query_template="FOR d IN people RETURN d"),
            {},
        )
    with pytest.raises(QueryDialectMismatch):
        await federation.execute_query(ctx, DynamicQuery(dialect="aql", text="FOR d IN people RETURN d"))
    with pytest.raises(QueryValidationError):
        await federation.execute_query(ctx, DynamicQuery(dialect="sqlite", text="DELETE FROM _documents"))

    planes = {
        "broken": PlaneDef(kind="graph", owner="optional-owner", required=False, precedence=10),
        "healthy": PlaneDef(kind="graph", owner="platform", tenant="shared"),
    }
    degraded = FederatedGraphStore(
        planes,
        stores={"broken": PatternFailingStore(tmp_path / "broken"), "healthy": stores["shared"]},
    )
    rows = await degraded.execute_query(
        ctx,
        DynamicQuery(
            dialect="sqlite",
            text="SELECT document FROM documents WHERE collection = 'people' ORDER BY _id",
        ),
    )
    assert [row["slug"] for row in rows] == ["s"]
    assert [skip.name for skip in degraded.last_skipped] == ["broken"]


@pytest.mark.asyncio
async def test_external_edge_capability_is_opt_in(tmp_path: Path, layered_planes: dict[str, PlaneDef]) -> None:
    """All-local batches use ordinary create_edges; foreign endpoints need the capability."""
    shared = SQLiteOntologyGraphStore(tmp_path / "shared")
    recording = RecordingEdgeStore(tmp_path / "tenant")
    await _seed(shared, _make_ctx("shared"), "people", [{"slug": "s"}])
    ctx = _make_ctx()
    await _seed(recording, ctx, "people", [{"slug": "a"}, {"slug": "b"}])
    await recording.ensure_collection(ctx, "works_with", edge=True)
    federation = FederatedGraphStore(layered_planes, stores={"shared": shared, "tenant": recording})

    created = await federation.create_edges(
        ctx,
        "works_with",
        [{"_from": "people/a", "_to": "people/b", "kind": "peer"}],
    )
    assert created == 1
    assert recording.edge_calls == [("create_edges", frozenset())]

    created = await federation.create_edges(
        ctx,
        "works_with",
        [{"_from": "people/a", "_to": "people/s", "kind": "peer"}],
    )
    assert created == 1
    assert recording.edge_calls[-1] == ("create_edges_with_external_endpoints", frozenset({"people/s"}))
    assert await shared.get_document(_make_ctx("shared"), "people", "s") is not None
    assert await recording.get_document(ctx, "people", "s") is None

    local_only = CapabilityLessEdgeStore(tmp_path / "local-only")
    await _seed(local_only, ctx, "people", [{"slug": "a"}])
    await local_only.ensure_collection(ctx, "works_with", edge=True)
    assert not isinstance(local_only, ExternalEndpointEdgeStore)
    refusing = FederatedGraphStore(layered_planes, stores={"shared": shared, "tenant": local_only})
    with pytest.raises(NotImplementedError):
        await refusing.create_edges(
            ctx,
            "works_with",
            [{"_from": "people/a", "_to": "people/s", "kind": "peer"}],
        )
    assert await local_only.get_all_edges(ctx, "works_with") == []


@pytest.mark.asyncio
async def test_missing_external_endpoint_aborts_batch(tmp_path: Path, layered_planes: dict[str, PlaneDef]) -> None:
    """An endpoint absent from every plane aborts the batch before any write."""
    stores = _stores(tmp_path)
    await _seed(stores["shared"], _make_ctx("shared"), "people", [{"slug": "s"}])
    ctx = _make_ctx()
    await _seed(stores["tenant"], ctx, "people", [{"slug": "a"}])
    await stores["tenant"].ensure_collection(ctx, "works_with", edge=True)
    federation = FederatedGraphStore(layered_planes, stores=stores)

    with pytest.raises(ValueError, match="people/ghost"):
        await federation.create_edges(
            ctx,
            "works_with",
            [
                {"_from": "people/a", "_to": "people/s", "kind": "peer"},
                {"_from": "people/a", "_to": "people/ghost", "kind": "peer"},
            ],
        )
    assert await stores["tenant"].get_all_edges(ctx, "works_with") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_limit", [0, -1, True, 1.5])
async def test_find_and_search_reject_invalid_limit(
    tmp_path: Path, layered_planes: dict[str, PlaneDef], invalid_limit: object
) -> None:
    """The federation rejects the limits a single store rejects."""
    federation = FederatedGraphStore(layered_planes, stores=_stores(tmp_path))
    with pytest.raises(ValueError, match="limit"):
        await federation.find_by_field(_make_ctx(), "people", "team", "x", limit=invalid_limit)
    with pytest.raises(ValueError, match="limit"):
        await federation.search_by_name(_make_ctx(), "people", "", limit=invalid_limit)


@pytest.mark.asyncio
async def test_strict_collection_applies_to_pattern_and_query_reads(tmp_path: Path) -> None:
    """A failing optional plane cannot let a pattern over a strict collection fall through."""
    planes = {
        "broken": PlaneDef(kind="graph", owner="optional-owner", precedence=10, required=False),
        "healthy": PlaneDef(kind="graph", owner="tenant"),
    }
    healthy = SQLiteOntologyGraphStore(tmp_path / "healthy")
    await _seed(healthy, _make_ctx(), "policies", [{"slug": "p1"}])
    federation = FederatedGraphStore(
        planes,
        strict_collections={"policies"},
        stores={"broken": PatternFailingStore(tmp_path / "broken"), "healthy": healthy},
    )
    strict_pattern = _pattern("SELECT document FROM documents WHERE collection = 'policies'")
    other_pattern = _pattern("SELECT document FROM documents WHERE collection = 'people'")

    with pytest.raises(PlaneUnavailableError):
        await federation.execute_pattern(_make_ctx(), strict_pattern, {})
    with pytest.raises(PlaneUnavailableError):
        await federation.execute_query(_make_ctx(), DynamicQuery(dialect="sqlite", text="SELECT document FROM documents WHERE collection = 'policies'"))
    assert await federation.execute_pattern(_make_ctx(), other_pattern, {}) == []
    assert [skip.name for skip in federation.last_skipped] == ["broken"]


@pytest.mark.asyncio
async def test_unbuilt_sqlite_plane_is_reported_unbuilt(tmp_path: Path, layered_planes: dict[str, PlaneDef]) -> None:
    """A plane that was never built is skipped as 'unbuilt' with a hint, and stays a ValueError."""
    stores = _stores(tmp_path)
    await _seed(stores["tenant"], _make_ctx(), "people", [{"slug": "a"}])
    planes = {name: plane.model_copy(update={"required": False}) for name, plane in layered_planes.items()}
    federation = FederatedGraphStore(planes, stores=stores)

    assert [row["_key"] for row in await federation.get_all_nodes(_make_ctx(), "people")] == ["a"]
    skipped = federation.last_skipped
    assert [(skip.name, skip.reason) for skip in skipped] == [("shared", "unbuilt")]
    assert skipped[0].hint
    with pytest.raises(ValueError, match="not initialized"):
        await stores["shared"].get_all_nodes(_make_ctx("shared"), "people")
