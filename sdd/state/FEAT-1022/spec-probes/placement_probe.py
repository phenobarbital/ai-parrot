# ruff: noqa: B007, B023, B905, E731
"""FEAT-1022 spec probe: the final placement routine (nodes and edges), exact undo, two-form FTS."""

import asyncio
import os
import random
import unicodedata
from datetime import datetime, timedelta, timezone

os.environ.setdefault("GRAPHINDEX_EMBEDDING_DIM", "3")
from parrot.knowledge.graphindex.persist_postgres import PostgresPersistence

S = "gi_place"
D = lambda n: datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=n)  # noqa: E731
TABLES = {"node_versions": ("version_id", "concept_id"), "edges": ("edge_id", "src")}


async def place(c, table, key, content, when=None):
    """Return (row_id, undo); undo = [(id, prior_lo, prior_up, after_lo, after_up)], prior (None, None) = created here."""
    pk, kc = TABLES[table]
    val = "content_hash" if table == "node_versions" else "source_id"
    t = await c.fetchval("SELECT least(coalesce($1::timestamptz, now()), now())", when)
    sel = f"SELECT {pk} id, {val} h, lower(validity) lo, upper(validity) up FROM {S}.{table} WHERE {kc}=$1 AND "
    cov = await c.fetchrow(sel + "validity @> $2::timestamptz", key, t)
    end = await c.fetchval(
        f"SELECT min(lower(validity)) FROM {S}.{table} WHERE {kc}=$1 AND lower(validity) > $2", key, t
    )
    if cov and cov["h"] == content and cov["up"] == end and (when is None or cov["lo"] == t):
        return cov["id"], []
    undo = []
    if cov:
        after = await c.fetchrow(
            f"UPDATE {S}.{table} SET validity=tstzrange(lower(validity),$2) WHERE {pk}=$1 RETURNING lower(validity) lo, upper(validity) up",
            cov["id"],
            t,
        )
        undo.append((cov["id"], cov["lo"], cov["up"], after["lo"], after["up"]))
    if table == "node_versions":
        rid = await c.fetchval(
            f"INSERT INTO {S}.node_versions(concept_id,title,content_hash,validity) VALUES($1,$2,$2,tstzrange($3,$4)) RETURNING version_id",
            key,
            content,
            t,
            end,
        )
    else:
        rid = await c.fetchval(
            f"INSERT INTO {S}.edges(src,dst,rel,source_id,validity) VALUES($1,'x','references',$2,tstzrange($3,$4)) RETURNING edge_id",
            key,
            content,
            t,
            end,
        )
    undo.append((rid, None, None, t, end))
    return rid, undo


async def undo_(c, table, undo):
    """Restore the recorded ranges; refuse (False) when any touched row moved since."""
    pk, _ = TABLES[table]
    for rid, _lo, _up, alo, aup in undo:
        now_ = await c.fetchrow(f"SELECT lower(validity) lo, upper(validity) up FROM {S}.{table} WHERE {pk}=$1", rid)
        if (now_["lo"], now_["up"]) != (alo, aup):
            return False
    for rid, lo, up, _a, _b in reversed(undo):
        await c.execute(
            f"UPDATE {S}.{table} SET validity=CASE WHEN $2::timestamptz IS NULL THEN 'empty'::tstzrange ELSE tstzrange($2,$3) END WHERE {pk}=$1",
            rid,
            lo,
            up,
        )
    return True


async def ranges(c, table, key):
    pk, kc = TABLES[table]
    val = "content_hash" if table == "node_versions" else "source_id"
    return [
        tuple(r)
        for r in await c.fetch(
            f"SELECT {val}, lower(validity), upper(validity) FROM {S}.{table} WHERE {kc}=$1 AND NOT isempty(validity) ORDER BY 2",
            key,
        )
    ]


async def main():
    p = PostgresPersistence(os.environ["GRAPHINDEX_PG_DSN"], schema=S)
    pool = await p._ensure_pool()
    async with pool.acquire() as c:
        await c.execute(
            f"INSERT INTO {S}.nodes(concept_id,category) SELECT x,'concept' FROM unnest($1::text[]) x",
            ["steven", "late"] + [f"r{i}" for i in range(60)],
        )
        for i in reversed(range(200)):
            await place(c, "node_versions", "steven", "Steven")
        print("200 undated loads, same content -> versions:", len(await ranges(c, "node_versions", "steven")))
        # random order must always end with the newest date current, contiguous history, no overlap; every undo is exact
        rnd = random.Random(7)
        ok_cur = ok_hist = ok_undo = n = 0
        for table in TABLES:
            for i in range(60):
                if table == "edges":
                    pass
                key = f"r{i}"
                loads = [(rnd.randrange(300), rnd.choice("abc")) for _ in range(12)]
                truth = {}
                for day, content in loads:
                    before = await ranges(c, table, key)
                    _, u = await place(c, table, key, content, D(day))
                    after = await ranges(c, table, key)
                    if u:
                        await undo_(c, table, u)
                        n += 1
                        ok_undo += (await ranges(c, table, key)) == before
                        await place(c, table, key, content, D(day))
                        assert await ranges(c, table, key) == after
                    truth[day] = content
                rows = await ranges(c, table, key)
                ok_cur += rows[-1][0] == truth[max(truth)] and rows[-1][2] is None
                at = lambda d: next(
                    r[0] for r in rows if r[1] <= D(d) and (r[2] is None or D(d) < r[2])
                )  # noqa: E731,B023
                ok_hist += all(at(d) == v for d, v in truth.items()) and all(
                    a[2] == b[1] for a, b in zip(rows, rows[1:])
                )
        print(
            f"random loads: newest is current {ok_cur}/120 | history right at every date {ok_hist}/120 | exact undo {ok_undo}/{n}"
        )
        for table in TABLES:
            k = "late"
            await place(c, table, k, "jan", D(0))
            _, u1 = await place(c, table, k, "feb", D(31))
            await place(c, table, k, "feb15", D(45))
            before = await ranges(c, table, k)
            print(
                table,
                "undo under a later nested write -> applied:",
                await undo_(c, table, u1),
                "| unchanged:",
                await ranges(c, table, k) == before,
            )
            _, u = await place(c, table, k, "feb15", D(45))
            print(table, "same load again -> rows written:", len(u))
            await place(c, table, k, "future", datetime(2031, 1, 1, tzinfo=timezone.utc))
            r = await ranges(c, table, k)
            print(
                table,
                "future date -> current:",
                r[-1][0],
                "| starts in the past:",
                r[-1][1] <= datetime.now(timezone.utc) + timedelta(seconds=5),
            )
            await c.execute(
                f"UPDATE {S}.{table} SET validity=tstzrange(lower(validity),now()) WHERE {TABLES[table][1]}='late' AND upper_inf(validity)"
            )
            await place(c, table, k, "back", None)
            print(table, "undated load after a removal -> current:", (await ranges(c, table, k))[-1][0])
        fold = lambda s: "".join(
            ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch)
        )  # noqa: E731
        for text in ("hablamos de Pokémon", "hablamos de pokemon"):
            for q in ("pokemon", "pokémon", "pokemon digimon"):
                doc = text if fold(text) == text else f"{text} {fold(text)}"
                print(
                    "FTS",
                    repr(text),
                    "~",
                    repr(q),
                    await c.fetchval(
                        "SELECT to_tsvector('simple',$1) @@ (plainto_tsquery('simple',$2) || plainto_tsquery('simple',$3))",
                        doc,
                        q,
                        fold(q),
                    ),
                )
    await p.close()


asyncio.run(main())
