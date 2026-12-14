"""FEAT-1022 spec probe: entity crossing, inbound graph hop, FTS cap, dated SQLite upsert, tool parameter shape."""

import asyncio
import json
import os
import random
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone

os.environ.setdefault("GRAPHINDEX_EMBEDDING_DIM", "3")

from pydantic import BaseModel, Field  # noqa: E402

from parrot.knowledge.graphindex.persist_postgres import PostgresPersistence  # noqa: E402
from parrot.tools.toolkit import AbstractToolkit  # noqa: E402

S = "gi_cross"
FTS_MAX = 500_000


def fold(s):
    return "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))


def fts_text(*parts):
    raw = " ".join(p for p in parts if p)
    both = raw if fold(raw) == raw else f"{raw[: len(raw)]} {fold(raw)}"
    if len(both.encode()) <= FTS_MAX:
        return both
    half = raw.encode()[: FTS_MAX // 2].decode("utf-8", "ignore")
    return f"{half} {fold(half)}".encode()[:FTS_MAX].decode("utf-8", "ignore")


class Cond(BaseModel):
    any_of: list[str] = Field(min_length=1)
    relation: str | None = None
    attributes: dict[str, str | int | float | bool] = Field(default_factory=dict)


def attr_sql(col, attrs, ph):
    out = []
    for k, v in attrs.items():
        out.append(f"({col} @> {ph(json.dumps({k: v}))}::jsonb OR {col} @> {ph(json.dumps({k: [v]}))}::jsonb)")
    return out


async def find(c, conds, attrs=None, text=None, lo=None, hi=None, after=None, limit=3):
    params = []

    def ph(v):
        params.append(v)
        return f"${len(params)}"

    where = ["upper_inf(nv.validity)"]
    for cond in conds:
        ids, extra = ph(cond.any_of), []
        if cond.relation:
            extra.append(f"e.rel = {ph(cond.relation)}")
        extra += attr_sql("e.domain_tags", cond.attributes, ph)
        tail = "".join(f" AND {x}" for x in extra)
        where.append(
            f"nv.concept_id IN (SELECT e.src FROM {S}.edges e WHERE e.dst = ANY({ids}::text[]) AND upper_inf(e.validity){tail}"
            f" UNION SELECT e.dst FROM {S}.edges e WHERE e.src = ANY({ids}::text[]) AND upper_inf(e.validity){tail})"
        )
    where += attr_sql("nv.domain_tags", attrs or {}, ph)
    if text:
        where.append(
            f"nv.fts @@ (websearch_to_tsquery('simple',{ph(text)}) || websearch_to_tsquery('simple',{ph(fold(text))}))"
        )
    if lo:
        where.append(f"lower(nv.validity) >= {ph(lo)}")
    if hi:
        where.append(f"lower(nv.validity) < {ph(hi)}")
    base = f"FROM {S}.node_versions nv JOIN {S}.nodes n USING (concept_id) WHERE {' AND '.join(where)}"
    total = await c.fetchval(f"SELECT count(*) {base}", *params)
    key = (
        f" AND (lower(nv.validity), nv.concept_id) < ({ph(after[0])}::timestamptz, {ph(after[1])}::text)"
        if after
        else ""
    )
    rows = await c.fetch(
        f"SELECT nv.concept_id id, lower(nv.validity) d {base}{key} ORDER BY lower(nv.validity) DESC, nv.concept_id DESC LIMIT {ph(limit)}::int",
        *params,
    )
    return total, rows


async def main():
    p = PostgresPersistence(os.environ["GRAPHINDEX_PG_DSN"], schema=S)
    pool = await p._ensure_pool()
    day = lambda n: datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=n)  # noqa: E731
    async with pool.acquire() as c:
        await c.execute(f"ALTER TABLE {S}.edges ADD COLUMN IF NOT EXISTS domain_tags jsonb")
        await c.execute(
            f"CREATE INDEX IF NOT EXISTS nv_tags ON {S}.node_versions USING gin (domain_tags jsonb_path_ops)"
        )

        async def node(i, title, body="", tags=None, when=None):
            await c.execute(f"INSERT INTO {S}.nodes(concept_id,category) VALUES($1,'document')", i)
            return await c.fetchval(
                f"INSERT INTO {S}.node_versions(concept_id,title,body,domain_tags,fts,validity) VALUES($1,$2,$3,$4::jsonb,"
                "to_tsvector('simple',$5),tstzrange(coalesce($6,now()),null)) RETURNING version_id",
                i,
                title,
                body,
                json.dumps(tags or {}),
                fts_text(title, body),
                when,
            )

        async def edge(a, b, rel, **tags):
            await c.execute(
                f"INSERT INTO {S}.edges(src,dst,rel,domain_tags) VALUES($1,$2,$3,$4::jsonb)",
                a,
                b,
                rel,
                json.dumps(tags),
            )

        await node("p:steven", "steven@x.com", "steven x com")
        await node("p:maria", "maria@x.com", "maria x com")
        vids = {}
        for i in range(7):
            vids[i] = await node(
                f"e{i}",
                f"mail {i}",
                "hablamos de Pokémon" if i != 3 else "Pikachu",
                {"entity_type": "email", "to": ["maria@x.com"]},
                day(i // 2),
            )
            await edge(f"e{i}", "p:steven", "references", roles=["from"])
            await edge(f"e{i}", "p:maria", "references", roles=["to"])
        await node("m0", "de maria", "Steven y Pokemon", {"entity_type": "email", "to": ["steven@x.com"]}, day(9))
        await edge("m0", "p:maria", "references", roles=["from"])
        await edge("m0", "p:steven", "references", roles=["to", "cc"])

        steven = Cond(any_of=["p:steven"], relation="references", attributes={"roles": "from"})
        seen, after = [], None
        while True:
            total, rows = await find(c, [steven], text="pokemon", after=after)
            if not rows:
                break
            seen += [r["id"] for r in rows]
            after = (rows[-1]["d"], rows[-1]["id"])
        print("A steven(from)+pokemon total", total, "paged", seen, "unique", len(set(seen)) == len(seen) == total)
        print(
            "B steven as cc",
            [r["id"] for r in (await find(c, [Cond(any_of=["p:steven"], attributes={"roles": "cc"})]))[1]],
        )
        print(
            "C steven(from) AND maria(to)",
            (await find(c, [steven, Cond(any_of=["p:maria"], attributes={"roles": "to"})]))[0],
        )
        print("D attribute only to=maria", (await find(c, [], attrs={"to": "maria@x.com", "entity_type": "email"}))[0])
        print("E date range", (await find(c, [steven], lo=day(1), hi=day(2)))[0])

        # inbound first hop, then outgoing
        hood = f"""WITH RECURSIVE hood AS (
            SELECT s AS id, 0 AS depth FROM unnest($1::text[]) s
            UNION SELECT x.id, h.depth+1 FROM hood h JOIN LATERAL (
                SELECT e.dst AS id FROM {S}.edges e WHERE e.src = h.id AND upper_inf(e.validity)
                UNION ALL SELECT e.src FROM {S}.edges e WHERE e.dst = h.id AND h.depth = 0 AND upper_inf(e.validity)
            ) x ON true WHERE h.depth < 5)
            SELECT id, min(depth) d FROM hood GROUP BY id ORDER BY 2, 1"""
        print("F hood from a person", [(r["id"], r["d"]) for r in await c.fetch(hood, ["p:steven"])])

        # vector follows an unchanged text, is dropped when the text changes
        await c.execute(
            f"INSERT INTO {S}.embeddings(concept_id,version_id,model,embedding) VALUES('e0',$1,'m','[1,0,0]')", vids[0]
        )
        copy = f"""INSERT INTO {S}.embeddings (concept_id, version_id, model, embedding)
            SELECT n.concept_id, n.version_id, b.model, b.embedding FROM {S}.node_versions n
            JOIN {S}.node_versions o ON o.version_id = $1 JOIN {S}.embeddings b ON b.version_id = o.version_id
            WHERE n.version_id = $2 AND (o.title, o.summary, o.body) IS NOT DISTINCT FROM (n.title, n.summary, n.body)
            ON CONFLICT DO NOTHING"""
        for label, body in (("same text", "hablamos de Pokémon"), ("new text", "otra cosa")):
            async with c.transaction():
                await c.execute(
                    f"UPDATE {S}.node_versions SET validity=tstzrange(lower(validity),now()) WHERE version_id=$1",
                    vids[0],
                )
                new = await c.fetchval(
                    f"INSERT INTO {S}.node_versions(concept_id,title,body) VALUES('e0','mail 0',$1) RETURNING version_id",
                    body,
                )
                await c.execute(copy, vids[0], new)
                print(
                    "G",
                    label,
                    "-> vectors on the new version",
                    await c.fetchval(f"SELECT count(*) FROM {S}.embeddings WHERE version_id=$1", new),
                )
            vids[0] = new

        # adversarial bodies must never break a write
        rnd = random.Random(1)
        bodies = {
            "2 MB unique ascii": " ".join(f"{rnd.getrandbits(40):x}" for _ in range(200_000)),
            "2-char cyrillic": " ".join(
                chr(0x430 + rnd.randrange(32)) + chr(0x430 + rnd.randrange(32)) + chr(0x430 + rnd.randrange(32))
                for _ in range(400_000)
            ),
            "accented": " ".join("é" + f"{rnd.getrandbits(24):x}" for _ in range(300_000)),
            "cjk": " ".join(chr(0x4E00 + rnd.randrange(20000)) for _ in range(400_000)),
            "one long word": "a" * 3_000_000,
            "hangul": " ".join(chr(0xAC00 + rnd.randrange(11000)) for _ in range(400_000)),
        }
        for label, body in bodies.items():
            try:
                n = await c.fetchval("SELECT length(to_tsvector('simple',$1))", fts_text("t", body))
                print("H", label, "ok, lexemes", n)
            except Exception as exc:  # noqa: BLE001
                print("H", label, "FAILED", type(exc).__name__, str(exc)[:80])
        for label, bad in (("NUL", "a\x00b"), ("lone surrogate", "a\udce9b")):
            try:
                await c.fetchval("SELECT $1::text", bad)
                print("I", label, "accepted")
            except Exception as exc:  # noqa: BLE001
                print("I", label, "rejected by the driver/server:", type(exc).__name__)
    await p.close()

    # SQLite: dated upsert and attribute matching with json_each
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE nodes(node_id TEXT PRIMARY KEY, title TEXT, domain_tags TEXT, valid_from TEXT)")
    db.execute("INSERT INTO nodes VALUES('old','legacy','{}',NULL)")
    up = (
        "INSERT INTO nodes VALUES(?,?,?,?) ON CONFLICT(node_id) DO UPDATE SET title=excluded.title, domain_tags=excluded.domain_tags,"
        " valid_from=excluded.valid_from WHERE excluded.valid_from >= coalesce(nodes.valid_from,'')"
    )
    iso = lambda d: d.astimezone(timezone.utc).isoformat(timespec="microseconds")  # noqa: E731
    for t, d in (("may", day(120)), ("jan", day(0)), ("may-v2", day(120))):
        cur = db.execute(up, ("promo", t, json.dumps({"to": ["a", "b"], "o": "x", "n": 3, "flag": True}), iso(d)))
        print(
            "J sqlite load",
            t,
            "rows",
            cur.rowcount,
            "->",
            db.execute("SELECT title FROM nodes WHERE node_id='promo'").fetchone()[0],
        )
    db.execute(up, ("old", "dated", "{}", iso(day(0))))
    print(
        "J legacy row without date replaced:", db.execute("SELECT title FROM nodes WHERE node_id='old'").fetchone()[0]
    )
    q = "SELECT count(*) FROM nodes n WHERE EXISTS (SELECT 1 FROM json_each(n.domain_tags, ?) j WHERE j.value = ?)"
    print(
        "K sqlite attributes",
        {
            str((k, v)): db.execute(q, (f'$."{k}"', v)).fetchone()[0]
            for k, v in (("to", "a"), ("to", "z"), ("o", "x"), ("n", 3), ("flag", True), ("missing", "x"))
        },
    )

    class Probe(AbstractToolkit):
        """Probe."""

        async def crossing(
            self,
            entities: list[Cond] | None = None,
            attributes: dict[str, str | int | float | bool] | None = None,
            text: str | None = None,
        ) -> dict:
            """Cross entities.

            Args:
                entities: Conditions.
                attributes: Attributes.
                text: Text.
            """
            return {"types": [type(e).__name__ for e in entities or []], "attributes": attributes}

    tool = next(t for t in Probe().get_tools() if t.name.endswith("crossing"))
    res = await tool.execute(entities=[{"any_of": ["p:steven"], "attributes": {"roles": "from"}}], attributes={"n": 3})
    print("L tool receives", res.result, "| schema has any_of:", "any_of" in json.dumps(tool.get_schema()))


asyncio.run(main())
