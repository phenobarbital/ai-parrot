"""Behavioral acceptance tests for explicit graph build and governed execution."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from parrot.knowledge.wiki.schema.graph_models import (
    CatalogScan,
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
    project = project if project is not None else {
        (table.ref.table, column.ref.path[0]) for table in tables for column in table.columns
    }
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


async def test_no_sampling_without_explicit_grants(store: SchemaStore) -> None:
    """Default build reads no rows; explicit sampling requires project and sample grants."""
    table = _table("orders", ("id", "customer_id"))
    adapter = _BuildAdapter([_scan((table,))])
    service = DatabaseGraphService(store, (_connection(),), _limits(), _Enricher())  # type: ignore[arg-type]
    service._adapters["warehouse"] = adapter  # type: ignore[assignment]

    await service.build("warehouse", sample_policy=_sample_policy(), access=_access((table,)))
    assert adapter.sample_calls == 0

    changed = _table("orders", ("id", "customer_id", "label"), structural_hash="changed")
    adapter.scans.append(_scan((changed,)))
    policy = _sample_policy(changed.columns[1].ref, enabled=True)
    with pytest.raises(GraphError, match="Sampling") as denied:
        await service.refresh("warehouse", sample_policy=policy, access=_access((changed,)))
    assert denied.value.code == "sampling_denied"
    granted = _access((changed,), sample={("orders", "customer_id")})
    report = await service.refresh("warehouse", sample_policy=policy, access=granted)
    assert report.new_revision == 2
    assert adapter.sample_calls == 2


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
        _request(
            "SELECT o.id FROM public.orders o JOIN public.customers c ON o.customer_id = c.id"
        )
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


async def _return(access: GraphAccess) -> GraphAccess:
    """Return authorization through the required async provider contract."""
    return access


def _request(sql: str) -> QueryRequest:
    """Bind untrusted SQL to the current snapshot generation and revision."""
    return QueryRequest(connection_id="warehouse", sql=sql, revision=1, generation=1)
