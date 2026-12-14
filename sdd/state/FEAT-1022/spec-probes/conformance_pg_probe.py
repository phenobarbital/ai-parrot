"""FEAT-1022 spec probe: run today's conformance cases (written for SQLite) against Postgres."""

import asyncio
import os
import sys

from parrot.knowledge.graphindex.factory import make_stub_tenant_context
from parrot.knowledge.graphindex.persist_postgres import PostgresPersistence

sys.path.insert(0, "packages/ai-parrot/tests/knowledge/graphindex")
from persistence_conformance import ALL_CASES  # noqa: E402


async def main():
    for i, case in enumerate(ALL_CASES):
        p = PostgresPersistence(os.environ["GRAPHINDEX_PG_DSN"], schema=f"gi_conf_{i}")
        try:
            await case(p, make_stub_tenant_context("t"))
            print("CASE", case.__name__, "ok")
        except Exception as exc:  # noqa: BLE001
            print("CASE", case.__name__, "FAILED", type(exc).__name__, str(exc)[:120])
        finally:
            await p.close()


asyncio.run(main())
