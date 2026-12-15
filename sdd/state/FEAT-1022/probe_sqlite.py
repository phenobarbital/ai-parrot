"""FEAT-1022 research probe: the SQLite graph backend with synthetic emails (invented data). Evidence, not a test."""

import asyncio
import hashlib
import sqlite3
import tempfile
from pathlib import Path
from parrot.knowledge.graphindex.persist_sqlite import SQLitePersistence
from parrot.knowledge.graphindex.factory import make_stub_tenant_context
from parrot.knowledge.graphindex.extractors.loader import _make_node_id
from parrot.knowledge.graphindex.schema import EdgeKind, NodeKind, UniversalEdge, UniversalNode, GraphUpdate

A, B = make_stub_tenant_context("acme"), make_stub_tenant_context("globex")


def node(i, s="", k=NodeKind.DOCUMENT, **t):
    return UniversalNode(node_id=i, kind=k, title=i, source_uri=f"mail://{i}", summary=s, domain_tags=t)


R, M = EdgeKind.REFERENCES, EdgeKind.MENTIONS


def edge(s, t, k, **g):
    return UniversalEdge(source_id=s, target_id=t, kind=k, domain_tags=g)


def db_files(folder):
    return sorted(f.name for f in folder.glob("*.db"))


async def main():
    d = Path(tempfile.mkdtemp())
    p = SQLitePersistence(d)
    ents = [node(x, k=NodeKind.CONCEPT) for x in ("person:steven", "person:maria", "topic:pokemon")]
    mails = [
        node("mail:1", "pokemon cards", sent_at="2026-03-01", subject="Weekly plan"),
        node("mail:2", "pokemon shelf", sent_at="2026-04-01", subject="Layout"),
        node("mail:3", "Steven asked about pokemon", sent_at="2026-04-02", subject="Re"),
        node("mail:4", "payroll", sent_at="2026-04-03", subject="Payroll"),
    ]
    es = [
        edge("mail:1", "person:steven", R, role=["from"]),
        edge("mail:2", "person:steven", R, role=["from"]),
        edge("mail:4", "person:steven", R, role=["from"]),
        edge("mail:3", "person:maria", R, role=["from"]),
        edge("mail:3", "person:steven", M),
        *(edge(f"mail:{i}", "topic:pokemon", M) for i in (1, 2, 3)),
    ]
    await p.persist_graph(A, ents + mails, es)
    await p.persist_graph(B, [node("person:steven", "globex Steven")], [])
    n, e = await p.load_graph(A)
    print(
        "1. acme Steven untouched by globex:",
        next(x.summary for x in n if x.node_id == "person:steven") != "globex Steven",
        "| files:",
        db_files(d),
    )
    db = sqlite3.connect(p._db_path(A))
    q = """SELECT n.node_id, json_extract(n.domain_tags,'$.subject') FROM nodes n JOIN edges e ON e.source_id=n.node_id
           WHERE ((e.target_id='person:steven' AND e.kind='references') OR (e.target_id='topic:pokemon' AND e.kind='mentions'))
             AND json_extract(n.domain_tags,'$.sent_at') >= ? GROUP BY n.node_id HAVING count(DISTINCT e.target_id)=2"""
    print(
        "2. crossing:",
        db.execute(q, ("2026-01-01",)).fetchall(),
        "| since april:",
        db.execute(q, ("2026-04-01",)).fetchall(),
    )
    print("3. role after reload:", next(x.domain_tags for x in e if x.source_id == "mail:1" and x.kind == R))

    def up(s, t):
        return GraphUpdate(nodes=[node("promo:x", s, sent_at=t)], agent_id="t", asserted_by="t")

    await p.apply_update(A, up("NEW", "2026-05-01"))
    await p.apply_update(A, up("OLD", "2026-01-01"))
    n, _ = await p.load_graph(A)
    print("4. late older load, current:", next(x.summary for x in n if x.node_id == "promo:x"))
    print(
        "5. fts 'cards':",
        db.execute("SELECT node_id FROM nodes_fts WHERE nodes_fts MATCH 'cards'").fetchall(),
        "| sqlite",
        sqlite3.sqlite_version,
    )
    f1, f2, f3 = b"price list v1", b"price list v1", b"price list v2"
    ids = [_make_node_id("sha256:" + hashlib.sha256(x).hexdigest(), "__root__") for x in (f1, f2, f3)]
    print("6. same bytes same id:", ids[0] == ids[1], "| edited file same id:", ids[0] == ids[2])
    await p.close()


asyncio.run(asyncio.wait_for(main(), 60))
