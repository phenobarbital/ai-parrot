"""Reference question of FEAT-1022: from MIME messages to every email where Steven talked about Pokemon."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from email.message import EmailMessage
from typing import Any

import pytest

from parrot.conf import GRAPHINDEX_PG_DSN
from parrot.knowledge.graphindex.crossing import EntityCondition, EntityQuery
from parrot.knowledge.graphindex.extractors.email_message import EmailExtractor
from parrot.knowledge.graphindex.factory import make_stub_tenant_context
from parrot.knowledge.graphindex.persist_postgres import PostgresPersistence
from parrot.knowledge.graphindex.persist_sqlite import SQLitePersistence

PG_DSN = GRAPHINDEX_PG_DSN
GUIDE = b"guide of returns"
STEVEN = {f"email:p{i}@x" for i in range(5)} | {"email:june@x"}


def _mail(mid: str, sender: str, body: str, date: str, file: str | None = None) -> bytes:
    message = EmailMessage()
    message["Message-ID"], message["From"], message["To"] = f"<{mid}@x>", sender, "maria@x.com"
    message["Subject"], message["Date"] = "news", date
    message.set_content(body)
    if file:
        message.add_attachment(GUIDE, maintype="application", subtype="octet-stream", filename=file)
    return message.as_bytes()


MAILBOX = [
    *(
        _mail(
            f"p{i}",
            "Steven Smith <steven@x.com>",
            ("We sell Pokémon cards", "About POKEMON")[i % 2],
            f"Mon, {5 + i:02d} Jan 2026 10:00:00 +0000",
            f"guide-{i}.bin" if i < 2 else None,
        )
        for i in range(5)
    ),
    _mail("june", "steven@x.com", "pokemon in june", "Mon, 01 Jun 2026 10:00:00 +0000"),
    _mail("maria", "Maria <maria@x.com>", "Steven told me about Pokemon", "Mon, 05 Jan 2026 10:00:00 +0000"),
    _mail("pikachu", "steven@x.com", "Pikachu rocks", "Mon, 05 Jan 2026 10:00:00 +0000"),
]


@pytest.fixture(params=["sqlite", "postgres"])
async def persistence(request: Any, tmp_path: Any) -> AsyncIterator[Any]:
    if request.param == "sqlite":
        yield SQLitePersistence(db_dir=tmp_path)
        return
    if not PG_DSN:
        pytest.skip("needs a disposable pgvector database in GRAPHINDEX_PG_DSN")
    backend = PostgresPersistence(PG_DSN, schema=f"graphindex_test_{uuid.uuid4().hex[:12]}")
    try:
        yield backend
    finally:
        pool = await backend._ensure_pool()
        async with pool.acquire() as conn:
            await conn.execute(f"DROP SCHEMA IF EXISTS {backend._schema} CASCADE")
        await backend.close()


async def _load(persistence: Any, ctx: Any, messages: list[bytes]) -> None:
    extractor = EmailExtractor()
    for raw in messages:
        await persistence.persist_graph(ctx, *await extractor.extract(raw))


async def test_reference_question(persistence: Any) -> None:
    """AC1: On both backends, find Steven and the six emails, newest first, with total == 6."""
    ctx = make_stub_tenant_context("test-tenant")
    await _load(persistence, ctx, MAILBOX)

    # 1. who is Steven?
    person_page = await persistence.find_by_entities(
        ctx, EntityQuery(text="steven", attributes={"entity_type": "person"})
    )
    assert person_page.total == 1
    steven_id = person_page.hits[0].node.node_id
    assert steven_id == "person:steven@x.com"

    # 2. every email he wrote that names Pokemon
    email_page = await persistence.find_by_entities(
        ctx,
        EntityQuery(
            entities=[EntityCondition(any_of=[steven_id], attributes={"roles": "from"})],
            text="pokemon",
            attributes={"entity_type": "email"},
        ),
    )
    assert email_page.total == 6
    assert {hit.node.node_id for hit in email_page.hits} == STEVEN
    # newest first: June email comes before January emails
    dates = [hit.date for hit in email_page.hits]
    assert dates == sorted(dates, reverse=True)


async def test_pages_add_up(persistence: Any) -> None:
    """AC2: With limit=2, three pages add up to the six without repetitions."""
    ctx = make_stub_tenant_context("test-tenant")
    await _load(persistence, ctx, MAILBOX)

    steven_id = "person:steven@x.com"
    all_hits: list[Any] = []
    cursor: str | None = None

    for _ in range(3):
        page = await persistence.find_by_entities(
            ctx,
            EntityQuery(
                entities=[EntityCondition(any_of=[steven_id], attributes={"roles": "from"})],
                text="pokemon",
                attributes={"entity_type": "email"},
                limit=2,
                cursor=cursor,
            ),
        )
        assert len(page.hits) == 2
        all_hits.extend(page.hits)
        cursor = page.next_cursor

    assert cursor is None  # no fourth page
    assert {hit.node.node_id for hit in all_hits} == STEVEN
    # no repetitions
    assert len(all_hits) == len({hit.node.node_id for hit in all_hits})


async def test_repeated_and_unordered_loads(persistence: Any) -> None:
    """AC3: Loading the mailbox twice and in any order changes nothing: one version for each node on Postgres."""
    ctx = make_stub_tenant_context("test-tenant")
    # First load in order
    await _load(persistence, ctx, MAILBOX)
    # Second load in reverse order
    await _load(persistence, ctx, list(reversed(MAILBOX)))

    steven_id = "person:steven@x.com"
    page = await persistence.find_by_entities(
        ctx,
        EntityQuery(
            entities=[EntityCondition(any_of=[steven_id], attributes={"roles": "from"})],
            text="pokemon",
            attributes={"entity_type": "email"},
        ),
    )
    assert page.total == 6
    assert {hit.node.node_id for hit in page.hits} == STEVEN

    # On Postgres, check that each node has exactly one version
    if hasattr(persistence, "history"):
        for email_id in STEVEN:
            versions = await persistence.history(ctx, email_id)
            assert len(versions) == 1, f"{email_id} has {len(versions)} versions, expected 1"


async def test_emails_that_share_a_file(persistence: Any) -> None:
    """AC4: The two emails with the same file are the ones that contain the attachment node."""
    import hashlib

    ctx = make_stub_tenant_context("test-tenant")
    await _load(persistence, ctx, MAILBOX)

    # Find the attachment node by its checksum (GUIDE content)
    # The node_id is computed as _make_node_id(uri, "__root__") which is a 16-char hex SHA-1 prefix
    checksum = hashlib.sha256(GUIDE).hexdigest()
    uri = f"sha256:{checksum}"
    # _make_node_id computes sha1 of "{uri}::__root__" and takes first 16 chars
    attachment_id = hashlib.sha1(f"{uri}::__root__".encode()).hexdigest()[:16]

    # Find emails that contain this attachment
    page = await persistence.find_by_entities(
        ctx,
        EntityQuery(
            entities=[EntityCondition(any_of=[attachment_id], relation="contains")],
            attributes={"entity_type": "email"},
        ),
    )
    # p0 and p1 have the attachment
    assert page.total == 2
    email_ids = {hit.node.node_id for hit in page.hits}
    assert email_ids == {"email:p0@x", "email:p1@x"}

    # Check that each edge has its own file name
    # Load the edges to verify file_names attribute
    nodes, edges = await persistence.load_graph(ctx)
    email_to_attachment_edges = [
        e for e in edges if e.source_id in email_ids and e.target_id == attachment_id and e.kind.value == "contains"
    ]
    assert len(email_to_attachment_edges) == 2
    file_names = {tuple(e.domain_tags.get("file_names", [])) for e in email_to_attachment_edges}
    # Each edge has its own file name
    assert file_names == {("guide-0.bin",), ("guide-1.bin",)}
