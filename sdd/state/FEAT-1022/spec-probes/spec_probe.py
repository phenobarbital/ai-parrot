"""FEAT-1022 spec probe: prove the design choices the proposal left at medium confidence.

Evidence only. Needs an EMPTY disposable pgvector database in GRAPHINDEX_PG_DSN.
"""

import asyncio
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("GRAPHINDEX_EMBEDDING_DIM", "3")

import orjson  # noqa: E402

from parrot.knowledge.graphindex.persist_postgres import PostgresPersistence  # noqa: E402
from parrot.knowledge.graphindex.persist_sqlite import SQLitePersistence  # noqa: E402
from parrot.knowledge.graphindex.pg_schema import create_pg_pool  # noqa: E402
from parrot.knowledge.graphindex.schema import (  # noqa: E402
    AssertionMeta,
    EdgeKind,
    GraphUpdate,
    NodeKind,
    UniversalEdge,
    UniversalNode,
)

DSN = os.environ["GRAPHINDEX_PG_DSN"]
CTX = SimpleNamespace(tenant_id="acme")


def d(month, day=1):
    return datetime(2026, month, day, tzinfo=timezone.utc)


def node(nid, title="t", summary=None, uri="u", **tags):
    return UniversalNode(
        node_id=nid, kind=NodeKind.DOCUMENT, title=title, source_uri=uri, summary=summary, domain_tags=tags
    )


async def place(conn, s, cid, title, when=None):
    """The candidate writer: returns (written_version, trimmed_version)."""
    t = await conn.fetchval("SELECT least(coalesce($1::timestamptz, now()), now())", when)
    await conn.execute(
        f"INSERT INTO {s}.nodes (concept_id, category) VALUES ($1,'document') ON CONFLICT DO NOTHING", cid
    )
    nxt = await conn.fetchval(
        f"SELECT min(lower(validity)) FROM {s}.node_versions WHERE concept_id=$1 AND lower(validity) > $2", cid, t
    )
    cov = await conn.fetchrow(
        f"SELECT version_id, content_hash, upper(validity) AS up FROM {s}.node_versions "
        "WHERE concept_id=$1 AND validity @> $2::timestamptz",
        cid,
        t,
    )
    if cov and cov["content_hash"] == title and cov["up"] == nxt:
        return None, None
    if cov:
        await conn.execute(
            f"UPDATE {s}.node_versions SET validity = tstzrange(lower(validity), $2) WHERE version_id=$1",
            cov["version_id"],
            t,
        )
    vid = await conn.fetchval(
        f"INSERT INTO {s}.node_versions (concept_id, title, content_hash, validity) "
        "VALUES ($1,$2,$2,tstzrange($3,$4)) RETURNING version_id",
        cid,
        title,
        t,
        nxt,
    )
    return vid, cov["version_id"] if cov else None


async def undo(conn, s, written, trimmed):
    """Exact inverse of place()."""
    rng = await conn.fetchrow(
        f"SELECT lower(validity) AS lo, upper(validity) AS up, isempty(validity) AS e FROM {s}.node_versions "
        "WHERE version_id=$1",
        written,
    )
    if rng["e"]:
        return
    await conn.execute(f"UPDATE {s}.node_versions SET validity='empty' WHERE version_id=$1", written)
    if trimmed:
        await conn.execute(
            f"UPDATE {s}.node_versions SET validity = tstzrange(coalesce(lower(validity), $2), $3) WHERE version_id=$1",
            trimmed,
            rng["lo"],
            rng["up"],
        )


async def show(conn, s, cid):
    rows = await conn.fetch(
        f"SELECT title, lower(validity) lo, upper(validity) up FROM {s}.node_versions WHERE concept_id=$1 "
        "AND NOT isempty(validity) ORDER BY lower(validity)",
        cid,
    )
    return " | ".join(
        f"{r['title']}[{r['lo']:%m-%d},{'now…' if r['up'] is None else format(r['up'], '%m-%d')})" for r in rows
    )


async def step(name, coro):
    print(f"\n### {name}")
    try:
        await coro
    except Exception as exc:  # noqa: BLE001
        print("  EXCEPTION", type(exc).__name__, " ".join(str(exc).split())[:200])


async def main():
    p = PostgresPersistence(DSN, schema="gi_a")
    pool = await p._ensure_pool()

    async def p1():
        async with pool.acquire() as c:
            await place(c, "gi_a", "promo", "may", d(5))
            await place(c, "gi_a", "promo", "jan", d(1))
            print("  late january load   :", await show(c, "gi_a", "promo"))
            await place(c, "gi_a", "promo", "mar", d(3))
            print("  middle march load   :", await show(c, "gi_a", "promo"))
            print("  same content again  :", await place(c, "gi_a", "promo", "mar", d(3)))
            w = await place(c, "gi_a", "promo", "mar-v2", d(3))
            print("  equal date          :", await show(c, "gi_a", "promo"))
            await undo(c, "gi_a", *w)
            print("  equal date, undone  :", await show(c, "gi_a", "promo"))
            w = await place(c, "gi_a", "promo", "jun", d(6))
            await undo(c, "gi_a", *w)
            print("  newest, undone      :", await show(c, "gi_a", "promo"))
            w = await place(c, "gi_a", "promo", "feb", d(2))
            print("  late feb            :", await show(c, "gi_a", "promo"))
            await undo(c, "gi_a", *w)
            print("  late feb, undone    :", await show(c, "gi_a", "promo"))
            await place(c, "gi_a", "promo", "future", datetime(2030, 1, 1, tzinfo=timezone.utc))
            cur = await c.fetchval(
                "SELECT title FROM gi_a.node_versions WHERE concept_id='promo' AND upper_inf(validity) AND validity @> now()"
            )
            print("  future date clamped : current =", cur)

    async def p2():
        async with pool.acquire() as c:
            await place(c, "gi_a", "gone", "v1", d(1))
            await c.execute(
                "UPDATE gi_a.node_versions SET validity=tstzrange(lower(validity), now()) WHERE concept_id='gone'"
            )
            print("  after removal       :", await show(c, "gi_a", "gone"))
            await place(c, "gi_a", "gone", "v1", d(1))
            print("  same load again     :", await show(c, "gi_a", "gone"))

    async def p3():
        async with pool.acquire() as c:
            async with c.transaction():
                await place(c, "gi_a", "twice", "a")
                await place(c, "gi_a", "twice", "b")
        try:
            print("  history()           :", [r.title for r in await p.history(CTX, "twice")])
        except Exception as exc:  # noqa: BLE001
            print("  history() today     :", type(exc).__name__, "on a row superseded at the same instant")

    async def p4():
        meta = AssertionMeta(asserted_by="agent:x", asserted_at="2026-01-01T00:00:00+00:00")
        e = UniversalEdge(source_id="s", target_id="t", kind=EdgeKind.REFERENCES, assertion=meta)
        await p.persist_graph(CTX, [node("s"), node("t")], [e])
        await p.persist_graph(CTX, [node("s"), node("t")], [e])
        async with pool.acquire() as c:
            n = await c.fetchval("SELECT count(*) FROM gi_a.edges WHERE src='s'")
            raw = await c.fetchval("SELECT assertion FROM gi_a.edges WHERE src='s' LIMIT 1")
        print("  rows after 2 identical writes:", n, "| raw jsonb:", raw[:40])

    async def p5():
        doc = [node("d1", uri="doc"), node("d2", uri="doc")]
        for _ in range(3):
            await p.replace_document_slice(CTX, "doc", doc, [])
        async with pool.acquire() as c:
            print(
                "  versions of d1 after 3 identical slices:",
                await c.fetchval("SELECT count(*) FROM gi_a.node_versions WHERE concept_id='d1'"),
            )

    async def p6():
        shared = await create_pg_pool(DSN, schema="gi_t1")
        a, b = PostgresPersistence(pool=shared, schema="gi_t1"), PostgresPersistence(pool=shared, schema="gi_t2")
        await a.persist_graph(CTX, [node("steven", "Steven ACME")], [])
        await b.persist_graph(CTX, [node("steven", "Steven GLOBEX")], [])
        print(
            "  t1:",
            [n.title for n in (await a.load_graph(CTX))[0]],
            "t2:",
            [n.title for n in (await b.load_graph(CTX))[0]],
        )
        print(
            "  vectors through the shared pool:",
            await b.upsert_embeddings(CTX, [("steven", [1.0, 0.0, 0.0])], model="m"),
        )
        hit = await b.hybrid_retrieve(CTX, query_embedding=[1.0, 0.0, 0.0])
        print("  hybrid on t2:", [h.title for h in hit])
        await a.close()
        print("  close() leaves the shared pool open:", not shared._closed)
        await shared.close()

    async def p7():
        async with pool.acquire() as c:
            await c.execute("INSERT INTO gi_a.nodes (concept_id, category) VALUES ('big','document')")
            for n in (100_000, 400_000):
                body = " ".join(f"w{i}" for i in range(n))
                try:
                    await c.fetchval("SELECT length(to_tsvector('simple', $1))", body)
                    print(f"  tsvector of {len(body)/1e6:.1f} MB: ok")
                except Exception as exc:  # noqa: BLE001
                    print(f"  tsvector of {len(body)/1e6:.1f} MB:", type(exc).__name__, str(exc)[:70])

    async def p8():
        async with pool.acquire() as c:
            for tags, flt in (
                ({"to": ["a", "b"]}, {"to": ["a"]}),
                ({"to": ["a", "b"]}, {"to": "a"}),
                ({"o": "x"}, {"o": "x"}),
            ):
                ok = await c.fetchval(
                    "SELECT $1::jsonb @> $2::jsonb", orjson.dumps(tags).decode(), orjson.dumps(flt).decode()
                )
                print("  ", tags, "@>", flt, "=", ok)

    for name, coro in (
        ("1 placement and exact undo", p1()),
        ("2 re-adding a removed dated node", p2()),
        ("3 history() with a same-instant version (today's code)", p3()),
        ("4 identical edge with assertion written twice (today's code)", p4()),
        ("5 identical slice replaced three times (today's code)", p5()),
        ("6 one pool, two tenant schemas (today's code)", p6()),
        ("7 tsvector size limit", p7()),
        ("8 jsonb containment for attributes", p8()),
    ):
        await step(name, coro)
    await p.close()

    async def s1():
        with tempfile.TemporaryDirectory() as tmp:
            s = SQLitePersistence(Path(tmp))
            await s.persist_graph(CTX, [node("a", "alpha one")], [])
            await s.persist_graph(CTX, [node("b", "beta two")], [])
            async with s._connect(CTX) as c:
                rows = await c.execute_fetchall("SELECT node_id FROM nodes_fts WHERE nodes_fts MATCH 'alpha'")
                print("  'alpha' findable after a second persist_graph:", bool(list(rows)))
            upd = lambda t: GraphUpdate(nodes=[node("b", t)], agent_id="x", asserted_by="x")  # noqa: E731
            await s.apply_update(CTX, upd("gamma three"))
            async with s._connect(CTX) as c:
                rows = await c.execute_fetchall("SELECT title FROM nodes_fts WHERE node_id='b'")
                print("  fts rows of b after one edit:", [r[0] for r in rows])

    async def s2():
        with tempfile.TemporaryDirectory() as tmp:
            s = SQLitePersistence(Path(tmp))
            try:
                await s.is_stale(None, "f.py", 1.0, "x")
                print("  is_stale(None) ok")
            except Exception as exc:  # noqa: BLE001
                print("  is_stale(None):", type(exc).__name__, exc)

    await step("9 sqlite full-text index across writes (today's code)", s1())
    await step("10 builder passes ctx=None to is_stale (today's code)", s2())


asyncio.run(main())
