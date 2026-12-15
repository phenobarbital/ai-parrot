"""The conformance suite of GraphIndex on Postgres (FEAT-1022). Needs a disposable pgvector in GRAPHINDEX_PG_DSN."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest

from parrot.conf import GRAPHINDEX_PG_DSN
from parrot.knowledge.graphindex.factory import make_stub_tenant_context
from parrot.knowledge.graphindex.persist_postgres import PostgresPersistence

from .persistence_conformance import ALL_CASES, CROSSING_CASES, DATED_CASES, EMBEDDING_CASES

PG_DSN = GRAPHINDEX_PG_DSN
pytestmark = pytest.mark.skipif(not PG_DSN, reason="needs a disposable pgvector database in GRAPHINDEX_PG_DSN")

CASES = [*ALL_CASES, *DATED_CASES, *CROSSING_CASES, *EMBEDDING_CASES]


@pytest.fixture
async def persistence() -> AsyncIterator[PostgresPersistence]:
    """A persistence in its own schema, dropped at the end."""
    schema = f"gi_conf_{uuid.uuid4().hex[:12]}"
    backend = PostgresPersistence(PG_DSN, schema=schema)
    yield backend
    pool = await backend._ensure_pool()
    async with pool.acquire() as conn:
        await conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
    await backend.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.__name__)
async def test_conformance(case: Any, persistence: PostgresPersistence) -> None:
    """Run one shared persistence conformance case against Postgres."""
    await case(persistence, make_stub_tenant_context("conformance"))
