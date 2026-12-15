"""FEAT-1022 research probe: GraphIndex Postgres plane with synthetic emails (invented data).

Evidence only, not a test suite. Run against an EMPTY, disposable pgvector database:

    docker run -d --rm --name gi-probe -e POSTGRES_PASSWORD=<pw> -p 127.0.0.1:55439:5432 pgvector/pgvector:pg16
    GRAPHINDEX_PG_DSN=<dsn> GRAPHINDEX_EMBEDDING_DIM=384 python sdd/state/FEAT-1022/probe.py
"""

import asyncio
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

DSN = os.environ["GRAPHINDEX_PG_DSN"]
os.environ.setdefault("GRAPHINDEX_EMBEDDING_DIM", "384")

from parrot.embeddings.graphindex import GraphIndexEmbedder  # noqa: E402
from parrot.knowledge.graphindex.factory import HashingGraphEmbedder  # noqa: E402
from parrot.knowledge.graphindex.persist_postgres import PostgresPersistence  # noqa: E402
from parrot.knowledge.graphindex.protocols import (  # noqa: E402
    EmbeddingPersistence,
    HybridRetrievalPersistence,
)
from parrot.knowledge.graphindex.schema import EdgeKind, NodeKind, UniversalEdge, UniversalNode  # noqa: E402

A = SimpleNamespace(tenant_id="acme")
B = SimpleNamespace(tenant_id="globex")
KIND = NodeKind.DOCUMENT
ENT = NodeKind.CONCEPT


def node(nid, title, kind=KIND, summary=None, **tags):
    return UniversalNode(
        node_id=nid, kind=kind, title=title, source_uri=f"mail://{nid}", summary=summary, domain_tags=tags
    )


def edge(s, t, kind, **tags):
    return UniversalEdge(source_id=s, target_id=t, kind=kind, domain_tags=tags)


def body_file(text):
    path = Path(tempfile.mkdtemp()) / "body.txt"
    path.write_text(text, encoding="utf-8")
    return str(path)


async def step(name, coro):
    print(f"\n### {name}")
    try:
        await coro
    except Exception as exc:  # noqa: BLE001
        print("  EXCEPTION", type(exc).__name__, " ".join(str(exc).split())[:160])


async def main():
    p = PostgresPersistence(DSN, schema="graphindex")
    print("protocols:", isinstance(p, EmbeddingPersistence), isinstance(p, HybridRetrievalPersistence))
    emb = GraphIndexEmbedder("sentence-transformers/all-MiniLM-L6-v2", 384)

    nodes = [
        node("person:steven", "Steven", ENT),
        node("person:maria", "Maria", ENT),
        node("topic:pokemon", "Pokemon", ENT),
        node("mail:1", "Weekly plan", summary="Steven says the pokemon cards arrive on Monday", sent_at="2026-03-01"),
        node("mail:2", "Store layout", summary="New pokemon shelf near the entrance", sent_at="2026-04-01"),
        node("mail:3", "Re: Steven", summary="Steven asked me about pokemon", sent_at="2026-04-02"),
        node("mail:4", "Payroll", summary="Payroll closes on Friday", sent_at="2026-04-03"),
        node("mail:5", "Trading cards", summary="Pikachu and Charizard boosters sold out", sent_at="2026-04-04"),
    ]
    R, M = EdgeKind.REFERENCES, EdgeKind.MENTIONS
    edges = [
        edge("mail:1", "person:steven", R, role="from"),
        edge("mail:2", "person:steven", R, role="from"),
        edge("mail:3", "person:maria", R, role="from"),
        edge("mail:4", "person:steven", R, role="from"),
        edge("mail:5", "person:steven", R, role="from"),
        edge("mail:3", "person:steven", M),
        edge("mail:1", "topic:pokemon", M),
        edge("mail:2", "topic:pokemon", M),
        edge("mail:3", "topic:pokemon", M),
    ]
    await emb.embed_nodes(nodes)
    print("persist:", await p.persist_graph(A, nodes, edges))

    async def a():
        print("  builder call upsert_embeddings(ctx, embedder.vectors()) ->")
        print("  ", await p.upsert_embeddings(A, emb.vectors()))

    await step("A. builder contract (dict)", a())

    async def b():
        n = await p.upsert_embeddings(A, list(emb.vectors().items()), model="minilm")
        q = (await emb.model.encode(["trading card games like pokemon"]))[0]
        print("  rows written with list of pairs:", n, "| query vec type", type(q).__name__)
        res = await p.hybrid_retrieve(A, query_embedding=q.tolist(), limit=5)
        print("  knn only :", [(c.concept_id, sorted(c.signals)) for c in res])
        res = await p.hybrid_retrieve(A, query_embedding=q.tolist(), fts_terms="pokemon", limit=8)
        print("  knn + fts:", [(c.concept_id, sorted(c.signals)) for c in res])

    await step("B. vector leg with an ai-parrot embedder", b())

    async def b2():
        q = (await emb.model.encode(["trading card games"]))[0]
        await p.hybrid_retrieve(A, query_embedding=q, limit=5)
        print("  numpy query accepted")

    await step("B2. numpy query vector", b2())

    async def c():
        for seeds in (["topic:pokemon"], ["person:steven"], ["person:steven", "topic:pokemon"], ["mail:1"]):
            res = await p.hybrid_retrieve(A, seeds=seeds, limit=20)
            print("  seeds", seeds, "->", [x.concept_id for x in res])

    await step("C. graph leg direction", c())

    async def d():
        await p.persist_graph(B, [node("globex:mail:9", "Secret pokemon deal", summary="globex only")], [])
        res = await p.hybrid_retrieve(A, fts_terms="secret", limit=5)
        print("  acme searches 'secret' ->", [x.concept_id for x in res])
        n, _ = await p.load_graph(A)
        print("  acme load_graph contains globex node:", any(x.node_id.startswith("globex") for x in n))

    await step("D. tenant isolation in one schema", d())

    async def e():
        await p.persist_graph(A, [node("promo:x", "Promo X", summary="NEW terms", sent_at="2026-05-01")], [])
        await p.persist_graph(A, [node("promo:x", "Promo X", summary="OLD terms", sent_at="2026-01-01")], [])
        for h in await p.history(A, "promo:x"):
            print("  ", h.summary, "| valid_from", h.valid_from.date(), "->", h.valid_to and h.valid_to.date())
        n, _ = await p.load_graph(A)
        print("  current:", next(x.summary for x in n if x.node_id == "promo:x"))

    await step("E. backfill: the older mail is ingested last", e())

    async def f():
        same = node("mail:4", "Payroll", summary="Payroll closes on Friday", sent_at="2026-04-03")
        same.embedding_ref = "faiss:99"
        await p.persist_graph(A, [same], [])
        print("  versions of mail:4 after identical re-ingest:", len(await p.history(A, "mail:4")))
        q = (await emb.model.encode(["payroll"]))[0]
        res = await p.hybrid_retrieve(A, query_embedding=q.tolist(), limit=10)
        print("  mail:4 still in knn leg:", any(x.concept_id == "mail:4" for x in res))

    await step("F. re-ingest with only a new faiss position", f())

    async def g():
        ref = body_file("The zorblax shipment is late")
        n = node("mail:6", "Logistics", summary="Shipping note", sent_at="2026-04-05")
        n.content_ref = ref
        await p.persist_graph(A, [n], [])
        print("  fts 'zorblax' ->", [x.concept_id for x in await p.hybrid_retrieve(A, fts_terms="zorblax")])

    await step("G. body text not searchable", g())

    async def h():
        _, es = await p.load_graph(A)
        e1 = next(x for x in es if x.source_id == "mail:1" and x.kind == R)
        print("  role tag after reload:", e1.domain_tags)

    await step("H. edge attributes", h())

    async def i():
        pool = await p._ensure_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch("""SELECT e.src FROM graphindex.edges e WHERE upper_inf(e.validity)
                   AND ((e.dst='person:steven' AND e.rel='references') OR (e.dst='topic:pokemon' AND e.rel='mentions'))
                   GROUP BY e.src HAVING count(DISTINCT e.dst)=2 ORDER BY 1""")
            print("  exhaustive intersection:", [r["src"] for r in rows])
        bulk = [node(f"bulk:{i}", f"Pokemon note {i}", summary="pokemon") for i in range(120)]
        await p.persist_graph(A, bulk, [])
        got = await p.hybrid_retrieve(A, fts_terms="pokemon", limit=20)
        print("  >120 matches exist; hybrid limit=20 returns", len(got), "with no total/truncated flag")

    await step("I. exhaustive crossing vs ranked cut", i())

    async def j():
        q = (await emb.model.encode(["payroll"]))[0].tolist()
        await p.upsert_embeddings(A, [("mail:1", q)], model="other-model")
        res = await p.hybrid_retrieve(A, query_embedding=q, limit=10)
        ids = [x.concept_id for x in res]
        print("  ids:", ids, "| mail:1 rows:", ids.count("mail:1"))

    await step("J. two embedding models for one node", j())

    async def k():
        await p.persist_graph(B, [node("person:steven", "Steven", ENT, summary="globex Steven")], [])
        n, _ = await p.load_graph(A)
        print("  acme now reads:", next(x.summary for x in n if x.node_id == "person:steven"))

    await step("K. two tenants use the same node id", k())

    async def m():
        await p.persist_graph(A, [node("dup", "Dup", summary="v1"), node("dup", "Dup", summary="v2")], [])
        print("  ", await p.history(A, "dup"))

    await step("L. two versions at the same instant", m())

    async def o():
        pool = await p._ensure_pool()
        async with pool.acquire() as conn:
            await conn.execute("INSERT INTO graphindex.nodes (concept_id, category) VALUES ('fut', 'concept')")
            await conn.execute(
                "INSERT INTO graphindex.node_versions (concept_id, title, validity, fts) VALUES "
                "('fut', 'future', tstzrange('2099-01-01', null), to_tsvector('simple', 'future'))"
            )
        n, _ = await p.load_graph(A)
        hits = await p.hybrid_retrieve(A, fts_terms="future")
        print("  load_graph sees it:", any(x.node_id == "fut" for x in n), "| hybrid sees it:", bool(hits))

    await step("M. future-dated version", o())

    async def q():
        await p.persist_graph(
            A,
            [node("mail:7", "Note")],
            [edge("mail:7", "person:steven", R, role="from"), edge("mail:7", "person:steven", R, role="cc")],
        )
        _, es = await p.load_graph(A)
        print("  edges stored:", sum(x.source_id == "mail:7" for x in es), "of 2")

    await step("N. sender who is also in cc", q())
    print("\n### O. HashingGraphEmbedder exposes vectors():", hasattr(HashingGraphEmbedder(384), "vectors"))

    await p.close()


asyncio.run(asyncio.wait_for(main(), 400))
