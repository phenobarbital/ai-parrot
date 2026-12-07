"""Behavioral acceptance tests for explicit graph build and governed execution."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlglot import exp, parse_one

from parrot.knowledge.wiki.schema.graph_adapters import BigQueryGraphAdapter, PgGraphAdapter
from parrot.knowledge.wiki.schema.graph_models import (
    CatalogScan,
    CategoryRecord,
    ColumnFact,
    ColumnGrant,
    ColumnRef,
    ConnectionSpec,
    Evidence,
    ExecutionResult,
    FacetStatus,
    GraphAccess,
    GraphError,
    GraphLimits,
    GraphSnapshot,
    QueryParameter,
    QueryRequest,
    RelationRecord,
    RetrievalRequest,
    SamplePolicy,
    TableNode,
    TableRef,
    encode_column_id,
    encode_table_id,
)
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime
from parrot.knowledge.wiki.schema.graph_service import DatabaseGraphService
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.store import WikiPageRecord

def _limits(**overrides: int) -> GraphLimits:
    """Return small explicit host-owned budgets."""
    values = {
        "max_tables": 20,
        "max_columns_per_table": 20,
        "max_candidates_per_table": 10,
        "max_context_tables": 10,
        "max_hops": 3,
        "max_context_chars": 20_000,
        "max_rows": 10,
        "max_result_bytes": 10_000,
        "timeout_seconds": 5,
        "max_concurrency": 1,
        "max_llm_calls": 1,
        "max_llm_output_tokens": 100,
    }
    values.update(overrides)
    return GraphLimits(**values)


def _connection() -> ConnectionSpec:
    """Return one PostgreSQL connection without embedding credentials."""
    return ConnectionSpec(
        connection_id="warehouse",
        driver="pg",
        database="analytics",
        schemas=("public",),
        credentials_env="TEST_GRAPH_DSN",
        generation=1,
    )


def _table(name: str, columns: tuple[str, ...], *, structural_hash: str | None = None) -> TableNode:
    """Build checked scalar metadata with canonical identities."""
    reference = TableRef(
        connection_id="warehouse",
        driver="pg",
        database="analytics",
        schema_name="public",
        table=name,
    )
    facts = tuple(
        ColumnFact(
            ref=ColumnRef(table=reference, path=(column,)),
            data_type="BIGINT" if column.endswith("id") else "TEXT",
            nullable=False,
            ordinal=index,
        )
        for index, column in enumerate(columns, start=1)
    )
    return TableNode(
        ref=reference,
        node_id=encode_table_id(reference),
        object_kind="BASE TABLE",
        columns=facts,
        primary_keys=(facts[0].ref,),
        unique_keys=((facts[0].ref,),),
        facets={
            "columns": FacetStatus(state="verified"),
            "primary_keys": FacetStatus(state="verified"),
            "foreign_keys": FacetStatus(state="verified"),
            "unique_keys": FacetStatus(state="verified"),
        },
        structural_hash=structural_hash or f"hash-{name}",
        comment=None,
        description=name,
        category_ids=(),
        enrichment_state="enriched",
    )


def _relation(
    source: TableNode,
    target: TableNode,
    pairs: tuple[tuple[str, str], ...],
    *,
    relation_id: str = "orders-customers",
    kind: str = "declared-key",
    evidence_kind: str = "constraint",
) -> RelationRecord:
    """Build a complete ordered join relation."""
    source_columns = {column.ref.path[0]: column.ref for column in source.columns}
    target_columns = {column.ref.path[0]: column.ref for column in target.columns}
    return RelationRecord(
        relation_id=relation_id,
        source=source.ref,
        target=target.ref,
        kind=kind,
        column_pairs=tuple((source_columns[left], target_columns[right]) for left, right in pairs),
        confidence=1.0,
        evidence=(Evidence(kind=evidence_kind, source_refs=(), detail="catalog relation"),),
        state="eligible",
        cardinality="many-to-one",
        enforced=True,
    )


def _scan(
    tables: tuple[TableNode, ...],
    relations: tuple[RelationRecord, ...] = (),
    *,
    complete: tuple[str, ...] = ("public",),
    failures: dict[str, str] | None = None,
) -> CatalogScan:
    """Return validated adapter output."""
    return CatalogScan(
        connection_id="warehouse",
        generation=1,
        tables=tables,
        relations=relations,
        enumerated_schemas=("public",),
        complete_schemas=complete,
        failures=failures or {},
    )


def _snapshot(
    tables: tuple[TableNode, ...],
    relations: tuple[RelationRecord, ...] = (),
    *,
    revision: int = 1,
    failures: dict[str, str] | None = None,
) -> GraphSnapshot:
    """Return one coherent graph revision."""
    return GraphSnapshot(
        connection_id="warehouse",
        generation=1,
        revision=revision,
        tables=tables,
        relations=relations,
        categories=(),
        communities=(),
        taxonomy_version="taxonomy-v1",
        enrichment_digest=f"digest-{revision}",
        failed_objects=failures or {},
    )


def _access(
    tables: tuple[TableNode, ...],
    *,
    policy_revision: str = "policy-v1",
    subject_id: str = "user-1",
    project: set[tuple[str, str]] | None = None,
    sample: set[tuple[str, str]] | None = None,
    functions: frozenset[str] = frozenset(),
) -> GraphAccess:
    """Grant exact columns, optionally withholding projection or sampling rights."""
    project = (
        project
        if project is not None
        else {(table.ref.table, column.ref.path[0]) for table in tables for column in table.columns}
    )
    sample = sample or set()
    grants = {
        table.node_id: {
            encode_column_id(column.ref): ColumnGrant(
                project=(table.ref.table, column.ref.path[0]) in project,
                use=True,
                sample=(table.ref.table, column.ref.path[0]) in sample,
            )
            for column in table.columns
        }
        for table in tables
    }
    return GraphAccess(
        subject_id=subject_id,
        policy_revision=policy_revision,
        connection_ids=frozenset({"warehouse"}),
        table_grants=grants,
        allowed_functions=functions,
    )


def _sample_policy(*columns: ColumnRef, enabled: bool = False) -> SamplePolicy:
    """Return an explicit bounded host sampling policy."""
    return SamplePolicy(enabled=enabled, columns=columns, max_rows=2, max_bytes=100)


class _Enricher:
    """Deterministic enrichment double that records actual invocations."""

    def __init__(self) -> None:
        self.taxonomy = SimpleNamespace(version="taxonomy-v1")
        self.calls = 0
        self.client = None
        self.model = None

    async def enrich(
        self,
        candidate: GraphSnapshot,
        previous: GraphSnapshot | None,
        *,
        samples: dict[str, list[dict[str, Any]]] | None = None,
    ) -> GraphSnapshot:
        """Return a validated candidate while preserving the requested revision."""
        self.calls += 1
        return candidate.model_copy(update={"enrichment_digest": f"enriched-{self.calls}"})


class _BuildAdapter:
    """Catalog adapter double with explicit scans and sampling enforcement."""

    def __init__(self, scans: list[CatalogScan]) -> None:
        self.scans = scans
        self.scan_calls = 0
        self.sample_calls = 0
        self.closed = 0

    async def scan(self, targets: tuple[TableRef, ...] | None = None) -> CatalogScan:
        """Return the next declared scan."""
        result = self.scans[min(self.scan_calls, len(self.scans) - 1)]
        self.scan_calls += 1
        return result

    async def sample(
        self,
        snapshot: GraphSnapshot,
        policy: SamplePolicy,
        access: GraphAccess,
    ) -> dict[str, list[dict[str, Any]]]:
        """Model the production project-plus-sample authorization rule."""
        self.sample_calls += 1
        for reference in policy.columns:
            grant = access.table_grants.get(encode_table_id(reference.table), {}).get(encode_column_id(reference))
            if grant is None or not grant.project or not grant.sample:
                raise GraphError("sampling_denied", "Sampling is not authorized.")
        return {}

    async def close(self) -> None:
        """Record ownership closure."""
        self.closed += 1


class _ExecutionAdapter:
    """Execution double that can hold one in-flight request."""

    def __init__(self) -> None:
        self.calls = 0
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.block = False

    async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:
        """Return bounded rows after an optional deterministic barrier."""
        self.calls += 1
        self.started.set()
        if self.block:
            await self.release.wait()
        return ExecutionResult(
            columns=("id",),
            rows=((1,),),
            row_count=1,
            truncated=False,
            revision=expected.revision,
            generation=expected.generation,
            duration_ms=1,
            remote_state="complete",
        )

    async def close(self) -> None:
        """Release no external resource in the test double."""


@pytest.fixture
def store(tmp_path: Path) -> SchemaStore:
    """Return an isolated authoritative graph store."""
    return SchemaStore(tmp_path / "schema.db")


async def _publish(store: SchemaStore, snapshot: GraphSnapshot) -> None:
    """Publish a graph through the real SQLite CAS boundary."""
    await store.initialize_graph()
    await store.publish_graph(snapshot, expected_revision=snapshot.revision - 1)


async def test_refresh_partial_failure_and_idempotence(store: SchemaStore) -> None:
    """Failed scans preserve facts; identical refresh leaves revision and LLM calls unchanged."""
    alpha = _table("alpha", ("id", "name"))
    changed_alpha = _table("alpha", ("id", "name"), structural_hash="changed-alpha")
    beta = _table("beta", ("id",))
    authored = _relation(alpha, beta, (("id", "id"),), relation_id="human-link", evidence_kind="human")
    adapter = _BuildAdapter(
        [
            _scan((alpha, beta), (authored,)),
            _scan((changed_alpha,), complete=(), failures={beta.node_id: "catalog_read_failed"}),
            _scan((changed_alpha,), complete=(), failures={beta.node_id: "catalog_read_failed"}),
        ]
    )
    enricher = _Enricher()
    service = DatabaseGraphService(store, (_connection(),), _limits(), enricher)  # type: ignore[arg-type]
    service._adapters["warehouse"] = adapter  # type: ignore[assignment]
    access = _access((alpha, beta))

    first = await service.build("warehouse", sample_policy=_sample_policy(), access=access)
    second = await service.refresh("warehouse", sample_policy=_sample_policy(), access=access)
    third = await service.refresh("warehouse", sample_policy=_sample_policy(), access=access)

    assert (first.new_revision, second.new_revision, third.new_revision) == (1, 2, 2)
    assert enricher.calls == 2
    current = await store.read_graph("warehouse")
    assert {table.node_id for table in current.tables} == {alpha.node_id, beta.node_id}
    assert tuple(relation.relation_id for relation in current.relations) == ("human-link",)
    assert current.failed_objects[beta.node_id] == "catalog_read_failed"


async def test_service_passes_the_declared_legacy_origin(store: SchemaStore) -> None:
    """A connection's declared legacy origin reaches the first publication guard."""
    table = _table("orders", ("id",))
    await store.initialize_graph()
    await store.upsert_pages(
        [
            WikiPageRecord(
                concept_id="table:legacy_alias/public.orders", category="table", source_id="schema:legacy_alias"
            )
        ]
    )
    connection = _connection().model_copy(update={"legacy_origin": "legacy_alias"})
    service = DatabaseGraphService(store, (connection,), _limits(), _Enricher())  # type: ignore[arg-type]
    service._adapters["warehouse"] = _BuildAdapter([_scan((table,))])  # type: ignore[assignment]

    with pytest.raises(GraphError) as caught:
        await service.build("warehouse", sample_policy=_sample_policy(), access=_access((table,)))
    assert caught.value.code == "migration_required"


async def test_sampling_is_refused_before_any_io(store: SchemaStore) -> None:
    """A disabled policy builds; an enabled one is refused, even with full grants, before any scan or sample."""
    table = _table("orders", ("id", "customer_id"))
    adapter = _BuildAdapter([_scan((table,))])
    service = DatabaseGraphService(store, (_connection(),), _limits(), _Enricher())  # type: ignore[arg-type]
    service._adapters["warehouse"] = adapter  # type: ignore[assignment]

    await service.build("warehouse", sample_policy=_sample_policy(), access=_access((table,)))
    scans = adapter.scan_calls
    policy = _sample_policy(table.columns[1].ref, enabled=True)
    granted = _access((table,), sample={("orders", "customer_id")})

    with pytest.raises(GraphError, match="Sampling") as built:
        await service.build("warehouse", sample_policy=policy, access=granted)
    assert built.value.code == "sampling_denied"
    with pytest.raises(GraphError, match="Sampling") as refreshed:
        await service.refresh("warehouse", sample_policy=policy, access=granted)
    assert refreshed.value.code == "sampling_denied"
    assert (adapter.scan_calls, adapter.sample_calls) == (scans, 0)
    assert (await store.read_graph("warehouse")).revision == 1

    with pytest.raises(GraphError) as anonymous:
        await service.build(
            "warehouse",
            sample_policy=_sample_policy(),
            access=_access((table,)).model_copy(update={"connection_ids": frozenset()}),
        )
    assert anonymous.value.code == "access_denied"


async def test_ast_and_lineage_attacks_deny(store: SchemaStore) -> None:
    """Commands, set operations, UDFs, hidden outputs, and cross-db sources cannot execute."""
    orders = _table("orders", ("id", "customer_id"))
    await _publish(store, _snapshot((orders,)))
    projected = {("orders", "customer_id")}
    access = _access((orders,), project=projected)
    runtime = GraphQueryRuntime(store, (_connection(),), _limits(), lambda: _return(access))

    attacks = (
        "DELETE FROM public.orders",
        "SELECT customer_id FROM public.orders UNION SELECT customer_id FROM public.orders",
        "SELECT mystery(customer_id) FROM public.orders",
        "SELECT id FROM public.orders",
        "SELECT customer_id FROM other.public.orders",
    )
    for sql in attacks:
        report = await runtime.validate(_request(sql))
        assert not report.valid, sql
    star = await runtime.validate(_request("SELECT * FROM public.orders"))
    whole_row = await runtime.validate(_request("SELECT orders FROM public.orders"))
    assert star.valid
    assert star.output_columns == ("customer_id",)
    assert tuple(reference.path for reference in star.references) == (("customer_id",),)
    assert (whole_row.valid, whole_row.code) == (False, "unresolved_lineage")
    parameterized = await runtime.validate(
        QueryRequest(
            connection_id="warehouse",
            sql="SELECT customer_id FROM public.orders WHERE customer_id = :customer_id",
            parameters=(QueryParameter(name="customer_id", type="int64", value=7),),
            revision=1,
            generation=1,
        )
    )
    assert parameterized.valid
    assert ":customer_id" in parameterized.normalized_sql
    assert runtime._adapters == {}


async def test_reauthorization_and_schema_drift(store: SchemaStore) -> None:
    """Changed policy and graph revision discard adapter output before release."""
    orders = _table("orders", ("id", "customer_id"))
    await _publish(store, _snapshot((orders,)))
    allowed = _access((orders,))
    changed_policy = _access((orders,), policy_revision="policy-v2")
    accesses = [allowed, allowed, changed_policy]

    async def provider() -> GraphAccess:
        return accesses.pop(0)

    runtime = GraphQueryRuntime(store, (_connection(),), _limits(), provider)
    runtime._adapters["warehouse"] = _ExecutionAdapter()  # type: ignore[assignment]
    with pytest.raises(GraphError) as changed:
        await runtime.execute(_request("SELECT id FROM public.orders"))
    assert changed.value.code == "stale_context"

    class _DriftingAdapter(_ExecutionAdapter):
        async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:
            result = await super().execute(request, expected)
            await store.publish_graph(
                expected.model_copy(update={"revision": 2, "enrichment_digest": "drift"}), expected_revision=1
            )
            return result

    runtime = GraphQueryRuntime(store, (_connection(),), _limits(), lambda: _return(allowed))
    runtime._adapters["warehouse"] = _DriftingAdapter()  # type: ignore[assignment]
    with pytest.raises(GraphError) as drift:
        await runtime.execute(_request("SELECT id FROM public.orders"))
    assert drift.value.code in {"schema_changed", "stale_context"}


async def test_each_join_needs_evidence(store: SchemaStore) -> None:
    """Category-only and composite-partial joins deny; complete evidenced pairs pass."""
    orders = _table("orders", ("id", "customer_id", "tenant_id"))
    customers = _table("customers", ("id", "tenant_id"))
    relation = _relation(orders, customers, (("customer_id", "id"), ("tenant_id", "tenant_id")))
    snapshot = _snapshot((orders, customers), (relation,))
    await _publish(store, snapshot)
    access = _access(snapshot.tables)
    runtime = GraphQueryRuntime(store, (_connection(),), _limits(), lambda: _return(access))

    partial = await runtime.validate(
        _request("SELECT o.id FROM public.orders o JOIN public.customers c ON o.customer_id = c.id")
    )
    complete = await runtime.validate(
        _request(
            "SELECT o.id FROM public.orders o JOIN public.customers c "
            "ON o.customer_id = c.id AND o.tenant_id = c.tenant_id"
        )
    )
    assert (partial.valid, partial.code) == (False, "join_unverified")
    assert complete.valid


async def test_capacity_and_unknown_job(store: SchemaStore) -> None:
    """Capacity rejects immediately and cancellation of one request never releases another."""
    orders = _table("orders", ("id",))
    await _publish(store, _snapshot((orders,)))
    access = _access((orders,))
    runtime = GraphQueryRuntime(store, (_connection(),), _limits(max_concurrency=1), lambda: _return(access))
    adapter = _ExecutionAdapter()
    adapter.block = True
    runtime._adapters["warehouse"] = adapter  # type: ignore[assignment]
    first = asyncio.create_task(runtime.execute(_request("SELECT id FROM public.orders")))
    await adapter.started.wait()

    with pytest.raises(GraphError) as capacity:
        await runtime.execute(_request("SELECT id FROM public.orders"))
    assert capacity.value.code == "capacity_exceeded"
    adapter.release.set()
    assert (await first).rows == ((1,),)


async def test_cancelled_execution_releases_capacity(store: SchemaStore) -> None:
    """Cancelling an in-flight execution frees its capacity slot for the next request."""
    orders = _table("orders", ("id",))
    await _publish(store, _snapshot((orders,)))
    access = _access((orders,))
    runtime = GraphQueryRuntime(store, (_connection(),), _limits(max_concurrency=1), lambda: _return(access))
    adapter = _ExecutionAdapter()
    adapter.block = True
    runtime._adapters["warehouse"] = adapter  # type: ignore[assignment]
    task = asyncio.create_task(runtime.execute(_request("SELECT id FROM public.orders")))
    await adapter.started.wait()
    assert runtime._active["warehouse"] == 1

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert runtime._active["warehouse"] == 0

    adapter.block = False
    assert (await runtime.execute(_request("SELECT id FROM public.orders"))).rows == ((1,),)
    assert adapter.calls == 2


async def _return(access: GraphAccess) -> GraphAccess:
    """Return authorization through the required async provider contract."""
    return access


def _request(sql: str) -> QueryRequest:
    """Bind untrusted SQL to the current snapshot generation and revision."""
    return QueryRequest(connection_id="warehouse", sql=sql, revision=1, generation=1)


def _pg_runtime(
    store: SchemaStore, access: GraphAccess, monkeypatch: pytest.MonkeyPatch
) -> tuple[GraphQueryRuntime, list[str]]:
    """Use the real PostgreSQL adapter and fake only its remote session."""
    monkeypatch.setenv("TEST_GRAPH_DSN", "postgresql://test")
    sent: list[str] = []

    async def session(self: PgGraphAdapter, sql: str, values: Any, tables: Any) -> tuple[Any, ...]:
        sent.append(sql)
        return ("id",), ((1,),), False

    monkeypatch.setattr(PgGraphAdapter, "_execute_session", session)
    return GraphQueryRuntime(store, (_connection(),), _limits(), lambda: _return(access)), sent


async def _governed(store: SchemaStore) -> tuple[TableNode, ...]:
    """Publish orders, customers and an unrelated vault with one declared relation."""
    orders = _table("orders", ("id", "customer_id", "tenant_id", "secret"))
    customers = _table("customers", ("id", "tenant_id"))
    vault = _table("vault", ("id",))
    relation = _relation(orders, customers, (("customer_id", "id"),))
    await _publish(store, _snapshot((orders, customers, vault), (relation,)))
    return orders, customers, vault


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id FROM public.orders WHERE (SELECT o2.secret FROM public.orders o2 LIMIT 1) > 's'",
        "SELECT id FROM public.orders WHERE 's3cr3t' IN (SELECT o2.secret FROM public.orders o2)",
        "SELECT id FROM public.orders ORDER BY (SELECT o2.secret FROM public.orders o2 LIMIT 1)",
        "SELECT count(*) FROM (SELECT DISTINCT secret FROM public.orders) t",
        "WITH c AS (SELECT DISTINCT secret, tenant_id FROM public.orders) SELECT tenant_id FROM c",
        "SELECT o.id FROM public.orders o JOIN public.customers c ON o.customer_id = c.id OR 1 = 1",
        "SELECT o.id FROM public.orders o JOIN public.customers c ON NOT (o.customer_id = c.id)",
        "SELECT o.id FROM public.orders o JOIN public.customers c ON o.customer_id = c.id "
        "JOIN public.customers c2 ON o.customer_id = c.id",
        "SELECT o.id FROM public.orders o JOIN public.vault c ON o.customer_id = c.id "
        "WHERE o.id IN (SELECT c.id FROM public.customers c)",
        "SELECT o.id FROM public.orders o JOIN public.customers c USING (id)",
        "SELECT id FROM public.orders WHERE id IN (SELECT id FROM public.vault)",
        "SELECT id FROM public.orders WHERE id = ANY (SELECT id FROM public.vault)",
        "WITH c AS (SELECT max(id) AS id FROM public.customers) "
        "SELECT o.id FROM public.orders o JOIN c ON o.customer_id = c.id",
        "SELECT * FROM public.orders o, public.orders o",
        "SELECT generate_series(1, 100000000) FROM public.orders",
        "SELECT U&'\\0061' FROM public.orders",
        "SELECT random() FROM public.orders",
        "SELECT id, count(*) OVER (ORDER BY secret) FROM public.orders",
        "SELECT CAST(secret AS TEXT) FROM public.orders",
        "SELECT o.id FROM public.orders o WHERE EXISTS "
        "(SELECT 1 FROM public.customers c WHERE c.id = o.customer_id)",
        "DROP TABLE public.orders",
        "SHOW search_path",
        "SELECT id FROM public.orders TABLESAMPLE SYSTEM (10)",
        "SELECT id FROM public.orders TABLESAMPLE BERNOULLI (5) REPEATABLE (1)",
        "SELECT id FROM public.orders FOR SYSTEM_TIME AS OF '2024-01-01'",
        "SELECT id FROM ONLY public.orders",
        "SELECT t.id FROM (SELECT id FROM public.orders) AS t TABLESAMPLE SYSTEM (10)",
    ],
)
async def test_review_attacks_never_reach_the_engine(
    store: SchemaStore, monkeypatch: pytest.MonkeyPatch, sql: str
) -> None:
    """Hidden-column reads, weak joins and unchecked functions are denied with a sanitized code."""
    tables = await _governed(store)
    secret = encode_column_id(tables[0].columns[3].ref)
    grants = _access(tables, functions=frozenset({"count", "max", "generate_series"}))
    table_grants = {key: dict(value) for key, value in grants.table_grants.items()}
    del table_grants[tables[0].node_id][secret]
    access = grants.model_copy(update={"table_grants": table_grants})
    runtime, sent = _pg_runtime(store, access, monkeypatch)

    with pytest.raises(GraphError):
        await runtime.execute(_request(sql))
    assert sent == []


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT o.id FROM public.orders o JOIN public.customers c ON o.customer_id = c.id AND c.id > 0",
        "WITH c AS (SELECT id FROM public.customers) "
        "SELECT o.id FROM public.orders o LEFT JOIN c ON (o.customer_id = c.id)",
        "SELECT t.id FROM (SELECT id FROM public.orders WHERE tenant_id > 0) t ORDER BY t.id",
        "SELECT count(*) AS total, (SELECT max(id) FROM public.vault) AS top FROM public.orders",
        "SELECT CASE WHEN id > 1 THEN 1 ELSE 0 END AS flag, random() AS r FROM public.orders",
    ],
)
async def test_governed_queries_still_run(store: SchemaStore, monkeypatch: pytest.MonkeyPatch, sql: str) -> None:
    """Ordinary evidenced joins, CTEs, derived tables and allowed functions execute."""
    tables = await _governed(store)
    access = _access(tables, functions=frozenset({"count", "max", "random"}))
    runtime, sent = _pg_runtime(store, access, monkeypatch)

    assert (await runtime.execute(_request(sql))).rows == ((1,),)
    assert len(sent) == 1


async def test_cte_in_another_scope_does_not_mask_a_real_table(
    store: SchemaStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A CTE name visible only in a derived table does not hide an unqualified real table elsewhere."""
    tables = await _governed(store)
    runtime, sent = _pg_runtime(store, _access(tables, functions=frozenset({"count"})), monkeypatch)
    sql = (
        "SELECT (SELECT count(*) FROM vault) AS n, x.id "
        "FROM (WITH vault AS (SELECT id FROM public.orders) SELECT id FROM vault) AS x"
    )

    report = await runtime.validate(_request(sql))

    assert (report.valid, report.code) == (False, "unsupported_source")
    with pytest.raises(GraphError):
        await runtime.execute(_request(sql))
    assert sent == []


async def test_bigquery_table_modifiers_are_denied(store: SchemaStore, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sampling and time travel are outside the BigQuery subset and never reach the transport."""
    runtime, transport = await _bigquery_runtime(store, monkeypatch)
    for sql in (
        "SELECT a FROM ds.pub TABLESAMPLE SYSTEM (10 PERCENT)",
        "SELECT a FROM ds.pub FOR SYSTEM_TIME AS OF TIMESTAMP '2024-01-01'",
    ):
        report = await runtime.validate(_request(sql))
        assert report.code == "unsupported_sql"
    assert transport.queries == []


async def test_bigquery_qualified_table_named_like_a_cte_is_catalog_qualified(
    store: SchemaStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A schema-qualified table is physical even when a CTE has the same name."""
    runtime, _transport = await _bigquery_runtime(store, monkeypatch)

    report = await runtime.validate(_request("WITH pub AS (SELECT a FROM ds.pub) SELECT a FROM ds.pub"))

    assert (report.valid, report.code) == (True, "ok")


async def test_revoked_star_column_and_user_type_deny(store: SchemaStore, monkeypatch: pytest.MonkeyPatch) -> None:
    """A grant revoked during execution discards the wider result; unknown column types deny."""
    tables = await _governed(store)
    full = _access(tables)
    narrow = _access(tables, project={("orders", "id")})
    accesses = [full, full, narrow]
    runtime, _sent = _pg_runtime(store, full, monkeypatch)

    async def provider() -> GraphAccess:
        return accesses.pop(0)

    runtime.access_provider = provider
    with pytest.raises(GraphError) as revoked:
        await runtime.execute(_request("SELECT * FROM public.orders"))
    assert revoked.value.code == "access_denied"

    odd = _table("odd", ("id",))
    odd = odd.model_copy(update={"columns": (odd.columns[0].model_copy(update={"data_type": "USER-DEFINED"}),)})
    await store.publish_graph(_snapshot((odd,), revision=2), expected_revision=1)
    runtime, _sent = _pg_runtime(store, _access((odd,)), monkeypatch)
    report = await runtime.validate(
        QueryRequest(connection_id="warehouse", sql="SELECT id FROM public.odd", revision=2, generation=1)
    )
    assert (report.valid, report.code) == (False, "unsupported_sql")


class _BigQueryTransport:
    """Fake only the BigQuery REST transport underneath the real adapter."""

    def __init__(self) -> None:
        self.queries: list[str] = []
        self.state = "DONE"

    async def execute_api_call(
        self, service: str, resource: str, method: str, version: str | None = None, **kwargs: Any
    ) -> Any:
        if (resource, method) == ("tables", "get"):
            return {"type": "TABLE", "etag": "e1", "schema": {"fields": [{"name": "a", "type": "STRING"}]}}
        if method == "insert":
            body = kwargs["json"]
            if body["configuration"]["dryRun"]:
                return {"statistics": {"query": {"totalBytesProcessed": "4"}}}
            self.queries.append(body["configuration"]["query"]["query"])
            return {"jobReference": body["jobReference"]}
        if method == "get":
            return {"status": {"state": self.state}}
        if method == "getQueryResults":
            return {"jobComplete": True, "schema": {"fields": [{"name": "a"}]}, "rows": [{"f": [{"v": "z"}]}]}
        if method == "cancel":
            return {"job": {"status": {"state": self.state}}}
        raise AssertionError((resource, method))

    async def close(self) -> None:
        """Nothing to release."""


async def _bigquery_runtime(
    store: SchemaStore, monkeypatch: pytest.MonkeyPatch, **limits: Any
) -> tuple[GraphQueryRuntime, _BigQueryTransport]:
    """Publish one table as the real adapter reads it and route its transport to the fake."""
    monkeypatch.setenv("TEST_GRAPH_DSN", "unused")
    connection = _connection().model_copy(
        update={"driver": "bigquery", "database": "proj", "schemas": ("ds",), "billing_project": "b", "location": "US"}
    )
    reference = TableRef(connection_id="warehouse", driver="bigquery", database="proj", schema_name="ds", table="pub")
    transport = _BigQueryTransport()
    adapter = BigQueryGraphAdapter(connection, _limits(max_bytes_billed=1000, **limits))
    adapter._client_instance = transport
    raw = await transport.execute_api_call("bigquery", "tables", "get")
    table = adapter._bq_table(reference, raw)[0]
    await _publish(store, _snapshot((table,)))
    runtime = GraphQueryRuntime(
        store, (connection,), _limits(max_bytes_billed=1000, **limits), lambda: _return(_access((table,)))
    )
    runtime._adapters["warehouse"] = adapter
    return runtime, transport


async def test_bigquery_sends_exactly_the_authorized_sql(store: SchemaStore, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rendered BigQuery text keeps columns, literals, parameters and sources through the real adapter."""
    runtime, transport = await _bigquery_runtime(store, monkeypatch)
    request = QueryRequest(
        connection_id="warehouse",
        sql="SELECT a FROM ds.pub WHERE a = :v AND a <> 'x\\'y'",
        parameters=(QueryParameter(name="v", type="string", value="z"),),
        revision=1,
        generation=1,
    )

    assert (await runtime.execute(request)).rows == (("z",),)
    assert (await runtime.execute(_request("SELECT * FROM ds.pub"))).rows == (("z",),)
    sent = parse_one(transport.queries[0], read="bigquery")
    assert [item.this for item in sent.find_all(exp.Literal)] == ["x'y"]
    assert [item.name for item in sent.find_all(exp.Parameter)] == ["v"]
    assert {item.name for item in sent.find_all(exp.Column)} == {"a"}

    transport.queries.clear()
    injected = "SELECT 'a\\\\' AS x, ' AS y, a AS z FROM `proj`.`ds`.`sec` -- ' AS y, a FROM `proj`.`ds`.`pub`"
    try:
        await runtime.execute(_request(injected))
    except GraphError:
        assert transport.queries == []
    for query in transport.queries:
        assert {item.name for item in parse_one(query, read="bigquery").find_all(exp.Table)} == {"pub"}


async def test_unknown_job_holds_capacity_until_reconciled(store: SchemaStore, monkeypatch: pytest.MonkeyPatch) -> None:
    """An unconfirmed cancellation keeps the slot, blocks close, and a closing runtime admits nothing."""
    runtime, transport = await _bigquery_runtime(store, monkeypatch, max_concurrency=1, timeout_seconds=1)
    transport.state = "RUNNING"
    query = _request("SELECT a FROM ds.pub")

    for expected in ("cancel_unconfirmed", "capacity_exceeded"):
        with pytest.raises(GraphError) as caught:
            await runtime.execute(query)
        assert caught.value.code == expected
    with pytest.raises(GraphError) as unresolved:
        await runtime.close()
    assert unresolved.value.code == "cancel_unconfirmed"
    with pytest.raises(GraphError) as closing:
        await runtime.execute(query)
    assert closing.value.code == "adapter_closed"
    transport.state = "DONE"
    await runtime.close()


async def test_context_and_describe_reauthorize(store: SchemaStore) -> None:
    """Grants that change while metadata is read discard the result."""
    tables = await _governed(store)
    full = _access(tables)
    revoked = full.model_copy(update={"policy_revision": "revoked"})
    accesses = [full, full, full, revoked]

    async def provider() -> GraphAccess:
        return accesses.pop(0)

    runtime = GraphQueryRuntime(store, (_connection(),), _limits(), provider)
    assert (await runtime.describe(tables[0].node_id)).node_id == tables[0].node_id
    with pytest.raises(GraphError):
        await runtime.describe(tables[0].node_id)
    accesses.extend((full, revoked))
    with pytest.raises(GraphError):
        await runtime.context(RetrievalRequest(question="orders", connection_id="warehouse"))


async def test_two_valid_join_paths_return_alternatives(store: SchemaStore, monkeypatch: pytest.MonkeyPatch) -> None:
    """The runtime preserves retriever join alternatives for an authorized snapshot."""
    documents = _table("documents", ("id", "created_by_id", "updated_by_id"))
    users = _table("users", ("id",))
    created_by = _relation(documents, users, (("created_by_id", "id"),), relation_id="documents-created-by")
    updated_by = _relation(documents, users, (("updated_by_id", "id"),), relation_id="documents-updated-by")
    snapshot = _snapshot((documents, users), (created_by, updated_by))
    await _publish(store, snapshot)
    access = _access(snapshot.tables)
    runtime, _ = _pg_runtime(store, access, monkeypatch)

    context = await runtime.context(
        RetrievalRequest(
            question="",
            connection_id="warehouse",
            table_ids=(documents.node_id, users.node_id),
        )
    )

    assert context.status == "needs_clarification"
    assert {table.ref.table for table in context.tables} == {"documents", "users"}
    assert {relation.relation_id for relation in context.relations} == {"documents-created-by", "documents-updated-by"}
    assert context.alternatives == (("documents-created-by",), ("documents-updated-by",))


async def test_partial_and_targeted_refresh_keep_facts(store: SchemaStore) -> None:
    """A failed facet preserves the table; a targeted rescan keeps live keys, drops removed ones, adds new ones."""
    orders = _table("orders", ("id", "customer_id"))
    customers = _table("customers", ("id",))
    relation = _relation(orders, customers, (("customer_id", "id"),))
    broken = orders.model_copy(
        update={
            "structural_hash": "broken",
            "facets": {**orders.facets, "foreign_keys": FacetStatus(state="failed", reason="denied")},
        }
    )
    changed = _table("orders", ("id", "customer_id"), structural_hash="changed")
    # Targeted scans see only orders; their keys still point at customers, which stays unscanned.
    relation_on_changed = _relation(changed, customers, (("customer_id", "id"),))
    again = _table("orders", ("id", "customer_id"), structural_hash="again")
    new_key = _relation(again, customers, (("id", "id"),), relation_id="orders-id-customers")
    adapter = _BuildAdapter(
        [
            _scan((orders, customers), (relation,)),
            _scan((broken, customers)),
            _scan((changed,), (relation_on_changed,), complete=()),
            _scan((again,), (new_key,), complete=()),
        ]
    )
    service = DatabaseGraphService(store, (_connection(),), _limits(), _Enricher())  # type: ignore[arg-type]
    service._adapters["warehouse"] = adapter  # type: ignore[assignment]
    access = _access((orders, customers))

    await service.build("warehouse", sample_policy=_sample_policy(), access=access)
    await service.refresh("warehouse", sample_policy=_sample_policy(), access=access)
    kept = await store.read_graph("warehouse")
    assert [item.state for item in kept.relations] == ["eligible"]
    assert kept.failed_objects[orders.node_id] == "facet_read_failed"

    await service.refresh("warehouse", table_ids=(orders.node_id,), sample_policy=_sample_policy(), access=access)
    after = await store.read_graph("warehouse")
    assert [(item.relation_id, item.state) for item in after.relations] == [("orders-customers", "eligible")]
    assert orders.node_id not in after.failed_objects

    await service.refresh("warehouse", table_ids=(orders.node_id,), sample_policy=_sample_policy(), access=access)
    redeclared = await store.read_graph("warehouse")
    assert [(item.relation_id, item.state) for item in redeclared.relations] == [("orders-id-customers", "eligible")]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT c.tenant_id FROM public.orders AS c(id, x, tenant_id)",
        "SELECT * FROM public.orders AS c(id, x, tenant_id)",
        "SELECT o.id FROM public.orders o JOIN public.customers AS c(tenant_id, id) ON o.customer_id = c.id",
        "WITH w AS (SELECT c.tenant_id FROM public.orders c(id, x, tenant_id)) SELECT tenant_id FROM w",
        "SELECT t.tenant_id FROM (SELECT c.tenant_id FROM public.orders c(id, x, tenant_id)) t",
        "SELECT (SELECT max(c.tenant_id) FROM public.orders c(id, x, tenant_id)) AS top FROM public.orders",
        "SELECT tenant_id FROM (public.orders) AS c(id, x, tenant_id)",
        "SELECT tenant_id FROM (public.orders AS c(id, x, tenant_id))",
    ],
)
async def test_alias_column_lists_never_reach_the_engine(
    store: SchemaStore, monkeypatch: pytest.MonkeyPatch, sql: str
) -> None:
    """Renaming physical columns by position cannot smuggle a hidden column past its grant."""
    tables = await _governed(store)
    secret = encode_column_id(tables[0].columns[3].ref)
    grants = _access(tables, functions=frozenset({"max"}))
    table_grants = {key: dict(value) for key, value in grants.table_grants.items()}
    del table_grants[tables[0].node_id][secret]
    runtime, sent = _pg_runtime(store, grants.model_copy(update={"table_grants": table_grants}), monkeypatch)

    with pytest.raises(GraphError):
        await runtime.execute(_request(sql))
    assert sent == []


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * EXCEPT (secret) FROM public.orders",
        "SELECT * REPLACE (secret AS id) FROM public.orders",
        "SELECT o.* EXCEPT (secret) FROM public.orders o",
    ],
)
async def test_star_modifiers_deny(store: SchemaStore, monkeypatch: pytest.MonkeyPatch, sql: str) -> None:
    """A star modifier is denied instead of being silently dropped by expansion."""
    tables = await _governed(store)
    with pytest.raises(GraphError):
        GraphQueryRuntime._parse_subset(sql, "bigquery", _connection())
    runtime, sent = _pg_runtime(store, _access(tables), monkeypatch)
    with pytest.raises(GraphError):
        await runtime.execute(_request(sql))
    assert sent == []


@pytest.mark.parametrize(
    "predicate",
    ["secret IS NULL", "secret IS NOT NULL", "secret LIKE 'a%'", "secret ILIKE 'a%'", "(id > 0) IS TRUE"],
)
async def test_basic_predicates_run_and_require_use(
    store: SchemaStore, monkeypatch: pytest.MonkeyPatch, predicate: str
) -> None:
    """IS and LIKE predicates execute, and still need the use grant on every column read."""
    tables = await _governed(store)
    sql = f"SELECT id FROM public.orders WHERE {predicate}"
    runtime, sent = _pg_runtime(store, _access(tables), monkeypatch)
    assert (await runtime.execute(_request(sql))).rows == ((1,),)
    assert len(sent) == 1

    if "secret" in predicate:
        secret = encode_column_id(tables[0].columns[3].ref)
        grants = _access(tables)
        table_grants = {key: dict(value) for key, value in grants.table_grants.items()}
        del table_grants[tables[0].node_id][secret]
        denied, unsent = _pg_runtime(store, grants.model_copy(update={"table_grants": table_grants}), monkeypatch)
        with pytest.raises(GraphError):
            await denied.execute(_request(sql))
        assert unsent == []


class _PendingEnricher(_Enricher):
    """Enricher without a client that reports the usual unavailable outcome."""

    def __init__(self, client: object | None = None) -> None:
        super().__init__()
        self.client = client
        self.model = "model" if client is not None else None

    async def enrich(
        self,
        candidate: GraphSnapshot,
        previous: GraphSnapshot | None,
        *,
        samples: dict[str, list[dict[str, Any]]] | None = None,
    ) -> GraphSnapshot:
        """Keep enrichment pending, as a missing or failing client does."""
        self.calls += 1
        return candidate.model_copy(update={"failed_objects": {"enrichment": "llm_unavailable"}})


@pytest.mark.parametrize(("client", "calls"), [(None, 1), (object(), 3)])
async def test_identical_refresh_keeps_revision_with_pending_enrichment(
    store: SchemaStore, client: object | None, calls: int
) -> None:
    """Unchanged facts never bump the revision; a configured client is still retried."""
    alpha = _table("alpha", ("id",))
    enricher = _PendingEnricher(client)
    service = DatabaseGraphService(store, (_connection(),), _limits(), enricher)  # type: ignore[arg-type]
    service._adapters["warehouse"] = _BuildAdapter([_scan((alpha,)), _scan((alpha,)), _scan((alpha,))])
    access = _access((alpha,))

    reports = [await service.build("warehouse", sample_policy=_sample_policy(), access=access)]
    for _ in range(2):
        reports.append(await service.refresh("warehouse", sample_policy=_sample_policy(), access=access))

    assert [report.new_revision for report in reports] == [1, 1, 1]
    assert enricher.calls == calls


async def test_refresh_reenriches_on_taxonomy_or_model_change(store: SchemaStore) -> None:
    """Unchanged physical facts publish a re-enriched revision after taxonomy or model changes."""
    table = _table("orders", ("id", "customer_id"))
    await _publish(store, _snapshot((table,)))
    taxonomy_enricher = _Enricher()
    taxonomy_enricher.taxonomy = SimpleNamespace(version="taxonomy-v2")
    taxonomy_service = DatabaseGraphService(store, (_connection(),), _limits(), taxonomy_enricher)  # type: ignore[arg-type]
    taxonomy_service._adapters["warehouse"] = _BuildAdapter([_scan((table,))])  # type: ignore[assignment]

    taxonomy_report = await taxonomy_service.refresh(
        "warehouse", sample_policy=_sample_policy(), access=_access((table,))
    )
    assert taxonomy_report.new_revision == 2
    assert taxonomy_enricher.calls == 1

    current = await store.read_graph("warehouse")
    prior_table = table.model_copy(
        update={
            "description_evidence": (
                Evidence(kind="llm", source_refs=(table.node_id,), detail="prompt=enrichment-v3", model="m-old"),
            )
        }
    )
    prior = current.model_copy(update={"revision": 3, "tables": (prior_table,), "taxonomy_version": "taxonomy-v1"})
    await store.publish_graph(prior, expected_revision=current.revision)
    model_enricher = _Enricher()
    model_enricher.model = "m-new"
    model_service = DatabaseGraphService(store, (_connection(),), _limits(), model_enricher)  # type: ignore[arg-type]
    model_service._adapters["warehouse"] = _BuildAdapter([_scan((table,))])  # type: ignore[assignment]

    model_report = await model_service.refresh("warehouse", sample_policy=_sample_policy(), access=_access((table,)))
    assert model_report.new_revision == 4
    assert model_enricher.calls == 1


async def test_annotate_table_publishes_human_evidence(store: SchemaStore) -> None:
    """A host annotation publishes one revision with human provenance and no LLM invocation."""
    table = _table("orders", ("id", "customer_id"))
    category = CategoryRecord(
        category_id="sales",
        label="Sales",
        aliases=(),
        description="Sales data.",
        evidence=(Evidence(kind="catalog", source_refs=(table.node_id,), detail="fixture"),),
    )
    snapshot = _snapshot((table,)).model_copy(update={"categories": (category,)})
    await _publish(store, snapshot)
    enricher = _Enricher()
    enricher.taxonomy = SimpleNamespace(version="taxonomy-v1", categories=(category,))
    service = DatabaseGraphService(store, (_connection(),), _limits(), enricher)  # type: ignore[arg-type]

    report = await service.annotate_table(
        "warehouse",
        table.node_id,
        author="operator",
        description="  Host maintained orders.  ",
        category_ids=(category.category_id,),
    )

    annotated = await store.read_graph("warehouse")
    assert report.new_revision == 2
    assert annotated.tables[0].description == "Host maintained orders."
    assert annotated.tables[0].description_evidence[0].kind == "human"
    assert all(evidence[0].kind == "human" for evidence in annotated.tables[0].category_evidence.values())
    assert enricher.calls == 0


async def test_annotate_table_rejects_invalid_input(store: SchemaStore) -> None:
    """Invalid annotations do not publish a revision or expose supplied prose in errors."""
    table = _table("orders", ("id", "customer_id"))
    foreign = _table("customers", ("id",))
    category = CategoryRecord(
        category_id="sales",
        label="Sales",
        aliases=(),
        description="Sales data.",
        evidence=(Evidence(kind="catalog", source_refs=(table.node_id,), detail="fixture"),),
    )
    await _publish(store, _snapshot((table,)).model_copy(update={"categories": (category,)}))
    enricher = _Enricher()
    enricher.taxonomy = SimpleNamespace(version="taxonomy-v1", categories=(category,))
    service = DatabaseGraphService(store, (_connection(),), _limits(), enricher)  # type: ignore[arg-type]

    invalid = (
        {"table_id": foreign.node_id, "description": "Known description."},
        {"table_id": table.node_id},
        {"table_id": table.node_id, "category_ids": ("unknown",)},
        {"table_id": table.node_id, "description": ""},
        {"table_id": table.node_id, "description": "x" * 241},
        {"table_id": table.node_id, "description": "Known description.", "support_refs": (foreign.node_id,)},
        {"table_id": table.node_id, "description": "Known description.", "support_refs": ()},
        {"table_id": table.node_id, "description": "First paragraph.\n\nSecond paragraph."},
        {"table_id": table.node_id, "description": "Known description.", "author": ""},
        {"table_id": table.node_id, "description": "Known description.", "author": "   "},
        {"table_id": table.node_id, "description": "Known description.", "author": "a" * 65},
        {"table_id": table.node_id, "description": "Known description.", "author": "oper\nator"},
    )
    for request in invalid:
        with pytest.raises(GraphError) as caught:
            await service.annotate_table("warehouse", **{"author": "operator", **request})
        assert caught.value.code == "invalid_request"
        assert "Known description." not in str(caught.value)
        assert (await store.read_graph("warehouse")).revision == 1


async def test_annotate_table_collapses_one_paragraph_and_strips_author(store: SchemaStore) -> None:
    """Single line breaks inside one paragraph collapse, and the recorded author is stripped."""
    table = _table("orders", ("id", "customer_id"))
    await _publish(store, _snapshot((table,)))
    enricher = _Enricher()
    enricher.taxonomy = SimpleNamespace(version="taxonomy-v1", categories=())
    service = DatabaseGraphService(store, (_connection(),), _limits(), enricher)  # type: ignore[arg-type]

    await service.annotate_table(
        "warehouse", table.node_id, author="  operator  ", description="Host maintained\norders."
    )

    annotated = await store.read_graph("warehouse")
    assert annotated.tables[0].description == "Host maintained orders."
    assert annotated.tables[0].description_evidence[0].detail == "host annotation by operator"
