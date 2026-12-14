"""Live-DB-gated tests for the GraphIndex Postgres schema/pool base (FEAT-520 TASK-2764)."""

from __future__ import annotations

import os
import uuid

import asyncpg
import pytest

from parrot.conf import default_dsn
from parrot.knowledge.graphindex import pg_schema

PG_DSN = os.environ.get("GRAPHINDEX_PG_DSN") or default_dsn
pytestmark = pytest.mark.skipif(not PG_DSN, reason="needs live Postgres")


@pytest.fixture
def tmp_schema() -> str:
    """A throwaway schema name, unique per test."""
    return f"graphindex_test_{uuid.uuid4().hex[:12]}"


@pytest.fixture
async def pg_pool(tmp_schema):
    """A pool pointed at a throwaway schema, dropped on teardown."""
    pool = await pg_schema.create_pg_pool(PG_DSN, schema=tmp_schema)
    try:
        yield pool
    finally:
        async with pool.acquire() as conn:
            await conn.execute(f"DROP SCHEMA IF EXISTS {tmp_schema} CASCADE")
        await pool.close()


async def test_migration_idempotent(pg_pool, tmp_schema):
    await pg_schema.ensure_schema(pg_pool, schema=tmp_schema)
    await pg_schema.ensure_schema(pg_pool, schema=tmp_schema)

    async with pg_pool.acquire() as conn:
        value = await conn.fetchval(f"SELECT value FROM {tmp_schema}.meta WHERE key = 'schema_version'")
        tables = {
            row["table_name"]
            for row in await conn.fetch(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = $1",
                tmp_schema,
            )
        }

    assert value == pg_schema.PG_SCHEMA_VERSION
    assert {
        "nodes",
        "node_versions",
        "edges",
        "embeddings",
        "symbols",
        "files",
        "commits",
        "commit_items",
        "meta",
    } <= tables


async def test_exclusion_constraint_rejects_overlap(pg_pool, tmp_schema):
    await pg_schema.ensure_schema(pg_pool, schema=tmp_schema)

    async with pg_pool.acquire() as conn:
        await conn.execute(
            f"INSERT INTO {tmp_schema}.nodes (concept_id, category) VALUES ($1, $2)",
            "concept-1",
            "document",
        )
        await conn.execute(
            f"INSERT INTO {tmp_schema}.node_versions (concept_id, title) VALUES ($1, $2)",
            "concept-1",
            "v1",
        )
        with pytest.raises(asyncpg.exceptions.ExclusionViolationError):
            await conn.execute(
                f"INSERT INTO {tmp_schema}.node_versions (concept_id, title) VALUES ($1, $2)",
                "concept-1",
                "v2 overlapping",
            )


async def test_edge_confidence_check(pg_pool, tmp_schema):
    await pg_schema.ensure_schema(pg_pool, schema=tmp_schema)

    async with pg_pool.acquire() as conn:
        # provenance=inferred WITHOUT confidence -> CHECK violation.
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            await conn.execute(
                f"""INSERT INTO {tmp_schema}.edges (src, dst, rel, provenance)
                    VALUES ($1, $2, $3, 'inferred')""",
                "a",
                "b",
                "relates_to",
            )
        # provenance=extracted WITH confidence -> CHECK violation.
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            await conn.execute(
                f"""INSERT INTO {tmp_schema}.edges (src, dst, rel, provenance, confidence)
                    VALUES ($1, $2, $3, 'extracted', 0.9)""",
                "a",
                "b",
                "relates_to",
            )
        # Valid combination succeeds.
        await conn.execute(
            f"""INSERT INTO {tmp_schema}.edges (src, dst, rel, provenance, confidence)
                VALUES ($1, $2, $3, 'inferred', 0.9)""",
            "a",
            "b",
            "relates_to",
        )


async def test_vector_codec_roundtrip(pg_pool, tmp_schema):
    await pg_schema.ensure_schema(pg_pool, schema=tmp_schema)

    async with pg_pool.acquire() as conn:
        await conn.execute(
            f"INSERT INTO {tmp_schema}.nodes (concept_id, category) VALUES ($1, $2)",
            "concept-1",
            "document",
        )
        version_id = await conn.fetchval(
            f"""INSERT INTO {tmp_schema}.node_versions (concept_id, title)
                VALUES ($1, $2) RETURNING version_id""",
            "concept-1",
            "v1",
        )
        vec = [0.1] * pg_schema.GRAPHINDEX_EMBEDDING_DIM
        await conn.execute(
            f"""INSERT INTO {tmp_schema}.embeddings (concept_id, version_id, embedding)
                VALUES ($1, $2, $3)""",
            "concept-1",
            version_id,
            vec,
        )
        roundtripped = await conn.fetchval(
            f"SELECT embedding FROM {tmp_schema}.embeddings WHERE version_id = $1",
            version_id,
        )
    # Newer pgvector drivers return a ``Vector`` object (``to_list()``); older ones return an array.
    values = roundtripped.to_list() if hasattr(roundtripped, "to_list") else list(roundtripped)
    assert values == pytest.approx(vec)


def test_tenant_schema_name():
    names = [pg_schema.tenant_schema_name(t) for t in ("Acme-1", "acme_1", "ACME 1", "x" * 200, "!!!")]
    for name in names:
        pg_schema.validate_schema_name(name)
        assert len(name) <= 60
    assert len(set(names)) == len(names)
    assert names[0].startswith("graphindex_acme_1_")
    assert names[4].startswith("graphindex__")
    for bad in ("", "   "):
        with pytest.raises(ValueError):
            pg_schema.tenant_schema_name(bad)


_NEW_PG = os.environ.get("GRAPHINDEX_PG_DSN")
_needs_env_dsn = pytest.mark.skipif(not _NEW_PG, reason="needs GRAPHINDEX_PG_DSN pointing at a disposable pgvector db")


@_needs_env_dsn
async def test_migration_adds_feat_1022_columns(pg_pool, tmp_schema):
    await pg_schema.ensure_schema(pg_pool, schema=tmp_schema)
    async with pg_pool.acquire() as conn:
        cols = {
            (r["table_name"], r["column_name"])
            for r in await conn.fetch(
                "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = $1",
                tmp_schema,
            )
        }
        indexes = {
            r["indexname"]
            for r in await conn.fetch("SELECT indexname FROM pg_indexes WHERE schemaname = $1", tmp_schema)
        }
    assert ("edges", "domain_tags") in cols
    assert ("commit_items", "undo") in cols
    assert "nv_domain_tags" in indexes
    assert pg_schema.PG_SCHEMA_VERSION == "2"


@_needs_env_dsn
async def test_migration_from_version_1(pg_pool, tmp_schema):
    await pg_schema.ensure_schema(pg_pool, schema=tmp_schema)
    async with pg_pool.acquire() as conn:
        await conn.execute(f"ALTER TABLE {tmp_schema}.edges DROP COLUMN domain_tags")
        await conn.execute(f"ALTER TABLE {tmp_schema}.commit_items DROP COLUMN undo")
        await conn.execute(f"UPDATE {tmp_schema}.meta SET value = '1' WHERE key = 'schema_version'")
        await conn.execute(f"INSERT INTO {tmp_schema}.edges (src, dst, rel) VALUES ('a', 'b', 'relates_to')")
    await pg_schema.ensure_schema(pg_pool, schema=tmp_schema)
    await pg_schema.ensure_schema(pg_pool, schema=tmp_schema)
    async with pg_pool.acquire() as conn:
        row = await conn.fetchrow(f"SELECT src, dst, domain_tags FROM {tmp_schema}.edges")
        undo = await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_schema = $1 AND table_name = 'commit_items' AND column_name = 'undo'",
            tmp_schema,
        )
        version = await conn.fetchval(f"SELECT value FROM {tmp_schema}.meta WHERE key = 'schema_version'")
    assert (row["src"], row["dst"], row["domain_tags"]) == ("a", "b", None)
    assert undo == 1
    assert version == "2"


@_needs_env_dsn
async def test_concurrent_first_use(pg_pool, tmp_schema):
    import asyncio

    await asyncio.gather(*(pg_schema.ensure_schema(pg_pool, schema=tmp_schema) for _ in range(8)))


def test_resolve_regconfig_mapping():
    assert pg_schema.resolve_regconfig("legal:core") == "spanish"
    assert pg_schema.resolve_regconfig("sym:python") == "simple"
    assert pg_schema.resolve_regconfig("unmapped:namespace") == "simple"


def test_no_sqlalchemy_imports():
    module_path = pg_schema.__file__
    with open(module_path, "r", encoding="utf-8") as fh:
        content = fh.read()
    assert "sqlalchemy" not in content.lower()


def test_default_dsn_fallback(monkeypatch):
    """Unset GRAPHINDEX_PG_DSN resolves to parrot.conf.default_dsn."""
    import importlib

    from navconfig import config as navconfig_config

    monkeypatch.delenv("GRAPHINDEX_PG_DSN", raising=False)
    monkeypatch.setattr(navconfig_config, "get", lambda key, fallback=None: fallback)

    reloaded = importlib.reload(pg_schema)
    try:
        assert reloaded.GRAPHINDEX_PG_DSN == default_dsn
    finally:
        importlib.reload(pg_schema)


def test_validate_schema_name_rejects_unsafe_identifiers():
    """Code-review finding: schema is spliced (never bound) into every
    DDL/DML statement — defense-in-depth identifier validation."""
    for bad in ("graphindex; DROP TABLE users; --", "a-b", "1abc", "a b", "Graphindex", ""):
        with pytest.raises(ValueError):
            pg_schema.validate_schema_name(bad)


def test_validate_schema_name_accepts_safe_identifiers():
    pg_schema.validate_schema_name("graphindex")
    pg_schema.validate_schema_name("graphindex_test_abc123")
    pg_schema.validate_schema_name("_leading_underscore")
