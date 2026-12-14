"""Tenant-bound Postgres GraphIndex persistence over a shared pool."""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any

import asyncpg
import pytest

from parrot.knowledge.graphindex.backends import create_graph_persistence
from parrot.knowledge.graphindex.factory import build_graph_memory_toolkit, make_stub_tenant_context
from parrot.knowledge.graphindex.pg_schema import create_pg_pool, resolve_pg_settings, tenant_schema_name
from parrot.knowledge.graphindex.schema import NodeKind, UniversalNode

DSN = os.environ.get("GRAPHINDEX_PG_DSN")


def _tenant_id(label: str) -> str:
    """Return a tenant id unique to this test process."""
    return f"task-6434-{label}-{uuid.uuid4().hex}"


def _node(title: str) -> UniversalNode:
    """Build the shared-id node used by the isolation probe."""
    return UniversalNode(
        node_id="person:steven",
        kind=NodeKind.CONCEPT,
        title=title,
        source_uri="tenant-test://person/steven",
    )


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
    """Equal node ids remain independent in two tenant schemas on one pool."""
    pool, schemas = shared_pool
    tenant_a = _tenant_id("alpha")
    tenant_b = _tenant_id("beta")
    schemas.update({tenant_schema_name(tenant_a), tenant_schema_name(tenant_b)})
    ctx_a = make_stub_tenant_context(tenant_a)
    ctx_b = make_stub_tenant_context(tenant_b)
    persistence_a = await create_graph_persistence("postgres", pool=pool, tenant_id=tenant_a)
    persistence_b = await create_graph_persistence("postgres", pool=pool, tenant_id=tenant_b)

    await persistence_a.persist_graph(ctx_a, [_node("Steven Alpha")], [])
    await persistence_b.persist_graph(ctx_b, [_node("Steven Beta")], [])

    nodes_a, _ = await persistence_a.load_graph(ctx_a)
    nodes_b, _ = await persistence_b.load_graph(ctx_b)
    assert [(node.node_id, node.title) for node in nodes_a] == [("person:steven", "Steven Alpha")]
    assert [(node.node_id, node.title) for node in nodes_b] == [("person:steven", "Steven Beta")]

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
