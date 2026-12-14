"""Unit tests for parrot.knowledge.graphindex.extractors.email_message."""

from __future__ import annotations

import asyncio
import hashlib
import os
import random
import subprocess
import sys
from datetime import datetime, timezone
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.knowledge.graphindex.builder import GraphIndexBuilder
from parrot.knowledge.graphindex.extractors.email_message import EmailExtractor
from parrot.knowledge.graphindex.extractors.loader import LoaderExtractor, PlainTextLoader, _make_node_id
from parrot.knowledge.graphindex.schema import EdgeKind, NodeKind, UniversalEdge, UniversalNode


def _walk_strings(value: Any):
    """Yield every string nested inside a dumped model structure."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _walk_strings(key)
            yield from _walk_strings(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _walk_strings(item)


def _assert_clean_postgres_text(nodes, edges) -> None:
    """Assert every serialized node/edge string is valid UTF-8 and free of NUL and lone surrogates."""
    for item in [*nodes, *edges]:
        dumped_json = item.model_dump_json()
        assert "\x00" not in dumped_json
        dumped_json.encode("utf-8")
        for text in _walk_strings(item.model_dump()):
            assert "\x00" not in text
            text.encode("utf-8")


def _build_sample_email() -> bytes:
    msg = EmailMessage()
    msg["Message-ID"] = "<msg-2@example.com>"
    msg["From"] = '"Steven, Jr" <Steven@X.com>'
    msg["To"] = "Maria <maria@x.com>, bob@x.com"
    msg["Cc"] = "Carol <CAROL@X.COM>"
    msg["Bcc"] = "hidden@x.com"
    msg["Subject"] = "Pokemon deck update"
    msg["Date"] = "Mon, 15 Jan 2024 12:30:00 +0200"
    msg["In-Reply-To"] = "<msg-1@example.com>"
    msg["References"] = "<root-0@example.com> <msg-1@example.com>"
    msg.set_content("Let us trade Pikachu tomorrow.\n")
    return msg.as_bytes()


@pytest.mark.asyncio
async def test_mapping_of_headers():
    extractor = EmailExtractor()
    raw = _build_sample_email()

    nodes, edges = await extractor.extract(raw, origin="inbox/work")

    expected_date = datetime(2024, 1, 15, 10, 30, 0, tzinfo=timezone.utc)

    # First node is the email document.
    email = nodes[0]
    assert email.node_id == "email:msg-2@example.com"
    assert email.kind == NodeKind.DOCUMENT
    assert email.title == "Pokemon deck update"
    assert email.source_uri == "email:msg-2@example.com"
    assert email.source_date == expected_date
    assert email.body == "Let us trade Pikachu tomorrow."
    assert email.summary is not None
    assert "Steven, Jr <steven@x.com>" in email.summary
    assert "Maria <maria@x.com>" in email.summary
    assert "bob@x.com" in email.summary
    assert "Carol <carol@x.com>" in email.summary
    assert email.domain_tags == {
        "entity_type": "email",
        "message_id": "msg-2@example.com",
        "subject": "Pokemon deck update",
        "from": ["steven@x.com"],
        "to": ["maria@x.com", "bob@x.com"],
        "cc": ["carol@x.com"],
        "bcc": ["hidden@x.com"],
        "in_reply_to": "msg-1@example.com",
        "origin": "inbox/work",
    }

    # Thread node is undated with stable content.
    nodes_by_id = {node.node_id: node for node in nodes}
    thread = nodes_by_id["thread:root-0@example.com"]
    assert thread.kind == NodeKind.CONCEPT
    assert thread.title == "root-0@example.com"
    assert thread.source_uri == "thread:root-0@example.com"
    assert thread.source_date is None
    assert thread.body is None
    assert thread.domain_tags == {"entity_type": "thread"}

    # Person nodes are undated, lowercased, and store address words in body (never display name).
    steven = nodes_by_id["person:steven@x.com"]
    assert steven.kind == NodeKind.CONCEPT
    assert steven.title == "steven@x.com"
    assert steven.source_uri == "person:steven@x.com"
    assert steven.source_date is None
    assert steven.body == "steven x com"
    assert steven.domain_tags == {"entity_type": "person"}
    assert "Jr" not in (steven.title + " " + (steven.body or ""))

    # Edges carry the email date and roles/names.
    edges_by_key = {(e.source_id, e.target_id, e.kind): e for e in edges}
    thread_edge = edges_by_key[("thread:root-0@example.com", "email:msg-2@example.com", EdgeKind.CONTAINS)]
    assert thread_edge.source_date == expected_date
    assert thread_edge.domain_tags == {}

    steven_edge = edges_by_key[("email:msg-2@example.com", "person:steven@x.com", EdgeKind.REFERENCES)]
    assert steven_edge.source_date == expected_date
    assert steven_edge.domain_tags == {"roles": ["from"], "name": "Steven, Jr"}

    bob_edge = edges_by_key[("email:msg-2@example.com", "person:bob@x.com", EdgeKind.REFERENCES)]
    assert bob_edge.source_date == expected_date
    assert bob_edge.domain_tags == {"roles": ["to"]}

    carol_edge = edges_by_key[("email:msg-2@example.com", "person:carol@x.com", EdgeKind.REFERENCES)]
    assert carol_edge.domain_tags == {"roles": ["cc"], "name": "Carol"}

    hidden_edge = edges_by_key[("email:msg-2@example.com", "person:hidden@x.com", EdgeKind.REFERENCES)]
    assert hidden_edge.domain_tags == {"roles": ["bcc"]}

    # Extracting the same message twice gives equal nodes and edges.
    nodes_again, edges_again = await extractor.extract(raw, origin="inbox/work")
    assert nodes_again == nodes
    assert edges_again == edges


@pytest.mark.asyncio
async def test_sender_also_in_cc_has_both_roles():
    msg = EmailMessage()
    msg["Message-ID"] = "<self-cc@example.com>"
    msg["From"] = "Steven <steven@x.com>"
    msg["To"] = "maria@x.com"
    msg["Cc"] = "STEVEN@X.COM"
    msg["Date"] = "Tue, 16 Jan 2024 09:00:00 +0000"
    msg.set_content("Keeping myself in copy.")

    nodes, edges = await EmailExtractor().extract(msg.as_bytes())

    person_nodes = [n for n in nodes if n.domain_tags.get("entity_type") == "person"]
    assert [n.node_id for n in person_nodes] == ["person:steven@x.com", "person:maria@x.com"]

    steven_edges = [e for e in edges if e.target_id == "person:steven@x.com"]
    assert len(steven_edges) == 1
    assert steven_edges[0].kind == EdgeKind.REFERENCES
    assert steven_edges[0].domain_tags == {"roles": ["from", "cc"], "name": "Steven"}

    email = nodes[0]
    assert email.domain_tags["from"] == ["steven@x.com"]
    assert email.domain_tags["cc"] == ["steven@x.com"]


@pytest.mark.asyncio
async def test_thread_root():
    extractor = EmailExtractor()

    # 1. References wins over In-Reply-To and Message-ID.
    msg_refs = EmailMessage()
    msg_refs["Message-ID"] = "<m3@x.com>"
    msg_refs["In-Reply-To"] = "<m2@x.com>"
    msg_refs["References"] = "<m1@x.com> <m2@x.com>"
    msg_refs.set_content("body")
    nodes, edges = await extractor.extract(msg_refs.as_bytes())
    assert nodes[1].node_id == "thread:m1@x.com"
    assert edges[0].source_id == "thread:m1@x.com"

    # 2. Only In-Reply-To -> uses In-Reply-To as thread root.
    msg_reply = EmailMessage()
    msg_reply["Message-ID"] = "<m2@x.com>"
    msg_reply["In-Reply-To"] = "<m1@x.com>"
    msg_reply.set_content("body")
    nodes, edges = await extractor.extract(msg_reply.as_bytes())
    assert nodes[1].node_id == "thread:m1@x.com"
    assert edges[0].source_id == "thread:m1@x.com"

    # 3. Neither References nor In-Reply-To -> uses own Message-ID.
    msg_first = EmailMessage()
    msg_first["Message-ID"] = "<m1@x.com>"
    msg_first.set_content("body")
    nodes, edges = await extractor.extract(msg_first.as_bytes())
    assert nodes[1].node_id == "thread:m1@x.com"
    assert edges[0].source_id == "thread:m1@x.com"


@pytest.mark.asyncio
async def test_html_only_body():
    msg = EmailMessage()
    msg["Message-ID"] = "<html-only@x.com>"
    msg["Subject"] = "HTML notice"
    msg.set_content(
        "<html><head><style>body { color: red; }</style>"
        "<script>alert('boom');</script></head>"
        "<body><h1>Hello &amp; welcome</h1><p>Only <b>visible</b>&nbsp;text.</p></body></html>",
        subtype="html",
    )

    nodes, _ = await EmailExtractor().extract(msg.as_bytes())
    body = nodes[0].body
    assert body is not None
    assert "Hello & welcome" in body
    assert "Only visible text." in body
    assert "<" not in body
    assert "color: red" not in body
    assert "alert" not in body

    # Multipart/alternative prefers plain text over HTML.
    mixed = EmailMessage()
    mixed["Message-ID"] = "<mixed@x.com>"
    mixed.set_content("Plain version wins.")
    mixed.add_alternative("<p>HTML version ignored.</p>", subtype="html")
    mixed_nodes, _ = await EmailExtractor().extract(mixed.as_bytes())
    assert mixed_nodes[0].body == "Plain version wins."


_MALFORMED_MESSAGES = [
    pytest.param(
        b"Message-ID: <no-date@x.com>\r\nFrom: a@x.com\r\nSubject: No date\r\n\r\nHello",
        id="no-date",
    ),
    pytest.param(
        b"Message-ID: <bad-date@x.com>\r\nDate: not a real date\r\nFrom: a@x.com\r\n\r\nHello",
        id="bad-date",
    ),
    pytest.param(
        b"Message-ID: <minus-zero@x.com>\r\nDate: Mon, 1 Jan 2024 10:00:00 -0000\r\nFrom: a@x.com\r\n\r\nHello",
        id="minus-0000-date",
    ),
    pytest.param(
        b"Message-ID: <bad-addr@x.com>\r\n"
        b"From: not-an-address, <has space@x.com>, " + (b"a" * 330 + b"@x.com") + b"\r\n\r\nHello",
        id="bad-address",
    ),
    pytest.param(
        b"From: \xff@x.com\r\nSubject: bad byte\r\n\r\nHello",
        id="invalid-utf8-from",
    ),
    pytest.param(
        b"Message-ID: <unk-cs@x.com>\r\nContent-Type: text/plain; charset=x-unknown-999\r\n\r\nHello world",
        id="unknown-charset",
    ),
    pytest.param(
        b"Message-ID: <bad-b64@x.com>\r\n"
        b"Content-Type: text/plain\r\n"
        b"Content-Transfer-Encoding: base64\r\n\r\n"
        b"!!!not valid base64===",
        id="bad-base64",
    ),
    pytest.param(
        b"From: a@x.com\r\nSubject: No message id\r\n\r\nBody without id",
        id="no-message-id",
    ),
    pytest.param(
        b"Message-ID: <>\r\nFrom: a@x.com\r\n\r\nEmpty angle brackets",
        id="empty-angle-brackets-message-id",
    ),
    pytest.param(
        b"Message-ID: <" + (b"x" * 5_000) + b"@x.com>\r\nFrom: a@x.com\r\n\r\nHuge id",
        id="5000-char-message-id",
    ),
    pytest.param(
        b"Message-ID: <nul@x.com>\r\nFrom: a@x.com\r\nSubject: Hi\x00there\r\n\r\nBody\x00with\x00nuls",
        id="nul-bytes",
    ),
    pytest.param(
        b"Message-ID: <utf7@x.com>\r\nContent-Type: text/plain; charset=utf-7\r\n\r\nHello +2AA- world",
        id="utf7-lone-surrogate",
    ),
    pytest.param(
        b"Message-ID: <no-boundary@x.com>\r\nContent-Type: multipart/mixed\r\n\r\nOrphan payload",
        id="multipart-without-boundary",
    ),
    pytest.param(
        b"Just plain text with no headers whatsoever.",
        id="plain-text-only",
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", _MALFORMED_MESSAGES)
async def test_malformed_messages(raw: bytes):
    nodes, edges = await EmailExtractor().extract(raw)
    assert len(nodes) >= 2
    assert nodes[0].kind == NodeKind.DOCUMENT
    assert nodes[1].domain_tags.get("entity_type") == "thread"
    assert len(edges) >= 1
    assert edges[0].kind == EdgeKind.CONTAINS
    _assert_clean_postgres_text(nodes, edges)

    # Check specific invariants for key malformed cases.
    if b"10:00:00 -0000" in raw:
        assert nodes[0].source_date == datetime(2024, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    if b"Message-ID: <>" in raw or (b"x" * 5_000) in raw or b"No message id" in raw:
        expected_id = f"sha256:{hashlib.sha256(raw).hexdigest()}"
        assert nodes[0].node_id == f"email:{expected_id}"
        assert nodes[1].node_id == f"thread:{expected_id}"


def _build_sample_email_with_attachments() -> bytes:
    inner = EmailMessage()
    inner["Message-ID"] = "<inner@example.com>"
    inner["From"] = "inner@example.com"
    inner["Subject"] = "Forwarded note"
    inner.set_content("Inner message body.")

    msg = EmailMessage()
    msg["Message-ID"] = "<with-att@example.com>"
    msg["From"] = "Steven <steven@x.com>"
    msg["To"] = "maria@x.com"
    msg["Subject"] = "Deck list and receipt"
    msg["Date"] = "Tue, 16 Jan 2024 11:00:00 +0000"
    msg.set_content("See attached files.")
    msg.add_attachment(b"%PDF-1.4\n%fake\n", maintype="application", subtype="pdf", filename="receipt.pdf")
    msg.add_attachment(b"col1,col2\n1,2\n", maintype="text", subtype="csv", filename="cards.csv")
    msg.add_attachment(inner, filename="forwarded.eml")
    return msg.as_bytes()


def _make_pdf(lines: list[tuple[int, str]]) -> bytes:
    fitz = pytest.importorskip("fitz")
    doc = fitz.open()
    page = doc.new_page()
    y = 72
    for size, text in lines:
        page.insert_text((72, y), text, fontsize=size)
        y += size * 2
    return doc.tobytes()


def _email_with_file(
    message_id: str,
    data: bytes,
    *,
    filename: str = "file.pdf",
    maintype: str = "application",
    subtype: str = "pdf",
    date: str = "Mon, 15 Jan 2024 10:00:00 +0000",
) -> bytes:
    msg = EmailMessage()
    msg["Message-ID"] = message_id
    msg["From"] = "steven@x.com"
    msg["To"] = "maria@x.com"
    msg["Subject"] = "Attachment test"
    msg["Date"] = date
    msg.set_content("Body text.")
    msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
    return msg.as_bytes()


def _simulated_pageindex_adapter() -> MagicMock:
    adapter = MagicMock()
    adapter.model = "heavy"
    adapter.client.ask = AsyncMock()
    adapter.client.default_model = "m"
    adapter.ask = AsyncMock(return_value="stub summary")
    return adapter


@pytest.mark.asyncio
async def test_random_mutations_never_raise():
    rng = random.Random(7)
    seeds = [bytearray(_build_sample_email()), bytearray(_build_sample_email_with_attachments())]
    extractor = EmailExtractor()

    for base in seeds:
        for _ in range(300):
            buf = bytearray(base)
            for _ in range(rng.randint(1, 12)):
                op = rng.randrange(4)
                if op == 0 and buf:
                    # Mutate a random byte (including NUL and invalid UTF-8 bytes).
                    idx = rng.randrange(len(buf))
                    buf[idx] = rng.choice([0x00, 0x0A, 0x0D, 0x20, 0x3A, 0x3C, 0x3E, 0x40, 0xFF, rng.randrange(256)])
                elif op == 1 and len(buf) > 4:
                    # Delete a slice.
                    start = rng.randrange(len(buf))
                    end = min(len(buf), start + rng.randint(1, 32))
                    del buf[start:end]
                elif op == 2:
                    # Insert random bytes.
                    idx = rng.randrange(len(buf) + 1)
                    chunk = bytes(rng.randrange(256) for _ in range(rng.randint(1, 24)))
                    buf[idx:idx] = chunk
                elif buf:
                    # Duplicate a header/body chunk.
                    start = rng.randrange(len(buf))
                    end = min(len(buf), start + rng.randint(1, 24))
                    idx = rng.randrange(len(buf) + 1)
                    buf[idx:idx] = buf[start:end]

            mutated = bytes(buf)
            if not mutated.strip():
                with pytest.raises(ValueError):
                    await extractor.extract(mutated)
                continue

            nodes, edges = await extractor.extract(mutated)
            _assert_clean_postgres_text(nodes, edges)


@pytest.mark.asyncio
async def test_same_file_two_names_is_one_attachment(tmp_path: Path):
    from parrot.knowledge.pageindex.toolkit import PageIndexToolkit

    pdf_bytes = _make_pdf(
        [
            (22, "Returns guide"),
            (11, "Return within 30 days with the receipt."),
            (18, "Exceptions"),
            (11, "Opened cards cannot be returned."),
        ]
    )
    sha = hashlib.sha256(pdf_bytes).hexdigest()
    expected_uri = f"sha256:{sha}"
    expected_id = _make_node_id(expected_uri, "__root__")

    toolkit = PageIndexToolkit(adapter=_simulated_pageindex_adapter(), storage_dir=tmp_path / "trees")
    loader_extractor = LoaderExtractor(toolkit=toolkit)
    loader_extractor.extract = AsyncMock(wraps=loader_extractor.extract)  # type: ignore[method-assign]
    extractor = EmailExtractor(loader_extractor=loader_extractor)

    raw_a = _email_with_file("<pdf-a@x.com>", pdf_bytes, filename="guide.pdf")
    raw_b = _email_with_file("<pdf-b@x.com>", pdf_bytes, filename="renamed.pdf")

    (nodes_a, edges_a), (nodes_b, edges_b) = await asyncio.gather(
        extractor.extract(raw_a),
        extractor.extract(raw_b),
    )

    assert loader_extractor.extract.call_count == 1
    assert loader_extractor.extract.call_args.kwargs["source_uri"] == expected_uri

    att_a = next(n for n in nodes_a if n.domain_tags.get("entity_type") == "attachment")
    att_b = next(n for n in nodes_b if n.domain_tags.get("entity_type") == "attachment")
    assert att_a.node_id == expected_id
    assert att_b.node_id == expected_id
    assert att_a.source_uri == expected_uri
    assert att_a.source_date is None
    assert att_a.domain_tags["sha256"] == sha
    assert att_a.domain_tags["media_type"] == "application/pdf"
    assert att_a.domain_tags["size"] == len(pdf_bytes)
    assert "file_names" not in att_a.domain_tags
    assert "filename" not in att_a.domain_tags

    assert nodes_a[0].domain_tags["attachments"] == [expected_id]
    assert nodes_b[0].domain_tags["attachments"] == [expected_id]

    edge_a = next(e for e in edges_a if e.source_id == "email:pdf-a@x.com" and e.target_id == expected_id)
    edge_b = next(e for e in edges_b if e.source_id == "email:pdf-b@x.com" and e.target_id == expected_id)
    assert edge_a.kind == EdgeKind.CONTAINS
    assert edge_a.source_date == nodes_a[0].source_date
    assert edge_a.domain_tags == {"file_names": ["guide.pdf"]}
    assert edge_b.domain_tags == {"file_names": ["renamed.pdf"]}

    trees = await toolkit.list_trees()
    sections_a = [n for n in nodes_a if n.kind == NodeKind.SECTION]
    sections_b = [n for n in nodes_b if n.kind == NodeKind.SECTION]
    assert sections_a
    assert trees == [expected_id]
    assert len(sections_a) == len(sections_b)
    for sec in (*sections_a, *sections_b):
        assert sec.source_uri == expected_uri
        assert sec.domain_tags.get("pageindex_tree_id") == expected_id
        assert sec.content_ref is not None
        assert sec.content_ref.startswith(f"pageindex://{expected_id}/")
    # Mutating returned section copies must not pollute cached sections.
    sections_a[0].embedding_ref = "mutated"
    assert sections_b[0].embedding_ref is None

    # Same file attached twice with two names in one email produces one edge with both names.
    dup = EmailMessage()
    dup["Message-ID"] = "<dup-att@x.com>"
    dup["From"] = "steven@x.com"
    dup.set_content("Two copies of one file.")
    dup.add_attachment(pdf_bytes, maintype="application", subtype="pdf", filename="first.pdf")
    dup.add_attachment(pdf_bytes, maintype="application", subtype="pdf", filename="second.pdf")
    dup_nodes, dup_edges = await extractor.extract(dup.as_bytes())
    assert loader_extractor.extract.call_count == 1
    dup_att_nodes = [n for n in dup_nodes if n.domain_tags.get("entity_type") == "attachment"]
    assert [n.node_id for n in dup_att_nodes] == [expected_id]
    dup_att_edges = [e for e in dup_edges if e.source_id == "email:dup-att@x.com" and e.target_id == expected_id]
    assert len(dup_att_edges) == 1
    assert dup_att_edges[0].domain_tags == {"file_names": ["first.pdf", "second.pdf"]}


@pytest.mark.asyncio
async def test_edited_file_is_another_attachment():
    extractor = EmailExtractor()
    data_v1 = b"%PDF-1.4\nhello world\n"
    data_v2 = b"%PDF-1.4\nhello worle\n"

    nodes_1, _ = await extractor.extract(_email_with_file("<v1@x.com>", data_v1, filename="report.pdf"))
    nodes_2, _ = await extractor.extract(_email_with_file("<v2@x.com>", data_v2, filename="report.pdf"))

    att_1 = next(n for n in nodes_1 if n.domain_tags.get("entity_type") == "attachment")
    att_2 = next(n for n in nodes_2 if n.domain_tags.get("entity_type") == "attachment")

    assert att_1.node_id != att_2.node_id
    assert att_1.domain_tags["sha256"] != att_2.domain_tags["sha256"]
    assert att_1.source_uri != att_2.source_uri


@pytest.mark.asyncio
async def test_file_name_never_reaches_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    pdf_bytes = b"%PDF-1.4\nminimal payload\n"
    sha = hashlib.sha256(pdf_bytes).hexdigest()
    expected_uri = f"sha256:{sha}"
    expected_id = _make_node_id(expected_uri, "__root__")
    seen_calls: list[dict[str, Any]] = []

    class _RecordingLoaderExtractor:
        async def extract(
            self, loader: object, source: str, *, source_uri: str | None = None
        ) -> tuple[list[UniversalNode], list[UniversalEdge]]:
            src_path = Path(source)
            seen_calls.append(
                {
                    "source": source,
                    "name": src_path.name,
                    "source_uri": source_uri,
                    "existed": src_path.exists(),
                    "bytes": src_path.read_bytes() if src_path.exists() else b"",
                    "parent": src_path.parent,
                }
            )
            root = UniversalNode(
                node_id=expected_id,
                kind=NodeKind.DOCUMENT,
                title=source_uri or source,
                source_uri=source_uri or source,
                summary="Recorded summary",
                domain_tags={"hierarchical": True},
            )
            return [root], []

    monkeypatch.setattr(GraphIndexBuilder, "_loader_for", staticmethod(lambda uri: object()))

    hostile_name = "../../x.pdf"
    raw = _email_with_file("<hostile@x.com>", pdf_bytes, filename=hostile_name)
    extractor = EmailExtractor(loader_extractor=_RecordingLoaderExtractor())  # type: ignore[arg-type]
    nodes, edges = await extractor.extract(raw)

    assert len(seen_calls) == 1
    call = seen_calls[0]
    assert call["existed"] is True
    assert call["bytes"] == pdf_bytes
    assert call["name"] == f"{sha}.pdf"
    assert call["source_uri"] == expected_uri
    assert "x.pdf" not in call["source"]
    assert ".." not in call["source"]

    # Temporary file and directory are removed after extraction.
    assert not Path(call["source"]).exists()
    assert not call["parent"].exists()
    assert not (tmp_path / "x.pdf").exists()

    att = next(n for n in nodes if n.domain_tags.get("entity_type") == "attachment")
    assert att.node_id == expected_id
    assert hostile_name not in att.title
    assert hostile_name not in att.source_uri
    assert hostile_name not in str(att.domain_tags)

    att_edge = next(e for e in edges if e.source_id == "email:hostile@x.com" and e.target_id == expected_id)
    assert att_edge.domain_tags == {"file_names": [hostile_name]}


@pytest.mark.asyncio
async def test_size_limit():
    pdf_bytes = b"%PDF-1.4\n" + (b"A" * 200)
    sha = hashlib.sha256(pdf_bytes).hexdigest()
    expected_id = _make_node_id(f"sha256:{sha}", "__root__")
    raw = _email_with_file("<big@x.com>", pdf_bytes, filename="huge.pdf")

    spy = MagicMock()
    spy.extract = AsyncMock(return_value=([], []))
    extractor = EmailExtractor(loader_extractor=spy, max_attachment_bytes=100)
    nodes, edges = await extractor.extract(raw)

    spy.extract.assert_not_called()
    att = next(n for n in nodes if n.domain_tags.get("entity_type") == "attachment")
    assert att.node_id == expected_id
    assert att.domain_tags["size"] == len(pdf_bytes)
    assert att.domain_tags["media_type"] == "application/pdf"
    assert any(e.source_id == "email:big@x.com" and e.target_id == expected_id for e in edges)

    # Without loader_extractor at all: same attachment node, never opened.
    no_loader_nodes, _ = await EmailExtractor().extract(raw)
    no_loader_att = next(n for n in no_loader_nodes if n.domain_tags.get("entity_type") == "attachment")
    assert no_loader_att == att


@pytest.mark.asyncio
async def test_unreadable_pdf_keeps_its_node(monkeypatch: pytest.MonkeyPatch):
    broken_pdf = b"%PDF-broken"
    sha = hashlib.sha256(broken_pdf).hexdigest()
    expected_uri = f"sha256:{sha}"
    expected_id = _make_node_id(expected_uri, "__root__")
    raw = _email_with_file("<broken@x.com>", broken_pdf, filename="broken.pdf")

    # 1. Real LoaderExtractor against broken PDF bytes: does not raise, node stays.
    real_extractor = EmailExtractor(loader_extractor=LoaderExtractor())
    nodes, edges = await real_extractor.extract(raw)
    att = next(n for n in nodes if n.domain_tags.get("entity_type") == "attachment")
    assert att.node_id == expected_id
    assert att.domain_tags["media_type"] == "application/pdf"
    assert any(e.source_id == "email:broken@x.com" and e.target_id == expected_id for e in edges)

    # 2. _loader_for returning None: does not raise, node stays, and failed read is NOT cached.
    spy = MagicMock()
    spy.extract = AsyncMock(
        return_value=(
            [
                UniversalNode(
                    node_id=expected_id,
                    kind=NodeKind.DOCUMENT,
                    title=expected_uri,
                    source_uri=expected_uri,
                    summary="Recovered later",
                    domain_tags={"flat": True},
                )
            ],
            [],
        )
    )
    retry_extractor = EmailExtractor(loader_extractor=spy)

    monkeypatch.setattr(GraphIndexBuilder, "_loader_for", staticmethod(lambda uri: None))
    nodes_none, _ = await retry_extractor.extract(raw)
    spy.extract.assert_not_called()
    att_none = next(n for n in nodes_none if n.domain_tags.get("entity_type") == "attachment")
    assert att_none.node_id == expected_id
    assert att_none.summary is None

    # A later email retries because the failed read was not remembered.
    monkeypatch.setattr(GraphIndexBuilder, "_loader_for", staticmethod(lambda uri: object()))
    raw_retry = _email_with_file("<retry@x.com>", broken_pdf, filename="retry.pdf")
    nodes_ok, _ = await retry_extractor.extract(raw_retry)
    assert spy.extract.call_count == 1
    att_ok = next(n for n in nodes_ok if n.domain_tags.get("entity_type") == "attachment")
    assert att_ok.node_id == expected_id
    assert att_ok.summary == "Recovered later"


@pytest.mark.asyncio
async def test_declared_type_does_not_change_the_node():
    pdf_bytes = b"%PDF-1.4\nsame bytes\n"
    raw_pdf = _email_with_file(
        "<typed-pdf@x.com>", pdf_bytes, filename="doc.pdf", maintype="application", subtype="pdf"
    )
    raw_octet = _email_with_file(
        "<typed-bin@x.com>", pdf_bytes, filename="mystery.bin", maintype="application", subtype="octet-stream"
    )

    extractor = EmailExtractor()
    nodes_pdf, _ = await extractor.extract(raw_pdf)
    nodes_octet, _ = await extractor.extract(raw_octet)

    att_pdf = next(n for n in nodes_pdf if n.domain_tags.get("entity_type") == "attachment")
    att_octet = next(n for n in nodes_octet if n.domain_tags.get("entity_type") == "attachment")
    assert att_pdf == att_octet
    assert att_pdf.domain_tags["media_type"] == "application/pdf"

    # Non-PDF bytes declared as application/pdf are NEVER opened by loader_extractor.
    spy = MagicMock()
    spy.extract = AsyncMock(return_value=([], []))
    spoof_raw = _email_with_file(
        "<spoof@x.com>", b"plain text pretending to be pdf", filename="fake.pdf", maintype="application", subtype="pdf"
    )
    spoof_nodes, _ = await EmailExtractor(loader_extractor=spy).extract(spoof_raw)
    spy.extract.assert_not_called()
    spoof_att = next(n for n in spoof_nodes if n.domain_tags.get("entity_type") == "attachment")
    assert spoof_att.domain_tags["media_type"] == "application/pdf"


@pytest.mark.asyncio
async def test_attached_message_and_inline_image():
    inner_pdf = b"%PDF-1.4\ninner pdf"
    inner = EmailMessage()
    inner["Message-ID"] = "<inner-msg@x.com>"
    inner["From"] = "secret@x.com"
    inner["To"] = "someone@x.com"
    inner["Subject"] = "Inner secret"
    inner.set_content("Should not be extracted as an email node.")
    inner.add_attachment(inner_pdf, maintype="application", subtype="pdf", filename="inner.pdf")

    msg = EmailMessage()
    msg["Message-ID"] = "<outer-msg@x.com>"
    msg["From"] = "steven@x.com"
    msg["To"] = "maria@x.com"
    msg["Subject"] = "Has inline image and attached message"
    msg.set_content("Plain fallback.")
    msg.add_alternative('<html><body><p>See logo:</p><img src="cid:logo123"></body></html>', subtype="html")
    html_part = msg.get_body(preferencelist=("html",))
    assert html_part is not None
    html_part.add_related(b"\x89PNG\r\n\x1a\ninline-logo", maintype="image", subtype="png", cid="<logo123>")
    msg.add_attachment(inner, filename="forwarded.eml")
    msg.add_attachment(b"\x89PNG\r\n\x1a\nattached-photo", maintype="image", subtype="png", filename="photo.png")

    nodes, edges = await EmailExtractor().extract(msg.as_bytes())

    # Inline HTML image is ignored; attached message and explicit attached photo become attachment nodes.
    att_nodes = [n for n in nodes if n.domain_tags.get("entity_type") == "attachment"]
    media_types = sorted(n.domain_tags["media_type"] for n in att_nodes)
    assert media_types == ["image/png", "message/rfc822"]

    # The attached message is NOT opened: no inner email, inner person, or inner PDF node.
    node_ids = {n.node_id for n in nodes}
    assert "email:inner-msg@x.com" not in node_ids
    assert "person:secret@x.com" not in node_ids
    inner_pdf_sha = hashlib.sha256(inner_pdf).hexdigest()
    inner_pdf_id = _make_node_id(f"sha256:{inner_pdf_sha}", "__root__")
    assert inner_pdf_id not in node_ids

    # Check edge file_names for the attached message and photo.
    att_edges = {
        e.target_id: e.domain_tags
        for e in edges
        if e.source_id == "email:outer-msg@x.com" and e.kind == EdgeKind.CONTAINS
    }
    assert sorted(tags.get("file_names") for tags in att_edges.values()) == [["forwarded.eml"], ["photo.png"]]


@pytest.mark.asyncio
async def test_file_inside_alternative():
    alt = MIMEMultipart("alternative")
    alt["Message-ID"] = "<alt-file@x.com>"
    alt["From"] = "steven@x.com"
    alt["Subject"] = "Weird client layout"
    alt.attach(MIMEText("Plain text body.", "plain"))
    alt.attach(MIMEText("<p>HTML body.</p>", "html"))
    pdf_bytes = b"%PDF-1.4\ninside alternative\n"
    pdf_part = MIMEApplication(pdf_bytes, _subtype="pdf")
    pdf_part.add_header("Content-Disposition", "inline", filename="hidden.pdf")
    alt.attach(pdf_part)

    raw = alt.as_bytes()
    parsed = message_from_bytes(raw, policy=policy.default)
    # Standard iter_attachments misses files placed inside multipart/alternative.
    assert list(parsed.iter_attachments()) == []

    sha = hashlib.sha256(pdf_bytes).hexdigest()
    expected_id = _make_node_id(f"sha256:{sha}", "__root__")
    nodes, edges = await EmailExtractor().extract(raw)

    att_nodes = [n for n in nodes if n.domain_tags.get("entity_type") == "attachment"]
    assert [n.node_id for n in att_nodes] == [expected_id]
    att_edge = next(e for e in edges if e.source_id == "email:alt-file@x.com" and e.target_id == expected_id)
    assert att_edge.domain_tags == {"file_names": ["hidden.pdf"]}


@pytest.mark.asyncio
async def test_media_type_is_clean():
    raw = (
        b"Message-ID: <nul-ct@x.com>\r\n"
        b"From: steven@x.com\r\n"
        b"Subject: Dirty content type\r\n"
        b'Content-Type: multipart/mixed; boundary="BOUND"\r\n'
        b"\r\n"
        b"--BOUND\r\n"
        b"Content-Type: text/plain\r\n"
        b"\r\n"
        b"Hello.\r\n"
        b"--BOUND\r\n"
        b'Content-Type: application/x-custom\x00evil; name="a\x00b.bin"\r\n'
        b'Content-Disposition: attachment; filename="a\x00b.bin"\r\n'
        b"\r\n"
        b"payload-bytes\r\n"
        b"--BOUND--\r\n"
    )
    nodes, edges = await EmailExtractor().extract(raw)
    _assert_clean_postgres_text(nodes, edges)

    att_nodes = [n for n in nodes if n.domain_tags.get("entity_type") == "attachment"]
    assert len(att_nodes) == 1
    assert "\x00" not in att_nodes[0].domain_tags["media_type"]
    att_edge = next(e for e in edges if e.source_id == "email:nul-ct@x.com" and e.target_id == att_nodes[0].node_id)
    assert att_edge.domain_tags == {"file_names": ["ab.bin"]}


@pytest.mark.asyncio
async def test_loader_extractor_source_uri_default_and_override(tmp_path: Path):
    doc_path = tmp_path / "notes.md"
    doc_path.write_text("# Section One\n\nSome content here.\n", encoding="utf-8")

    loader = PlainTextLoader(str(doc_path))
    extractor = LoaderExtractor()

    default_nodes, _ = await extractor.extract(loader, str(doc_path))
    assert default_nodes
    assert default_nodes[0].node_id == _make_node_id(str(doc_path), "__root__")
    assert default_nodes[0].source_uri == str(doc_path)

    custom_uri = "sha256:0123456789abcdef"
    override_nodes, _ = await extractor.extract(loader, str(doc_path), source_uri=custom_uri)
    assert override_nodes
    assert override_nodes[0].node_id == _make_node_id(custom_uri, "__root__")
    assert override_nodes[0].source_uri == custom_uri
    assert all(n.source_uri == custom_uri for n in override_nodes)


@pytest.mark.asyncio
async def test_empty_message_raises():
    extractor = EmailExtractor()
    for empty in (b"", b"   ", b"\r\n\t \n"):
        with pytest.raises(ValueError, match="empty message"):
            await extractor.extract(empty)


def test_lazy_export_does_not_load_bs4():
    src_dir = str(Path(__file__).resolve().parents[3] / "src")
    existing_pp = os.environ.get("PYTHONPATH", "")
    env = {
        **os.environ,
        "PYTHONPATH": f"{src_dir}:{existing_pp}" if existing_pp else src_dir,
    }
    script = (
        "import sys; "
        "import parrot.knowledge.graphindex.extractors as ex; "
        "assert 'bs4' not in sys.modules, 'bs4 was eagerly loaded'; "
        "assert 'EmailExtractor' in ex.__all__, f'missing from __all__ in {ex.__file__}'; "
        "cls = ex.EmailExtractor; "
        "assert cls.__name__ == 'EmailExtractor'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout!r}\nstderr={proc.stderr!r}"
