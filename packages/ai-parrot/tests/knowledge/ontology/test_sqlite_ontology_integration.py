"""SQLite backend integration with existing ontology contracts."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import textwrap
from datetime import datetime, timezone
from pathlib import Path

import pytest
from parrot.knowledge.ontology.authorization import AuthorizationChecker
from parrot.knowledge.ontology.contracts import DynamicQuery, create_ontology_graph_store
from parrot.knowledge.ontology.exceptions import (
    QueryDialectMismatch,
    QueryValidationError,
    TraversalPatternUnavailable,
)
from parrot.knowledge.ontology.schema import (
    AuthorizationRule,
    AuthorizationSpec,
    EntityDef,
    MergedOntology,
    RelationDef,
    TenantContext,
    TraversalPattern,
)


def _make_ctx(tenant_id: str) -> TenantContext:
    """Build a minimal local tenant context with an employees/reports_to ontology.

    Args:
        tenant_id: Tenant identifier for the context.

    Returns:
        A tenant context whose ontology declares one entity collection
        (``employees``) and one edge collection (``reports_to``); the
        ``arango_db``/``pgvector_schema`` fields are inert placeholders the
        SQLite backend never reads.
    """
    ontology = MergedOntology(
        name="integration",
        version="1.0",
        entities={"Employee": EntityDef(collection="employees", key_field="slug")},
        relations={
            "reports_to": RelationDef(
                **{"from": "Employee", "to": "Employee"},
                edge_collection="reports_to",
            )
        },
        traversal_patterns={},
        layers=[],
        merge_timestamp=datetime.now(timezone.utc),
    )
    return TenantContext(
        tenant_id=tenant_id,
        arango_db="unused_arango_db",
        pgvector_schema="unused_pg",
        ontology=ontology,
    )


async def _make_store(tmp_path: Path, tenant_id: str = "tenant-alpha"):
    """Create the SQLite store via the public factory and initialize the ontology.

    Args:
        tmp_path: Root directory for the per-tenant SQLite files.
        tenant_id: Tenant to initialize.

    Returns:
        ``(store, ctx)`` with the ``employees`` vertex collection and the
        ``reports_to`` edge collection registered.
    """
    store = create_ontology_graph_store("sqlite", root=tmp_path)
    ctx = _make_ctx(tenant_id)
    await store.initialize_tenant(ctx)
    await store.ensure_collection(ctx, "employees")
    await store.ensure_collection(ctx, "reports_to", edge=True)
    return store, ctx


def test_factory_without_arango(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Proceso aislado bloquea imports graph_store/arango y usa factory SQLite real."""
    script = textwrap.dedent(
        """
        import sys
        import tempfile

        # Simulate a deployment without the Arango stack: any attempt to
        # import the Arango graph store (or the driver itself) fails hard.
        for name in list(sys.modules):
            if name == "arango" or name.startswith("arango."):
                sys.modules.pop(name)
        sys.modules.pop("parrot.knowledge.ontology.graph_store", None)

        class _BlockedImport:
            def find_module(self, name, path=None):
                if name == "arango" or name.startswith("arango."):
                    return self
                if name == "parrot.knowledge.ontology.graph_store":
                    return self
                return None

            def load_module(self, name):
                raise ImportError(f"blocked import in clean process: {name}")

        sys.meta_path.insert(0, _BlockedImport())

        from parrot.knowledge.ontology.contracts import create_ontology_graph_store
        from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore

        with tempfile.TemporaryDirectory() as root:
            store = create_ontology_graph_store("sqlite", root=root)
            assert isinstance(store, SQLiteOntologyGraphStore), type(store)
            assert store.dialect == "sqlite"

        # The factory must not have pulled the Arango store back in.
        assert "parrot.knowledge.ontology.graph_store" not in sys.modules
        assert "arango" not in sys.modules
        print("clean-process-ok")
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, f"clean-process factory failed:\n{result.stdout}\n{result.stderr}"
    assert "clean-process-ok" in result.stdout


@pytest.mark.asyncio
async def test_declared_pattern_with_entities(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ontología mínima local ejecuta plantilla sqlite con binds, documentos y relaciones reales."""
    store, ctx = await _make_store(tmp_path)
    await store.upsert_nodes(
        ctx,
        "employees",
        [
            {"slug": "alice", "name": "Alice", "department": "engineering"},
            {"slug": "bob", "name": "Bob", "department": "engineering"},
            {"slug": "carol", "name": "Carol", "department": "sales"},
        ],
        "slug",
    )
    created = await store.create_edges(
        ctx,
        "reports_to",
        [
            {"_from": "employees/bob", "_to": "employees/alice", "kind": "reports_to"},
            {"_from": "employees/carol", "_to": "employees/alice", "kind": "reports_to"},
        ],
    )
    assert created == 2

    # A declared sqlite pattern runs with collection binds and value binds.
    pattern = TraversalPattern(
        description="employees of one department",
        trigger_intents=["department_members"],
        query_template="FOR d IN employees FILTER d.department == @department RETURN d",
        query_templates={
            "sqlite": (
                "SELECT document FROM documents "
                "WHERE collection = :collection_employees "
                "AND json_extract(document, '$.department') = :department "
                "LIMIT :row_limit"
            )
        },
    )
    rows = await store.execute_pattern(
        ctx,
        pattern,
        {"department": "engineering", "row_limit": 10},
        collection_binds={"@employees": "employees"},
    )
    # A single ``document`` projection is JSON-decoded into the stored body.
    assert sorted(row["slug"] for row in rows) == ["alice", "bob"]
    assert all(row["department"] == "engineering" for row in rows)
    assert all(row["name"] for row in rows)

    # The same pattern with another bind value sees the other department.
    rows = await store.execute_pattern(
        ctx,
        pattern,
        {"department": "sales", "row_limit": 10},
        collection_binds={"employees": "employees"},
    )
    assert [row["slug"] for row in rows] == ["carol"]

    # A raw dynamic query over the edges view returns real relations.
    edge_rows = await store.execute_query(
        ctx,
        DynamicQuery(
            dialect="sqlite",
            text=(
                "SELECT _from, _to, kind FROM edges "
                "WHERE collection = :collection_reports_to AND _to = :manager"
            ),
            bind_vars={"manager": "employees/alice"},
            collection_binds={"reports_to": "reports_to"},
        ),
    )
    assert sorted(row["_from"] for row in edge_rows) == ["employees/bob", "employees/carol"]
    assert all(row["kind"] == "reports_to" for row in edge_rows)

    # The declared relations are traversable through the contract surface.
    assert await store.is_reachable(
        ctx,
        "employees/bob",
        "employees/alice",
        edge_collection="reports_to",
        max_depth=1,
    )
    assert not await store.is_reachable(
        ctx,
        "employees/alice",
        "employees/bob",
        edge_collection="reports_to",
        max_depth=1,
    )


@pytest.mark.asyncio
async def test_authorization_reachability(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AuthorizationChecker conserva OR/default deny con store SQLite y tenants aislados."""
    store, ctx = await _make_store(tmp_path)
    await store.upsert_nodes(
        ctx,
        "employees",
        [
            {"slug": "alice", "name": "Alice", "department": "engineering"},
            {"slug": "bob", "name": "Bob", "department": "engineering"},
            {"slug": "carol", "name": "Carol", "department": "sales"},
        ],
        "slug",
    )
    await store.create_edges(
        ctx,
        "reports_to",
        [{"_from": "employees/bob", "_to": "employees/alice", "kind": "reports_to"}],
    )
    checker = AuthorizationChecker(graph_store=store)

    # OR semantics: the first matching rule short-circuits the rest.
    or_spec = AuthorizationSpec(
        rules=[
            AuthorizationRule(rule="has_role", role="hr_admin"),
            AuthorizationRule(rule="target_is_self"),
        ]
    )
    allowed, reason = await checker.check(
        or_spec,
        {"user_id": "employees/bob", "roles": []},
        {"target": "employees/bob"},
        tenant_id=ctx.tenant_id,
    )
    assert allowed is True and reason is None
    allowed, reason = await checker.check(
        or_spec,
        {"user_id": "employees/carol", "roles": ["hr_admin"]},
        {"target": "employees/bob"},
        tenant_id=ctx.tenant_id,
    )
    assert allowed is True and reason is None

    # Management-chain reachability runs against the real SQLite store:
    # bob reports to alice, so alice manages bob (outbound reports_to).
    chain_spec = AuthorizationSpec(rules=[AuthorizationRule(rule="target_in_management_chain")])
    allowed, reason = await checker.check(
        chain_spec,
        {"user_id": "employees/bob"},
        {"target": "employees/alice"},
        tenant_id=ctx.tenant_id,
    )
    assert allowed is True and reason is None
    allowed, reason = await checker.check(
        chain_spec,
        {"user_id": "employees/alice"},
        {"target": "employees/bob"},
        tenant_id=ctx.tenant_id,
    )
    assert allowed is False and reason == "no authorization rule matched"

    # Default deny: no matching rule denies with the documented reason.
    role_spec = AuthorizationSpec(rules=[AuthorizationRule(rule="has_role", role="hr_admin")])
    allowed, reason = await checker.check(
        role_spec,
        {"user_id": "employees/bob", "roles": ["viewer"]},
        {"target": "employees/alice"},
        tenant_id=ctx.tenant_id,
    )
    assert allowed is False and reason == "no authorization rule matched"

    # Tenant isolation: the same ids in another tenant have no edges, so the
    # management-chain rule cannot leak across tenants.
    other_ctx = _make_ctx("tenant-beta")
    await store.initialize_tenant(other_ctx)
    await store.ensure_collection(other_ctx, "employees")
    await store.ensure_collection(other_ctx, "reports_to", edge=True)
    await store.upsert_nodes(
        other_ctx,
        "employees",
        [
            {"slug": "alice", "name": "Other Alice", "department": "engineering"},
            {"slug": "bob", "name": "Other Bob", "department": "engineering"},
        ],
        "slug",
    )
    allowed, reason = await checker.check(
        chain_spec,
        {"user_id": "employees/bob"},
        {"target": "employees/alice"},
        tenant_id=other_ctx.tenant_id,
    )
    assert allowed is False and reason == "no authorization rule matched"
    # The original tenant still resolves its own chain.
    allowed, reason = await checker.check(
        chain_spec,
        {"user_id": "employees/bob"},
        {"target": "employees/alice"},
        tenant_id=ctx.tenant_id,
    )
    assert allowed is True and reason is None


@pytest.mark.asyncio
async def test_failure_and_recovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Patrón/dialecto erróneo, deadline y cancelación fallan; después una consulta válida funciona."""
    store, ctx = await _make_store(tmp_path)
    await store.upsert_nodes(
        ctx,
        "employees",
        [
            {"slug": f"emp-{index}", "name": f"Employee {index}", "department": "engineering"}
            for index in range(100)
        ],
        "slug",
    )
    valid_query = DynamicQuery(
        dialect="sqlite",
        text="SELECT document FROM documents WHERE collection = :collection_employees LIMIT 1",
        collection_binds={"employees": "employees"},
    )

    # A pattern without a sqlite template fails closed.
    aql_only = TraversalPattern(
        description="aql only",
        query_template="FOR d IN employees RETURN d",
    )
    with pytest.raises(TraversalPatternUnavailable):
        await store.execute_pattern(ctx, aql_only, {})

    # A dialect mismatch is rejected before execution.
    with pytest.raises(QueryDialectMismatch):
        await store.execute_query(ctx, DynamicQuery(dialect="aql", text="FOR d IN employees RETURN d"))

    # A mutation statement never reaches the database.
    with pytest.raises(QueryValidationError):
        await store.execute_query(ctx, DynamicQuery(dialect="sqlite", text="DELETE FROM documents"))

    # The store still answers a valid query after those failures.
    rows = await store.execute_query(ctx, valid_query)
    assert len(rows) == 1
    assert rows[0]["department"] == "engineering"

    # The 2s progress-handler deadline aborts an expensive query.
    monkeypatch.setattr(
        "parrot.knowledge.ontology.sqlite_store._QUERY_TIMEOUT_SECONDS",
        0.001,
    )
    with pytest.raises(QueryValidationError):
        await store.execute_query(
            ctx,
            DynamicQuery(
                dialect="sqlite",
                text=(
                    "SELECT count(*) FROM documents AS a, documents AS b, documents AS c "
                    "WHERE a.collection = :collection_employees"
                ),
                collection_binds={"employees": "employees"},
            ),
        )
    monkeypatch.undo()

    # Recovery: a valid query works after the deadline fired.
    rows = await store.execute_query(ctx, valid_query)
    assert len(rows) == 1
    assert rows[0]["department"] == "engineering"

    # Cancellation propagates instead of being swallowed.
    async def run_query() -> None:
        await store.execute_query(ctx, valid_query)

    task = asyncio.create_task(run_query())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    # And the store is still usable after the cancellation.
    rows = await store.execute_query(ctx, valid_query)
    assert len(rows) == 1
    assert rows[0]["department"] == "engineering"


def test_registered_factory_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Override registrado gana y registro se restaura al terminar el test."""
    from parrot.knowledge.ontology import contracts as _contracts
    from parrot.knowledge.ontology.contracts import register_ontology_backend
    from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore

    sentinel = object()

    def make_sentinel(**options):  # noqa: ANN001, ANN202
        return sentinel

    register_ontology_backend("sqlite", make_sentinel)
    try:
        # The registered override wins over the built-in sqlite path.
        assert create_ontology_graph_store("sqlite", root=tmp_path) is sentinel
    finally:
        # Restore the registry so neighboring tests see the built-in backend.
        _contracts._ONTOLOGY_BACKENDS.pop("sqlite", None)

    # After restoration the built-in factory produces the real SQLite store.
    builtin = create_ontology_graph_store("sqlite", root=tmp_path)
    assert isinstance(builtin, SQLiteOntologyGraphStore)
    assert "sqlite" not in _contracts._ONTOLOGY_BACKENDS
