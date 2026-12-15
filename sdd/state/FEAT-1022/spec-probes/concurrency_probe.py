# ruff: noqa: B023
"""FEAT-1022 spec probe: concurrent ingestion of emails that share people (today's write path)."""

import asyncio
import os
import sys
import time

os.environ.setdefault("GRAPHINDEX_EMBEDDING_DIM", "3")
from parrot.knowledge.graphindex.factory import make_stub_tenant_context  # noqa: E402
from parrot.knowledge.graphindex.persist_postgres import PostgresPersistence  # noqa: E402
from parrot.knowledge.graphindex.schema import NodeKind, UniversalNode  # noqa: E402


def node(i, title="x"):
    return UniversalNode(node_id=i, kind=NodeKind.CONCEPT, title=title, source_uri=f"mailto:{i}")


async def main():
    ctx = make_stub_tenant_context("t")
    for label, order in (
        ("opposite order", lambda ns, k: ns if k % 2 else ns[::-1]),
        ("sorted by id", lambda ns, k: sorted(ns, key=lambda n: n.node_id)),
    ):
        p = PostgresPersistence(os.environ["GRAPHINDEX_PG_DSN"], schema="gi_conc_" + label.split()[0])
        await p._ensure_pool()
        errors, ok = {}, 0
        for r in range(15):
            people = [node(f"r{r}p{j}") for j in range(40)]
            res = await asyncio.gather(
                *(p.persist_graph(ctx, order([*people, node(f"r{r}mail{k}")], k), []) for k in range(8)),
                return_exceptions=True,
            )
            for x in res:
                if isinstance(x, Exception):
                    errors[type(x).__name__] = errors.get(type(x).__name__, 0) + 1
                else:
                    ok += 1
        nodes, _ = await p.load_graph(ctx)
        print(
            "CONC",
            label,
            "ok",
            ok,
            "of 120 | errors",
            errors,
            "| people with one current version:",
            len({n.node_id for n in nodes if "p" in n.node_id}) == len([n for n in nodes if "p" in n.node_id]),
        )
        await p.close()
    before = set(sys.modules)
    t = time.perf_counter()
    from parrot.knowledge.retrieval.lexicon import normalize_text

    print(
        "IMPORT lexicon adds",
        len(set(sys.modules) - before),
        "modules in",
        round(time.perf_counter() - t, 2),
        "s |",
        normalize_text("Pokémon ÑANDÚ"),
    )


asyncio.run(main())
