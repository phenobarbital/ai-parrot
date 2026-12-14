"""FEAT-1022 spec probe: several workers create the same tenant schema at once (today's ensure_schema, then locked)."""

import asyncio
import os

import asyncpg

from parrot.knowledge.graphindex import pg_schema


async def main():
    dsn = os.environ["GRAPHINDEX_PG_DSN"]
    admin = await asyncpg.connect(dsn)
    await admin.execute("CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS btree_gist")
    await admin.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    pools = [await asyncpg.create_pool(dsn, min_size=1, max_size=2) for _ in range(8)]
    original = pg_schema._ddl
    for label, ddl in (
        ("today", original),
        ("advisory lock", lambda s: f"SELECT pg_advisory_xact_lock(hashtext('{s}'));" + original(s)),
    ):
        pg_schema._ddl = ddl
        errors, runs = {}, 0
        for r in range(6):
            schema = f"gi_race_{label.split()[0]}_{r}"
            for res in await asyncio.gather(
                *(pg_schema.ensure_schema(p, schema=schema) for p in pools), return_exceptions=True
            ):
                runs += 1
                if isinstance(res, Exception):
                    errors[type(res).__name__] = errors.get(type(res).__name__, 0) + 1
        print("RACE", label, "| calls", runs, "| errors", errors)
    for p in pools:
        await p.close()
    await admin.close()


asyncio.run(main())
