"""Tenant-bound Postgres GraphIndex persistence over a shared pool."""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any

import asyncpg
import pytest

from parrot.conf import GRAPHINDEX_PG_DSN
from parrot.knowledge.graphindex.backends import create_graph_persistence
from parrot.knowledge.graphindex.crossing import EntityCondition, EntityQuery
from parrot.knowledge.graphindex.factory import build_graph_memory_toolkit, make_stub_tenant_context
from parrot.knowledge.graphindex.pg_schema import create_pg_pool, resolve_pg_settings, tenant_schema_name
from parrot.knowledge.graphindex.protocols import EntityCrossingPersistence
from parrot.knowledge.graphindex.schema import EdgeKind, NodeKind, UniversalEdge, UniversalNode

DSN = GRAPHINDEX_PG_DSN


def _tenant_id(label: str) -> str:
    """Return a tenant id unique to this test process."""
    return f"task-6434-{label}-{uuid.uuid4().hex}"


def _node(title: str) -> UniversalNode:
    """Build the shared-id node used by the isolation probe."""
    return UniversalNode(
        node_id="person:steven",
        kind=NodeKind.DOCUMENT,
        title=title,
        source_uri="tenant-test://person/steven",
    )


def _email(title: str, body: str) -> UniversalNode:
    """Build the shared-id email used by every isolation search leg."""
    return UniversalNode(
        node_id="email:shared",
        kind=NodeKind.CONCEPT,
        title=title,
        source_uri="tenant-test://email/shared",
        body=body,
        domain_tags={"entity_type": "email"},
    )


def _vector(position: int) -> list[float]:
    """Return a configured-size probe vector with one active position."""
    vector = [0.0] * resolve_pg_settings().embedding_dim
    vector[position] = 1.0
    return vector


@pytest.fixture
async def shared_pool() -> AsyncIterator[tuple[asyncpg.Pool, set[str]]]:
    """Yield one pgvector-ready pool and drop tenant schemas registered by a test."""
    if not DSN:
        pytest.skip("needs GRAPHINDEX_PG_DSN")

    pool = await create_pg_pool(DSN, schema="public")
    schemas: set[str] = set()
    try:
        yield pool, schemas
    finally:
        async with pool.acquire() as conn:
            for schema in sorted(schemas):
                await conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        await pool.close()


def test_schema_name_is_safe_and_distinct() -> None:
    """Sanitization remains SQL-safe without merging similar tenant ids."""
    slash_name = tenant_schema_name("Acme/West")
    space_name = tenant_schema_name("Acme West")

    assert re.fullmatch(r"[a-z_][a-z0-9_]*", slash_name)
    assert len(slash_name) <= 63
    assert slash_name != space_name


async def test_options_are_exclusive() -> None:
    """Explicit schemas cannot be combined with tenant-derived schemas."""
    with pytest.raises(ValueError, match="pass schema or tenant_id"):
        await create_graph_persistence(
            "postgres",
            dsn="postgresql://unused",
            schema="explicit_schema",
            tenant_id="acme",
        )

    with pytest.raises(ValueError, match="pass schema or isolate_tenant"):
        await build_graph_memory_toolkit(
            backend="postgres",
            dsn="postgresql://unused",
            schema="explicit_schema",
            tenant_id="acme",
            isolate_tenant=True,
        )


async def test_isolation_needs_postgres(tmp_path: Any) -> None:
    """Tenant isolation cannot be requested from another backend."""
    with pytest.raises(ValueError, match="need backend='postgres'"):
        await build_graph_memory_toolkit(db_dir=tmp_path, backend="sqlite", isolate_tenant=True)


async def test_two_tenants_one_pool(shared_pool: tuple[asyncpg.Pool, set[str]]) -> None:
    """Equal node ids, text, vectors, and relations remain independent in two tenant schemas on one pool."""
    pool, schemas = shared_pool
    tenant_a = _tenant_id("alpha")
    tenant_b = _tenant_id("beta")
    schemas.update({tenant_schema_name(tenant_a), tenant_schema_name(tenant_b)})
    ctx_a = make_stub_tenant_context(tenant_a)
    ctx_b = make_stub_tenant_context(tenant_b)
    persistence_a = await create_graph_persistence("postgres", pool=pool, tenant_id=tenant_a)
    persistence_b = await create_graph_persistence("postgres", pool=pool, tenant_id=tenant_b)

    email_a = _email("Pokemon Alpha", "Steven talked about Pokemon")
    email_b = _email("Pikachu Beta", "Steven talked about Pikachu")
    relation = UniversalEdge(source_id="email:shared", target_id="person:steven", kind=EdgeKind.REFERENCES)
    await persistence_a.persist_graph(ctx_a, [_node("Steven Alpha"), email_a], [relation])
    await persistence_b.persist_graph(ctx_b, [_node("Steven Beta"), email_b], [relation])

    nodes_a, _ = await persistence_a.load_graph(ctx_a)
    nodes_b, _ = await persistence_b.load_graph(ctx_b)
    assert sorted((node.node_id, node.title) for node in nodes_a) == [
        ("email:shared", "Pokemon Alpha"),
        ("person:steven", "Steven Alpha"),
    ]
    assert sorted((node.node_id, node.title) for node in nodes_b) == [
        ("email:shared", "Pikachu Beta"),
        ("person:steven", "Steven Beta"),
    ]

    text_a = await persistence_a.hybrid_retrieve(ctx_a, fts_terms="Pokemon")
    text_b = await persistence_b.hybrid_retrieve(ctx_b, fts_terms="Pikachu")
    assert [hit.title for hit in text_a] == ["Pokemon Alpha"]
    assert [hit.title for hit in text_b] == ["Pikachu Beta"]
    assert await persistence_a.hybrid_retrieve(ctx_a, fts_terms="Pikachu") == []
    assert await persistence_b.hybrid_retrieve(ctx_b, fts_terms="Pokemon") == []

    vector = _vector(0)
    await persistence_a.upsert_embeddings(ctx_a, {"email:shared": vector}, model="tenant-test", nodes=[email_a])
    await persistence_b.upsert_embeddings(ctx_b, {"email:shared": vector}, model="tenant-test", nodes=[email_b])
    vector_a = await persistence_a.hybrid_retrieve(ctx_a, query_embedding=vector, model="tenant-test")
    vector_b = await persistence_b.hybrid_retrieve(ctx_b, query_embedding=vector, model="tenant-test")
    assert [hit.title for hit in vector_a] == ["Pokemon Alpha"]
    assert [hit.title for hit in vector_b] == ["Pikachu Beta"]

    assert isinstance(persistence_a, EntityCrossingPersistence)
    assert isinstance(persistence_b, EntityCrossingPersistence)
    query = EntityQuery(
        entities=[EntityCondition(any_of=["person:steven"], relation=EdgeKind.REFERENCES)],
        attributes={"entity_type": "email"},
    )
    crossing_a = await persistence_a.find_by_entities(ctx_a, query)
    crossing_b = await persistence_b.find_by_entities(ctx_b, query)
    assert (crossing_a.total, [hit.node.title for hit in crossing_a.hits]) == (1, ["Pokemon Alpha"])
    assert (crossing_b.total, [hit.node.title for hit in crossing_b.hits]) == (1, ["Pikachu Beta"])

    await persistence_a.close()
    async with pool.acquire() as conn:
        assert await conn.fetchval("SELECT 1") == 1
    await persistence_b.close()


async def test_bound_instance_refuses_other_tenant(shared_pool: tuple[asyncpg.Pool, set[str]]) -> None:
    """Representative public methods reject missing and mismatched contexts."""
    pool, _ = shared_pool
    tenant_id = _tenant_id("bound")
    persistence = await create_graph_persistence("postgres", pool=pool, tenant_id=tenant_id)
    other_ctx = make_stub_tenant_context(_tenant_id("other"))
    calls: tuple[Callable[[Any], Any], ...] = (
        lambda ctx: persistence.load_graph(ctx),
        lambda ctx: persistence.persist_graph(ctx, [], []),
        lambda ctx: persistence.list_commits(ctx),
        lambda ctx: persistence.is_stale(ctx, "doc://missing", 0.0, "missing"),
    )

    for call in calls:
        for ctx in (None, other_ctx):
            with pytest.raises(PermissionError, match="is bound to tenant"):
                await call(ctx)


async def test_concurrent_first_use(shared_pool: tuple[asyncpg.Pool, set[str]]) -> None:
    """Concurrent instances can initialize one new tenant schema safely."""
    pool, schemas = shared_pool
    tenant_id = _tenant_id("concurrent")
    schemas.add(tenant_schema_name(tenant_id))
    ctx = make_stub_tenant_context(tenant_id)
    persistences = [await create_graph_persistence("postgres", pool=pool, tenant_id=tenant_id) for _ in range(8)]

    results = await asyncio.gather(*(persistence.load_graph(ctx) for persistence in persistences))

    assert results == [([], [])] * 8
    await asyncio.gather(*(persistence.close() for persistence in persistences))
    async with pool.acquire() as conn:
        assert await conn.fetchval("SELECT 1") == 1


async def test_default_schema_is_unchanged() -> None:
    """The legacy Postgres construction remains unbound in the resolved schema."""
    persistence = await create_graph_persistence("postgres", dsn="postgresql://unused")

    assert persistence._schema == resolve_pg_settings().schema_name
    assert persistence._tenant_id is None
    await persistence.close()
