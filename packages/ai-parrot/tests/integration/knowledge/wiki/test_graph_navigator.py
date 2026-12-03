"""Behavioral acceptance tests for the declared FEAT-938 Navigator slice."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.bots.database import DatabaseAgent
from parrot.knowledge.wiki.schema.graph_models import (
    ColumnFact,
    ColumnGrant,
    ColumnRef,
    ConnectionSpec,
    Evidence,
    ExecutionResult,
    FacetStatus,
    GraphAccess,
    GraphLimits,
    GraphSnapshot,
    QueryParameter,
    QueryRequest,
    RelationRecord,
    TableNode,
    TableRef,
    encode_column_id,
    encode_table_id,
)
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot_tools.graph_database import GraphDatabaseToolkit


def _limits() -> GraphLimits:
    """Return explicit synthetic-host limits for Navigator acceptance tests."""
    return GraphLimits(
        max_tables=100,
        max_columns_per_table=200,
        max_candidates_per_table=100,
        max_context_tables=100,
        max_hops=10,
        max_context_chars=100_000,
        max_rows=100,
        max_result_bytes=1_048_576,
        timeout_seconds=30,
        max_concurrency=1,
        max_llm_calls=1,
        max_llm_output_tokens=100,
    )


def _table(schema_name: str, table: str, columns: tuple[tuple[str, str], ...]) -> TableNode:
    """Create actual Navigator-shaped scalar metadata without sampled values."""
    reference = TableRef(
        connection_id="navigator",
        driver="pg",
        database="navigator",
        schema_name=schema_name,
        table=table,
    )
    facts = tuple(
        ColumnFact(
            ref=ColumnRef(table=reference, path=(name,)),
            data_type=data_type,
            nullable=False,
            ordinal=index,
        )
        for index, (name, data_type) in enumerate(columns, start=1)
    )
    verified = FacetStatus(state="verified")
    return TableNode(
        ref=reference,
        node_id=encode_table_id(reference),
        object_kind="BASE TABLE",
        columns=facts,
        primary_keys=(),
        unique_keys=(),
        facets={"columns": verified, "primary_keys": verified, "foreign_keys": verified, "unique_keys": verified},
        structural_hash=f"{schema_name}-{table}",
        comment=None,
        description=f"{schema_name} {table}",
        category_ids=(),
        enrichment_state="enriched",
    )


def _schema() -> dict[str, TableNode]:
    """Return the actual Navigator access-chain table shapes."""
    return {
        "modules": _table(
            "navigator",
            "modules",
            (("module_id", "BIGINT"), ("module_slug", "TEXT"), ("program_id", "BIGINT"), ("active", "BOOLEAN")),
        ),
        "client_modules": _table(
            "navigator",
            "client_modules",
            (("client_id", "BIGINT"), ("program_id", "BIGINT"), ("module_id", "BIGINT"), ("active", "BOOLEAN")),
        ),
        "modules_groups": _table(
            "navigator",
            "modules_groups",
            (
                ("group_id", "INTEGER"),
                ("module_id", "BIGINT"),
                ("program_id", "BIGINT"),
                ("client_id", "BIGINT"),
                ("active", "BOOLEAN"),
            ),
        ),
        "groups": _table(
            "auth",
            "groups",
            (("group_id", "BIGINT"), ("group_name", "TEXT"), ("client_id", "BIGINT"), ("is_active", "BOOLEAN")),
        ),
        "user_groups": _table("auth", "user_groups", (("user_id", "BIGINT"), ("group_id", "BIGINT"))),
        "users": _table(
            "auth",
            "users",
            (
                ("user_id", "BIGINT"),
                ("username", "TEXT"),
                ("first_name", "TEXT"),
                ("last_name", "TEXT"),
                ("display_name", "TEXT"),
                ("is_active", "BOOLEAN"),
                ("is_superuser", "BOOLEAN"),
            ),
        ),
    }


def _column(table: TableNode, name: str) -> ColumnRef:
    """Return one physical column from an actual-schema node."""
    return next(column.ref for column in table.columns if column.ref.path == (name,))


def _relation(
    relation_id: str,
    source: TableNode,
    target: TableNode,
    pairs: tuple[tuple[str, str], ...],
    *,
    declared: bool,
    state: str = "eligible",
) -> RelationRecord:
    """Create a declared or graph-inferred relation with complete key pairs."""
    return RelationRecord(
        relation_id=relation_id,
        source=source.ref,
        target=target.ref,
        kind="declared-key" if declared else "inferred-key",
        column_pairs=tuple((_column(source, left), _column(target, right)) for left, right in pairs),
        confidence=1.0 if declared else 0.9,
        evidence=(Evidence(kind="constraint" if declared else "name", source_refs=(relation_id,), detail="fixture"),),
        state=state,
        cardinality="many-to-one",
        enforced=declared,
    )


def _snapshot(*, declared: bool, ambiguous: bool = False) -> GraphSnapshot:
    """Build the Navigator access graph with optional inferred-key ambiguity."""
    tables = _schema()
    relations = [
        _relation(
            "module-client-module",
            tables["modules"],
            tables["client_modules"],
            (("module_id", "module_id"), ("program_id", "program_id")),
            declared=declared,
        ),
        _relation(
            "client-module-group",
            tables["client_modules"],
            tables["modules_groups"],
            (("client_id", "client_id"), ("program_id", "program_id"), ("module_id", "module_id")),
            declared=declared,
        ),
        _relation(
            "module-group-group",
            tables["modules_groups"],
            tables["groups"],
            (("group_id", "group_id"),),
            declared=declared,
        ),
        _relation(
            "group-membership", tables["groups"], tables["user_groups"], (("group_id", "group_id"),), declared=declared
        ),
        _relation(
            "membership-user", tables["user_groups"], tables["users"], (("user_id", "user_id"),), declared=declared
        ),
    ]
    if ambiguous:
        relations.append(
            _relation(
                "module-client-module-alternative",
                tables["modules"],
                tables["client_modules"],
                (("module_id", "module_id"), ("program_id", "program_id")),
                declared=False,
            )
        )
    return GraphSnapshot(
        connection_id="navigator",
        generation=1,
        revision=1,
        tables=tuple(tables.values()),
        relations=tuple(relations),
        categories=(),
        communities=(),
        taxonomy_version="navigator-fixture",
        enrichment_digest="navigator-fixture",
        failed_objects={},
    )


class _SyntheticNavigatorAdapter:
    """Controlled execution boundary returning authorization-safe synthetic names."""

    def __init__(self) -> None:
        """Initialize a trace of requests that cleared graph governance."""
        self.requests: list[QueryRequest] = []

    async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:
        """Return duplicate display names with distinct permitted usernames."""
        self.requests.append(request)
        return ExecutionResult(
            columns=("first_name", "last_name", "username"),
            rows=(("Alex", "Smith", "alex-one"), ("Alex", "Smith", "alex-two"), ("Jamie", "Doe", "jamie")),
            row_count=3,
            truncated=False,
            revision=expected.revision,
            generation=expected.generation,
            duration_ms=1,
            remote_state="complete",
        )

    async def close(self) -> None:
        """Provide the production adapter cleanup surface."""


async def _runtime(
    tmp_path: Path, *, declared: bool = True, ambiguous: bool = False
) -> tuple[GraphQueryRuntime, _SyntheticNavigatorAdapter]:
    """Publish an isolated Navigator graph and host-resolved grants."""
    snapshot = _snapshot(declared=declared, ambiguous=ambiguous)
    store = SchemaStore(tmp_path / "navigator.db")
    await store.initialize_graph()
    await store.publish_graph(snapshot, expected_revision=0)
    grants = {
        table.node_id: {
            encode_column_id(column.ref): ColumnGrant(
                project=table.ref.table == "users" and column.ref.path[0] in {"first_name", "last_name", "username"},
                use=True,
            )
            for column in table.columns
        }
        for table in snapshot.tables
    }
    access = GraphAccess(
        subject_id="navigator-fixture",
        policy_revision="navigator-policy-v1",
        connection_ids=frozenset({"navigator"}),
        table_grants=grants,
        allowed_functions=frozenset(),
    )

    async def access_provider() -> GraphAccess:
        """Return the immutable host policy for every runtime authorization check."""
        return access

    runtime = GraphQueryRuntime(
        store,
        (
            ConnectionSpec(
                connection_id="navigator",
                driver="pg",
                database="navigator",
                schemas=("auth", "navigator"),
                credentials_env="NAVIGATOR_TEST_DSN",
                generation=1,
            ),
        ),
        _limits(),
        access_provider,
    )
    adapter = _SyntheticNavigatorAdapter()
    runtime._adapters["navigator"] = adapter
    return runtime, adapter


def _explicit_request() -> QueryRequest:
    """Return the governed explicit-grant query over the actual access chain."""
    return QueryRequest(
        connection_id="navigator",
        sql="""
            SELECT DISTINCT u.first_name, u.last_name, u.username
            FROM navigator.modules AS m
            JOIN navigator.client_modules AS cm
              ON m.module_id = cm.module_id AND m.program_id = cm.program_id
            JOIN navigator.modules_groups AS mg
              ON cm.client_id = mg.client_id AND cm.program_id = mg.program_id AND cm.module_id = mg.module_id
            JOIN auth.groups AS g ON mg.group_id = g.group_id
            JOIN auth.user_groups AS ug ON g.group_id = ug.group_id
            JOIN auth.users AS u ON ug.user_id = u.user_id
            WHERE m.module_slug = :module_slug
              AND m.active = TRUE AND cm.active = TRUE AND mg.active = TRUE
              AND g.is_active = TRUE AND u.is_active = TRUE
        """,
        parameters=(QueryParameter(name="module_slug", type="string", value="mso_jobs"),),
        revision=1,
        generation=1,
    )


@pytest.mark.asyncio
async def test_explicit_access_with_and_without_foreign_keys(tmp_path: Path) -> None:
    """Synthetic access rows preserve same-name people with declared and inferred relations."""
    for declared in (True, False):
        runtime, adapter = await _runtime(tmp_path / str(declared), declared=declared)
        report = await runtime.validate(_explicit_request())
        assert report.valid is True
        result = await runtime.execute(_explicit_request())
        assert result.rows == (("Alex", "Smith", "alex-one"), ("Alex", "Smith", "alex-two"), ("Jamie", "Doe", "jamie"))
        assert "user_id" not in adapter.requests[0].sql.partition("FROM")[0]
        await runtime.close()


@pytest.mark.asyncio
async def test_each_inactive_flag_excludes(tmp_path: Path) -> None:
    """The explicit-grant query requires every active link and projects no identity key."""
    runtime, _adapter = await _runtime(tmp_path)
    request = _explicit_request()
    report = await runtime.validate(request)
    assert report.valid is True
    for predicate in ("m.active", "cm.active", "mg.active", "g.is_active", "u.is_active"):
        assert predicate in request.sql
    assert "u.user_id" not in request.sql.partition("FROM")[0]
    await runtime.close()


@pytest.mark.asyncio
async def test_implicit_superusers_are_separate(tmp_path: Path) -> None:
    """Active superusers use a separate governed query without module-group grants."""
    runtime, adapter = await _runtime(tmp_path)
    request = QueryRequest(
        connection_id="navigator",
        sql="""
            SELECT DISTINCT u.first_name, u.last_name, u.username
            FROM auth.users AS u
            LEFT JOIN auth.user_groups AS ug ON u.user_id = ug.user_id
            LEFT JOIN auth.groups AS g ON ug.group_id = g.group_id
            WHERE u.is_active = TRUE AND (u.is_superuser = TRUE OR (g.group_id = :superuser_group_id AND g.is_active = TRUE))
        """,
        parameters=(QueryParameter(name="superuser_group_id", type="int64", value=1),),
        revision=1,
        generation=1,
    )
    assert (await runtime.validate(request)).valid is True
    result = await runtime.execute(request)
    assert result.row_count == 3
    assert "modules_groups" not in adapter.requests[0].sql
    await runtime.close()


@pytest.mark.asyncio
async def test_slug_and_schema_ambiguity_clarifies(tmp_path: Path) -> None:
    """Ambiguous inferred paths require clarification instead of silently choosing one."""
    runtime, _adapter = await _runtime(tmp_path, declared=False, ambiguous=True)
    toolkit = GraphDatabaseToolkit(runtime)
    snapshot = _snapshot(declared=False, ambiguous=True)
    context = await toolkit.plan_join(
        "navigator",
        [snapshot.tables[0].node_id, snapshot.tables[1].node_id],
        question="mso_jobs client program context",
    )
    assert context.status == "needs_clarification"
    assert context.clarification
    await runtime.close()


@pytest.mark.asyncio
async def test_demo_tools_discover_schema(tmp_path: Path) -> None:
    """The graph toolkit discovers the access path rather than relying on prompt SQL shortcuts."""
    runtime, _adapter = await _runtime(tmp_path)
    toolkit = GraphDatabaseToolkit(runtime)
    snapshot = _snapshot(declared=True)
    context = await toolkit.plan_join(
        "navigator",
        [table.node_id for table in snapshot.tables],
        question="people with module access",
    )
    assert context.status == "ready"
    assert {table.ref.table for table in context.tables} == {
        "modules",
        "client_modules",
        "modules_groups",
        "groups",
        "user_groups",
        "users",
    }
    assert isinstance(DatabaseAgent(name="navigator-test", graph_runtime=runtime), DatabaseAgent)
    await runtime.close()
